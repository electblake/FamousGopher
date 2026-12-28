import argparse
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import qt_themes
from PySide6.QtCore import QProcess, QSettings, QSignalBlocker, Qt, QUrl
from PySide6.QtGui import QActionGroup, QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QDockWidget, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QPlainTextEdit, QTableWidget, QTableWidgetItem,
    QTabBar, QTabWidget,
    QVBoxLayout, QWidget,
)

from .api_providers import API_PROVIDERS, TMDB, WIKIPEDIA
from .browser import BrowserSession
from .credentials import SessionCredentials, WindowsCredentials
from .graph import GraphPanel, describe
from .library import Library
from .paths import directories
from .person_choice import PersonChoice, person_labels
from .person_links import PersonLinks
from .profile_properties import ProfileProperties
from .profile_review import ProfileReview
from .profiles import BrowserProfiles, button, row
from .provider_settings import TMDbSettings
from .providers import PROVIDERS
from .update_dialog import UpdateDialog
from .updates import install_after_exit

APP_ICON = Path(__file__).resolve().parent.parent / "assets" / "FamousGopher-icon.ico"


class SessionSettings:
    def __init__(self):
        self.values = {}

    def contains(self, key):
        return key in self.values

    def value(self, key, default=None, *, type=None):
        value = self.values.get(key, default)
        return type(value) if type is not None else value

    def setValue(self, key, value):
        self.values[key] = value


class Window(QMainWindow):
    def __init__(self, root, settings, credentials=None):
        super().__init__()
        self.root = root
        self.settings = settings
        self.credentials = credentials
        self.library = Library(root)
        self.search_person = None
        self.shown_person = None
        self.scan_target = None
        self.update_installer = None
        self.scan_cancelled = False
        self.browser_worker = False
        self.setWindowTitle("FamousGopher")
        icon = QIcon(str(APP_ICON.resolve(strict=True)))
        QApplication.instance().setWindowIcon(icon)
        self.setWindowIcon(icon)
        self.resize(1180, 640)
        self.view_menu = self.menuBar().addMenu("&View")
        self.themes()
        help_menu = self.menuBar().addMenu("&Help")
        self.update_action = help_menu.addAction("Check for updates…", self.show_updates)
        self.workspace = QTabWidget()
        self.setCentralWidget(self.workspace)
        search = QWidget()
        self.workspace.addTab(search, "Search")
        self.graph = GraphPanel(self.library, self.settings)
        self.graph_request = None
        self.graph_lookup = None
        self.graph.title_search_requested.connect(self.search_from_graph)
        self.graph.view.search_requested.connect(self.search_graph_node)
        self.graph.view.links_requested.connect(self.manage_graph_links)
        self.graph.view.source_requested.connect(self.open_graph_source)
        self.graph.view.explore_requested.connect(self.explore_graph_node)
        self.graph.view.add_requested.connect(self.add_graph_node)
        self.workspace.addTab(self.graph, "Graph")
        self.active_workspace = search
        self.workspace_history = [search]
        self.provider_tabs = {}
        self.workspace.setTabsClosable(True)
        for index in range(2):
            for side in (QTabBar.LeftSide, QTabBar.RightSide):
                self.workspace.tabBar().setTabButton(index, side, None)
        self.workspace.tabCloseRequested.connect(self.close_provider_settings)
        self.workspace.currentChanged.connect(self.workspace_changed)
        body = QVBoxLayout(search)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Person, movie, or TV show")
        self.search = button("Search", self.search_catalog)
        self.visit = button("Scan providers", self.start_scan)
        self.results = QListWidget()
        self.results.setAccessibleName("Search results")
        self.results.setWordWrap(True)
        self.results.setStyleSheet("selection-color: palette(highlighted-text);"
                                   "selection-background-color: palette(highlight);")
        self.results.currentItemChanged.connect(self.refresh_result_action)
        self.results.itemActivated.connect(self.open_search_result)
        self.result_action = button("Open profile", self.open_search_result)
        self.result_status = QLabel()
        self.query.returnPressed.connect(self.search.click)
        self.query.textChanged.connect(self.refresh_controls)
        self.query.textEdited.connect(self.clear_result)
        self.clear_button = button("Clear", self.clear)
        body.addLayout(row(self.query, self.search, self.visit, self.clear_button))
        body.addWidget(self.results, 1)
        body.addWidget(self.result_status)
        actions = row(self.result_action)
        actions.addStretch()
        body.addLayout(actions)
        self.providers_panel()
        self.history = QListWidget()
        self.history.setAccessibleName("People")
        self.history.setStyleSheet("selection-color: palette(highlighted-text);"
                                   "selection-background-color: palette(highlight);")
        self.history.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history.customContextMenuRequested.connect(self.people_menu)
        self.history.itemSelectionChanged.connect(self.people_selected)
        self.history.itemClicked.connect(self.people_clicked)
        library = QWidget()
        layout = QVBoxLayout(library)
        layout.addWidget(self.history)
        self.add_to_graph = button("Add to Graph", self.add_selected_person)
        layout.addWidget(self.add_to_graph)
        self.people_dock = self.dock("People", "peopleDock", library, Qt.RightDockWidgetArea)
        self.profiles = BrowserProfiles(self)
        self.profiles.setObjectName("browserProfiles")
        self.addDockWidget(Qt.LeftDockWidgetArea, self.profiles)
        self.splitDockWidget(self.providers_dock, self.profiles, Qt.Vertical)
        self.view_menu.addAction(self.profiles.toggleViewAction())
        self.profiles.open_requested.connect(
            lambda path: self.run_worker("open", path, "about:blank"))
        self.details = ProfileProperties()
        person_panel = QWidget()
        person_layout = QVBoxLayout(person_panel)
        person_layout.setContentsMargins(0, 0, 0, 0)
        person_layout.addWidget(self.details)
        self.review_button = button("Review values…", self.review_selected)
        self.links_button = button("Links…", self.manage_links)
        person_layout.addLayout(row(self.review_button, self.links_button))
        self.merge_button = button("Merge duplicate…", self.merge_selected)
        person_layout.addWidget(self.merge_button)
        self.person_dock = self.dock("Profile", "person", person_panel, Qt.RightDockWidgetArea)
        self.graph.view.focused.connect(self.graph_focused)
        self.splitDockWidget(self.people_dock, self.person_dock, Qt.Vertical)
        self.activity_panel()
        self.extraction_docks = (self.providers_dock, self.profiles, self.activity)
        self.extraction_visibility = {
            dock: settings.value(f"view/{dock.objectName()}", dock is not self.activity, type=bool)
            for dock in self.extraction_docks
        }
        self.resizeDocks([self.providers_dock, self.people_dock], [380, 320], Qt.Horizontal)
        self.resizeDocks([self.people_dock, self.person_dock], [220, 390], Qt.Vertical)
        self.process = QProcess(self)
        self.browser = BrowserSession(self)
        self.browser_command = None
        self.cancel_scan_button = button("Cancel scan", self.cancel_scan)
        self.statusBar().addPermanentWidget(self.cancel_scan_button)
        self.statusBar().hide()
        self.process.started.connect(self.send_worker_input)
        self.process.readyReadStandardError.connect(self.show_stderr)
        self.process.finished.connect(self.finished)
        self.process.stateChanged.connect(self.refresh_controls)
        self.browser.ready.connect(self.start_browser_worker)
        self.browser.finished.connect(self.browser_finished)
        self.browser.errorOccurred.connect(self.browser_error)
        self.browser.stateChanged.connect(self.refresh_controls)
        self.populate_history()
        self.clear()
        self.refresh_controls()
        if settings.contains("geometry"):
            self.restoreGeometry(settings.value("geometry"))
            self.restoreState(settings.value("dockState"), 2)
        for dock, visible in self.extraction_visibility.items():
            dock.setVisible(visible)

    def providers_panel(self):
        sources = (*PROVIDERS, *API_PROVIDERS)
        self.sites = QTableWidget(len(sources), 2)
        self.sites.setHorizontalHeaderLabels(["Site", "Last"])
        self.sites.verticalHeader().hide()
        self.sites.horizontalHeader().setStretchLastSection(True)
        self.sites.setMinimumWidth(380)
        self.sites.setColumnWidth(0, 175)
        self.sites.setColumnWidth(1, 95)
        self.sites.setFixedHeight(self.sites.horizontalHeader().sizeHint().height()
                                    + self.sites.rowHeight(0) * len(sources) + 2 * self.sites.frameWidth())
        self.sites.setEditTriggers(QTableWidget.NoEditTriggers)
        self.sites.setSelectionBehavior(QTableWidget.SelectRows)
        self.sites.setSelectionMode(QTableWidget.SingleSelection)
        self.hosts = {}
        for index, site in enumerate(sources):
            host = QTableWidgetItem("TMDB" if site == TMDB else site.removeprefix("www."))
            enabled = self.settings.value(f"enabled/{site}", False, type=bool)
            host.setCheckState(Qt.Checked if enabled else Qt.Unchecked)
            host.setData(Qt.UserRole, site)
            self.hosts[site] = host
            self.sites.setItem(index, 0, host)
            self.sites.setItem(index, 1, QTableWidgetItem())
            self.refresh_last_used(site)
        self.sites.itemChanged.connect(self.toggle_site)
        self.sites.itemDoubleClicked.connect(self.provider_double_clicked)
        open_settings = QShortcut(QKeySequence(Qt.Key_Return), self.sites)
        open_settings.setContext(Qt.WidgetWithChildrenShortcut)
        open_settings.activated.connect(self.open_selected_provider_settings)
        self.sites.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sites.customContextMenuRequested.connect(self.provider_menu)
        self.providers_dock = self.dock("Providers", "providers", self.sites, Qt.LeftDockWidgetArea)

    def activity_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.output = QPlainTextEdit(readOnly=True)
        copy_output = button("Copy", lambda: QApplication.clipboard().setText(self.output.toPlainText()))
        clear_output = button("Clear", self.output.clear)
        actions = row(copy_output, clear_output)
        actions.addStretch()
        layout.addLayout(actions)
        layout.addWidget(self.output)

        def refresh_actions():
            has_output = not self.output.document().isEmpty()
            copy_output.setEnabled(has_output)
            clear_output.setEnabled(has_output)

        self.output.textChanged.connect(refresh_actions)
        refresh_actions()
        self.activity = self.dock("Activity", "activity", panel, Qt.BottomDockWidgetArea)

    def provider_menu(self, point):
        index = self.sites.rowAt(point.y())
        if index >= 0:
            site = self.sites.item(index, 0).data(Qt.UserRole)
            menu = QMenu(self.sites)
            menu.addAction("Settings", lambda: self.open_provider_settings(site))
            menu.addAction("Open in Chrome",
                           lambda: self.run_worker("open", str(self.profiles.profile), f"https://{site}/"))
            if site == TMDB:
                menu.addAction("About TMDB", self.about_tmdb)
            menu.exec(self.sites.viewport().mapToGlobal(point))

    def provider_double_clicked(self, item):
        if item.column() == 0:
            self.open_provider_settings(item.data(Qt.UserRole))

    def open_selected_provider_settings(self):
        row_index = self.sites.currentRow()
        if row_index >= 0:
            self.open_provider_settings(self.sites.item(row_index, 0).data(Qt.UserRole))

    def open_provider_settings(self, provider):
        if provider not in self.provider_tabs:
            panel = TMDbSettings(self.credentials) if provider == TMDB else QWidget()
            self.provider_tabs[provider] = panel
            self.workspace.addTab(panel, f"{self.hosts[provider].text()} Settings")
        self.workspace.setCurrentWidget(self.provider_tabs[provider])

    def close_provider_settings(self, index):
        panel = self.workspace.widget(index)
        for provider, page in self.provider_tabs.items():
            if page is panel:
                if self.workspace.currentWidget() is panel:
                    previous = self.workspace_history[-2]
                    self.workspace.setCurrentWidget(previous)
                self.workspace_history.remove(panel)
                self.workspace.removeTab(index)
                del self.provider_tabs[provider]
                panel.deleteLater()
                return

    def about_tmdb(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("About TMDB")
        layout = QVBoxLayout(dialog)
        logo = QSvgWidget(str(APP_ICON.with_name("TMDB-logo.svg").resolve(strict=True)))
        logo.setFixedSize(111, 80)
        logo.setAccessibleName("The Movie Database")
        layout.addWidget(logo, alignment=Qt.AlignHCenter)
        layout.addWidget(QLabel("This product uses the TMDB API but is not endorsed or certified by TMDB."))
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def toggle_site(self, item):
        if item.column() == 0:
            site = item.data(Qt.UserRole)
            self.settings.setValue(f"enabled/{site}", item.checkState() == Qt.Checked)
            self.refresh_controls()

    def selected_sites(self):
        return [site for site, item in self.hosts.items() if item.checkState() == Qt.Checked]

    def refresh_last_used(self, site):
        used = self.settings.value(f"providers/{site}/last_used", "")
        self.sites.item(self.hosts[site].row(), 1).setText(used if used else "Never")

    def dock(self, title, name, widget, area):
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        self.view_menu.addAction(dock.toggleViewAction())
        return dock

    def themes(self):
        app = QApplication.instance()
        if app.property("systemStyle") is None:
            app.setProperty("systemStyle", app.style().objectName())
            app.setProperty("systemPalette", app.palette())
        menu = self.view_menu.addMenu("&Theme")
        self.theme_group = QActionGroup(self)
        current = self.settings.value("theme", "monokai")
        for name in ["system", *sorted(qt_themes.get_themes())]:
            action = menu.addAction(name.replace("_", " ").title().replace("Github", "GitHub"))
            action.setData(name)
            action.setCheckable(True)
            self.theme_group.addAction(action)
            action.setChecked(name == current)
            if name == "system":
                menu.addSeparator()
        self.theme_group.triggered.connect(lambda action: self.set_theme(action.data()))
        if current != "system":
            self.set_theme(current)

    def set_theme(self, name):
        app = QApplication.instance()
        if name == "system":
            qt_themes.set_theme(None, style=app.property("systemStyle"))
            app.setPalette(app.property("systemPalette"))
        else:
            qt_themes.set_theme(name)
        self.settings.setValue("theme", name)

    def clear(self):
        self.query.clear()
        self.clear_result()

    def clear_result(self):
        self.search_person = None
        self.clear_matches()
        self.show_person(None)

    def clear_matches(self):
        self.results.clear()
        self.result_status.hide()
        self.refresh_result_action()

    def refresh_result_action(self):
        item = self.results.currentItem()
        self.result_action.setVisible(item is not None)
        if item is not None:
            kind, _, _ = item.data(Qt.UserRole)
            self.result_action.setText("Add to Graph" if kind == "title" else "Open profile")

    def show_matches(self, entries):
        self.clear_matches()
        for label, data in entries:
            item = QListWidgetItem(label, self.results)
            item.setData(Qt.UserRole, data)
        if entries:
            self.results.setCurrentRow(0)
        else:
            self.result_status.setText("No matches")
            self.result_status.show()

    def search_from_graph(self, query):
        self.workspace.setCurrentIndex(0)
        self.query.setText(query)
        self.clear_matches()
        self.query.setFocus()
        if query and self.search.isEnabled():
            self.search_catalog()

    def search_graph_node(self, key):
        name = self.library.person(key[1])["name"] if key[0] == "person" else self.graph.descriptions[key][0]
        self.search_from_graph(name)

    def explore_graph_node(self, key):
        if self.graph.isolated is not None:
            self.graph.isolate(key)
        if self.graph_request is None or not self.graph_request[1]:
            self.graph_request = (key, False)
        self.start_graph_request()

    def add_graph_node(self, key):
        self.graph_request = (key, True)
        self.start_graph_request()

    def start_graph_request(self):
        if self.graph_request is None or self.process.state() != QProcess.NotRunning or self.browser_command:
            return
        key, add = self.graph_request
        self.graph_request = None
        if not add and (self.workspace.currentWidget() is not self.graph or self.graph.view.anchor != key):
            return
        kind, identifier = key
        if kind == "title":
            if identifier.startswith("tmdb:"):
                action = "title-read" if add else "graph-title-preview"
                self.request_graph_record(key, action, identifier, add)
            elif add:
                self.graph.show_record(key)
            return
        if kind == "person":
            if add and self.library.person(identifier)["scanned"] is not None:
                self.graph.show_record(key)
                return
            sources = self.library.profile_sources(identifier)
            identifier = next((source["source_id"] for source in sources
                               if source["provider"] == "themoviedb.org"), None)
        if identifier is not None:
            action = "graph-person-add" if add else "graph-person-preview"
            self.request_graph_record(key, action, identifier, add)
        elif add:
            self.graph.show_record(key)

    def request_graph_record(self, key, action, identifier, add):
        if not add and (self.credentials is None or self.credentials.read() is None):
            return
        self.graph_lookup = key
        self.run_worker(action, TMDB, identifier)

    def preview_graph_title(self, root, cast):
        previews = []
        for identifier, name, url, _ in cast:
            person_id = self.library.linked_person({"id": identifier, "url": url})
            key = ("person", person_id) if person_id is not None else ("tmdb-person", identifier)
            previews.append((key, (name, describe(name, "person", None), "person"), None))
        self.graph.set_preview(root, previews)

    def preview_graph_person(self, root, person):
        previews = []
        for credit in person["screen_credits"]:
            if credit["role"] == "cast":
                identifier, name, kind, year = credit["title"]
                previews.append((("title", identifier), (name, describe(name, kind, year), kind),
                                 credit["report"].get("popularity")))
        self.graph.set_preview(root, previews)

    def manage_graph_links(self, key):
        self.graph.view.focus_node(key)
        self.manage_links()

    def open_graph_source(self, key):
        source_id = key[1]
        if source_id.startswith("tmdb:"):
            _, media, identifier = source_id.split(":")
            url = f"https://{TMDB}/{media}/{identifier}"
        else:
            url = f"https://www.imdb.com/title/{source_id}/"
        QDesktopServices.openUrl(QUrl(url))

    def search_catalog(self):
        self.clear_matches()
        self.run_worker("search", TMDB, self.query.text().strip())

    def open_search_result(self):
        kind, provider, source_id = self.results.currentItem().data(Qt.UserRole)
        if kind == "title":
            self.run_worker("title-read", provider, source_id)
        else:
            if kind == "person":
                self.pending = []
                self.scan_target = None
            self.run_worker("api-read", provider, source_id)

    def populate_history(self):
        people = self.library.saved_people()
        names = person_labels(people)
        with QSignalBlocker(self.history):
            self.history.clear()
            for person in people:
                item = QListWidgetItem(names[person["id"]], self.history)
                item.setData(Qt.UserRole, person["id"])
        self.select_history(self.shown_person)

    def select_history(self, person_id):
        item = next((self.history.item(index) for index in range(self.history.count())
                     if self.history.item(index).data(Qt.UserRole) == person_id), None)
        with QSignalBlocker(self.history):
            self.history.setCurrentItem(item)
        self.add_to_graph.setEnabled(item is not None)

    def people_selected(self):
        selected = self.history.selectedItems()
        if selected:
            self.load_person(selected[0])
        else:
            if self.workspace.currentWidget() is not self.graph:
                self.search_person = None
            self.show_person(None)

    def load_person(self, item):
        person_id = item.data(Qt.UserRole)
        person = self.show_person(person_id)
        if self.workspace.currentWidget() is not self.graph:
            self.search_person = person_id
            self.query.setText(person["name"])
            self.clear_matches()

    def people_clicked(self, item):
        if self.workspace.currentWidget() is not self.graph and self.search_person != item.data(Qt.UserRole):
            self.load_person(item)

    def add_selected_person(self):
        item, = self.history.selectedItems()
        self.add_person_to_graph(item.data(Qt.UserRole))

    def people_menu(self, point):
        item = self.history.itemAt(point)
        if item is not None:
            person_id = item.data(Qt.UserRole)
            menu = QMenu(self.history)
            action = menu.addAction("Add to Graph")
            if menu.exec(self.history.viewport().mapToGlobal(point)) == action:
                self.add_person_to_graph(person_id)

    def add_person_to_graph(self, person_id):
        self.workspace.setCurrentWidget(self.graph)
        self.graph.show_record(("person", person_id))

    def show_person(self, person_id):
        self.shown_person = person_id
        self.select_history(person_id)
        if person_id is None:
            self.details.set_person(None)
            self.review_button.hide()
            self.links_button.hide()
            self.merge_button.hide()
            return
        person = self.library.person(person_id)
        self.details.set_person(person, self.library.links(person_id))
        self.review_button.setVisible(person["scanned"] is not None)
        self.links_button.show()
        self.merge_button.setVisible(self.library.has_other_person(person_id))
        return person

    def save_person(self, person, target_id=None):
        person_id = self.library.save_person(person, target_id)
        in_graph = self.workspace.currentWidget() is self.graph
        self.populate_history()
        if in_graph:
            self.graph.refresh()
        if self.shown_person is not None:
            self.show_person(self.shown_person)
        elif not in_graph or self.graph.view.anchor is None:
            self.search_person = person_id
            self.show_person(person_id)
        return person_id

    def graph_focused(self, focus):
        if self.workspace.currentWidget() is not self.graph:
            return
        self.show_person(focus[1] if focus is not None and focus[0] == "person" else None)

    def workspace_changed(self, index):
        current = self.workspace.widget(index)
        if current is self.active_workspace:
            return
        was_in_graph = self.active_workspace is self.graph
        self.active_workspace = current
        if current in self.workspace_history:
            self.workspace_history.remove(current)
        self.workspace_history.append(current)
        in_graph = current is self.graph
        if was_in_graph == in_graph:
            return
        for dock in self.extraction_docks:
            if in_graph:
                self.extraction_visibility[dock] = not dock.isHidden()
                dock.hide()
            else:
                dock.setVisible(self.extraction_visibility[dock])
            dock.toggleViewAction().setVisible(not in_graph)
        if in_graph:
            self.graph.refresh()

    def merge_selected(self):
        keep = self.shown_person
        saved = self.library.person(keep)
        people = self.library.people_choices()
        names = person_labels(people)
        choices = [row for row in people if row["id"] != keep]
        choices.sort(key=lambda row: row["name"].casefold() != saved["name"].casefold())
        dialog = PersonChoice(self, "Merge duplicate", f"Keep {names[keep]}", choices, names, "Merge records")
        if dialog.exec() == QDialog.Accepted:
            duplicate = dialog.selected_id()
            self.library.merge_people(keep, duplicate)
            if self.scan_target == duplicate:
                self.scan_target = keep
            if self.search_person == duplicate:
                self.search_person = keep
            self.populate_history()
            if self.workspace.currentWidget() is self.graph:
                focus = ("person", keep) if self.graph.view.anchor == ("person", duplicate) else None
                self.graph.refresh(focus)
            self.show_person(keep)
        dialog.deleteLater()

    def review_selected(self):
        person_id = self.shown_person
        dialog = ProfileReview(self, self.library, person_id)
        dialog.exec()
        dialog.deleteLater()
        self.populate_history()
        if self.workspace.currentWidget() is self.graph:
            self.graph.refresh()
        self.show_person(person_id)

    def manage_links(self):
        person_id = self.shown_person
        dialog = PersonLinks(self, self.library, person_id)
        dialog.exec()
        dialog.deleteLater()
        self.show_person(person_id)

    def save_scan(self, person):
        linked = self.library.linked_person(person)
        if linked is not None:
            return self.save_person(person, linked)
        identifiers = self.library.identifier_matches(person)
        matches = identifiers | self.library.source_matches(person)
        provider = urlsplit(person["url"]).hostname.removeprefix("www.")
        name = " ".join(person["name"].casefold().split())
        choices = [row for row in self.library.people_choices()
                   if row["id"] in matches or " ".join(row["name"].casefold().split()) == name]
        if len(identifiers) == 1:
            match, = identifiers
            if not self.has_provider_profile(match, provider):
                return self.save_person(person, match)
        if self.scan_target is not None and matches <= {self.scan_target}:
            target = next((row for row in choices if row["id"] == self.scan_target), None)
            if target is not None and not self.has_provider_profile(self.scan_target, provider):
                return self.save_person(person, self.scan_target)
        if not choices:
            return self.save_person(person)
        choices.sort(key=lambda row: (row["id"] != self.scan_target, row["id"] not in matches))
        dialog = PersonChoice(self, "Choose person", "", choices, person_labels(choices),
                              "Use selected person", new_person=True)
        result = dialog.exec()
        selected_id = dialog.selected_id() if result == QDialog.Accepted else None
        dialog.deleteLater()
        if result != QDialog.Rejected:
            return self.save_person(person, selected_id)
        return None

    def has_provider_profile(self, person_id, provider):
        return any(source["provider"] == provider for source in self.library.profile_sources(person_id))

    def refresh_controls(self):
        state = self.process.state()
        idle = state == QProcess.NotRunning and self.browser_command is None
        self.cancel_scan_button.setVisible(
            state == QProcess.Running and self.action != "open" and not self.scan_cancelled
        )
        self.update_action.setEnabled(idle)
        self.query.setEnabled(idle)
        self.clear_button.setEnabled(idle)
        self.profiles.setEnabled(idle)
        self.profiles.set_profile_editing(self.browser.state() == QProcess.NotRunning)
        self.sites.setEnabled(idle)
        self.search.setEnabled(idle and bool(self.query.text().strip()))
        self.results.setEnabled(idle)
        self.result_action.setEnabled(idle)
        self.visit.setEnabled(idle and bool(self.selected_sites())
                              and bool(self.query.text().strip()))

    def show_updates(self):
        dialog = UpdateDialog(self)
        dialog.check()
        if dialog.exec() == QDialog.Accepted and self.close():
            self.update_installer = dialog.installer
        dialog.deleteLater()

    def start_scan(self):
        self.clear_matches()
        self.pending = self.selected_sites()
        self.search_name = self.query.text().strip()
        self.scan_target = self.search_person
        self.scan_next()

    def scan_next(self):
        site = self.pending.pop(0)
        self.settings.setValue(f"providers/{site}/last_used", date.today().isoformat())
        self.refresh_last_used(site)
        if site in API_PROVIDERS:
            self.api_site = site
            self.run_worker("api-find", site, self.search_name)
        else:
            self.run_worker("scan", str(self.profiles.profile), self.search_name, site)

    def run_worker(self, action, profile, value, *sites):
        self.action = action
        self.scan_cancelled = False
        self.worker_input = None
        self.cancel_scan_button.setText("Cancel" if action in {"search", "title-read"} or action.startswith("graph-")
                                        else "Cancel scan")
        self.browser_worker = action in {"open", "scan"} or (action == "api-read" and profile == WIKIPEDIA)
        if profile == TMDB:
            token = self.credentials.read() if self.credentials is not None else None
            if token is None:
                self.open_provider_settings(TMDB)
                return
            self.worker_input = token.encode("utf-8")
        self.statusBar().show()
        message = {
            "open": "Opening Chrome…",
            "scan": "Choose a person in Chrome",
            "api-find": "Searching profiles…",
            "api-read": "Reading profile…",
            "search": "Searching…",
            "title-read": "Adding to Graph…",
            "graph-person-add": "Adding to Graph…",
            "graph-title-preview": "Loading connections…",
            "graph-person-preview": "Loading connections…",
        }[action]
        self.statusBar().showMessage(message)
        if self.browser_worker:
            self.browser_command = action, profile, value, sites
            if self.browser.endpoint is None:
                self.statusBar().showMessage("Starting Chrome…")
                browser_profile = Path(profile) if action in {"open", "scan"} else self.profiles.profile
                self.browser.launch(browser_profile)
            else:
                self.start_browser_worker(self.browser.endpoint)
        else:
            self.start_worker(action, profile, value, *sites)

    def start_worker(self, *arguments):
        self.process.start(sys.executable, ["-X", "utf8", "-m", "famousgopher.worker", *arguments])

    def start_browser_worker(self, endpoint):
        action, profile, value, sites = self.browser_command
        self.browser_command = None
        if action in {"open", "scan"}:
            self.statusBar().showMessage("Choose a person in Chrome" if action == "scan" else "Opening Chrome…")
            self.start_worker(action, endpoint, value, *sites)
        else:
            self.statusBar().showMessage("Reading profile…")
            self.start_worker(action, profile, value, endpoint)

    def browser_error(self, error):
        if error == QProcess.FailedToStart:
            self.browser_finished()

    def browser_finished(self, *_):
        if self.browser_command is not None:
            self.browser_command = None
            self.append_output(self.browser.startup.decode("utf-8") or self.browser.errorString())
            self.statusBar().hide()
        elif self.process.state() != QProcess.NotRunning and self.browser_worker:
            self.statusBar().showMessage("Chrome closed")
        self.refresh_controls()

    def send_worker_input(self):
        if self.worker_input is not None:
            self.process.write(self.worker_input)
            self.worker_input = None
        self.process.closeWriteChannel()

    def cancel_scan(self):
        self.scan_cancelled = True
        self.cancel_scan_button.hide()
        if sys.platform == "win32":
            # Stop the venv launcher and worker while the shared Chrome process stays open.
            taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
            subprocess.run([str(taskkill), "/PID", str(self.process.processId()), "/T", "/F"],
                           check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            self.process.kill()

    def show_stderr(self):
        self.append_output(bytes(self.process.readAllStandardError()).decode("utf-8"))

    def append_output(self, text):
        if self.workspace.currentWidget() is self.graph:
            self.extraction_visibility[self.activity] = True
        else:
            self.activity.show()
        self.output.appendPlainText(text)

    def finished(self, code, status):
        self.statusBar().clearMessage()
        self.statusBar().hide()
        if self.scan_cancelled:
            self.graph_request = None
            return
        if code != 0 and self.browser_worker and self.browser.endpoint is None:
            self.statusBar().show()
            self.statusBar().showMessage("Chrome closed", 5000)
        if self.action == "search" and code == 0:
            results = json.loads(bytes(self.process.readAllStandardOutput()))
            self.show_matches([
                (f"{describe(name, kind, year)}\n{context}" if context else describe(name, kind, year),
                 ("person" if kind == "person" else "title", TMDB, source_id))
                for source_id, name, kind, year, context in results
            ])
        elif self.action == "title-read" and code == 0:
            title, cast, popularity = json.loads(bytes(self.process.readAllStandardOutput()))
            self.library.store_title(title, cast, popularity=popularity)
            self.workspace.setCurrentWidget(self.graph)
            self.graph.show_record(("title", title[0]))
        elif self.action in {"graph-title-preview", "graph-person-preview"} and code == 0:
            result = json.loads(bytes(self.process.readAllStandardOutput()))
            root = self.graph_lookup
            if self.workspace.currentWidget() is self.graph and root == self.graph.view.anchor:
                if self.action == "graph-title-preview":
                    self.preview_graph_title(root, result[1])
                else:
                    self.preview_graph_person(root, result)
        elif self.action == "graph-person-add" and code == 0:
            person = json.loads(bytes(self.process.readAllStandardOutput()))
            self.scan_target = None
            person_id = self.save_scan(person)
            if person_id is not None:
                self.add_person_to_graph(person_id)
        elif self.action == "api-find" and code == 0:
            results = json.loads(bytes(self.process.readAllStandardOutput()))
            self.choose_result(results)
        elif self.action in {"scan", "api-read"} and code == 0:
            self.scan_target = self.save_scan(json.loads(bytes(self.process.readAllStandardOutput())))
            if self.scan_target is not None:
                if self.workspace.currentWidget() is not self.graph:
                    self.search_person = self.scan_target
                    self.show_person(self.scan_target)
                if self.pending:
                    self.scan_next()
        self.start_graph_request()

    def choose_result(self, results):
        if len(results) == 1:
            source_id = results[0][0]
            self.run_worker("api-read", self.api_site, source_id)
        else:
            self.workspace.setCurrentIndex(0)
            self.show_matches([
                (f"{name} ({description})" if description else name, ("scan-person", self.api_site, source_id))
                for source_id, name, description in results
            ])

    def closeEvent(self, event):
        if self.process.state() != QProcess.NotRunning or self.browser_command is not None:
            event.ignore()
            return
        if self.browser.state() != QProcess.NotRunning:
            self.browser.terminate()
            if not self.browser.waitForFinished(5000):
                event.ignore()
                return
        in_graph = self.workspace.currentWidget() is self.graph
        for dock in self.extraction_docks:
            visible = self.extraction_visibility[dock] if in_graph else not dock.isHidden()
            self.settings.setValue(f"view/{dock.objectName()}", visible)
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("dockState", self.saveState(2))
        super().closeEvent(event)


def run_window(app, root, settings, credentials):
    window = Window(root, settings, credentials)
    window.show()
    return app.exec(), window.update_installer


def main():
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--no-profile", action="store_true")
    options, qt_args = parser.parse_known_args()
    if sys.platform == "win32":
        from ctypes import c_wchar_p, oledll

        set_app_id = oledll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_app_id.argtypes = [c_wchar_p]
        set_app_id("FamousGopher.Desktop")
    app = QApplication([sys.argv[0], *qt_args])
    if options.no_profile:
        with TemporaryDirectory(prefix="FamousGopher-") as folder:
            exit_code, installer = run_window(app, Path(folder), SessionSettings(), SessionCredentials())
    else:
        settings = QSettings(str(directories.user_config_path / "settings.ini"), QSettings.IniFormat)
        credentials = WindowsCredentials() if sys.platform == "win32" else None
        exit_code, installer = run_window(app, directories.user_data_path, settings, credentials)
    if installer is not None:
        install_after_exit(installer)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()

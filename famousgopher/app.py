import json
import sys
from datetime import date
from html import escape
from urllib.parse import urlsplit

import qt_themes
from platformdirs import user_config_path, user_data_path
from PySide6.QtCore import QProcess, QSettings, Qt, QUrl
from PySide6.QtGui import QActionGroup, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDockWidget, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QPlainTextEdit, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextBrowser,
    QVBoxLayout, QWidget,
)

from .graph import GraphPanel
from .library import Library
from .profiles import BrowserProfiles, button, row
from .providers import PROVIDERS

FIELDS = {
    "birthDate": "Birth date", "deathDate": "Death date", "jobTitle": "Professions",
    "description": "Biography",
}


def person_html(person):
    source = urlsplit(person["url"]).hostname.removeprefix("www.")
    parts = [
        f'<h2>{escape(person["name"])}</h2>',
        f'<p><a href="{escape(person["url"])}">{escape(source)}</a></p>',
    ]
    for label, value in person["personal_details"].items():
        text = field_text(value)
        parts.append(f"<p><b>{escape(label)}</b><br>{text}</p>")
    for key, value in person["facts"].items():
        if (key == "birthDate" and "Born" in person["personal_details"]
                or key == "deathDate" and "Died" in person["personal_details"]):
            continue
        parts.append(f"<p><b>{FIELDS[key]}</b><br>{field_text(value)}</p>")
    if person["official_sites"]:
        parts.append("<h3>Official sites</h3>")
    for site in person["official_sites"]:
        url = escape(site["url"])
        label = escape(site["label"])
        if label and label != url:
            parts.append(f"<b>{label}</b><br>")
        parts.append(f'<a href="{url}">{url}</a><br>')
    parts.append(f"<p>Scanned {escape(person['scanned'])}</p>")
    return "".join(parts)


def field_text(value):
    if isinstance(value, list):
        value = ", ".join(map(str, value))
    return escape(str(value).replace(" · ", ", "))


class Window(QMainWindow):
    def __init__(self, root, settings):
        super().__init__()
        self.root = root
        self.settings = settings
        self.library = Library(root)
        self.setWindowTitle("FamousGopher")
        self.resize(1180, 640)
        self.view_menu = self.menuBar().addMenu("&View")
        self.themes()
        self.workspace = QTabWidget()
        self.setCentralWidget(self.workspace)
        search = QWidget()
        self.workspace.addTab(search, "Search")
        self.graph = GraphPanel(self.library, self.settings)
        self.workspace.addTab(self.graph, "Graph")
        self.workspace.currentChanged.connect(self.workspace_changed)
        body = QVBoxLayout(search)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Person’s name")
        self.visit = button("Search", self.start_scan)
        self.query.returnPressed.connect(self.visit.click)
        self.query.textChanged.connect(self.refresh_controls)
        self.query.textEdited.connect(self.clear_result)
        body.addLayout(row(self.query, self.visit, button("Clear", self.clear)))
        body.addStretch()
        self.providers_panel()
        self.history = QListWidget()
        self.history.itemClicked.connect(self.load_person)
        library = QWidget()
        layout = QVBoxLayout(library)
        layout.addWidget(self.history)
        layout.addWidget(button("Open folder", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.library.path.parent)))))
        left = self.dock("Saved people", "people", library, Qt.LeftDockWidgetArea)
        self.profiles = BrowserProfiles(self)
        self.profiles.setObjectName("browserProfiles")
        self.addDockWidget(Qt.RightDockWidgetArea, self.profiles)
        self.view_menu.addAction(self.profiles.toggleViewAction())
        self.profiles.open_requested.connect(
            lambda path: self.run_worker("open", path, "about:blank"))
        self.details = QTextBrowser()
        self.details.setOpenExternalLinks(True)
        self.person_dock = self.dock("Person", "person", self.details, Qt.RightDockWidgetArea)
        self.splitDockWidget(self.profiles, self.person_dock, Qt.Vertical)
        self.output = QPlainTextEdit(readOnly=True)
        self.activity = self.dock("Activity", "activity", self.output, Qt.BottomDockWidgetArea)
        self.resizeDocks([self.providers_dock, self.profiles], [380, 320], Qt.Horizontal)
        self.resizeDocks([self.providers_dock, left], [220, 390], Qt.Vertical)
        self.resizeDocks([self.profiles, self.person_dock], [220, 390], Qt.Vertical)
        self.activity.hide()
        self.process = QProcess(self)
        self.process.readyReadStandardError.connect(self.show_stderr)
        self.process.finished.connect(self.finished)
        self.process.stateChanged.connect(self.refresh_controls)
        self.populate_history()
        self.clear()
        self.refresh_controls()
        if settings.contains("geometry"):
            self.restoreGeometry(settings.value("geometry"))
            self.restoreState(settings.value("dockState"), 2)

    def providers_panel(self):
        self.sites = QTableWidget(len(PROVIDERS), 3)
        self.sites.setHorizontalHeaderLabels(["Site", "Last", "Supports"])
        self.sites.verticalHeader().hide()
        self.sites.horizontalHeader().setStretchLastSection(True)
        self.sites.setMinimumWidth(380)
        self.sites.setColumnWidth(0, 175)
        self.sites.setColumnWidth(1, 95)
        self.sites.setColumnWidth(2, 90)
        self.sites.setFixedHeight(self.sites.horizontalHeader().sizeHint().height()
                                    + self.sites.rowHeight(0) * len(PROVIDERS) + 2 * self.sites.frameWidth())
        self.sites.setEditTriggers(QTableWidget.NoEditTriggers)
        self.sites.setSelectionBehavior(QTableWidget.SelectRows)
        self.sites.setSelectionMode(QTableWidget.SingleSelection)
        self.hosts = {}
        for index, site in enumerate(PROVIDERS):
            host = QTableWidgetItem(site.removeprefix("www."))
            enabled = self.settings.value(f"enabled/{site}", site == "www.imdb.com", type=bool)
            host.setCheckState(Qt.Checked if enabled else Qt.Unchecked)
            host.setData(Qt.UserRole, site)
            self.hosts[site] = host
            self.sites.setItem(index, 0, host)
            self.sites.setItem(index, 1, QTableWidgetItem())
            self.sites.setItem(index, 2, QTableWidgetItem("Search"))
            self.refresh_last_used(site)
        self.sites.itemChanged.connect(self.toggle_site)
        self.sites.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sites.customContextMenuRequested.connect(self.provider_menu)
        self.providers_dock = self.dock("Providers", "providers", self.sites, Qt.LeftDockWidgetArea)

    def provider_menu(self, point):
        index = self.sites.rowAt(point.y())
        if index >= 0:
            site = self.sites.item(index, 0).data(Qt.UserRole)
            menu = QMenu(self.sites)
            chrome = menu.addAction("Open in Chrome")
            if menu.exec(self.sites.viewport().mapToGlobal(point)) == chrome:
                self.run_worker("open", str(self.profiles.profile), f"https://{site}/")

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
        self.history.clearSelection()
        self.details.clear()

    def populate_history(self, selected_id=None):
        self.history.clear()
        for person in self.library.saved_people():
            item = QListWidgetItem(f"{person['name']} ({person['provider']})", self.history)
            item.setData(Qt.UserRole, person["person_id"])
            if person["person_id"] == selected_id:
                self.history.setCurrentItem(item)

    def load_person(self, item):
        person = self.library.person(item.data(Qt.UserRole))
        self.query.setText(person["name"])
        self.details.setHtml(person_html(person))

    def save_person(self, person):
        person_id = self.library.save_person(person)
        self.populate_history(person_id)
        self.details.setHtml(person_html(self.library.person(person_id)))
        if self.workspace.currentWidget() is self.graph:
            self.graph.refresh()

    def workspace_changed(self, index):
        if self.workspace.widget(index) is self.graph:
            self.graph.refresh()

    def refresh_controls(self):
        idle = self.process.state() == QProcess.NotRunning
        self.profiles.setEnabled(idle)
        self.sites.setEnabled(idle)
        self.visit.setEnabled(idle and bool(self.selected_sites())
                              and bool(self.query.text().strip()))

    def start_scan(self):
        self.pending = self.selected_sites()
        self.search_name = self.query.text().strip()
        self.scan_next()

    def scan_next(self):
        site = self.pending.pop(0)
        self.settings.setValue(f"providers/{site}/last_used", date.today().isoformat())
        self.refresh_last_used(site)
        self.run_worker("scan", str(self.profiles.profile), self.search_name, site)

    def run_worker(self, action, profile, value, *sites):
        self.action = action
        self.statusBar().show()
        self.statusBar().showMessage(f"Searching {sites[0].removeprefix('www.')}" if action == "scan"
                                     else "Chrome session open")
        self.process.start(sys.executable, ["-X", "utf8", "-m", "famousgopher.worker",
                                            action, profile, value, *sites])

    def show_stderr(self):
        self.activity.show()
        self.output.appendPlainText(bytes(self.process.readAllStandardError()).decode("utf-8"))

    def finished(self, code, status):
        self.statusBar().clearMessage()
        self.statusBar().hide()
        if self.action == "scan" and code == 0:
            self.save_person(json.loads(bytes(self.process.readAllStandardOutput())))
            if self.pending:
                self.scan_next()

    def closeEvent(self, event):
        if self.graph.picker.is_busy():
            event.ignore()
            return
        if self.process.state() != QProcess.NotRunning:
            event.ignore()
            self.statusBar().showMessage("Close the Chrome session before exiting.")
            return
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("dockState", self.saveState(2))
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    root = user_data_path("FamousGopher", appauthor=False, ensure_exists=True)
    config = user_config_path("FamousGopher", appauthor=False, ensure_exists=True)
    window = Window(root, QSettings(str(config / "settings.ini"), QSettings.IniFormat))
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

import json
import os
import sys
from contextlib import closing
from math import hypot
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QPoint, QProcess, QSettings, Qt, QTimer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtGui import QContextMenuEvent, QDesktopServices
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QMessageBox, QTabBar

from famousgopher.api_providers import TMDB, WIKIDATA
from famousgopher.app import Window
from famousgopher.browser import browser_context, browser_page
from famousgopher.credentials import SessionCredentials, WindowsCredentials
from famousgopher.imdb import scan, search_url
from famousgopher.person_choice import PersonChoice
from famousgopher.person_links import PersonLinks
from famousgopher.profile_review import ProfileReview

PROFILE = "https://www.imdb.com/name/nm1234567/?ref_=fn_all_nme_1"
HTML = """
<script type="application/ld+json">
{"@type":"Article","name":"Renée Example","mainEntity":{"@type":"Person","name":"Renée Example",
"birthDate":"1978-05-20","jobTitle":["Actor","Writer"],"description":"A &lt;script&gt; &amp; B"}}
</script>
<main><h1>Renée Example <span data-testid="hero__primary-text-suffix">(I)</span></h1>
<section data-testid="PersonalDetails"><h3>Personal details</h3>
<ul><li data-testid="nm_pd_ans"><span>Alternative names</span><div><ul><li>Ré Example</li></ul></div>
<button aria-label="Expand Alternative names"
onclick="this.parentElement.querySelector('ul').insertAdjacentHTML('beforeend', '<li>R. Example</li>')">Expand</button></li>
<li data-testid="nm_pd_he"><span>Height</span><div>1.75 m</div></li>
<li data-testid="nm_pd_bl"><span>Born</span><div><ul><li>May 20, 1978</li><li>Montréal, Québec</li></ul></div></li>
<li data-testid="nm_pd_os"><span>Official sites</span><div><ul>
<li><a href="https://example.org/">Website</a></li>
<li><a href="/name/nm1234567/externalsites/">More</a></li>
<li><a href="https://www.instagram.com/example/">Instagram</a></li>
</ul></div></li></ul></section></main>
"""
BIO = """
<main><h1>Biography</h1>
<div data-testid="sub-section-overview"><ul>
<li data-testid="list-item"><span>Born</span><div>May 20, 1978 · Montréal, Québec</div></li>
<li data-testid="list-item"><span>Birth name</span><div>Renée Example</div></li>
<li data-testid="list-item"><span>Height</span><div>1.75 m</div></li>
<li data-testid="list-item"><span>Nickname</span><div>Ren</div></li>
</ul></div>
<div data-testid="sub-section-mini_bio"><div class="ipc-html-content-inner-div">
Full published biography. A &lt;script&gt; &amp; B.
</div></div></main>
"""


def profile_rows(window):
    return {window.details.item(row, 0).text(): window.details.item(row, 1).text()
            for row in range(window.details.rowCount())}


def profile_text(window):
    return "\n".join(profile_rows(window).values())


class FamousGopherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        self.window = Window(self.root, self.settings)
        self.window.show()
        self.addCleanup(self.window.close)

    def test_clean_window(self):
        window = self.window
        self.assertFalse(window.activity.isVisible())
        self.assertEqual(window.findChildren(QComboBox), [])
        self.assertEqual(profile_text(window), "")
        window.details.add_property("Name", "Result")
        window.clear()
        self.assertEqual(profile_text(window), "")

    def test_provider_settings_open_from_mouse_and_keyboard_and_restore_the_last_tab(self):
        window = self.window
        table = window.sites
        tabs = window.workspace
        host = window.hosts[TMDB]
        host.setCheckState(Qt.Checked)
        window.query.setText("Cillian Murphy")
        QApplication.processEvents()
        position = table.visualItemRect(host).topLeft() + QPoint(45, table.rowHeight(host.row()) // 2)
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=position)
        QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=position)
        self.assertEqual(tabs.tabText(tabs.currentIndex()), "TMDB Settings")
        self.assertEqual(host.checkState(), Qt.Checked)
        self.assertEqual(tabs.count(), 3)

        with patch("famousgopher.app.QMenu") as menu_type:
            window.provider_menu(position)
            settings_action, = [call.args[1] for call in menu_type.return_value.addAction.call_args_list
                                if call.args[0] == "Settings"]
            settings_action()
        self.assertEqual(tabs.count(), 3)
        table.setCurrentItem(window.hosts[WIKIDATA])
        table.setFocus()
        QTest.keyClick(table, Qt.Key_Return)
        self.assertEqual(tabs.tabText(tabs.currentIndex()), "wikidata.org Settings")
        self.assertEqual(tabs.count(), 4)
        window.close_provider_settings(tabs.currentIndex())
        self.assertEqual(tabs.tabText(tabs.currentIndex()), "TMDB Settings")
        window.close_provider_settings(tabs.currentIndex())
        self.assertEqual(tabs.tabText(tabs.currentIndex()), "Search")
        self.assertEqual(window.query.text(), "Cillian Murphy")
        window.open_provider_settings(TMDB)
        provider_index = tabs.currentIndex()
        tabs.setCurrentIndex(1)
        window.close_provider_settings(provider_index)
        self.assertIs(tabs.currentWidget(), window.graph)
        tabs.setCurrentIndex(0)
        self.assertFalse(window.providers_dock.isHidden())
        for index in (0, 1):
            for side in (QTabBar.LeftSide, QTabBar.RightSide):
                self.assertIsNone(tabs.tabBar().tabButton(index, side))
        self.assertEqual(host.checkState(), Qt.Checked)

    @unittest.skipUnless(sys.platform == "win32", "Windows Credential Manager")
    def test_tmdb_settings_store_token_and_worker_uses_it_after_reopening(self):
        target = f"FamousGopher/Test/{uuid4()}"
        store = WindowsCredentials(target)
        self.addCleanup(lambda: store.remove() if store.read() is not None else None)
        window = self.window
        window.credentials = store
        window.open_provider_settings(TMDB)
        panel = window.workspace.currentWidget()
        self.assertEqual(panel.token.echoMode(), QLineEdit.Normal)
        link, = [widget for widget in panel.findChildren(QLabel) if "Get API Key" in widget.text()]
        with patch.object(QDesktopServices, "openUrl") as open_url:
            link.linkActivated.emit("https://www.themoviedb.org/settings/api")
        self.assertEqual(open_url.call_args.args[0].toString(), "https://www.themoviedb.org/settings/api")
        panel.token.setText("first-fixture-token")
        panel.save_button.click()
        self.assertEqual(panel.token.text(), "first-fixture-token")
        panel.visibility.click()
        self.assertEqual(panel.token.echoMode(), QLineEdit.Password)
        panel.visibility.click()
        self.assertEqual(panel.token.echoMode(), QLineEdit.Normal)
        self.assertEqual(store.read(), "first-fixture-token")
        panel.token.setText("second-fixture-token")
        panel.save_button.click()
        self.assertEqual(store.read(), "second-fixture-token")
        window.close()

        reopened = Window(self.root, self.settings, WindowsCredentials(target))
        self.addCleanup(reopened.close)
        reopened.hosts[TMDB].setCheckState(Qt.Checked)
        reopened.query.setText("Cillian Murphy")
        start = reopened.process.start
        script = """
import io
import json
from urllib.parse import urlsplit
from famousgopher import api_providers
from famousgopher.worker import main

def response(request, *, timeout):
    assert request.get_header("Authorization") == "Bearer second-fixture-token"
    assert "second-fixture-token" not in request.full_url
    if urlsplit(request.full_url).path == "/3/search/person":
        value = {"results": [{"id": 2037, "name": "Cillian Murphy", "known_for": []}]}
    else:
        assert urlsplit(request.full_url).path == "/3/person/2037"
        value = {
            "id": 2037, "name": "Cillian Murphy", "external_ids": {},
            "combined_credits": {"crew": [], "cast": [{
                "media_type": "tv", "id": 60574, "name": "Peaky Blinders",
                "first_air_date": "2013-09-12", "credit_id": "credit-fixture"
            }]}
        }
    return io.BytesIO(json.dumps(value).encode())

api_providers.urlopen = response
main()
"""

        def fixture(executable, arguments):
            self.assertNotIn("second-fixture-token", arguments)
            start(executable, ["-X", "utf8", "-c", script, *arguments[-3:]])

        with patch.object(reopened.process, "start", side_effect=fixture):
            finished = QSignalSpy(reopened.process.finished)
            reopened.visit.click()
            self.assertTrue(finished.wait(5000))
            self.assertTrue(finished.wait(5000))
        self.assertEqual([finished.at(i)[0] for i in range(2)], [0, 0], reopened.output.toPlainText())
        self.assertEqual(reopened.library.saved_people()[0]["name"], "Cillian Murphy")
        self.assertEqual(reopened.library.graph_titles()[0]["name"], "Peaky Blinders")
        self.assertNotIn("second-fixture-token", reopened.output.toPlainText())
        reopened.open_provider_settings(TMDB)
        current = reopened.workspace.currentWidget()
        self.assertEqual(current.token.text(), "second-fixture-token")
        self.assertTrue(current.remove_button.isEnabled())
        current.remove_button.click()
        self.assertIsNone(store.read())

    def test_profile_property_view_preserves_layout_and_value_actions(self):
        window = self.window
        table = window.details
        self.assertEqual(window.person_dock.windowTitle(), "Profile")
        self.assertEqual(window.person_dock.toggleViewAction().text(), "Profile")
        self.assertEqual(table.rowCount(), 0)
        self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(2)], ["Property", "Value"])

        website = "https://example.org/" + "longpathsegment" * 10
        biography = "<First paragraph>\n" + "A longer biography that should wrap in the dock. " * 8
        person_id = window.save_person({
            "id": "nm1234567", "name": "Renée Example", "url": PROFILE, "scanned": "2026-12-22",
            "personal_details": {"Born": "May 21, 1978, Montréal, Québec", "Height": "", "Piercings": False},
            "facts": {"birthDate": "1978-05-20", "description": biography,
                      "jobTitle": ["Actor", "Writer"]},
            "official_sites": [{"label": "Website", "url": website}],
        })
        window.library.save_link(person_id, website, "website", "Website")
        window.show_person(person_id)
        self.assertEqual(profile_rows(window), {
            "Name": "Renée Example", "Birthplace": "Montréal, Québec", "Piercings": "No", "Birth date": "1978-05-20",
            "Biography": biography.strip(), "Professions": "Actor\nWriter", "Official sites": website,
        })
        table.resizeRowsToContents()
        self.assertEqual(table.item(6, 0).text(), "Biography")
        self.assertGreater(table.rowHeight(5), table.rowHeight(0))
        self.assertGreater(table.rowHeight(6), table.rowHeight(0))
        table.setCurrentCell(6, 1)
        QTest.keyClick(table, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(QApplication.clipboard().text(), biography.strip())
        table.setCurrentCell(5, 1)
        with patch.object(QDesktopServices, "openUrl") as open_url:
            QTest.keyClick(table, Qt.Key_Return)
        self.assertEqual(open_url.call_args.args[0].toString(), website)

        window.add_person_to_graph(person_id)
        self.assertEqual(profile_rows(window)["Name"], "Renée Example")
        window.person_dock.setWindowTitle("Person")
        window.addDockWidget(Qt.LeftDockWidgetArea, window.person_dock)
        window.person_dock.hide()
        window.close()
        reopened = Window(self.root, self.settings)
        self.addCleanup(reopened.close)
        reopened.show()
        self.assertEqual(reopened.dockWidgetArea(reopened.person_dock), Qt.LeftDockWidgetArea)
        self.assertFalse(reopened.person_dock.isVisible())
        self.assertEqual(reopened.person_dock.toggleViewAction().text(), "Profile")
        self.assertEqual(reopened.people_dock.windowTitle(), "People")

    def test_profile_review_selects_a_conflict_and_multiple_values(self):
        window = self.window
        person_id = self.save_test_person("nm9000001", "1980-01-01")
        scan = {"id": "alex-example", "name": "Alex Example", "scanned": "2026-12-22",
                "url": "https://example.org/people/alex-example", "personal_details": {},
                "facts": {"birthDate": "1980-03-03", "jobTitle": ["Actor", "Writer"]}, "official_sites": []}
        window.save_person(scan, person_id)
        self.assertEqual(profile_rows(window)["Birth date"], "1980-01-01")
        self.assertNotIn("Professions", profile_rows(window))
        dialog = ProfileReview(window, window.library, person_id)
        self.addCleanup(dialog.close)
        dialog.show()
        labels = [dialog.fields.itemText(i) for i in range(dialog.fields.count())]
        dialog.fields.setCurrentIndex(labels.index("Birth date (Conflict)"))
        for index in range(dialog.candidates.count()):
            if dialog.candidates.item(index).text().startswith("1980-03-03"):
                dialog.candidates.setCurrentRow(index)
                break
        evidence = dialog.sources.item(0)
        self.assertIn("example.org", evidence.text())
        self.assertIn("2026-12-22", evidence.text())
        QTest.mouseClick(dialog.apply, Qt.LeftButton)
        self.assertEqual(window.library.person(person_id)["facts"]["birthDate"], "1980-03-03")
        self.assertEqual(dialog.fields.currentText(), "Birth date (Conflict)")

        labels = [dialog.fields.itemText(i) for i in range(dialog.fields.count())]
        dialog.fields.setCurrentIndex(labels.index("Professions (New)"))
        for index in range(dialog.candidates.count()):
            dialog.candidates.item(index).setCheckState(Qt.Checked)
        QTest.mouseClick(dialog.apply, Qt.LeftButton)
        dialog.close()
        window.save_person({**scan, "facts": {}})
        self.assertEqual(set(profile_rows(window)["Professions"].splitlines()), {"Actor", "Writer"})
        self.assertEqual(profile_rows(window)["Birth date"], "1980-03-03")
        self.assertNotIn("example.org", profile_text(window))

    def test_api_scan_uses_the_confirmed_search_result(self):
        window = self.window
        window.hosts["www.wikidata.org"].setCheckState(Qt.Checked)
        window.query.setText("Alex Example")
        responses = {
            "api-find": [("Q101", "Alex Example", "Writer"), ("Q102", "Alex Example", "Actor")],
            "api-read": {"id": "Q102", "name": "Alex Example", "url": "https://www.wikidata.org/wiki/Q102",
                         "scanned": "2026-12-22", "personal_details": {}, "official_sites": [],
                         "facts": {"jobTitle": ["Actor"]}},
        }
        requested = []
        start = window.process.start

        def fixture(executable, arguments):
            action, provider, value = arguments[-3:]
            requested.append((action, provider, value))
            payload = json.dumps(responses[action])
            start(executable, ["-c", "import sys; sys.stdout.write(sys.argv[1])", payload])

        with patch.object(window.process, "start", side_effect=fixture):
            finished = QSignalSpy(window.process.finished)
            window.visit.click()
            self.assertTrue(finished.wait(5000))
            self.assertEqual(window.results.count(), 2)
            window.results.setCurrentRow(1)
            window.result_action.click()
            self.assertTrue(finished.wait(5000))
        self.assertEqual(requested, [("api-find", "www.wikidata.org", "Alex Example"),
                                     ("api-read", "www.wikidata.org", "Q102")])
        self.assertEqual(profile_rows(window)["Professions"], "Actor")
        self.assertEqual(window.library.person_id("wikidata.org", "Q102"), window.shown_person)

    def test_performer_fields_and_approved_links_reopen_as_profile_data(self):
        window = self.window
        links = [
            {"url": "https://example.org/", "label": "Website"},
            {"url": "https://instagram.com/example", "label": "Instagram"},
            {"url": "https://youtube.com/@example", "label": "YouTube"},
        ]
        scan = {"id": "nm9000001", "name": "Alex Example", "url": "https://www.imdb.com/name/nm9000001/",
                "scanned": "2026-12-22", "facts": {}, "personal_details": {"Birthplace": "Toronto"},
                "official_sites": links, "performer": {
                    "alias_list": ["Alex A.", "A. Example"], "disambiguation": "Performer",
                    "gender": "Nonbinary", "ethnicity": "Published ethnicity", "country": "Canada",
                    "birthdate": "1980-01", "death_date": "2025", "hair_color": "Brown",
                    "eye_color": "Hazel", "skin_color": "Published complexion", "tattoos": "Arm",
                    "piercings": False, "height_cm": 175, "weight": 65, "measurements": "32-24-34 in",
                    "fake_tits": False, "penis_length": 12.5, "circumcised": False,
                    "career_start": "2002", "career_end": "2024-05",
                }}
        saved = window.save_person(scan)
        another = {**scan, "id": "alex-example", "url": "https://example.org/people/alex-example",
                   "official_sites": [links[1]]}
        window.save_person(another, saved)
        self.assertEqual(len(window.library.link_candidates(saved)[links[1]["url"]]), 2)
        self.assertNotIn("Official sites", profile_rows(window))

        dialog = PersonLinks(window, window.library, saved)
        self.addCleanup(dialog.close)
        for link in links:
            row = next(i for i in range(dialog.candidates.count())
                       if dialog.candidates.item(i).text() == link["url"])
            dialog.candidates.setCurrentRow(row)
            QTimer.singleShot(0, lambda: QApplication.activeModalWidget().save.click())
            dialog.accept_link.click()
        self.assertEqual(dialog.candidates.count(), 0)
        window.library.save_link(saved, "https://instagram.com/another", "social", "Second account")
        window.library.save_link(saved, links[0]["url"], "website", "Personal site")
        window.save_person({**another, "official_sites": []})
        window.close()
        reopened = Window(self.root, self.settings)
        self.addCleanup(reopened.close)
        reopened.load_person(reopened.history.item(0))
        values = profile_rows(reopened)
        self.assertEqual(reopened.library.person(saved)["performer"], scan["performer"])
        self.assertEqual(values["Birth date"], "1980-01")
        self.assertEqual(values["Birthplace"], "Toronto")
        self.assertEqual(values["Country"], "Canada")
        self.assertEqual(values["Breast augmentation"], "No")
        self.assertEqual(values["Circumcision"], "No")
        self.assertEqual(values["Height"], "175 cm")
        self.assertEqual(values["Measurements"], "32-24-34 in")
        self.assertEqual(values["Weight"], "65 kg")
        self.assertEqual(values["Penis length"], "12.5 cm")
        self.assertEqual(values["Official sites"], links[0]["url"])
        self.assertEqual(len(values["Social accounts"].splitlines()), 3)
        self.assertIn("Personal site", [link["label"] for link in reopened.library.links(saved)])
        reopened.library.remove_link(saved, links[2]["url"])
        reopened.save_person(scan)
        self.assertNotIn(links[2]["url"], reopened.library.link_candidates(saved))
        self.assertNotIn(links[2]["url"], profile_text(reopened))

    def test_provider_dock_controls_search(self):
        window = self.window
        self.assertTrue(window.providers_dock.isVisible())
        self.assertEqual(window.dockWidgetArea(window.providers_dock), Qt.LeftDockWidgetArea)
        window.workspace.setCurrentWidget(window.graph)
        self.assertTrue(all(dock.isHidden() for dock in window.extraction_docks))
        self.assertFalse(window.providers_dock.toggleViewAction().isVisible())
        window.workspace.setCurrentIndex(0)
        self.assertTrue(window.providers_dock.isVisible())
        self.assertEqual(window.centralWidget().findChildren(QComboBox), [])
        window.query.setText("Example")
        self.assertFalse(window.visit.isEnabled())
        window.hosts["www.imdb.com"].setCheckState(Qt.Checked)
        self.assertTrue(window.visit.isEnabled())
        window.hosts["www.imdb.com"].setCheckState(Qt.Unchecked)
        self.assertFalse(window.visit.isEnabled())
        window.workspace.setCurrentWidget(window.graph)
        window.close()
        reopened = Window(self.root, self.settings)
        self.addCleanup(reopened.close)
        reopened.show()
        reopened.query.setText("Example")
        self.assertFalse(reopened.visit.isEnabled())
        self.assertTrue(reopened.providers_dock.isVisible())
        reopened.hosts["www.imdb.com"].setCheckState(Qt.Checked)
        self.assertTrue(reopened.visit.isEnabled())

    def test_people_selection_refreshes_by_id_and_dock_placement_is_restored(self):
        window = self.window
        history = window.history
        self.assertEqual(window.people_dock.windowTitle(), "People")
        self.assertEqual(window.dockWidgetArea(window.people_dock), Qt.RightDockWidgetArea)
        self.assertEqual(window.dockWidgetArea(window.person_dock), Qt.RightDockWidgetArea)
        self.assertIn(window.people_dock.toggleViewAction(), window.view_menu.actions())
        self.assertFalse(window.add_to_graph.isEnabled())
        first = self.save_test_person("nm9000001", "1980-01-01")
        second = self.save_test_person("nm9000002", "1985-02-02")
        self.assertEqual(history.count(), 2)
        self.assertNotEqual(history.item(0).text(), history.item(1).text())
        self.assertEqual(history.currentItem().data(Qt.UserRole), first)

        QTest.mouseClick(history.viewport(), Qt.LeftButton, pos=history.visualItemRect(history.item(0)).center())
        self.assertEqual(window.shown_person, second)
        self.assertIn("1985-02-02", profile_text(window))
        QTest.keyClick(history, Qt.Key_Down)
        self.assertEqual(window.shown_person, first)
        self.assertIn("1980-01-01", profile_text(window))

        window.library.choose_value(first, "facts", "birthDate", "1980-03-03")
        self.save_test_person("nm9000001", "1980-03-03")
        self.assertEqual(history.currentRow(), 0)
        self.assertEqual(history.currentItem().data(Qt.UserRole), first)
        self.assertIn("1980-03-03", profile_text(window))
        history.clearSelection()
        self.assertEqual(profile_text(window), "")
        self.assertFalse(window.add_to_graph.isEnabled())

        window.addDockWidget(Qt.LeftDockWidgetArea, window.people_dock)
        window.close()
        reopened = Window(self.root, self.settings)
        self.addCleanup(reopened.close)
        reopened.show()
        self.assertEqual(reopened.dockWidgetArea(reopened.people_dock), Qt.LeftDockWidgetArea)
        self.assertEqual(reopened.history.count(), 2)

    def test_people_graph_actions_use_the_selected_or_clicked_person(self):
        window = self.window
        history = window.history
        first = self.save_test_person("nm9000001", "1980-01-01")
        second = self.save_test_person("nm9000002", "1985-02-02")
        window.library.store_title(("tt0000001", "A Title", "movie", 2000),
                                   [("nm9000002", "Alex Example", "https://www.imdb.com/name/nm9000002/", 1)])
        window.workspace.setCurrentWidget(window.graph)
        graph = window.graph.view
        self.assertIsNone(graph.anchor)
        QTest.keyClick(history, Qt.Key_Up)
        self.assertEqual(window.shown_person, second)
        self.assertIsNone(graph.anchor)
        QTest.mouseClick(window.add_to_graph, Qt.LeftButton)
        self.assertEqual(graph.anchor, ("person", second))
        self.assertIn((("person", second), ("title", "tt0000001")), graph.edges)

        QTest.keyClick(history, Qt.Key_Down)
        self.assertEqual(window.shown_person, first)
        self.assertEqual(graph.anchor, ("person", second))
        node = graph.nodes[("person", second)]
        QTest.mouseClick(graph.viewport(), Qt.LeftButton, pos=graph.mapFromScene(node.pos()))
        self.assertEqual(window.shown_person, second)

        window.workspace.setCurrentIndex(0)
        QTest.mouseClick(window.add_to_graph, Qt.LeftButton)
        self.assertIs(window.workspace.currentWidget(), window.graph)
        self.assertIs(graph.nodes[("person", second)], node)

        selected_at_menu = []

        def choose_action():
            menu = QApplication.activePopupWidget()
            action, = menu.actions()
            selected_at_menu.append((history.currentItem().data(Qt.UserRole), action.text()))
            QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())

        for tab in (window.workspace.widget(0), window.graph):
            window.workspace.setCurrentWidget(tab)
            history.setCurrentRow(0)
            clicked = history.visualItemRect(history.item(1)).center()
            self.assertEqual(history.itemAt(clicked).data(Qt.UserRole), first)
            QTimer.singleShot(0, choose_action)
            history.customContextMenuRequested.emit(clicked)
            self.assertIs(window.workspace.currentWidget(), window.graph)
            self.assertEqual(graph.anchor, ("person", first))
            self.assertEqual(window.shown_person, first)
            self.assertIn("1980-01-01", profile_text(window))
        self.assertEqual(selected_at_menu, [(second, "Add to Graph"), (second, "Add to Graph")])

    def save_test_person(self, source_id, birth_date):
        return self.window.save_person({
            "id": source_id, "name": "Alex Example", "url": f"https://www.imdb.com/name/{source_id}/",
            "scanned": "2026-12-22", "personal_details": {}, "facts": {"birthDate": birth_date},
            "official_sites": [],
        })

    def test_scan_finishes_on_graph_without_replacing_search_input(self):
        window = self.window
        window.browser.endpoint = "ws://127.0.0.1:1/devtools/browser/test"
        query = "  Renee Example  "
        person = {
            "id": "nm1234567", "name": "Renée Example", "url": PROFILE,
            "personal_details": {"Height": "1.75 m"}, "facts": {"jobTitle": ["Actor"]},
            "official_sites": [{"label": "Website", "url": "https://example.org/"}],
            "scanned": "2026-12-22",
        }
        self.assertEqual(window.workspace.currentIndex(), 0)
        self.assertEqual(window.workspace.tabText(0), "Search")
        self.assertEqual(window.workspace.tabText(1), "Graph")
        self.assertEqual(window.dockWidgetArea(window.person_dock), Qt.RightDockWidgetArea)
        self.assertTrue(window.person_dock.isVisible())
        self.assertFalse(window.workspace.isAncestorOf(window.details))

        window.query.setText(query)
        window.hosts["www.imdb.com"].setCheckState(Qt.Checked)
        worker = "import sys; sys.stdin.readline(); sys.stdout.write(sys.argv[1])"
        start = window.process.start
        with patch.object(window.process, "start", side_effect=lambda *_: start(
                sys.executable, ["-X", "utf8", "-c", worker, json.dumps(person)])):
            window.visit.click()
        self.addCleanup(window.process.waitForFinished)
        self.addCleanup(window.process.kill)
        self.assertTrue(window.process.waitForStarted())
        self.assertFalse(window.visit.isEnabled())
        tab_bar = window.workspace.tabBar()
        QTest.mouseClick(tab_bar, Qt.LeftButton, pos=tab_bar.tabRect(1).center())
        self.assertEqual(window.workspace.currentIndex(), 1)
        self.assertTrue(window.person_dock.isVisible())
        self.assertEqual(profile_text(window), "")

        finished = QSignalSpy(window.process.finished)
        window.process.closeWriteChannel()
        self.assertTrue(finished.wait(5000))
        self.assertEqual(window.process.exitStatus(), QProcess.NormalExit)
        self.assertEqual(window.process.exitCode(), 0)
        self.assertEqual(window.workspace.currentIndex(), 1)
        saved_id = window.history.currentItem().data(Qt.UserRole)
        self.assertEqual(window.library.person(saved_id), person)
        self.assertIn(("person", saved_id), window.graph.view.nodes)
        self.assertEqual(window.history.currentRow(), 0)
        details = profile_text(window)
        for value in ("Renée Example", "1.75 m", "Actor"):
            self.assertIn(value, details)
        self.assertEqual(window.history.currentItem().text(), "Renée Example")
        self.assertNotIn("imdb.com", profile_text(window))
        self.assertIn("https://example.org/", window.library.link_candidates(saved_id))
        self.assertNotIn("https://example.org/", details)

        QTest.mouseClick(tab_bar, Qt.LeftButton, pos=tab_bar.tabRect(0).center())
        self.assertEqual(window.query.text(), query)
        self.assertEqual(profile_text(window), details)
        window.clear()
        self.assertEqual(window.query.text(), "")
        self.assertEqual(profile_text(window), "")
        self.assertEqual(window.history.selectedItems(), [])

    def test_title_search_adds_show_and_cast_and_preserves_graph_layout(self):
        window = self.window
        window.credentials = SessionCredentials()
        window.credentials.save("fixture-token")
        title_id = "tmdb:tv:1396"
        actor_id = "17419"
        results = {
            "search": [[title_id, "Breaking Bad", "tvSeries", 2008, ""],
                       ["tmdb:movie:1396", "Breaking Bad", "movie", None, ""]],
            "title-read": [[title_id, "Breaking Bad", "tvSeries", 2008],
                           [[actor_id, "Bryan Cranston", f"https://{TMDB}/person/{actor_id}", 0]], 100.0],
        }
        start = window.process.start

        def fixture(executable, arguments):
            start(executable, ["-c", "import sys; assert sys.stdin.read() == 'fixture-token'; print(sys.argv[1])",
                               json.dumps(results[arguments[-3]])])

        window.workspace.setCurrentWidget(window.graph)
        local = window.graph.picker
        local.open()
        local.query.setText("Breaking Bad")
        with patch.object(window.process, "start", side_effect=fixture):
            finished = QSignalSpy(window.process.finished)
            local.more.click()
            self.assertTrue(finished.wait(5000))
            self.assertEqual(window.results.count(), 2)
            self.assertEqual(window.results.item(0).text(), "Breaking Bad (TV show, 2008)")
            self.assertEqual(window.results.item(1).text(), "Breaking Bad (Movie)")
            window.result_action.click()
            self.assertTrue(finished.wait(5000))
        self.assertEqual(finished.at(1)[0], 0, window.output.toPlainText())
        self.assertIs(window.workspace.currentWidget(), window.graph)
        self.assertEqual(window.query.text(), "Breaking Bad")

        graph = window.graph.view
        title = ("title", title_id)
        actor = ("person", window.library.person_id("themoviedb.org", actor_id))
        link = (actor, title)
        self.assertEqual(set(graph.nodes), {actor, title})
        self.assertEqual(set(graph.edges), {link})
        self.assertTrue(graph.nodes[title].isSelected())
        offset = graph.mapFromScene(graph.nodes[title].pos()) - graph.viewport().rect().center()
        self.assertLessEqual(hypot(offset.x(), offset.y()), 2)

        QTest.mouseClick(window.graph.layout_button, Qt.LeftButton)
        self.assertTrue(window.graph.inputs["center"].isVisible())
        graph.clock.stop()
        previous = graph.nodes[actor].pos()
        window.graph.inputs["distance"].setValue(220)
        graph.step()
        self.assertNotEqual(graph.nodes[actor].pos(), previous)
        previous_size = graph.nodes[actor].boundingRect().width()
        window.graph.inputs["size"].setValue(32)
        self.assertGreater(graph.nodes[actor].boundingRect().width(), previous_size)
        window.graph.reset_controls()
        self.assertEqual(graph.options["distance"], 145)
        self.assertEqual(graph.options["size"], 18)
        self.assertTrue(graph.nodes[title].isSelected())

        window.workspace.setCurrentIndex(0)
        window.save_person({
            "id": "nm1234567", "name": "Renée Example", "url": PROFILE,
            "personal_details": {}, "facts": {}, "official_sites": [], "scanned": "2026-12-22",
        })
        window.workspace.setCurrentWidget(window.graph)
        self.assertEqual(len(graph.nodes), 3)
        self.assertEqual(set(graph.edges), {link})
        self.assertTrue(graph.nodes[title].isSelected())

        local.open()
        local.query.setText(title_id)
        self.assertEqual(local.results.count(), 1)
        local.results.setCurrentRow(0)
        QTest.mouseClick(local.add, Qt.LeftButton)
        self.assertEqual(len(graph.nodes), 3)
        self.assertTrue(graph.nodes[title].isSelected())
        viewport = graph.viewport()
        start = QPoint(8, 8)
        center = graph.mapFromScene(graph.nodes[title].pos())
        QTest.mousePress(viewport, Qt.LeftButton, pos=start)
        QTest.mouseMove(viewport, start + QPoint(30, 40))
        QTest.mouseRelease(viewport, Qt.LeftButton, pos=start + QPoint(30, 40))
        self.assertEqual(graph.mapFromScene(graph.nodes[title].pos()) - center, QPoint(30, 40))
        self.assertTrue(graph.nodes[title].isSelected())
        QTest.keyClick(graph, Qt.Key_Plus)
        self.assertGreater(graph.transform().m11(), 1)

    def test_click_through_cast_and_credits_before_and_after_merge(self):
        window = self.window
        library = window.library
        peaky, inception, oppenheimer = "tt2442560", "tt1375666", "tt15398776"
        actor_source, duplicate_source, other_source = "nm0614165", "nm9000001", "nm9000002"
        def cast(source_id, name, order):
            return source_id, name, f"https://www.imdb.com/name/{source_id}/", order

        library.store_title((peaky, "Peaky Blinders", "tvSeries", 2013),
                            [cast(actor_source, "Cillian Murphy", 1)])
        library.store_title((inception, "Inception", "movie", 2010),
                            [cast(actor_source, "Cillian Murphy", 3),
                             cast(duplicate_source, "Cillian Murphy", 2), cast("nm0362766", "Tom Hardy", 1)])
        library.store_title((oppenheimer, "Oppenheimer", "movie", 2023),
                            [cast(duplicate_source, "Cillian Murphy", 1)])
        library.store_title(("tt9000002", "Another Film", "movie", 2000),
                            [cast(other_source, "Cillian Murphy", 1)])
        keep_id = library.person_id("imdb.com", actor_source)
        duplicate = library.person_id("imdb.com", duplicate_source)
        other = library.person_id("imdb.com", other_source)
        self.assertIsNone(library.person(keep_id)["scanned"])
        for source, date in ((actor_source, "1976-05-25"), (duplicate_source, "1976-05-26")):
            window.save_person({
                "id": source, "name": "Cillian Murphy", "url": f"https://www.imdb.com/name/{source}/",
                "personal_details": {}, "facts": {"birthDate": date}, "official_sites": [],
                "scanned": "2026-12-22",
            })
        with closing(library.connect()) as db, db:
            db.executemany("INSERT INTO selected_values VALUES (?, 'facts', 'birthDate', ?)",
                           [(keep_id, '"1976-05-25"'), (duplicate, '"1976-05-26"')])
            db.execute("INSERT INTO person_links VALUES (?, ?, 'social', 'Example')",
                       (duplicate, "https://example.org/actor"))

        window.workspace.setCurrentWidget(window.graph)
        graph = window.graph.view
        graph.focus_node(("title", peaky))
        self.assertEqual(profile_text(window), "")
        self.assertEqual(window.history.selectedItems(), [])
        self.assertEqual(window.graph.connections.text(), "Main cast")

        actor_position = graph.mapFromScene(graph.nodes[("person", keep_id)].pos())
        QTest.mouseClick(graph.viewport(), Qt.LeftButton, pos=actor_position)
        self.assertEqual(graph.anchor, ("person", keep_id))
        self.assertIn("Cillian Murphy", profile_text(window))
        self.assertEqual(window.history.currentItem().data(Qt.UserRole), keep_id)
        self.assertEqual(window.graph.connections.text(), "Credits")
        window.graph.populate_connections()
        inception_action = next(action for action in window.graph.connection_menu.actions()
                                if action.text().startswith("Inception"))
        inception_action.trigger()
        self.assertEqual(graph.anchor, ("title", inception))
        self.assertEqual(profile_text(window), "")
        window.graph.populate_connections()
        self.assertTrue(any(action.text().startswith("Tom Hardy")
                            for action in window.graph.connection_menu.actions()))

        graph.focus_node(("person", keep_id))
        labels = []

        def confirm_merge():
            dialog = QApplication.activeModalWidget()
            labels.extend(dialog.results.item(index).text() for index in range(dialog.results.count()))
            dialog.query.setText("1976-05-26")
            dialog.results.setCurrentRow(0)
            dialog.choose.click()

        QTimer.singleShot(0, confirm_merge)
        window.merge_button.click()
        self.assertTrue(any("1976-05-26" in label for label in labels))
        self.assertTrue(all("imdb" not in label and duplicate_source not in label for label in labels))
        self.assertEqual(graph.anchor, ("person", keep_id))
        self.assertNotIn(("person", duplicate), graph.nodes)
        self.assertEqual(library.person_id("imdb.com", other_source), other)
        self.assertEqual(library.person_id("imdb.com", duplicate_source), keep_id)
        self.assertEqual({title["source_id"] for title in library.credits_for_person(keep_id)},
                         {peaky, inception, oppenheimer})
        self.assertEqual([row["id"] for row in library.main_cast(inception)].count(keep_id), 1)
        self.assertIn("1976-05-25", profile_text(window))
        self.assertIn("https://example.org/actor", profile_text(window))
        with closing(library.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM scans").fetchone()[0], 2)
            conflict, = db.execute("SELECT * FROM merge_conflicts")
            self.assertEqual(json.loads(conflict["value"]), "1976-05-26")
            self.assertEqual(json.loads(conflict["source_profiles"])[0]["source_id"], duplicate_source)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

        graph.focus_node(("title", peaky))
        window.graph.populate_connections()
        window.graph.connection_menu.actions()[0].trigger()
        self.assertEqual(graph.anchor, ("person", keep_id))
        window.graph.populate_connections()
        next(action for action in window.graph.connection_menu.actions()
             if action.text().startswith("Inception")).trigger()
        self.assertEqual(graph.anchor, ("title", inception))
        window.graph.populate_connections()
        self.assertEqual(len(window.graph.connection_menu.actions()), 2)
        self.assertEqual(profile_text(window), "")

    def test_graph_node_menu_isolates_by_depth_and_removes_from_view(self):
        window = self.window
        panel = window.graph
        graph = panel.view
        actor = ("1", "Example Actor", f"https://{TMDB}/person/1", 0)
        window.library.store_title(("tmdb:tv:2", "Example Show", "tvSeries", 2020), [actor])
        window.library.store_title(("tmdb:movie:3", "Example Movie", "movie", 2021), [actor])
        window.library.store_title(("tmdb:movie:4", "Unconnected", "movie", 2022), [])
        window.workspace.setCurrentWidget(panel)
        show = ("title", "tmdb:tv:2")
        movie = ("title", "tmdb:movie:3")
        person = ("person", window.library.person_id("themoviedb.org", "1"))
        panel.show_record(person)
        self.assertGreater(graph.node_size(person), graph.node_size(show))
        graph.focus_node(show)

        def choose_action(label):
            with patch("famousgopher.graph_view.QMenu") as menu:
                instance = menu.return_value
                instance.exec.side_effect = lambda _: next(
                    call.args[1] for call in instance.addAction.call_args_list if call.args[0] == label)()
                position = graph.mapFromScene(graph.nodes[show].pos())
                graph.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, position,
                                                          graph.viewport().mapToGlobal(position)))
                self.assertTrue(instance.exec.called)

        choose_action("Isolate")
        self.assertEqual(set(graph.nodes), {show, person})
        panel.inputs["depth"].setValue(2)
        self.assertEqual(set(graph.nodes), {show, person, movie})
        choose_action("Remove from Graph")
        self.assertNotIn(show, graph.nodes)
        self.assertEqual(len(window.library.main_cast(show[1])), 1)
        panel.show_all()
        self.assertEqual(len(graph.nodes), 3)

    def test_graph_limits_ranked_connections_and_remembers_the_limit(self):
        window = self.window
        panel = window.graph
        person = ("1", "Example Actor", f"https://{TMDB}/person/1", 0)
        for number in range(2, 17):
            window.library.store_title((f"tmdb:movie:{number}", f"Film {number}", "movie", 2020),
                                       [person], popularity=number)
        show_id = "tmdb:tv:20"
        cast = [(str(number), f"Actor {number}", f"https://{TMDB}/person/{number}", number)
                for number in range(20, 35)]
        window.library.store_title((show_id, "Example Show", "tvSeries", 2020), cast)
        crew_title = "tmdb:movie:40"
        window.library.save_person({
            "id": person[0], "name": person[1], "url": person[2], "scanned": "2026-12-29",
            "personal_details": {}, "facts": {}, "official_sites": [],
            "screen_credits": [{"title": (crew_title, "Crew-only Film", "movie", 2022),
                                "role": "crew", "report": {"credit_id": "crew-report"}}],
        })

        window.workspace.setCurrentWidget(panel)
        actor_key = ("person", window.library.person_id("themoviedb.org", person[0]))
        show_key = ("title", show_id)
        self.assertEqual(panel.inputs["connection_limit"].value(), 12)
        self.assertEqual([key[1] for key in panel.neighbors[actor_key]],
                         [f"tmdb:movie:{number}" for number in range(16, 4, -1)])
        panel.view.focus_node(show_key)
        self.assertEqual([panel.descriptions[key][0] for key in panel.neighbors[show_key]],
                         [f"Actor {number}" for number in range(20, 32)])
        self.assertNotIn(("title", "tmdb:movie:2"), panel.view.nodes)
        self.assertNotIn(("title", crew_title), panel.view.nodes)
        self.assertIn(("title", crew_title), panel.descriptions)
        self.assertEqual(len(window.library.credits_for_person(actor_key[1])), 15)
        self.assertEqual(len(window.library.main_cast(show_id)), 15)

        panel.inputs["connection_limit"].setValue(3)
        self.assertEqual(len(panel.view.edges), 3)
        reopened = Window(self.root, self.settings)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.graph.inputs["connection_limit"].value(), 3)

        panel.inputs["connection_limit"].setValue(0)
        self.assertEqual(len(panel.view.edges), 15)
        panel.reset_controls()
        self.assertEqual(panel.inputs["connection_limit"].value(), 12)

    def test_graph_clicks_preview_tmdb_connections_until_explicitly_added(self):
        window = self.window
        window.credentials = SessionCredentials()
        window.credentials.save("fixture-token")
        panel = window.graph
        root = ("title", "tmdb:tv:1396")
        person = ("tmdb-person", "17419")
        movie = ("title", "tmdb:movie:369885")
        saved_title = (root[1], "Breaking Bad", "tvSeries", 2008)
        actor = (person[1], "Bryan Cranston", f"https://{TMDB}/person/{person[1]}", 0)
        window.library.store_title(saved_title, [])
        window.workspace.setCurrentWidget(panel)
        self.assertEqual(set(panel.view.nodes), {root})
        self.assertEqual(panel.view.edges, {})
        profile = {"id": actor[0], "name": actor[1], "url": actor[2], "scanned": "2026-12-29",
                   "personal_details": {}, "facts": {}, "official_sites": [],
                   "screen_credits": [{"title": [movie[1], "Why Him?", "movie", 2016], "role": "cast",
                                       "report": {"credit_id": "fixture-credit", "popularity": 20}}]}
        responses = {"graph-title-preview": [saved_title, [actor], 100], "graph-person-preview": profile,
                     "graph-person-add": profile}
        start = window.process.start

        def fixture(executable, arguments):
            response = responses[arguments[-3]]
            if arguments[-3:] == ["graph-title-preview", TMDB, movie[1]]:
                response = [[movie[1], "Why Him?", "movie", 2016], [actor], 20]
            start(executable, ["-c", "import sys; assert sys.stdin.read() == 'fixture-token'; print(sys.argv[1])",
                               json.dumps(response)])

        with patch.object(window.process, "start", side_effect=fixture):
            finished = QSignalSpy(window.process.finished)
            panel.view.explore_node(root)
            self.assertTrue(finished.wait(5000))
            self.assertIn(person, panel.view.preview_nodes)
            self.assertIn((person, root), panel.view.edges)
            self.assertEqual(window.library.saved_people(), [])
            self.assertEqual(window.library.main_cast(root[1]), [])

            panel.view.explore_node(person)
            self.assertTrue(finished.wait(5000))
            self.assertIn((person, movie), panel.view.edges)
            self.assertNotIn((person, root), panel.view.edges)
            self.assertEqual(len(window.library.graph_titles()), 1)

            panel.view.explore_node(movie)
            self.assertTrue(finished.wait(5000))
            self.assertEqual(panel.view.anchor, movie)
            panel.back_button.click()
            self.assertEqual(panel.view.anchor, person)
            self.assertEqual(set(panel.view.edges), {(person, movie)})
            panel.back_button.click()
            self.assertEqual(panel.view.anchor, root)
            self.assertEqual(set(panel.view.edges), {(person, root)})
            self.assertFalse(panel.back_button.isEnabled())
            self.assertEqual(window.process.state(), QProcess.NotRunning)
            self.assertEqual(finished.count(), 3)
            self.assertEqual(window.library.saved_people(), [])
            self.assertEqual(len(window.library.graph_titles()), 1)

            panel.view.add_requested.emit(person)
            self.assertTrue(finished.wait(5000))
        saved_id = window.library.person_id("themoviedb.org", person[1])
        self.assertEqual(window.library.person(saved_id)["name"], actor[1])
        self.assertIsNone(panel.view.nodes.get(person))
        self.assertNotIn(("person", saved_id), panel.view.preview_nodes)
        self.assertTrue(all(finished.at(index)[0] == 0 for index in range(4)), window.output.toPlainText())

    def test_clear_graph_rebuilds_from_added_records_and_node_menu_targets_clicked_record(self):
        window = self.window
        panel = window.graph
        graph = panel.view
        actor = ("1", "Example Actor", f"https://{TMDB}/person/1", 0)
        show = ("title", "tmdb:tv:2")
        movie = ("title", "tmdb:movie:3")
        window.library.store_title((show[1], "Example Show", "tvSeries", 2020), [actor])
        person = ("person", window.library.person_id("themoviedb.org", actor[0]))
        window.library.store_title((movie[1], "Example Movie", "movie", 2021), [actor])
        window.workspace.setCurrentWidget(panel)
        self.assertEqual(set(graph.nodes), {show, movie})
        self.assertEqual(graph.edges, {})
        graph.focus_node(show)

        self.assertEqual(len({graph.nodes[key].brush().color().name() for key in (person, movie, show)}), 3)
        self.assertEqual(len({graph.nodes[key].path().elementCount() for key in (person, movie, show)}), 3)

        def choose_action(key, label):
            graph.clock.stop()
            graph.centerOn(graph.nodes[key])
            position = graph.mapFromScene(graph.nodes[key].pos())
            with patch("famousgopher.graph_view.QMenu") as menu:
                menu.return_value.exec.side_effect = lambda _: next(
                    call.args[1] for call in menu.return_value.addAction.call_args_list if call.args[0] == label)()
                graph.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, position,
                                                          graph.viewport().mapToGlobal(position)))
                self.assertTrue(menu.return_value.exec.called)

        with patch.object(window, "search_catalog") as search:
            choose_action(show, "Search")
        search.assert_called_once_with()
        self.assertEqual(window.query.text(), "Example Show")
        self.assertEqual(window.workspace.currentIndex(), 0)
        window.workspace.setCurrentWidget(panel)
        with patch.object(QDesktopServices, "openUrl") as open_url:
            choose_action(movie, "Open source")
        self.assertEqual(open_url.call_args.args[0].toString(), f"https://{TMDB}/movie/3")
        with patch.object(window, "manage_links") as links:
            choose_action(person, "Links…")
        links.assert_called_once_with()
        self.assertEqual(window.shown_person, person[1])

        panel.clear_button.click()
        self.assertEqual(graph.nodes, {})
        self.assertEqual(graph.edges, {})
        self.assertEqual(len(window.library.main_cast(show[1])), 1)
        panel.refresh()
        self.assertEqual(graph.nodes, {})
        panel.show_record(show)
        self.assertEqual(set(graph.nodes), {show, person})
        panel.show_all_button.click()
        self.assertEqual(set(graph.nodes), {show, movie})

    def test_remove_graph_node_hides_only_neighbors_without_remaining_connections(self):
        window = self.window
        panel = window.graph
        actor = ("1", "Example Actor", f"https://{TMDB}/person/1", 0)
        other_actor = ("2", "Other Actor", f"https://{TMDB}/person/2", 1)
        only = ("tmdb:movie:2", "One Credit", "movie", 2020)
        shared = ("tmdb:tv:3", "Shared Credit", "tvSeries", 2021)
        standalone = ("tmdb:movie:4", "No Cast", "movie", 2022)
        window.library.store_title(only, [actor])
        window.library.store_title(shared, [actor, other_actor])
        window.library.store_title(standalone, [])
        actor_key = ("person", window.library.person_id("themoviedb.org", actor[0]))
        other_key = ("person", window.library.person_id("themoviedb.org", other_actor[0]))
        only_key, shared_key, standalone_key = (("title", title[0]) for title in (only, shared, standalone))

        window.workspace.setCurrentWidget(panel)
        panel.isolate(actor_key)
        self.assertNotIn(other_key, panel.view.nodes)
        panel.remove_node(actor_key)
        self.assertEqual(set(panel.view.nodes), {shared_key, standalone_key})
        self.assertEqual(len(window.library.main_cast(only[0])), 1)
        panel.refresh()
        self.assertNotIn(only_key, panel.view.nodes)
        panel.show_record(only_key)
        self.assertIn(only_key, panel.view.nodes)

        panel.show_record(actor_key)
        self.assertIn((actor_key, only_key), panel.view.edges)
        self.assertIn((actor_key, shared_key), panel.view.edges)
        panel.remove_node(actor_key)
        self.assertNotIn(only_key, panel.view.nodes)
        panel.show_all()
        self.assertEqual(set(panel.view.nodes), {only_key, shared_key, standalone_key})
        panel.view.focus_node(shared_key)
        self.assertEqual(set(panel.view.nodes), {actor_key, other_key, only_key, shared_key, standalone_key})

    def test_scan_link_choice_keeps_same_name_people_separate(self):
        window = self.window
        person = {"id": "nm1000001", "name": "Alex Example", "scanned": "2026-12-22",
                  "url": "https://www.imdb.com/name/nm1000001/", "personal_details": {}, "facts": {},
                  "official_sites": [{"label": "Site", "url": "https://example.org/alex"}]}
        first = window.save_scan(person)
        second_scan = {**person, "id": "nm1000002", "url": "https://www.imdb.com/name/nm1000002/",
                       "official_sites": []}
        QTimer.singleShot(0, lambda: QApplication.activeModalWidget().done(PersonChoice.NEW_PERSON))
        second = window.save_scan(second_scan)
        self.assertNotEqual(first, second)
        provider_scan = {**person, "id": "famousbirthdays.com-alex-example",
                         "url": "https://www.famousbirthdays.com/people/alex-example.html",
                         "external_ids": {"imdb.com": person["id"]}}
        ambiguous = {**provider_scan, "external_ids": {}}
        QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
        self.assertIsNone(window.save_scan(ambiguous))
        self.assertIsNone(window.library.linked_person(provider_scan))

        self.assertEqual(window.save_scan(provider_scan), first)
        self.assertEqual(window.save_scan(provider_scan), first)
        self.assertEqual(len(window.library.saved_people()), 2)
        self.assertEqual(len(window.library.profile_sources(first)), 2)
        self.assertEqual(len(window.library.profile_sources(second)), 1)

    def test_profiles(self):
        dock = self.window.profiles
        original = dock.profile
        dock.populate(dock.create_session("Second"))
        second = dock.profile
        dock.sessions.currentItem().setText("Research")
        dock.populate(self.settings.value("profiles/active"))
        self.assertEqual(dock.profile, second)
        self.assertEqual(dock.sessions.currentItem().text(), "Research")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            dock.delete_session()
        self.assertFalse(second.exists())
        self.assertEqual(dock.profile, original)

    def test_scan_and_reopen(self):
        name = "Renée Example"
        self.window.hosts["www.imdb.com"].setCheckState(Qt.Checked)
        self.assertEqual(search_url(name), "https://www.imdb.com/find/?q=Ren%C3%A9e+Example&s=nm")
        with browser_context(self.window.profiles.profile, headless=True) as context:
            page = context.pages[0]
            bio = "https://www.imdb.com/name/nm1234567/bio/"
            result = f'<a class="ipc-title-link-wrapper" href="{PROFILE}">Renée Example</a>'
            searches = iter((
                f'<main>{result}<a class="ipc-title-link-wrapper" href="/name/nm7654321/">Renée Example</a></main>'
                '<script>setTimeout(() => document.querySelector("a").click(), 100)</script>',
                '<main>Verification</main><script>location.href += "&_ssoLoop=1"</script>',
            ))
            page.route(search_url(name), lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=next(searches)))
            page.route(search_url(name) + "&_ssoLoop=1", lambda route: route.fulfill(
                content_type="text/html; charset=utf-8",
                body=f'<main>{result}<a class="ipc-title-link-wrapper" href="/name/nm7654321/">Another Person</a></main>'))
            profiles = iter((HTML, """
                <script type="application/ld+json">{"@type":"Article","mainEntity":
                {"@type":"Person","name":"Renée Example"}}</script><main><h1>Renée Example</h1></main>
            """))
            biographies = iter((BIO, "<main><h1>Biography</h1></main>"))
            page.route(PROFILE, lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=next(profiles)))
            page.route(bio, lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=next(biographies)))
            person = scan(page, name)
            sparse = scan(page, name)
        self.assertEqual(person["name"], name)
        self.assertEqual(person["id"], "nm1234567")
        self.assertEqual(person["facts"]["birthDate"], "1978-05-20")
        self.assertEqual(person["personal_details"], {"Birthplace": "Montréal, Québec", "Birth name": name})
        self.assertEqual(person["performer"], {
            "disambiguation": "(I)", "height_cm": "1.75 m", "alias_list": ["Ré Example", "R. Example", "Ren"],
        })
        self.assertEqual(sparse["performer"], {})
        target = self.window.save_scan(person)
        self.assertEqual(self.window.save_scan(sparse), target)
        evidence = self.window.library.profile_evidence(target)
        self.assertEqual(len(evidence[("facts", "birthDate")]['"1978-05-20"']["sources"]), 3)
        self.assertEqual(set(evidence[("facts", "description")]), {
            '"Full published biography. A <script> & B."', '"A <script> & B"',
        })
        self.window.close()
        reopened = Window(self.root, self.settings)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.history.count(), 1)
        reopened.load_person(reopened.history.item(0))
        self.assertEqual(reopened.query.text(), name)
        self.assertIn("A <script> & B", profile_text(reopened))
        self.assertIn("Actor\nWriter", profile_text(reopened))
        self.assertEqual(set(reopened.library.link_candidates(reopened.shown_person)), {
            "https://example.org/", "https://www.instagram.com/example/",
        })
        self.assertNotIn("·", reopened.history.item(0).text())
        self.assertEqual(reopened.output.toPlainText(), "")
        self.assertTrue(reopened.visit.isEnabled())

    def test_open_chrome_reuses_the_active_browser_profile_and_tab(self):
        window = self.window
        start = window.browser.start
        finished = QSignalSpy(window.process.finished)

        def close_chrome():
            if window.browser.endpoint is not None:
                with browser_page(window.browser.endpoint) as page:
                    page.context.new_cdp_session(page).send("Browser.close")
                self.assertTrue(window.browser.waitForFinished(10000))

        self.addCleanup(close_chrome)
        with patch.object(window.browser, "start", side_effect=lambda executable, args: start(
                executable, ["--headless", *args])) as launch:
            window.run_worker("open", str(window.profiles.profile), "data:text/html,<title>Profile session</title>")
            self.assertTrue(finished.wait(15000), window.output.toPlainText())
            self.assertEqual(window.process.exitCode(), 0, window.output.toPlainText())
            endpoint = window.browser.endpoint
            process_id = window.browser.processId()

            window.profiles.open_requested.emit(str(window.profiles.profile))
            self.assertTrue(finished.wait(10000), window.output.toPlainText())
            self.assertEqual(window.process.exitCode(), 0, window.output.toPlainText())
        self.assertEqual(window.browser.processId(), process_id)
        self.assertEqual(window.browser.endpoint, endpoint)
        self.assertEqual(launch.call_count, 1)
        with browser_page(endpoint) as page:
            self.assertEqual(page.title(), "Profile session")
            self.assertEqual(len(page.context.pages), 1)

    def test_cancel_scan_restores_search_without_saving_or_starting_another_provider(self):
        window = self.window
        window.browser.endpoint = "ws://127.0.0.1:1/devtools/browser/test"
        window.hosts["www.imdb.com"].setCheckState(Qt.Checked)
        window.hosts[WIKIDATA].setCheckState(Qt.Checked)
        window.query.setText("Renée Example")
        start = window.process.start
        with patch.object(window.process, "start",
                          side_effect=lambda executable, _: start(executable, ["-c", "import time; time.sleep(30)"])):
            started = QSignalSpy(window.process.started)
            stopped = QSignalSpy(window.process.finished)
            window.visit.click()
            self.assertTrue(started.count() or started.wait(5000))
            self.assertTrue(window.cancel_scan_button.isVisible())
            window.cancel_scan_button.click()
            self.assertTrue(stopped.count() or stopped.wait(5000))
        self.assertTrue(window.visit.isEnabled())
        self.assertFalse(window.cancel_scan_button.isVisible())
        self.assertEqual(window.query.text(), "Renée Example")
        self.assertEqual(window.library.saved_people(), [])

    def test_chrome_exit_during_imdb_scan_restores_search(self):
        window = self.window
        window.browser.endpoint = "ws://127.0.0.1:1/devtools/browser/test"
        window.hosts["www.imdb.com"].setCheckState(Qt.Checked)
        window.query.setText("Natalie Portman")
        start = window.process.start
        with patch.object(window.process, "start", side_effect=lambda executable, _: start(
                executable, ["-c", "import sys; sys.stderr.write('TargetClosedError'); sys.exit(1)"])):
            finished = QSignalSpy(window.process.finished)
            window.visit.click()
            window.browser.clear_endpoint()
            self.assertTrue(finished.count() or finished.wait(5000))
        self.assertEqual(window.statusBar().currentMessage(), "Chrome closed")
        self.assertTrue(window.visit.isEnabled())
        self.assertEqual(window.query.text(), "Natalie Portman")
        self.assertEqual(window.library.saved_people(), [])

    def test_measurement_scans_keep_source_sections_and_selected_values(self):
        from famousgopher.providers import BODYSIZEX, CELEBRITY_INSIDE, PROVIDERS

        with browser_context(self.root, headless=True) as browser:
            page = browser.pages[0]
            wait_for_url = page.wait_for_url

            def choose_result(*args, **kwargs):
                page.get_by_role("link", name="Example Person").click()
                wait_for_url(*args, **kwargs)

            for host, path, html in (
                (BODYSIZEX, "/example/", """
                    <h1 class="post-title">Example Person</h1>
                    <article class="post post-12">
                    <h3 class="wp-block-heading">Height and Weight</h3>
                    <figure class="wp-block-table"><table>
                    <tr><th>Height</th><td>5 ft 7 in / 170 cm</td></tr>
                    <tr><th>Dress Size</th><td>&ndash;</td></tr>
                    </table></figure></article>"""),
                (CELEBRITY_INSIDE, "/body-measurements/actress/example/", """
                    <link rel="shortlink" href="https://celebrityinside.com/?p=42">
                    <article><div class="entry">
                    <p><strong>Summary:</strong></p><ul><li>Height: 170 cm</li></ul>
                    <p><strong>Example Person Personal Details:</strong></p><ul><li>Occupation: Actor</li></ul>
                    <p><strong>Example Person Body Measurements:</strong></p>
                    <p>Standing at 5 feet 7&frac14; inches and weighing 56 kilograms.</p>
                    <ul><li>Height in Feet: 5 feet 7&frac14; inches</li><li>Height in Centimeters: 171 cm</li>
                    <li>Weight in Kilograms: 52 kg</li><li>Weight in Pounds: 115 lbs</li>
                    <li>Cup Size: B</li><li>Shoe Size: US 8</li></ul></div></article>"""),
            ):
                url = f"https://{host}{path}"
                page.route(f"https://{host}/?s=Example+Person", lambda route: route.fulfill(
                    content_type="text/html",
                    body=f'<article><h2 class="post-title"><a href="{url}">Example Person</a></h2></article>'))
                page.route(url, lambda route: route.fulfill(
                    content_type="text/html", body=f'<link rel="canonical" href="{url}">{html}'))
                with patch.object(page, "wait_for_url", side_effect=choose_result):
                    person = PROVIDERS[host](page, "Example Person")
                if host == BODYSIZEX:
                    self.assertEqual(person["personal_details"], {})
                    person_id = self.window.save_scan(person)
                    self.window.library.choose_value(person_id, "performer", "height_cm", "170 cm")
                    self.window.scan_target = person_id
                else:
                    self.assertEqual(person["personal_details"], {"Cup size": "B", "Shoe size": "8 US"})
                    self.assertEqual(self.window.save_scan(person), person_id)
                    self.assertEqual(self.window.save_scan(person), person_id)

        library = self.window.library
        self.assertEqual(library.person(person_id)["performer"]["height_cm"], "170 cm")
        evidence = library.profile_evidence(person_id)
        height = evidence["performer", "height_cm"]
        self.assertEqual({candidate["value"] for candidate in height.values()}, {"170 cm", "171 cm"})
        self.assertEqual({candidate["value"] for candidate in evidence["performer", "weight"].values()},
                         {"52 kg", "56 kg"})
        reports = height[json.dumps("171 cm")]["sources"]
        self.assertEqual({json.loads(row["statement"])["source_section"] for row in reports}, {"Body Measurements"})
        self.assertTrue(any("Height in Feet" in json.loads(row["statement"])["text"] for row in reports))

    def test_famous_people_scan_keeps_profile_provenance_after_sparse_rescan(self):
        from famousgopher.providers import FAMOUS_PEOPLE, PROVIDERS

        url = f"https://{FAMOUS_PEOPLE}/profiles/example-person-5037.php"
        profile = f'<meta property="og:url" content="{url}"><div class="pname"><h1>Example Person <span class="bio">Biography</span></h1></div>'
        full = profile + """
            <div class="main_qf">
                <p class="quickfactsdata"><span class="quickfactstitle">Birthday:</span> March 10, 1984 (Pisces)</p>
                <p class="quickfactsdata"><span class="quickfactstitle">Born In:</span> Example City, Canada</p>
            </div>
            <div class="fps-desc">
                <p class="quickfactsdata"><span class="quickfactstitle">Also Known As:</span> Example A</p>
                <p class="quickfactsdata"><span class="quickfactstitle">Born Country:</span> Canada</p>
                <p class="quickfactsdata"><span class="quickfactstitle">Ancestry:</span> Irish</p>
                <p class="quickfactsdata"><span class="quickfactstitle">Height:</span> 5'7" (170 cm)</p>
                <p class="quickfactsdata"><span class="combi_links">
                    <a class="also_listed_bottom">Actresses</a>
                    <a class="also_listed_bottom">Directors</a>
                    <a class="also_listed_bottom">Canadian Women</a>
                </span></p>
            </div>
            <div class="sec_heading">Career</div><div class="newpara_desc">First directed a play.</div>
            <div class="sec_heading">Personal Life</div>
            <div class="newpara_desc">Example Person has dual citizenship – Canada and Ireland.</div>
        """
        with browser_context(self.window.profiles.profile, headless=True) as context:
            page = context.pages[0]
            page.route(f"https://{FAMOUS_PEOPLE}/", lambda route: route.fulfill(
                content_type="text/html", body='<form id="cse-search-box" action="/search.php"><input name="q"></form>'))
            page.route(f"https://{FAMOUS_PEOPLE}/search.php?*", lambda route: route.fulfill(
                content_type="text/html", body=f'<a href="{url}?ref=search">Example Person</a>'
                '<script>setTimeout(() => document.querySelector("a").click(), 300)</script>'))
            result_html = full
            page.route(url + "?ref=search", lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=result_html))
            person = PROVIDERS[FAMOUS_PEOPLE](page, "Example Person")
            self.assertEqual((person["id"], person["url"], person["name"]), ("5037", url, "Example Person"))
            self.assertEqual(person["facts"], {"birthDate": "1984-03-10", "jobTitle": ["Actress", "Director"]})
            self.assertEqual(person["performer"], {"height_cm": "170 cm", "alias_list": ["Example A"]})
            self.assertEqual(person["personal_details"], {
                "Birthplace": "Example City, Canada", "Birth country": "Canada", "Ancestry": "Irish",
                "Career": "First directed a play.", "Countries of citizenship": ["Canada", "Ireland"],
            })
            person_id = self.window.save_scan(person)
            self.window.library.choose_value(person_id, "performer", "height_cm", "171 cm")
            result_html = profile
            sparse = PROVIDERS[FAMOUS_PEOPLE](page, "Example Person")
            self.assertEqual(sparse["performer"], {})
            self.assertEqual(self.window.save_scan(sparse), person_id)
        library = self.window.library
        self.assertEqual(library.person(person_id)["performer"]["height_cm"], "171 cm")
        evidence = library.profile_evidence(person_id)
        original, = evidence["performer", "height_cm"][json.dumps("170 cm")]["sources"]
        self.assertEqual(original["url"], url)
        self.assertEqual(original["scanned_at"], person["scanned"])
        self.assertEqual(json.loads(original["statement"]), {
            "source_section": "Quick Facts", "text": {"Height": "5'7\" (170 cm)"},
        })

    def test_directory_scans(self):
        from famousgopher.providers import BABEPEDIA, BIRTHDAYS, MODELS, PROVIDERS

        self.assertEqual(self.window.sites.rowCount(), 10)
        self.assertNotIn("www.freeones.com", self.window.hosts)
        self.assertEqual(self.window.sites.verticalScrollBar().maximum(), 0)
        self.window.hosts["www.imdb.com"].setCheckState(Qt.Unchecked)
        for host in (BIRTHDAYS, BABEPEDIA, MODELS):
            self.window.hosts[host].setCheckState(Qt.Checked)
        self.assertEqual(self.window.selected_sites(), [BIRTHDAYS, BABEPEDIA, MODELS])
        profile_url = f"https://{BABEPEDIA}/babe/Example"
        models_url = f"https://{MODELS}/models/example"
        pages = {
            f"https://{BIRTHDAYS}/": '<form action="/people/example.html"><input id="main-search"></form>',
            f"https://{BIRTHDAYS}/people/example.html": """
                <script type="application/ld+json">{"@graph":[{"@type":"Person",
                "name":"Example","url":"https://www.famousbirthdays.com/people/example.html",
                "birthDate":"1980-01-01","sameAs":["https://instagram.com/example"]}]}</script>""",
            f"https://{BABEPEDIA}/": '<form action="/babe/Example"><input placeholder="Search"></form>',
            profile_url: """
                <h1 id="babename">Example</h1>
                <h2 id="aka"><small>Also known as:</small> Alias A - Alias B</h2>
                <div id="aliasinfo"><span class="aliasname">Alias A</span></div>
                <div class="info-item"><span class="label">Born:</span><span class="value">Tuesday 1st of January 1980</span></div>
                <div class="info-item"><span class="label">Died:</span><span class="value">Thursday 2nd of January 2020 (age 40)</span></div>
                <div class="info-item"><span class="label">Years active:</span><span class="value">1999-present (26 years active)</span></div>
                <div class="info-item"><span class="label">Birthplace:</span><span class="value">Cork, Ireland <a class="countryrank">(#7)</a></span></div>
                <div class="info-item"><span class="label">Nationality:</span><span class="value">(Canadian)</span></div>
                <div class="info-item"><span class="label">Profession:</span><span class="value">Actor</span></div>
                <div class="info-item"><span class="label">Weight:</span><span class="value">122 lbs (or 55 kg)</span></div>
                <div class="info-item"><span class="label">Measurements:</span><span class="value">34–24–34 in</span></div>
                <div class="info-item"><span class="label">Boobs:</span><span class="value">Real/Natural</span></div>
                <div class="info-item"><span class="label">Skin color:</span><span class="value">Unknown</span></div>
                <div id="socialicons"><a href="https://instagram.com/example">Instagram</a>
                <a href="https://www.imdb.com/name/nm1234567/">IMDb</a></div>""",
            f"https://{MODELS}/": """
                <input name="keywords" oninput="setTimeout(() => document.getElementById('match').click(), 20)">
                <a href="/models/another-example">Example</a>
                <a id="match" href="/models/example">Example</a>""",
            models_url: f"""
                <meta property="og:url" content="{models_url}">
                <div id="nameBox"><h3>Example</h3></div>
                <div id="biodata"><div>Nationality: Canadian</div></div>
                <div id="p-credits"><ul><li>Paris <br><a href="/agency/example">Example Paris</a></li></ul></div>
                <div id="biotxt"><div class="mdcdbmore">Model and printmaker.</div><a>more</a></div>
                <table id="inchtable"><thead><tr><th>Height (ft in)</th><th>Bust (in)</th><th>Shoe (us)</th></tr></thead>
                <tbody><tr><td>5' 7"</td><td>32"</td><td>8</td></tr></tbody></table>
                <table id="cmtable"><thead><tr><th>Height (cm)</th><th>Bust (cm)</th><th>Shoe (us)</th></tr></thead>
                <tbody><tr><td>170</td><td>81</td><td>8</td></tr></tbody></table>
                <div id="socialLinks"><a href="https://instagram.com/example">Instagram</a></div>""",
        }
        with browser_context(self.window.profiles.profile, headless=True) as context:
            page = context.pages[0]
            page.route("**/*", lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=pages[route.request.url.split("?")[0]]))
            scanned = {}
            saved = {}
            for site in self.window.selected_sites():
                person = PROVIDERS[site](page, "Example")
                self.assertEqual(person["official_sites"][0]["url"], "https://instagram.com/example")
                self.assertEqual(person["name"], "Example")
                saved[site] = self.window.save_person(person)
                scanned[site] = person
            saved_id = saved[BABEPEDIA]
            self.window.library.choose_value(saved_id, "performer", "weight", "56 kg")
            self.assertEqual(self.window.save_scan(PROVIDERS[BABEPEDIA](page, "Example")), saved_id)
            pages[profile_url] = '<h1 id="babename">Example</h1>'
            sparse = PROVIDERS[BABEPEDIA](page, "Example")
            self.assertEqual(sparse["performer"], {})
            self.assertEqual(self.window.save_scan(sparse), saved_id)
            pages[models_url] = f'<meta property="og:url" content="{models_url}"><div id="nameBox"><h3>Example</h3></div>'
            sparse = PROVIDERS[MODELS](page, "Example")
            self.assertEqual(sparse["personal_details"], {})
            self.assertEqual(sparse["performer"], {})
            self.assertEqual(self.window.save_scan(sparse), saved[MODELS])
        babepedia = scanned[BABEPEDIA]
        self.assertEqual(babepedia["personal_details"], {"Birthplace": "Cork, Ireland", "Nationality": "Canadian"})
        self.assertEqual(babepedia["performer"], {
            "weight": "122 lbs (or 55 kg)", "measurements": "34–24–34 in", "alias_list": ["Alias A", "Alias B"],
            "career_start": "1999", "career_end": "present", "fake_tits": False,
        })
        self.assertEqual(babepedia["facts"], {
            "birthDate": "1980-01-01", "deathDate": "2020-01-02", "jobTitle": ["Actor"],
        })
        self.assertEqual(babepedia["external_ids"], {"imdb.com": "nm1234567"})
        self.assertEqual(len(babepedia["official_sites"]), 1)
        self.window.show_person(saved_id)
        properties = profile_rows(self.window)
        self.assertEqual(properties["Weight"], "56 kg")
        self.assertEqual(properties["Measurements"], "34–24–34 in")
        self.assertEqual(properties["Breast augmentation"], "No")
        self.assertNotIn("Skin color", properties)
        self.assertNotIn("babepedia.com", profile_text(self.window))
        birth = self.window.library.profile_evidence(saved_id)[("facts", "birthDate")]['"1980-01-01"']
        self.assertEqual(len(birth["sources"]), 2)
        self.assertEqual(json.loads(birth["sources"][0]["statement"]), {"text": "Tuesday 1st of January 1980"})
        model_id = saved[MODELS]
        self.window.show_person(model_id)
        model = profile_rows(self.window)
        self.assertEqual(model["Height"], "170 cm")
        self.assertEqual(model["Bust"], "81 cm")
        self.assertEqual(model["Shoe size"], "8 US")
        self.assertEqual(model["Agencies"], "Example Paris")
        self.assertEqual(model["Biography"], "Model and printmaker.")
        self.assertNotIn("models.com", profile_text(self.window))
        measurements = self.window.library.profile_evidence(model_id)[("performer", "height_cm")]
        measure, = measurements.values()
        raw = json.loads(measure["sources"][0]["statement"])["text"]
        self.assertEqual([report["value"] for report in raw], ["170", '5\' 7"'])
        self.assertEqual(self.window.history.count(), 3)
        self.assertEqual(len(self.window.library.saved_people()), 3)

    def test_famous_birthdays_collects_bio_sections_and_retains_them_after_sparse_scan(self):
        from famousgopher.providers import famous_birthdays

        profile_url = "https://www.famousbirthdays.com/people/alex-example.html"
        person = {"@type": "Person", "name": "Alex Example", "url": profile_url,
                  "birthDate": "1980-01-01", "birthPlace": {"name": "Cork, Ireland"},
                  "description": "Short profile", "jobTitle": "Actor"}
        structured = '<script type="application/ld+json">' + json.dumps({"@graph": [person]}) + "</script>"
        full = structured + """
            <p><span>Birthplace</span><span>Cork, <a href="/birthplace/ireland.html">Ireland</a></span></p>
            <h2>About</h2><p>Short profile</p><h2>Before fame</h2><p>Worked in a theatre.</p>
            <h2>Trivia</h2><p>Performs in two languages.</p>
        """
        with browser_context(self.window.profiles.profile, headless=True) as context:
            page = context.pages[0]
            page.route("https://www.famousbirthdays.com/", lambda route: route.fulfill(
                content_type="text/html", body='<form action="/people/alex-example.html"><input id="main-search"></form>'))
            responses = iter((full, structured))
            page.route(f"{profile_url}*", lambda route: route.fulfill(
                content_type="text/html", body=next(responses)))
            found = famous_birthdays(page, "Alex Example")
            saved = self.window.save_scan(found)
            self.assertEqual(profile_rows(self.window)["Birth country"], "Ireland")
            self.assertEqual(profile_rows(self.window)["Birthplace"], "Cork, Ireland")
            self.assertEqual(profile_rows(self.window)["Before fame"], "Worked in a theatre.")
            self.assertNotIn("About", profile_rows(self.window))
            sparse = famous_birthdays(page, "Alex Example")
            self.assertNotIn("Trivia", sparse["personal_details"])
            self.assertEqual(self.window.save_scan(sparse), saved)
            self.assertEqual(profile_rows(self.window)["Trivia"], "Performs in two languages.")

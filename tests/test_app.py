import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QProcess, QSettings, Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox

from famousgopher.app import Window
from famousgopher.browser import browser_context
from famousgopher.imdb import scan, search_url

PROFILE = "https://www.imdb.com/name/nm1234567/?ref_=fn_all_nme_1"
HTML = """
<script type="application/ld+json">
{"@type":"Person","name":"Renée Example","birthDate":"1978-05-20",
"jobTitle":["Actor","Writer"],"description":"A <script> & B"}
</script>
<main><section><h3>Personal details</h3>
<ul><li><span>Height</span><div>1.75 m</div></li></ul>
<ul><li><span>Official sites</span><ul>
<li><a href="https://example.org/">Website</a></li>
<li><a href="/name/nm1234567/externalsites/">More</a></li>
</ul></li></ul></section></main>
"""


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
        self.assertEqual(window.details.toPlainText(), "")
        window.details.setText("Result")
        window.clear()
        self.assertEqual(window.details.toPlainText(), "")

    def test_provider_dock_controls_search(self):
        window = self.window
        self.assertTrue(window.providers_dock.isVisible())
        self.assertEqual(window.dockWidgetArea(window.providers_dock), Qt.LeftDockWidgetArea)
        self.assertEqual(window.centralWidget().findChildren(QComboBox), [])
        window.query.setText("Example")
        self.assertTrue(window.visit.isEnabled())
        window.hosts["www.imdb.com"].setCheckState(Qt.Unchecked)
        self.assertFalse(window.visit.isEnabled())
        window.close()
        reopened = Window(self.root, self.settings)
        self.addCleanup(reopened.close)
        reopened.query.setText("Example")
        self.assertFalse(reopened.visit.isEnabled())
        reopened.hosts["www.imdb.com"].setCheckState(Qt.Checked)
        self.assertTrue(reopened.visit.isEnabled())

    def test_scan_finishes_on_graph_without_replacing_search_input(self):
        window = self.window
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
        self.assertEqual(window.details.toPlainText(), "")

        finished = QSignalSpy(window.process.finished)
        window.process.closeWriteChannel()
        self.assertTrue(finished.wait(5000))
        self.assertEqual(window.process.exitStatus(), QProcess.NormalExit)
        self.assertEqual(window.process.exitCode(), 0)
        self.assertEqual(window.workspace.currentIndex(), 1)
        saved_id = window.history.currentItem().data(Qt.UserRole)
        self.assertEqual(window.library.person(saved_id), person)
        self.assertEqual(window.history.currentRow(), 0)
        details = window.details.toPlainText()
        for value in ("Renée Example", "imdb.com", "1.75 m", "Actor", "https://example.org/", "2026-12-22"):
            self.assertIn(value, details)
        self.assertIn(f'href="{PROFILE.replace("&", "&amp;")}"', window.details.toHtml())

        QTest.mouseClick(tab_bar, Qt.LeftButton, pos=tab_bar.tabRect(0).center())
        self.assertEqual(window.query.text(), query)
        self.assertEqual(window.details.toPlainText(), details)
        window.clear()
        self.assertEqual(window.query.text(), "")
        self.assertEqual(window.details.toPlainText(), "")
        self.assertEqual(window.history.selectedItems(), [])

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
        self.assertEqual(search_url(name), "https://www.imdb.com/find/?q=Ren%C3%A9e+Example&s=nm")
        with browser_context(self.window.profiles.profile, headless=True) as context:
            page = context.pages[0]
            page.route(search_url(name), lambda route: route.fulfill(
                content_type="text/html", body=f'<script>location.href="{PROFILE}"</script>'))
            page.route(PROFILE, lambda route: route.fulfill(
                content_type="text/html; charset=utf-8", body=HTML))
            person = scan(page, name)
        self.assertEqual(person["name"], name)
        self.assertEqual(person["id"], "nm1234567")
        self.assertEqual(person["facts"]["birthDate"], "1978-05-20")
        self.assertEqual(person["personal_details"]["Height"], "1.75 m")
        self.assertEqual(person["official_sites"], [{"label": "Website", "url": "https://example.org/"}])
        self.window.save_person(person)
        self.window.save_person(person)
        self.window.close()
        reopened = Window(self.root, self.settings)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.history.count(), 1)
        reopened.load_person(reopened.history.item(0))
        self.assertEqual(reopened.query.text(), name)
        self.assertIn("A <script> & B", reopened.details.toPlainText())
        self.assertIn("Actor, Writer", reopened.details.toPlainText())
        self.assertIn("https://example.org/", reopened.details.toPlainText())
        self.assertNotIn("·", reopened.history.item(0).text())
        self.assertEqual(reopened.output.toPlainText(), "")
        self.assertTrue(reopened.visit.isEnabled())

    def test_directory_scans(self):
        from famousgopher.providers import BABEPEDIA, BIRTHDAYS, FREEONES, PROVIDERS

        self.assertEqual(self.window.sites.rowCount(), 4)
        self.assertEqual(self.window.sites.verticalScrollBar().maximum(), 0)
        self.window.hosts["www.imdb.com"].setCheckState(Qt.Unchecked)
        for host in (BIRTHDAYS, BABEPEDIA, FREEONES):
            self.window.hosts[host].setCheckState(Qt.Checked)
        self.assertEqual(self.window.selected_sites(), [BIRTHDAYS, BABEPEDIA, FREEONES])
        pages = {
            f"https://{BIRTHDAYS}/": '<form action="/people/example.html"><input id="main-search"></form>',
            f"https://{BIRTHDAYS}/people/example.html": """
                <script type="application/ld+json">{"@graph":[{"@type":"Person",
                "name":"Example","birthDate":"1980-01-01","sameAs":["https://instagram.com/example"]}]}</script>""",
            f"https://{BABEPEDIA}/": '<form action="/babe/Example"><input placeholder="Search"></form>',
            f"https://{BABEPEDIA}/babe/Example": """
                <h1 id="babename">Example</h1><span>Born:</span><span>1980</span>
                <div id="socialicons"><a href="https://instagram.com/example">Instagram</a></div>""",
            f"https://{FREEONES}/": '<script>location.href="/example/"</script>',
            f"https://{FREEONES}/example/": '<h1 class="performer-title">Example</h1>',
            f"https://{FREEONES}/example/bio/": """
                <div data-fxgp-bio-field-container data-field-key="name" data-field-value="Example"></div>
                <div data-fxgp-bio-field-container data-field-key="country" data-field-value="Canada"></div>
                <div class="follow"><a href="https://instagram.com/example">Instagram</a></div>""",
        }
        with browser_context(self.window.profiles.profile, headless=True) as context:
            page = context.pages[0]
            page.route("**/*", lambda route: route.fulfill(
                content_type="text/html", body=pages[route.request.url.split("?")[0]]))
            for site in self.window.selected_sites():
                person = PROVIDERS[site](page, "Example")
                self.assertEqual(person["official_sites"][0]["url"], "https://instagram.com/example")
                self.assertEqual(person["name"], "Example")
                self.window.save_person(person)
        self.assertEqual(person["personal_details"], {"Country": "Canada"})
        self.assertEqual(self.window.history.count(), 3)
        self.assertEqual(len(self.window.library.saved_people()), 3)

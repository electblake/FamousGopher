import gzip
import json
import os
import sys
from math import hypot
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QPoint, QProcess, QSettings, Qt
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
        self.assertIn(("person", saved_id), window.graph.view.nodes)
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

    def test_graph_import_focus_and_layout_survive_search_saves(self):
        window = self.window
        title_id = "tt2442560"
        actor_id = "nm0614165"
        datasets = {
            "title.basics": [
                "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear",
                f"{title_id}\ttvSeries\tPeaky Blinders\tPeaky Blinders\t0\t2013",
                "tt0000001\tmovie\tPeaky Blinders\tPeaky Blinders\t0\t1990",
            ],
            "name.basics": ["nconst\tprimaryName\tbirthYear", f"{actor_id}\tCillian Murphy\t1976"],
            "title.principals": ["tconst\tordering\tnconst\tcategory", f"{title_id}\t1\t{actor_id}\tactor"],
        }
        for name, lines in datasets.items():
            with gzip.open(self.root / f"{name}.tsv.gz", "wt", encoding="utf-8") as file:
                file.write("\n".join(lines) + "\n")
        self.settings.setValue("graph/imdb_datasets", str(self.root))
        window.workspace.setCurrentWidget(window.graph)
        picker = window.graph.picker
        picker.open()
        self.addCleanup(picker.process.waitForFinished)
        self.addCleanup(picker.process.kill)
        picker.query.setText("Peaky Blinders")
        finished = QSignalSpy(picker.process.finished)
        QTest.mouseClick(picker.lookup, Qt.LeftButton)
        self.assertTrue(finished.wait(5000))
        self.assertEqual(picker.process.exitCode(), 0, picker.stderr.toPlainText())
        self.assertEqual(picker.results.count(), 2)
        show = next(picker.results.item(i) for i in range(picker.results.count())
                    if "TV show, 2013" in picker.results.item(i).text())
        picker.results.setCurrentItem(show)
        finished = QSignalSpy(picker.process.finished)
        QTest.mouseClick(picker.add, Qt.LeftButton)
        self.assertTrue(finished.wait(5000))
        self.assertEqual(picker.process.exitCode(), 0, picker.stderr.toPlainText())
        self.assertFalse(picker.isVisible())

        graph = window.graph.view
        title = ("title", title_id)
        actor = ("person", window.library.person_id("imdb.com", actor_id))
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

        picker.open()
        picker.query.setText(title_id)
        self.assertEqual(picker.results.count(), 1)
        picker.results.setCurrentRow(0)
        QTest.mouseClick(picker.add, Qt.LeftButton)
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

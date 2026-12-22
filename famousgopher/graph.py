"""Graph workspace, local record picker and IMDb dataset actions."""
import json
import sys
from collections import Counter, defaultdict

from PySide6.QtCore import QProcess, Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .graph_view import CONTROLS, GraphView
from .imdb_credits import SCREEN_TYPES
from .profiles import button, row


KINDS = {"person": "Person", **SCREEN_TYPES}


def describe(name, kind, year, source):
    label = f"{KINDS[kind]}, {year}" if year is not None else KINDS[kind]
    return f"{name} ({label})\n{source}"


class RecordPicker(QDialog):
    focused = Signal(tuple)

    def __init__(self, graph, settings):
        super().__init__(graph)
        self.graph = graph
        self.settings = settings
        self.setWindowTitle("Add to Graph")
        self.setWindowModality(Qt.WindowModal)
        self.resize(510, 400)

        self.query = QLineEdit()
        self.query.setPlaceholderText("Name, title, or IMDb ID")
        self.query.textChanged.connect(self.local_matches)
        self.lookup = button("Find in IMDb", self.find_imdb)
        self.folder = button("IMDb datasets…", self.choose_folder)
        self.results = QListWidget()
        self.results.setAccessibleName("Matches")
        self.results.currentItemChanged.connect(self.refresh_controls)
        self.results.itemActivated.connect(self.add_selected)
        self.status = QLabel()
        self.status.hide()
        self.stderr = QPlainTextEdit(readOnly=True)
        self.stderr.hide()
        actions = QDialogButtonBox(QDialogButtonBox.Close)
        actions.rejected.connect(self.reject)
        self.add = actions.addButton("Add", QDialogButtonBox.ActionRole)
        self.add.clicked.connect(self.add_selected)
        body = QVBoxLayout(self)
        body.addLayout(row(self.query, self.lookup, self.folder))
        body.addWidget(self.results, 1)
        body.addWidget(self.status)
        body.addWidget(self.stderr)
        body.addWidget(actions)
        self.query.returnPressed.connect(self.find_imdb)

        self.process = QProcess(self)
        self.process.finished.connect(self.worker_finished)
        self.process.stateChanged.connect(self.refresh_controls)
        self.local_matches()

    def open(self):
        self.stderr.hide()
        self.local_matches()
        super().open()
        self.query.setFocus()

    def choose_folder(self):
        directory = QFileDialog.getExistingDirectory(
            self, "IMDb datasets folder", self.settings.value("graph/imdb_datasets", ""))
        if directory:
            self.settings.setValue("graph/imdb_datasets", directory)
            self.local_matches()
        return directory

    def local_matches(self):
        query = self.query.text().strip().casefold()
        records = [(description, ("local", *key))
                   for key, (_, description) in self.graph.descriptions.items()
                   if query in description.casefold()]
        self.show_matches(records[:80], "No local matches")

    def show_matches(self, records, empty_message):
        self.results.clear()
        for description, data in records:
            item = QListWidgetItem(description, self.results)
            item.setData(Qt.UserRole, data)
        self.status.setText(empty_message)
        self.status.setVisible(not records)
        self.refresh_controls()

    def find_imdb(self):
        if not self.lookup.isEnabled():
            return
        directory = self.settings.value("graph/imdb_datasets", "")
        if not directory:
            directory = self.choose_folder()
        if directory:
            self.start("find-credits", directory, self.query.text().strip())

    def add_selected(self):
        if not self.add.isEnabled():
            return
        origin, *key = self.results.currentItem().data(Qt.UserRole)
        if origin == "local":
            self.focused.emit(tuple(key))
            self.accept()
        else:
            source_id, = key
            self.start("add-credits", self.settings.value("graph/imdb_datasets"), source_id,
                       str(self.graph.library.path.parent))

    def start(self, action, *arguments):
        self.action = action
        self.stderr.clear()
        self.stderr.hide()
        self.status.setText("Searching IMDb datasets…" if action == "find-credits" else "Adding to Graph…")
        self.status.show()
        self.process.start(sys.executable, ["-X", "utf8", "-m", "famousgopher.worker", action, *arguments])

    def is_busy(self):
        return self.process.state() != QProcess.NotRunning

    def refresh_controls(self):
        idle = not self.is_busy()
        self.query.setEnabled(idle)
        self.folder.setEnabled(idle)
        self.lookup.setEnabled(idle and bool(self.query.text().strip()))
        self.results.setEnabled(idle)
        self.add.setEnabled(idle and self.results.currentItem() is not None)

    def reject(self):
        if not self.is_busy():
            super().reject()

    def worker_finished(self, code, status):
        self.status.hide()
        stderr = bytes(self.process.readAllStandardError()).decode("utf-8")
        if stderr:
            self.stderr.setPlainText(stderr)
            self.stderr.show()
        if code == 0 and status == QProcess.NormalExit:
            result = json.loads(bytes(self.process.readAllStandardOutput()))
            if self.action == "find-credits":
                self.show_matches([
                    (describe(name, kind, year, source_id), ("imdb", source_id))
                    for source_id, name, kind, year in result
                ], "No IMDb matches")
            else:
                self.focused.emit(tuple(result))
                self.accept()


class GraphPanel(QWidget):
    def __init__(self, library, settings):
        super().__init__()
        self.library = library
        self.descriptions = {}
        self.neighbors = defaultdict(list)
        self.view = GraphView()
        self.view.focused.connect(self.update_connections)
        self.picker = RecordPicker(self, settings)
        self.picker.focused.connect(self.refresh)

        controls = QWidget()
        controls.hide()
        form = QGridLayout(controls)
        form.setContentsMargins(0, 0, 0, 0)
        self.inputs = {}
        for index, (key, (label, minimum, maximum, default)) in enumerate(CONTROLS.items()):
            field = QSpinBox()
            field.setRange(minimum, maximum)
            field.setValue(default)
            field.valueChanged.connect(lambda value, key=key: self.view.set_option(key, value))
            self.inputs[key] = field
            caption = QLabel(label)
            caption.setBuddy(field)
            form.addWidget(caption, index // 2, 2 * (index % 2))
            form.addWidget(field, index // 2, 2 * (index % 2) + 1)
        form.addWidget(button("Reset layout controls", self.reset_controls), 2, 2, 1, 2)

        toolbar = row(button("Add…", self.picker.open))
        toolbar.addStretch(1)
        self.connections = QPushButton()
        self.connections.hide()
        self.connection_menu = QMenu(self.connections)
        self.connection_menu.aboutToShow.connect(self.populate_connections)
        self.connections.setMenu(self.connection_menu)
        toolbar.addWidget(self.connections)
        self.layout_button = QPushButton("Layout", checkable=True)
        self.layout_button.toggled.connect(controls.setVisible)
        toolbar.addWidget(self.layout_button)
        body = QVBoxLayout(self)
        body.addLayout(toolbar)
        body.addWidget(controls)
        body.addWidget(self.view, 1)

    def reset_controls(self):
        for key, field in self.inputs.items():
            field.setValue(CONTROLS[key][-1])

    def update_connections(self, focus):
        self.connections.setVisible(bool(self.neighbors.get(focus)))
        if focus is not None:
            self.connections.setText("Credits" if focus[0] == "person" else "Main cast")

    def populate_connections(self):
        self.connection_menu.clear()
        keys = self.neighbors[self.view.anchor]
        if self.view.anchor[0] == "person":
            keys = sorted(keys, key=lambda key: self.descriptions[key][0].casefold())
        counts = Counter(self.descriptions[key][0] for key in keys)
        for key in keys:
            name, description = self.descriptions[key]
            label, sources = description.rsplit("\n", 1)
            if key[0] == "person":
                label = name
            if counts[name] > 1:
                label = f"{label} ({sources})"
            action = self.connection_menu.addAction(label)
            action.triggered.connect(lambda checked=False, target=key: self.view.focus_node(target))

    def refresh(self, focus=None):
        people, titles, credits = self.library.graph_snapshot()
        self.descriptions = {
            ("person", person["id"]): (person["name"],
                                       describe(person["name"], "person", None, person["sources"]))
            for person in people
        }
        self.descriptions.update({
            ("title", title["source_id"]): (
                title["name"], describe(title["name"], title["kind"], title["year"], title["source_id"]))
            for title in titles
        })
        self.neighbors.clear()
        links = set()
        for credit in credits:
            person, title = ("person", credit["person_id"]), ("title", credit["title_id"])
            links.add((person, title))
            self.neighbors[person].append(title)
            self.neighbors[title].append(person)
        self.view.refresh(self.descriptions, links, focus)
        self.update_connections(self.view.anchor)

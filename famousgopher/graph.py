"""Graph workspace and saved record picker."""
from collections import defaultdict

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .graph_view import CONTROLS, GraphView
from .person_choice import person_labels
from .profiles import button, row


KINDS = {"person": "Person", "movie": "Movie", "tvMovie": "TV movie",
         "tvSeries": "TV show", "tvMiniSeries": "TV miniseries"}


def describe(name, kind, year):
    label = f"{KINDS[kind]}, {year}" if year is not None else KINDS[kind]
    return f"{name} ({label})"


class RecordPicker(QDialog):
    focused = Signal(tuple)

    def __init__(self, graph):
        super().__init__(graph)
        self.graph = graph
        self.setWindowTitle("Add to Graph")
        self.setWindowModality(Qt.WindowModal)
        self.resize(440, 300)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Name or title")
        self.query.textChanged.connect(self.populate)
        self.results = QListWidget()
        self.results.setAccessibleName("People and titles")
        self.results.currentItemChanged.connect(lambda item, previous: self.add.setEnabled(item is not None))
        self.results.itemActivated.connect(self.add_selected)
        actions = QDialogButtonBox(QDialogButtonBox.Close)
        actions.rejected.connect(self.reject)
        self.more = actions.addButton("Search TMDB…", QDialogButtonBox.ActionRole)
        self.more.clicked.connect(self.find_more)
        self.add = actions.addButton("Add", QDialogButtonBox.ActionRole)
        self.add.setEnabled(False)
        self.add.clicked.connect(self.add_selected)
        body = QVBoxLayout(self)
        body.addWidget(self.query)
        body.addWidget(self.results)
        body.addWidget(actions)

    def open(self):
        self.populate()
        super().open()
        self.query.setFocus()

    def populate(self):
        query = self.query.text().strip().casefold()
        self.results.clear()
        for key, (_, description, _) in self.graph.descriptions.items():
            if key in self.graph.remote_records:
                continue
            if query in description.casefold() or query == str(key[1]).casefold():
                item = QListWidgetItem(description, self.results)
                item.setData(Qt.UserRole, key)

    def add_selected(self):
        self.focused.emit(tuple(self.results.currentItem().data(Qt.UserRole)))
        self.accept()

    def find_more(self):
        self.reject()
        self.graph.title_search_requested.emit(self.query.text().strip())


class GraphPanel(QWidget):
    title_search_requested = Signal(str)

    def __init__(self, library, settings):
        super().__init__()
        self.library = library
        self.settings = settings
        self.descriptions = {}
        self.neighbors = defaultdict(list)
        self.hidden_nodes = set()
        self.shown_orphans = set()
        self.added_nodes = None
        self.pinned_nodes = set()
        self.remote_records = {}
        self.remote_connections = {}
        self.isolated = None
        self.depth_anchor = None
        self.navigation_focus = None
        self.back_history = []
        self.view = GraphView()
        self.view.focused.connect(self.selection_changed)
        self.view.removal_requested.connect(self.remove_node)
        self.view.isolation_requested.connect(self.isolate)
        self.picker = RecordPicker(self)
        self.picker.focused.connect(self.show_record)

        controls = QWidget()
        controls.hide()
        form = QGridLayout(controls)
        form.setContentsMargins(0, 0, 0, 0)
        self.inputs = {}
        for index, (key, (label, minimum, maximum, default)) in enumerate(CONTROLS.items()):
            field = QSpinBox()
            field.setRange(minimum, maximum)
            field.setValue(default)
            if key == "depth":
                field.setSpecialValueText("All")
                field.valueChanged.connect(self.set_depth)
            elif key == "connection_limit":
                field.setSpecialValueText("All")
                field.setValue(settings.value("graph/connection_limit", default, type=int))
                field.valueChanged.connect(self.set_connection_limit)
            else:
                field.valueChanged.connect(lambda value, key=key: self.view.set_option(key, value))
            self.inputs[key] = field
            caption = QLabel(label)
            caption.setBuddy(field)
            form.addWidget(caption, index // 2, 2 * (index % 2))
            form.addWidget(field, index // 2, 2 * (index % 2) + 1)
        form.addWidget(button("Reset", self.reset_controls), 3, 3, Qt.AlignRight)

        self.show_all_button = button("Show all", self.show_all)
        self.show_all_button.hide()
        self.clear_button = button("Clear Graph", self.clear_graph)
        self.clear_button.setEnabled(False)
        self.back_button = button("Back", self.go_back)
        self.back_button.setEnabled(False)
        toolbar = row(self.back_button, button("Add…", self.picker.open), self.clear_button, self.show_all_button)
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

    def selection_changed(self, focus):
        if focus != self.navigation_focus:
            if focus is not None and self.navigation_focus is not None:
                self.back_history.append(self.navigation_focus)
            self.navigation_focus = focus
        if self.isolated is None and focus != self.depth_anchor:
            self.refresh()
        self.update_connections(focus)
        self.update_back()

    def update_back(self):
        while self.back_history:
            key = self.back_history[-1]
            if key != self.navigation_focus and key in self.descriptions and key not in self.hidden_nodes:
                break
            self.back_history.pop()
        self.back_button.setEnabled(bool(self.back_history))

    def go_back(self):
        self.update_back()
        if not self.back_history:
            return
        key = self.back_history.pop()
        self.navigation_focus = key
        if self.isolated is not None:
            self.isolated = key
        self.refresh(key)

    def set_depth(self, depth):
        if depth == 0:
            self.isolated = None
        self.refresh()

    def set_connection_limit(self, limit):
        self.settings.setValue("graph/connection_limit", limit)
        self.refresh()

    def remove_node(self, key):
        self.hidden_nodes.add(key)
        if self.isolated == key:
            self.isolated = None
        self.refresh()

    def isolate(self, key):
        self.isolated = key
        with QSignalBlocker(self.inputs["depth"]):
            if self.inputs["depth"].value() == 0:
                self.inputs["depth"].setValue(1)
        self.refresh(key)

    def show_all(self):
        self.added_nodes = None
        self.reset_visibility()

    def clear_graph(self):
        self.added_nodes = set()
        self.reset_visibility()

    def reset_visibility(self):
        self.hidden_nodes.clear()
        self.pinned_nodes.clear()
        self.remote_records.clear()
        self.remote_connections.clear()
        self.back_history.clear()
        self.navigation_focus = None
        self.isolated = None
        with QSignalBlocker(self.inputs["depth"]):
            self.inputs["depth"].setValue(0)
        self.view.scene().clearSelection()
        self.refresh()

    def show_record(self, key):
        if self.added_nodes is not None:
            self.added_nodes.add(key)
        else:
            self.pinned_nodes.add(key)
        self.hidden_nodes.discard(key)
        if key not in self.view.nodes:
            self.isolated = None
        self.refresh(key)

    def set_preview(self, root, records):
        self.remote_records.update({key: record for key, record, _ in records if key not in self.descriptions})
        self.remote_connections[root] = [(key, popularity) for key, _, popularity in records]
        self.refresh()

    def populate_connections(self):
        self.connection_menu.clear()
        keys = self.neighbors[self.view.anchor]
        for key in keys:
            _, label, _ = self.descriptions[key]
            action = self.connection_menu.addAction(label)
            action.triggered.connect(lambda checked=False, target=key: self.view.explore_node(target))

    def refresh(self, focus=None):
        people, titles, credits = self.library.graph_snapshot()
        labels = person_labels(people)
        self.descriptions = {
            ("person", person["id"]): (labels[person["id"]], labels[person["id"]], "person")
            for person in people
        }
        self.descriptions.update({
            ("title", title["source_id"]): (
                title["name"], describe(title["name"], title["kind"], title["year"]), title["kind"])
            for title in titles
        })
        self.remote_records = {key: record for key, record in self.remote_records.items()
                               if key not in self.descriptions}
        self.descriptions.update(self.remote_records)
        self.neighbors = defaultdict(list)
        links = set()
        disconnected = {("title", title["source_id"]) for title in titles if title["from_credits"]}
        for credit in credits:
            person, title = ("person", credit["person_id"]), ("title", credit["title_id"])
            if person in self.hidden_nodes or title in self.hidden_nodes:
                disconnected.update((person, title))
                continue
            links.add((person, title))
            self.neighbors[person].append(title)
            self.neighbors[title].append(person)
        popularity = {("title", title["source_id"]): title["popularity"] for title in titles}
        root = self.isolated or focus or self.view.anchor
        if root in self.descriptions and root not in self.hidden_nodes:
            remote = self.remote_connections.get(root, ())
            for neighbor, score in remote:
                if neighbor in self.hidden_nodes or neighbor not in self.descriptions:
                    continue
                if self.descriptions[neighbor][2] != "person" and score is not None:
                    popularity[neighbor] = score
                edge = (neighbor, root) if root[0] == "title" else (root, neighbor)
                if edge not in links:
                    links.add(edge)
                    self.neighbors[root].append(neighbor)
                    self.neighbors[neighbor].append(root)
            if root[0] == "title" and remote:
                ordered = list(dict.fromkeys([key for key, _ in remote if key in self.neighbors[root]]
                                             + self.neighbors[root]))
                self.neighbors[root] = ordered
        for key, neighbors in self.neighbors.items():
            if self.descriptions[key][2] == "person":
                neighbors.sort(key=lambda title: (popularity.get(title) is None,
                                                   -(popularity.get(title) or 0)))
        limit = self.inputs["connection_limit"].value()
        if limit:
            preferred = {key: set(neighbors[:limit]) for key, neighbors in self.neighbors.items()}
            limited = {(person, title) for person, title in links
                       if title in preferred[person] and person in preferred[title]}
            disconnected.update(key for link in links - limited for key in link)
            self.neighbors = defaultdict(list, {
                key: kept for key, neighbors in self.neighbors.items()
                if (kept := [neighbor for neighbor in neighbors[:limit] if key in preferred[neighbor]])
            })
            links = limited
        # Check for disconnected records before applying isolation or depth.
        orphans = disconnected - self.neighbors.keys() - self.hidden_nodes
        self.shown_orphans.intersection_update(orphans)
        if focus in orphans:
            self.shown_orphans.add(focus)
        available = self.descriptions.keys() - self.hidden_nodes
        if self.added_nodes is None:
            roots = {("person", row["id"]) for row in self.library.saved_people()}
            roots.update(("title", title["source_id"]) for title in titles if title["added"] or not title["from_credits"])
            roots |= self.pinned_nodes
        else:
            roots = self.added_nodes
        visible = roots & available
        if self.isolated not in available:
            self.isolated = None
        self.depth_anchor = focus if focus is not None else self.view.anchor
        depth = self.inputs["depth"].value()
        links_to_show = set()
        if root in available:
            reached = {root}
            frontier = reached
            for _ in range(depth or 1):
                links_to_show.update((key, neighbor) if key[0] != "title" else (neighbor, key)
                                     for key in frontier for neighbor in self.neighbors[key])
                frontier = {neighbor for key in frontier for neighbor in self.neighbors[key]} - reached
                reached |= frontier
                if not frontier:
                    break
            visible = reached if self.isolated is not None else visible | reached
        visible -= orphans - self.shown_orphans - {root}
        links &= links_to_show
        self.neighbors = {key: [neighbor for neighbor in self.neighbors[key] if neighbor in visible]
                          for key in visible}
        descriptions = {key: value for key, value in self.descriptions.items() if key in visible}
        links = {(a, b) for a, b in links if a in visible and b in visible}
        self.view.preview_nodes = visible - roots
        self.show_all_button.setVisible(bool(self.added_nodes is not None or self.hidden_nodes
                                            or self.isolated is not None or depth))
        self.clear_button.setEnabled(bool(visible))
        self.view.refresh(descriptions, links, focus if focus in visible else None)
        self.update_connections(self.view.anchor)
        self.update_back()

"""Choose profile values and inspect the source evidence behind them."""
import json

from PySide6.QtCore import QSignalBlocker, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QListWidget, QListWidgetItem, QVBoxLayout

from .evidence import MULTI_VALUE_FIELDS, field_values, mapped_property, normalized
from .performer_fields import PERFORMER_FIELDS, performer_value
from .profile_properties import FACT_LABELS, display_value


def property_label(key):
    section, field = key
    if section == "facts":
        return FACT_LABELS[field]
    if section == "performer":
        return PERFORMER_FIELDS[field]
    return "Name" if section == "identity" else field


class ProfileReview(QDialog):
    def __init__(self, parent, library, person_id):
        super().__init__(parent)
        self.library = library
        self.person_id = person_id
        self.setWindowTitle("Review values")
        self.resize(520, 380)
        self.fields = QComboBox()
        self.fields.setAccessibleName("Property")
        self.fields.currentIndexChanged.connect(self.show_candidates)
        self.candidates = QListWidget()
        self.candidates.setAccessibleName("Candidate values")
        self.candidates.setWordWrap(True)
        self.candidates.setStyleSheet("selection-color: palette(highlighted-text);"
                                      "selection-background-color: palette(highlight);")
        self.candidates.currentItemChanged.connect(self.show_sources)
        self.sources = QListWidget()
        self.sources.setAccessibleName("Scan evidence")
        self.sources.setWordWrap(True)
        self.sources.itemActivated.connect(self.open_source)
        actions = QDialogButtonBox(QDialogButtonBox.Close)
        actions.rejected.connect(self.reject)
        self.apply = actions.addButton("Choose value", QDialogButtonBox.ActionRole)
        self.apply.clicked.connect(self.choose)
        layout = QVBoxLayout(self)
        layout.addWidget(self.fields)
        layout.addWidget(self.candidates, 1)
        layout.addWidget(self.sources, 1)
        layout.addWidget(actions)
        self.load()

    def load(self, selected=None):
        person = self.library.person(self.person_id)
        self.current = {}
        for section, values in (("identity", {"name": person["name"]}),
                                ("personal_details", person["personal_details"]), ("facts", person["facts"]),
                                ("performer", person.get("performer", {}))):
            for field, value in values.items():
                key = mapped_property(section, field, normalized(field, value))
                self.current[key] = value
        self.evidence = self.library.profile_evidence(self.person_id)
        fields = []
        for key, candidates in self.evidence.items():
            current = self.current_values(key)
            other = candidates.keys() - current
            state = ""
            if other:
                state = ("New" if key[1] in MULTI_VALUE_FIELDS or not current and len(candidates) == 1
                         else "Conflict")
            fields.append((key, state))
        with QSignalBlocker(self.fields):
            self.fields.clear()
            for key, state in sorted(fields, key=lambda item: (not item[1], property_label(item[0]))):
                label = property_label(key)
                self.fields.addItem(f"{label} ({state})" if state else label, key)
                if key == selected:
                    self.fields.setCurrentIndex(self.fields.count() - 1)
        self.show_candidates()

    def current_values(self, key):
        _, field = key
        if key not in self.current:
            return set()
        return {json.dumps(normalized(field, value), sort_keys=True)
                for value in field_values(field, self.current[key])}

    def show_candidates(self):
        self.candidates.clear()
        self.sources.clear()
        key = self.fields.currentData()
        if key is None:
            return
        key = tuple(key)
        current = self.current_values(key)
        multiple = key[1] in MULTI_VALUE_FIELDS
        for comparable, candidate in self.evidence[key].items():
            selected = comparable in current
            label = display_value(performer_value(key[1], candidate["value"]))
            if not multiple and selected:
                label = f"{label} (Current)"
            item = QListWidgetItem(label, self.candidates)
            item.setData(Qt.UserRole, comparable)
            if multiple:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if selected else Qt.Unchecked)
        self.apply.setText("Choose values" if multiple else "Choose value")
        self.apply.setEnabled(multiple)

    def show_sources(self, item):
        self.sources.clear()
        key = self.fields.currentData()
        if key is None:
            self.apply.setEnabled(False)
            return
        self.apply.setEnabled(item is not None or key[1] in MULTI_VALUE_FIELDS)
        if item is None:
            return
        candidate = self.evidence[tuple(key)][item.data(Qt.UserRole)]
        for row in candidate["sources"]:
            value = display_value(performer_value(key[1], row["value"]))
            if row["provider"] is None:
                profiles = json.loads(row["source_profiles"])
                sources = ", ".join(f"{profile['provider']} ({profile['source_id']})" for profile in profiles)
                label = sources
            else:
                label = f"{row['provider']} ({row['source_id']})\n{row['scanned_at']}"
            if row["statement"] and (section := json.loads(row["statement"]).get("source_section")):
                label = f"{label}\n{section}"
            if row["value"] != candidate["value"]:
                label = f"{label}\n{value}"
            record = QListWidgetItem(label, self.sources)
            record.setData(Qt.UserRole, row["url"])
            if row["url"]:
                record.setToolTip(row["url"])

    def open_source(self, item):
        url = item.data(Qt.UserRole)
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def choose(self):
        key = tuple(self.fields.currentData())
        candidates = self.evidence[key]
        if key[1] in MULTI_VALUE_FIELDS:
            items = (self.candidates.item(i) for i in range(self.candidates.count()))
            value = [candidates[item.data(Qt.UserRole)]["value"] for item in items
                     if item.checkState() == Qt.Checked]
        else:
            value = candidates[self.candidates.currentItem().data(Qt.UserRole)]["value"]
        self.library.choose_value(self.person_id, *key, value)
        self.load(key)

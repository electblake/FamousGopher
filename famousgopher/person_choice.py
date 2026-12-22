"""Explicit choices for attaching source profiles and merging canonical people."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout,
)


class PersonChoice(QDialog):
    NEW_PERSON = 2

    def __init__(self, parent, title, summary, people, action, *, new_person=False, matches=()):
        super().__init__(parent)
        self.people = people
        self.matches = matches
        self.setWindowTitle(title)
        self.resize(440, 270)

        context = QLabel(summary)
        context.setTextFormat(Qt.PlainText)
        context.setWordWrap(True)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Find a person")
        self.query.textChanged.connect(self.populate)
        self.results = QListWidget()
        self.results.setAccessibleName("People")
        self.results.currentItemChanged.connect(self.refresh_controls)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.rejected.connect(self.reject)
        if new_person:
            create = buttons.addButton("Create person", QDialogButtonBox.ActionRole)
            create.clicked.connect(lambda: self.done(self.NEW_PERSON))
        self.choose = buttons.addButton(action, QDialogButtonBox.ActionRole)
        self.choose.clicked.connect(self.accept_selected)

        layout = QVBoxLayout(self)
        layout.addWidget(context)
        layout.addWidget(self.query)
        layout.addWidget(self.results)
        layout.addWidget(buttons)
        self.populate()

    def populate(self):
        query = self.query.text().strip().casefold()
        self.results.clear()
        for person in self.people:
            description = f"{person['name']}\n{person['sources']}"
            if query in description.casefold():
                if person["id"] in self.matches:
                    description += "\nMatching source link"
                item = QListWidgetItem(description, self.results)
                item.setData(Qt.UserRole, person["id"])
        self.refresh_controls()

    def refresh_controls(self):
        self.choose.setEnabled(self.results.currentItem() is not None)

    def accept_selected(self):
        if self.choose.isEnabled():
            self.accept()

    def selected_id(self):
        return self.results.currentItem().data(Qt.UserRole)

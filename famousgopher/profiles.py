"""Image Gopher's profile dock and shared Qt controls."""
import shutil
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QSignalBlocker, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDockWidget, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)


def row(*widgets):
    layout = QHBoxLayout()
    for widget in widgets:
        layout.addWidget(widget)
    return layout


def button(text, slot):
    widget = QPushButton(text)
    widget.clicked.connect(slot)
    return widget


class BrowserProfiles(QDockWidget):
    changed = Signal()
    open_requested = Signal(str)

    def __init__(self, window):
        super().__init__("Browser Profiles", window)
        self.settings = window.settings
        self.default_base = window.root / "profiles"
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(QLabel("Profiles folder"))
        self.path = QLineEdit(self.settings.value("profiles/base", str(self.default_base)))
        self.path.editingFinished.connect(self.apply_folder)
        layout.addWidget(self.path)
        browse = button("Browse…", self.browse)
        layout.addLayout(row(browse, button("Open folder", self.open_folder)))
        self.sessions = QListWidget()
        self.sessions.setAccessibleName("Active profile")
        self.sessions.setEditTriggers(QListWidget.DoubleClicked | QListWidget.EditKeyPressed)
        self.sessions.currentItemChanged.connect(self.select_profile)
        self.sessions.itemChanged.connect(self.rename_session)
        add = button("Add…", self.add_session)
        delete = button("Delete", self.delete_session)
        layout.addLayout(row(add,
                             button("Open Chrome", lambda: self.open_requested.emit(str(self.profile))),
                             delete))
        self.profile_editors = (self.path, browse, self.sessions, add, delete)
        layout.addWidget(self.sessions)
        self.setWidget(panel)
        self.base = Path(self.path.text())
        self.base.mkdir(parents=True, exist_ok=True)
        self.populate(self.settings.value("profiles/active", ""))

    @property
    def profile(self):
        return self.base / self.sessions.currentItem().data(Qt.UserRole)

    def set_profile_editing(self, enabled):
        for widget in self.profile_editors:
            widget.setEnabled(enabled)

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.base)))

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Profiles folder", str(self.base))
        if folder:
            self.path.setText(folder)
            self.apply_folder()

    def apply_folder(self):
        base = Path(self.path.text()).expanduser().absolute()
        if base != self.base:
            base.mkdir(parents=True, exist_ok=True)
            self.base = base
            self.settings.setValue("profiles/base", str(base))
            self.populate("")
        self.path.setText(str(base))

    def create_session(self, name):
        folder = self.base / f"session-{uuid4().hex}"
        folder.mkdir()
        (folder / "famousgopher.txt").write_text(name, encoding="utf-8")
        return folder.name

    def add_session(self):
        name, accepted = QInputDialog.getText(self, "Add session", "Profile name")
        if accepted and name.strip():
            self.populate(self.create_session(name.strip()))

    def rename_session(self, item):
        folder = self.base / item.data(Qt.UserRole)
        (folder / "famousgopher.txt").write_text(item.text(), encoding="utf-8")

    def delete_session(self):
        folder = self.profile
        name = self.sessions.currentItem().text()
        answer = QMessageBox.question(
            self, "Delete session", f'Permanently delete “{name}” and its Chrome data?\n\n{folder}',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            shutil.rmtree(folder)
            self.populate(self.sessions.currentItem().data(Qt.UserRole))

    def populate(self, selected):
        profiles = {}
        for marker in sorted(self.base.glob("session-*/famousgopher.txt")):
            profiles[marker.parent.name] = marker.read_text(encoding="utf-8")
        if not profiles:
            profiles[self.create_session("Default")] = "Default"
        with QSignalBlocker(self.sessions):
            self.sessions.clear()
            for key, name in profiles.items():
                item = QListWidgetItem(name, self.sessions)
                item.setData(Qt.UserRole, key)
                item.setFlags(item.flags() | Qt.ItemIsEditable)
                if key == selected:
                    self.sessions.setCurrentItem(item)
            if selected not in profiles:
                self.sessions.setCurrentRow(0)
        self.select_profile()

    def select_profile(self):
        self.settings.setValue("profiles/active", self.profile.name)
        self.changed.emit()

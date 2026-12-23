"""Settings controls for providers that have configuration."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit, QWidget

from .profiles import button, row


TMDB_API_SETTINGS = "https://www.themoviedb.org/settings/api"


class TMDbSettings(QWidget):
    def __init__(self, credentials):
        super().__init__()
        self.credentials = credentials
        form = QFormLayout(self)
        if credentials is None:
            form.addRow(QLabel("Saving TMDB credentials requires Windows Credential Manager."))
            return

        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setMaximumWidth(340)
        label = QLabel("API Read Access Token")
        label.setBuddy(self.token)
        link = QLabel(f'<a href="{TMDB_API_SETTINGS}">Get API Key</a>')
        link.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        link.setFocusPolicy(Qt.StrongFocus)
        link.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        form.addRow(label, row(self.token, link))
        self.save_button = button("Save", self.save)
        self.remove_button = button("Remove", self.remove)
        actions = row(self.save_button, self.remove_button)
        actions.addStretch()
        form.addRow("", actions)
        self.token.textChanged.connect(self.refresh_save)
        self.token.returnPressed.connect(self.save_button.click)
        self.refresh()

    def refresh_save(self):
        self.save_button.setEnabled(bool(self.token.text().strip()))

    def refresh(self):
        saved = self.credentials.read() is not None
        self.token.clear()
        self.token.setPlaceholderText("Saved" if saved else "")
        self.remove_button.setEnabled(saved)
        self.refresh_save()

    def save(self):
        self.credentials.save(self.token.text().strip())
        self.refresh()

    def remove(self):
        self.credentials.remove()
        self.refresh()

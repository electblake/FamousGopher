"""Settings controls for providers that have configuration."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit, QPushButton, QWidget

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
        self.token.setMaximumWidth(340)
        self.visibility = QPushButton("Hide token")
        self.visibility.setCheckable(True)
        self.visibility.toggled.connect(self.set_token_hidden)
        label = QLabel("API Read Access Token")
        label.setBuddy(self.token)
        link = QLabel(f'<a href="{TMDB_API_SETTINGS}">Get API Key</a>')
        link.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        link.setFocusPolicy(Qt.StrongFocus)
        link.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        form.addRow(label, row(self.token, self.visibility, link))
        self.save_button = button("Save", self.save)
        self.remove_button = button("Remove", self.remove)
        actions = row(self.save_button, self.remove_button)
        actions.addStretch()
        form.addRow("", actions)
        self.token.textChanged.connect(self.refresh_save)
        self.token.returnPressed.connect(self.save_button.click)
        self.refresh()

    def refresh_save(self):
        value = self.token.text().strip()
        self.save_button.setEnabled(bool(value) and value != self.saved_token)

    def refresh(self):
        self.saved_token = self.credentials.read()
        self.token.setText(self.saved_token or "")
        self.remove_button.setEnabled(self.saved_token is not None)
        self.refresh_save()

    def set_token_hidden(self, hidden):
        self.token.setEchoMode(QLineEdit.Password if hidden else QLineEdit.Normal)
        self.visibility.setText("Show token" if hidden else "Hide token")

    def save(self):
        self.credentials.save(self.token.text().strip())
        self.refresh()

    def remove(self):
        self.credentials.remove()
        self.refresh()

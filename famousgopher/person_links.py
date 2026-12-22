"""Manage person links and review source-reported URLs."""
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QListWidget, QListWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)

from .profiles import button, row


LINK_KINDS = {"website": "Website", "social": "Social account"}
SOCIAL_HOSTS = {"instagram.com", "facebook.com", "tiktok.com", "youtube.com", "twitter.com",
                "x.com", "twitch.tv", "linkedin.com", "bsky.app"}


class EditLink(QDialog):
    def __init__(self, parent, title, url="", kind="website", label=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(410, 0)
        self.url = QLineEdit(url)
        self.kind = QComboBox()
        for key, text in LINK_KINDS.items():
            self.kind.addItem(text, key)
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.label = QLineEdit(label)
        actions = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        self.save = actions.button(QDialogButtonBox.Save)
        self.url.textChanged.connect(self.update_controls)
        form = QFormLayout(self)
        form.addRow("URL", self.url)
        form.addRow("Type", self.kind)
        form.addRow("Label or platform", self.label)
        form.addRow(actions)
        self.update_controls()

    def update_controls(self):
        url = QUrl(self.url.text().strip())
        self.save.setEnabled(url.isValid() and url.scheme() in {"http", "https"} and bool(url.host()))

    def values(self):
        return self.url.text().strip(), self.kind.currentData(), self.label.text().strip()


class PersonLinks(QDialog):
    def __init__(self, parent, library, person_id):
        super().__init__(parent)
        self.library = library
        self.person_id = person_id
        self.setWindowTitle("Profile links")
        self.resize(500, 360)
        tabs = QTabWidget()
        links = QWidget()
        review = QWidget()
        tabs.addTab(links, "Links")
        tabs.addTab(review, "Review")

        self.links = QListWidget()
        self.links.setAccessibleName("Profile links")
        self.links.setWordWrap(True)
        self.links.itemActivated.connect(self.open_link)
        self.links.currentItemChanged.connect(self.update_links)
        self.edit = button("Edit…", self.edit_link)
        self.remove = button("Remove", self.remove_link)
        link_layout = QVBoxLayout(links)
        link_layout.addWidget(self.links)
        link_layout.addLayout(row(button("Add…", self.add_link), self.edit, self.remove))

        self.candidates = QListWidget()
        self.candidates.setAccessibleName("Reported links")
        self.candidates.setWordWrap(True)
        self.candidates.currentItemChanged.connect(self.show_evidence)
        self.sources = QListWidget()
        self.sources.setAccessibleName("Link evidence")
        self.sources.setWordWrap(True)
        for listing in (self.links, self.candidates, self.sources):
            listing.setStyleSheet("selection-color: palette(highlighted-text);"
                                  "selection-background-color: palette(highlight);")
        self.sources.itemActivated.connect(self.open_link)
        self.accept_link = button("Accept…", self.accept_candidate)
        self.reject_link = button("Reject", self.reject_candidate)
        review_layout = QVBoxLayout(review)
        review_layout.addWidget(self.candidates)
        review_layout.addWidget(self.sources)
        review_layout.addLayout(row(self.accept_link, self.reject_link))

        actions = QDialogButtonBox(QDialogButtonBox.Close)
        actions.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(actions)
        self.reload()

    def reload(self):
        self.links.clear()
        for link in self.library.links(self.person_id):
            kind = LINK_KINDS[link["kind"]]
            title = f"{link['label']} ({kind})" if link["label"] else kind
            item = QListWidgetItem(f"{title}\n{link['url']}", self.links)
            item.setData(Qt.UserRole, link["url"])
            item.setData(Qt.UserRole + 1, (link["kind"], link["label"]))
        self.update_links()

        self.evidence = self.library.link_candidates(self.person_id)
        self.candidates.clear()
        for url in self.evidence:
            item = QListWidgetItem(url, self.candidates)
            item.setData(Qt.UserRole, url)
        self.show_evidence(None)

    def update_links(self):
        selected = self.links.currentItem() is not None
        self.edit.setEnabled(selected)
        self.remove.setEnabled(selected)

    def show_evidence(self, selected):
        self.sources.clear()
        self.accept_link.setEnabled(selected is not None)
        self.reject_link.setEnabled(selected is not None)
        if selected is not None:
            for source in self.evidence[selected.data(Qt.UserRole)]:
                item = QListWidgetItem(
                    f"{source['provider']} ({source['source_id']})\n{source['scanned_at']}", self.sources)
                item.setData(Qt.UserRole, source["source_url"])

    def edit_values(self, title, url="", kind="website", label="", previous_url=None):
        dialog = EditLink(self, title, url, kind, label)
        if dialog.exec() == QDialog.Accepted:
            self.library.save_link(self.person_id, *dialog.values(), previous_url)
            self.reload()
        dialog.deleteLater()

    def add_link(self):
        self.edit_values("Add link")

    def edit_link(self):
        item = self.links.currentItem()
        url = item.data(Qt.UserRole)
        self.edit_values("Edit link", url, *item.data(Qt.UserRole + 1), previous_url=url)

    def remove_link(self):
        self.library.remove_link(self.person_id, self.links.currentItem().data(Qt.UserRole))
        self.reload()

    def accept_candidate(self):
        url = self.candidates.currentItem().data(Qt.UserRole)
        host = urlsplit(url).hostname.removeprefix("www.")
        kind = "social" if host in SOCIAL_HOSTS else "website"
        self.edit_values("Accept link", url, kind, self.evidence[url][0]["label"])

    def reject_candidate(self):
        self.library.remove_link(self.person_id, self.candidates.currentItem().data(Qt.UserRole))
        self.reload()

    @staticmethod
    def open_link(item):
        QDesktopServices.openUrl(QUrl(item.data(Qt.UserRole)))

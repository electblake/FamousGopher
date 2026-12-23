"""Native read-only inspector for the selected person's profile."""
import re

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWidgets import QApplication, QHeaderView, QMenu, QTableWidget, QTableWidgetItem

from .performer_fields import PERFORMER_FIELDS, performer_value


FACT_LABELS = {
    "birthDate": "Birth date",
    "deathDate": "Death date",
    "jobTitle": "Professions",
    "description": "Biography",
}

DATE_PROPERTIES = {"Born": ("birthDate", "Birthplace", "Birth details"),
                   "Died": ("deathDate", "Place of death", "Death details")}
DATE_AND_PLACE = re.compile(
    r"(?:[A-Za-z]+ \d{1,2},? \d{4}|\d{4}(?:-\d{2}(?:-\d{2})?)?)(?:(?:, | in )(.+))?"
)


def display_value(value):
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(filter(None, map(display_value, value)))
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value).replace(" · ", ", ").strip()


class ProfileProperties(QTableWidget):
    def __init__(self):
        super().__init__(0, 2)
        self.setAccessibleName("Profile properties")
        self.setHorizontalHeaderLabels(["Property", "Value"])
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.setSelectionMode(QTableWidget.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.ElideNone)
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(23)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        self.setColumnWidth(0, 110)
        self.row_layout = QTimer(self, singleShot=True)
        self.row_layout.timeout.connect(self.resizeRowsToContents)
        header.sectionResized.connect(self.schedule_row_layout)
        self.itemActivated.connect(self.activate_link)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.value_menu)

    def set_person(self, person, links=()):
        self.setRowCount(0)
        if person is None:
            return
        self.add_property("Name", person["name"])
        facts = person["facts"]
        details = person["personal_details"]
        performer = person.get("performer", {})
        labels = {PERFORMER_FIELDS[key] for key, value in performer.items() if display_value(value)}
        for label, value in details.items():
            if label in labels:
                continue
            if label in DATE_PROPERTIES:
                date_key, place_label, details_label = DATE_PROPERTIES[label]
                if facts.get(date_key) or FACT_LABELS[date_key] in labels:
                    if match := DATE_AND_PLACE.fullmatch(display_value(value)):
                        if not details.get(place_label):
                            self.add_property(place_label, match[1])
                    else:
                        self.add_property(details_label, value)
                    continue
            self.add_property(label, value)
        for key, value in facts.items():
            if key != "description" and FACT_LABELS[key] not in labels:
                self.add_property(FACT_LABELS[key], value)
        for key, value in performer.items():
            self.add_property(PERFORMER_FIELDS[key], performer_value(key, value))
        for kind, label in (("website", "Official sites"), ("social", "Social accounts")):
            urls = [link["url"] for link in links if link["kind"] == kind]
            self.add_property(label, urls, urls)
        if "description" in facts:
            self.add_property(FACT_LABELS["description"], facts["description"])
        self.scrollToTop()
        self.schedule_row_layout()

    def add_property(self, label, value, urls=()):
        text = display_value(value)
        if not text:
            return
        index = self.rowCount()
        self.insertRow(index)
        name = QTableWidgetItem(label)
        item = QTableWidgetItem(text)
        for cell in (name, item):
            cell.setTextAlignment(Qt.AlignLeft | Qt.AlignTop)
        if urls:
            item.setData(Qt.UserRole, urls)
            font = self.font()
            font.setUnderline(True)
            item.setFont(font)
            item.setForeground(self.palette().link())
        self.setItem(index, 0, name)
        self.setItem(index, 1, item)

    def schedule_row_layout(self):
        self.row_layout.start(0)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy) and self.currentRow() >= 0:
            self.copy_row(self.currentRow())
            event.accept()
        else:
            super().keyPressEvent(event)

    def copy_row(self, row):
        QApplication.clipboard().setText(self.item(row, 1).text())

    def activate_link(self, item):
        urls = self.item(item.row(), 1).data(Qt.UserRole)
        if not urls:
            return
        if len(urls) == 1:
            QDesktopServices.openUrl(QUrl(urls[0]))
        else:
            menu = QMenu(self)
            for url in urls:
                self.link_action(menu, url, url)
            menu.exec(self.viewport().mapToGlobal(self.visualItemRect(item).bottomLeft()))

    def value_menu(self, point):
        item = self.itemAt(point)
        if item is None:
            return
        menu = QMenu(self)
        menu.addAction("Copy value", lambda: self.copy_row(item.row()))
        urls = self.item(item.row(), 1).data(Qt.UserRole)
        if urls:
            self.add_link_actions(menu, urls)
        menu.exec(self.viewport().mapToGlobal(point))

    def add_link_actions(self, menu, urls):
        if len(urls) == 1:
            self.link_action(menu, "Open link", urls[0])
        else:
            links = menu.addMenu("Open link")
            for url in urls:
                self.link_action(links, url, url)

    @staticmethod
    def link_action(menu, label, url):
        menu.addAction(label, lambda: QDesktopServices.openUrl(QUrl(url)))

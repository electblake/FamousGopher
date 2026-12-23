"""Interactive release check, download and installer handoff."""
import json
import sys
from importlib.metadata import version

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QProgressBar, QVBoxLayout


class UpdateDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Check for updates")
        self.setMinimumWidth(380)
        self.current_version = version("famousgopher")
        self.installer = None
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        self.diagnostic = QPlainTextEdit(readOnly=True)
        self.diagnostic.hide()
        actions = QDialogButtonBox(QDialogButtonBox.Close)
        actions.rejected.connect(self.reject)
        self.close_button = actions.button(QDialogButtonBox.Close)
        self.download_button = actions.addButton("Download update", QDialogButtonBox.ActionRole)
        self.download_button.clicked.connect(self.download)
        self.download_button.hide()
        self.install_button = actions.addButton("Quit and install", QDialogButtonBox.AcceptRole)
        actions.accepted.connect(self.accept)
        self.install_button.hide()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Installed version {self.current_version}"))
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.diagnostic)
        layout.addWidget(actions)

        self.process = QProcess(self)
        self.process.finished.connect(self.worker_finished)
        self.process.errorOccurred.connect(self.worker_error)

    def check(self):
        self.start("check", "Checking for updates…", self.current_version)

    def download(self):
        self.download_button.hide()
        self.start("download", "Downloading update…", self.release["version"], self.release["digest"])

    def start(self, action, message, *arguments):
        self.action = action
        self.status.setText(message)
        self.progress.show()
        self.close_button.setEnabled(False)
        self.process.start(sys.executable, ["-X", "utf8", "-m", "famousgopher.updates", action, *arguments])

    def stop_progress(self):
        self.progress.hide()
        self.close_button.setEnabled(True)

    def show_diagnostic(self, original):
        self.status.hide()
        self.diagnostic.setPlainText(original)
        self.diagnostic.show()

    def worker_error(self, error):
        if error == QProcess.FailedToStart:
            self.stop_progress()
            self.show_diagnostic(self.process.errorString())

    def worker_finished(self, code, status):
        self.stop_progress()
        if status != QProcess.NormalExit:
            self.show_diagnostic(self.process.errorString())
        elif code:
            self.show_diagnostic(bytes(self.process.readAllStandardError()).decode("utf-8"))
        elif self.action == "check":
            self.release = json.loads(bytes(self.process.readAllStandardOutput()))
            if not self.release["available"]:
                self.status.setText("FamousGopher is up to date.")
            elif "digest" not in self.release:
                self.status.setText(f"Version {self.release['version']} is available for Windows x64.")
            else:
                self.status.setText(f"Version {self.release['version']} is available.")
                self.download_button.show()
        else:
            self.installer = json.loads(bytes(self.process.readAllStandardOutput()))
            self.status.setText("Update verified.")
            self.install_button.show()

    def done(self, result):
        if self.process.state() == QProcess.NotRunning:
            super().done(result)

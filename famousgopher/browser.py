import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright
from PySide6.QtCore import QProcess, Signal


class BrowserSession(QProcess):
    ready = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.endpoint = None
        self.startup = b""
        self.readyReadStandardError.connect(self.read_startup)
        self.finished.connect(self.clear_endpoint)

    def launch(self, profile):
        self.startup = b""
        profile = profile.resolve(strict=True)
        if sys.platform == "win32":
            chrome = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
        else:
            chrome = {"darwin": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                      "linux": "/opt/google/chrome/chrome"}[sys.platform]
        self.start(str(chrome), [
            f"--user-data-dir={profile}", "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
            "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "about:blank",
        ])

    def read_startup(self):
        output = bytes(self.readAllStandardError())
        if self.endpoint is not None:
            return
        self.startup += output
        if match := re.search(rb"DevTools listening on (ws://127\.0\.0\.1:\d+/devtools/browser/[^\s]+)", self.startup):
            self.endpoint = match[1].decode("ascii")
            self.startup = b""
            self.ready.emit(self.endpoint)

    def clear_endpoint(self):
        self.endpoint = None


@contextmanager
def browser_page(endpoint):
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(endpoint)
        page = browser.contexts[0].pages[0]
        page.bring_to_front()
        yield page


@contextmanager
def browser_context(profile, *, headless):
    profile = profile.resolve(strict=True)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            profile, channel="chrome", headless=headless)
        yield context
        context.close()

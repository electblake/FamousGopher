import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from playwright.sync_api import sync_playwright


def open_browser(profile, url):
    chrome = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
    subprocess.run([str(chrome), f"--user-data-dir={profile}", "--no-first-run",
                    "--no-default-browser-check", "--disable-background-mode", url], check=True)


@contextmanager
def browser_context(profile, *, headless):
    profile = profile.resolve(strict=True)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            profile, channel="chrome", headless=headless)
        yield context
        context.close()

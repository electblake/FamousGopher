"""Run Chrome outside the Qt event loop."""
import json
import sys
from pathlib import Path

from .browser import browser_context, open_browser
from .providers import PROVIDERS


def main():
    action, profile, value, *sites = sys.argv[1:]
    if action == "open":
        open_browser(profile, value)
    elif action == "scan":
        with browser_context(Path(profile), headless=False) as context:
            site, = sites
            person = PROVIDERS[site](context.pages[0], value)
        print(json.dumps(person))


if __name__ == "__main__":
    main()

"""Run provider operations outside the Qt event loop."""
import json
import sys

from .api_providers import API_PROVIDERS, TMDB, WIKIPEDIA, tmdb_read, tmdb_read_title, tmdb_search
from .browser import browser_page
from .providers import PROVIDERS


def main():
    action, location, value, *extra = sys.argv[1:]
    if action in {"open", "scan"}:
        with browser_page(location) as page:
            if action == "open":
                if value != "about:blank":
                    page.goto(value, wait_until="domcontentloaded")
            else:
                site, = extra
                print(json.dumps(PROVIDERS[site](page, value)))
    elif action in {"api-find", "api-read"}:
        operation = API_PROVIDERS[location][action == "api-read"]
        if location == TMDB:
            result = operation(value, sys.stdin.read())
        elif action == "api-read" and location == WIKIPEDIA:
            endpoint, = extra
            with browser_page(endpoint) as page:
                result = operation(value, page)
        else:
            result = operation(value)
        print(json.dumps(result))
    elif action in {"search", "title-read", "graph-title-preview", "graph-person-preview", "graph-person-add"}:
        operation = {"search": tmdb_search, "title-read": tmdb_read_title, "graph-title-preview": tmdb_read_title,
                     "graph-person-preview": tmdb_read, "graph-person-add": tmdb_read}[action]
        print(json.dumps(operation(value, sys.stdin.read())))


if __name__ == "__main__":
    main()

"""Run browser and dataset operations outside the Qt event loop."""
import json
import sys
from pathlib import Path

from .api_providers import API_PROVIDERS, TMDB, WIKIPEDIA
from .browser import browser_page
from .imdb_credits import find_records, import_credits
from .library import IMDB, Library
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
    elif action == "find-credits":
        print(json.dumps(find_records(Path(location), value)))
    elif action == "add-credits":
        root, = extra
        library = Library(Path(root))
        if value.startswith("nm"):
            import_credits(library, Path(location), {value}, set())
            print(json.dumps(["person", library.person_id(IMDB, value)]))
        else:
            import_credits(library, Path(location), set(), {value})
            print(json.dumps(["title", value]))


if __name__ == "__main__":
    main()

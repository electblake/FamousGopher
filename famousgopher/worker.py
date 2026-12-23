"""Run browser and dataset operations outside the Qt event loop."""
import json
import sys
from pathlib import Path

from .api_providers import API_PROVIDERS, TMDB
from .browser import browser_context, open_browser
from .imdb_credits import find_records, import_credits
from .library import IMDB, Library
from .providers import PROVIDERS


def main():
    action, location, value, *extra = sys.argv[1:]
    if action == "open":
        open_browser(location, value)
    elif action == "scan":
        with browser_context(Path(location), headless=False) as context:
            site, = extra
            person = PROVIDERS[site](context.pages[0], value)
        print(json.dumps(person))
    elif action in {"api-find", "api-read"}:
        operation = API_PROVIDERS[location][action == "api-read"]
        if location == TMDB:
            result = operation(value, sys.stdin.read())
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

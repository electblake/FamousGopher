"""Maintain the local FamousGopher data library."""
import argparse
from pathlib import Path

from platformdirs import user_data_path

from .imdb_credits import import_credits
from .library import Library


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    credits = commands.add_parser("import-credits", help="Import IMDb principal cast")
    credits.add_argument("datasets", type=Path)
    credits.add_argument("ids", nargs="+", metavar="IMDB_ID", help="IMDb name or title IDs")
    backup = commands.add_parser("backup", help="Create a consistent SQLite backup")
    backup.add_argument("destination", type=Path)
    args = parser.parse_args()

    root = user_data_path("FamousGopher", appauthor=False, ensure_exists=True)
    library = Library(root)
    if args.command == "backup":
        library.backup(args.destination)
    else:
        ids = {"nm": set(), "tt": set()}
        for value in args.ids:
            ids[value[:2]].add(value)
        import_credits(library, args.datasets, ids["nm"], ids["tt"])


if __name__ == "__main__":
    main()

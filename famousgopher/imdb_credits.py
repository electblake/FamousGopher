"""Load IMDb's downloadable principal cast data for selected people and titles."""
import csv
import gzip
from heapq import nsmallest

SCREEN_TYPES = {"movie": "Movie", "tvMovie": "TV movie", "tvSeries": "TV show",
                "tvMiniSeries": "TV miniseries"}
CAST_CATEGORIES = {"actor", "actress", "self"}
MISSING = r"\N"


def rows(path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as file:
        records = csv.reader(file, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(records)
        yield from records


def find_records(datasets, query):
    query = query.strip().casefold()

    def matches():
        for source_id, kind, name, _, _, year, *_ in rows(datasets / "title.basics.tsv.gz"):
            if kind in SCREEN_TYPES and (query in name.casefold() or query == source_id):
                yield source_id, name, kind, None if year == MISSING else int(year)
        for source_id, name, year, *_ in rows(datasets / "name.basics.tsv.gz"):
            if query in name.casefold() or query == source_id:
                yield source_id, name, "person", None if year == MISSING else int(year)

    def rank(record):
        source_id, name, _, _ = record
        name = name.casefold()
        return (query not in (source_id, name), not name.startswith(query), name, source_id)

    return nsmallest(80, matches(), key=rank)


def import_credits(library, datasets, person_ids, title_ids):
    """Import principal cast for the supplied titles and the people's credited titles."""
    principals = datasets / "title.principals.tsv.gz"
    targets = set(title_ids)
    if person_ids:
        targets.update(
            title for title, _, person, category, *_ in rows(principals)
            if person in person_ids and category in CAST_CATEGORIES
        )

    titles = {
        source_id: (source_id, name, kind, None if year == MISSING else int(year))
        for source_id, kind, name, _, _, year, *_ in rows(datasets / "title.basics.tsv.gz")
        if source_id in targets and kind in SCREEN_TYPES
    }
    selected_titles = [titles[source_id] for source_id in sorted(title_ids)]
    selected_titles.extend(titles[source_id] for source_id in sorted(titles.keys() - title_ids))
    credits = [
        (title, person, int(billing))
        for title, billing, person, category, *_ in rows(principals)
        if title in titles and category in CAST_CATEGORIES
    ]
    names_needed = set(person_ids)
    names_needed.update(person for _, person, _ in credits)
    names = {
        source_id: name for source_id, name, *_ in rows(datasets / "name.basics.tsv.gz")
        if source_id in names_needed
    }
    library.store_credits(selected_titles, {source_id: names[source_id]
                                           for source_id in sorted(names_needed)}, credits)

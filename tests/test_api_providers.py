import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from famousgopher import api_providers as sources
from famousgopher.library import Library


def claim(value, *, rank="normal", references=()):
    return {
        "rank": rank, "mainsnak": {"snaktype": "value", "datavalue": {"value": value}},
        "references": list(references),
    }


class WikimediaTests(unittest.TestCase):
    def test_wikipedia_filters_search_to_people_and_keeps_sparse_profile(self):
        pages = [
            {"pageid": 1, "title": "Alex Example (actor)", "index": 1,
             "pageprops": {"wikibase_item": "Q1"}},
            {"pageid": 2, "title": "Alex Example (film)", "index": 2,
             "pageprops": {"wikibase_item": "Q2"}},
            {"pageid": 3, "title": "Alex Example (writer)", "index": 3,
             "pageprops": {"wikibase_item": "Q3"}},
        ]
        human, film = {"P31": [claim({"id": "Q5"})]}, {"P31": [claim({"id": "Q11424"})]}
        entities = {"Q1": {"claims": human, "descriptions": {"en": {"value": "Actor"}}},
                    "Q2": {"claims": film}, "Q3": {"claims": human, "descriptions": {}}}
        with patch.object(sources, "mediawiki", return_value={"query": {"pages": pages}}), patch.object(
                sources, "wikidata_entities", return_value=entities):
            self.assertEqual(sources.wikipedia_find("Alex Example"), [
                ("1", "Alex Example (actor)", "Actor"), ("3", "Alex Example (writer)", ""),
            ])
        article = {"title": "Alex Example", "pageid": 1, "fullurl": "https://en.wikipedia.org/wiki/Alex_Example",
                   "extract": "A brief biography."}
        with patch.object(sources, "mediawiki", return_value={"query": {"pages": [article]}}), patch.object(
                sources, "browser_context"), patch.object(sources, "article_fields", return_value={
                    "born": {"date": "1980-01-01", "place": "Toronto", "text": "1 January 1980"},
                    "nationality": "Canadian", "citizenship": "French", "website": ["https://example.org/"],
                }):
            profile = sources.wikipedia_read("1")
        self.assertEqual(profile["id"], "1")
        self.assertEqual(profile["facts"]["birthDate"], "1980-01-01")
        self.assertEqual(profile["personal_details"], {
            "Birthplace": "Toronto", "Nationality": "Canadian", "Citizenship": "French",
        })
        self.assertEqual(profile["performer"], {})

    def test_wikidata_preserves_precision_references_and_source_identity(self):
        ref = {"hash": "fixture", "snaks": {"P854": [claim("https://example.org/evidence")["mainsnak"]]}}
        record = {
            "labels": {"en": {"value": "Alex Example"}}, "aliases": {},
            "claims": {"P31": [claim({"id": "Q5"})], "P569": [
                claim({"time": "+1980-00-00T00:00:00Z", "precision": 9}, references=[ref]),
                claim({"time": "+1980-05-00T00:00:00Z", "precision": 10}, rank="preferred", references=[ref]),
            ], "P19": [claim({"id": "Q1"})], "P27": [claim({"id": "Q2"}), claim({"id": "Q3"})],
            "P345": [claim("nm1234567")]},
        }
        names = {key: {"labels": {"en": {"value": label}}}
                 for key, label in [("Q1", "Toronto"), ("Q2", "Canada"), ("Q3", "France")]}
        with patch.object(sources, "wikidata_entities", side_effect=[{"Q100": record}, names]):
            profile = sources.wikidata_read("Q100")
        self.assertEqual(profile["facts"]["birthDate"], "1980-05")
        self.assertEqual(profile["personal_details"]["Countries of citizenship"], ["Canada", "France"])
        self.assertEqual(profile["external_ids"], {"imdb.com": "nm1234567"})
        with TemporaryDirectory() as folder:
            library = Library(Path(folder))
            person = library.save_person(profile)
            groups = library.profile_evidence(person)[("facts", "birthDate")]
            self.assertEqual(set(groups), {'"1980"', '"1980-05"'})
            self.assertEqual(library.save_person(profile), person)
            statement = groups['"1980-05"']["sources"][0]["statement"]
            self.assertIn('"references"', statement)
            self.assertIn("https://example.org/evidence", statement)

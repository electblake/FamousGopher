import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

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
        page = Mock()
        with patch.object(sources, "mediawiki", return_value={"query": {"pages": [article]}}), patch.object(
                sources, "article_fields", return_value={
                    "born": {"date": "1980-01-01", "place": "Toronto", "text": "1 January 1980"},
                    "nationality": "Canadian", "citizenship": "French", "website": ["https://example.org/"],
                }):
            profile = sources.wikipedia_read("1", page)
        page.goto.assert_called_once_with(article["fullurl"], wait_until="domcontentloaded")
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


class TMDbTests(unittest.TestCase):
    def test_person_search_sends_bearer_token_and_keeps_ambiguous_matches(self):
        results = {"results": [
            {"id": 2037, "name": "Cillian Murphy", "known_for_department": "Acting",
             "known_for": [{"media_type": "tv", "name": "Peaky Blinders"}]},
            {"id": 9999, "name": "Cillian Murphy", "known_for": []},
        ]}
        with patch.object(sources, "urlopen", return_value=BytesIO(json.dumps(results).encode())) as fetch:
            self.assertEqual(sources.tmdb_find("Cillian Murphy", "test-token"), [
                ("2037", "Cillian Murphy", "Acting, Peaky Blinders"), ("9999", "Cillian Murphy", ""),
            ])
        request = fetch.call_args.args[0]
        self.assertEqual(request.full_url,
                         "https://api.themoviedb.org/3/search/person?query=Cillian+Murphy&include_adult=true&language=en-US")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_full_then_sparse_person_keeps_credit_reports_and_cast_connections(self):
        tv = {"media_type": "tv", "id": 60574, "name": "Peaky Blinders",
              "first_air_date": "2013-09-12", "character": "Thomas Shelby", "credit_id": "tv-cast-fixture"}
        movie = {"media_type": "movie", "id": 27205, "title": "Inception",
                 "release_date": "2010-07-15", "character": "Robert Fischer", "credit_id": "movie-cast-fixture"}
        crew = {**tv, "job": "Executive Producer", "credit_id": "tv-crew-fixture"}
        sparse = {"id": 2037, "name": "Cillian Murphy", "gender": 0, "birthday": None,
                  "external_ids": {}, "combined_credits": {"cast": [], "crew": []}}
        full = {**sparse, "gender": 2, "birthday": "1976-05-25", "biography": "Fixture biography.",
                "also_known_as": ["キリアン・マーフィー"], "place_of_birth": "Douglas, Cork, Ireland",
                "known_for_department": "Acting", "homepage": "https://example.org/",
                "external_ids": {"imdb_id": "nm0614165", "instagram_id": "fixture"},
                "combined_credits": {"cast": [tv, movie], "crew": [crew]}}
        with patch.object(sources, "tmdb_request", side_effect=[full, sparse]) as fetch:
            first, second = (sources.tmdb_read("2037", "test-token") for _ in range(2))
        fetch.assert_called_with("person/2037", "test-token",
                                 language="en-US", append_to_response="combined_credits,external_ids")
        self.assertEqual(first["url"], "https://www.themoviedb.org/person/2037")
        self.assertEqual(first["personal_details"], {
            "Birthplace": "Douglas, Cork, Ireland", "Department": "Acting",
        })
        self.assertEqual(first["external_ids"], {"imdb.com": "nm0614165"})
        self.assertEqual(second["performer"], {})
        with TemporaryDirectory() as folder:
            library = Library(Path(folder))
            library.store_title(("tt2442560", "Peaky Blinders", "tvSeries", 2013),
                                [("nm0614165", "Cillian Murphy", "https://www.imdb.com/name/nm0614165/", 0)])
            target, = library.identifier_matches(first)
            self.assertEqual(library.save_person(first, target), target)
            library.choose_value(target, "facts", "description", "Chosen biography.")
            self.assertEqual(library.save_person(second), target)
            library = Library(Path(folder))
            self.assertEqual(library.person(target)["facts"], {
                "birthDate": "1976-05-25", "description": "Chosen biography.",
            })
            self.assertEqual(set(library.link_candidates(target)),
                             {"https://example.org/", "https://www.instagram.com/fixture/"})
            reports = library.screen_credits(target)
            self.assertEqual([(row["role"], row["credit_id"]) for row in reports], [
                ("cast", "tv-cast-fixture"), ("cast", "movie-cast-fixture"), ("crew", "tv-crew-fixture"),
            ])
            self.assertEqual(json.loads(reports[0]["report"])["character"], "Thomas Shelby")
            self.assertEqual(json.loads(reports[2]["report"])["job"], "Executive Producer")
            _, titles, edges = library.graph_snapshot()
            self.assertEqual({row["source_id"]: row["kind"] for row in titles}, {
                "tmdb:tv:60574": "tvSeries", "tmdb:movie:27205": "movie", "tt2442560": "tvSeries",
            })
            self.assertEqual({tuple(edge) for edge in edges}, {
                (target, "tmdb:tv:60574"), (target, "tmdb:movie:27205"), (target, "tt2442560"),
            })

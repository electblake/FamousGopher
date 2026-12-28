import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from famousgopher.library import Library

CILLIAN_MURPHY = "nm0614165"


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.library = Library(self.root)

    def scan(self, birth_date="1976-05-25", scanned="2026-12-22T09:00:00Z"):
        return {
            "id": CILLIAN_MURPHY,
            "name": "Cillian Murphy",
            "url": f"https://www.imdb.com/name/{CILLIAN_MURPHY}/",
            "scanned": scanned,
            "personal_details": {"Height": "1.72 m", "Piercings": False},
            "facts": {"birthDate": birth_date},
            "official_sites": [{"label": "Website", "url": "https://example.org/"}],
        }

    def test_evidence_coalesces_equivalent_values_and_preserves_decisions(self):
        first = self.scan()
        person_id = self.library.save_person(first)
        second = {**first, "id": "example-profile", "url": "https://example.org/person/example-profile",
                  "facts": {"birthDate": "May 25, 1976"}, "personal_details": {"Height": "175 cm"}}
        self.library.save_person(second, person_id)
        # Use a distinct source report with the same units as the original scan.
        self.library.save_person({**second, "personal_details": {"Height": "172 cm"}})
        self.library.save_person({**first, "facts": {"birthDate": "1976-05-26"}})
        self.library.save_person({**second, "facts": {"birthDate": "1976"}})
        self.library.save_person({**second, "facts": {}})

        dates = self.library.profile_evidence(person_id)[("facts", "birthDate")]
        same_day = dates['"1976-05-25"']["sources"]
        self.assertEqual({row["value"] for row in same_day}, {"1976-05-25", "May 25, 1976"})
        self.assertEqual(set(dates), {'"1976-05-25"', '"1976-05-26"', '"1976"'})
        heights = self.library.profile_evidence(person_id)[("personal_details", "Height")]
        self.assertEqual({row["value"] for row in heights['"172 cm"']["sources"]}, {"1.72 m", "172 cm"})
        self.assertEqual(self.library.person(person_id)["facts"]["birthDate"], "1976-05-25")

        self.library.choose_value(person_id, "facts", "birthDate", "1976-05-26")
        self.library.save_person(second)
        reopened = Library(self.root)
        self.assertEqual(reopened.person(person_id)["facts"]["birthDate"], "1976-05-26")
        self.assertEqual(set(reopened.profile_evidence(person_id)[("facts", "birthDate")]), set(dates))

    def test_title_cast_reuses_provider_id_without_merging_names(self):
        movie = ("tmdb:movie:42", "Example", "movie", 2010)
        show = ("tmdb:tv:42", "Example", "tvSeries", 2013)
        first = ("1", "Alex Example", "https://www.themoviedb.org/person/1", 0)
        second = ("2", "Alex Example", "https://www.themoviedb.org/person/2", 1)
        self.library.store_title(movie, [first, second])
        self.library.store_title(show, [first])
        self.library.store_title(movie, [first])
        with self.assertRaises(sqlite3.IntegrityError):
            self.library.store_title(movie, [("3", None, "https://www.themoviedb.org/person/3", 2)])

        reopened = Library(self.root)
        first_id = reopened.person_id("themoviedb.org", "1")
        second_id = reopened.person_id("themoviedb.org", "2")
        self.assertNotEqual(first_id, second_id)
        self.assertEqual([person["id"] for person in reopened.main_cast(movie[0])], [first_id, second_id])
        self.assertEqual({title["source_id"] for title in reopened.credits_for_person(first_id)}, {movie[0], show[0]})

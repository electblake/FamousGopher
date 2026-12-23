import gzip
import json
import shutil
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from famousgopher.data import main
from famousgopher.library import FILENAME, Library

PEAKY_BLINDERS = "tt2442560"
INCEPTION = "tt1375666"
CILLIAN_MURPHY = "nm0614165"
TOM_HARDY = "nm0362766"
SAME_NAME = "nm9000001"
SAME_TITLE = "tt9000001"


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

    def test_backup_restores_source_evidence_selected_values_and_conflicts(self):
        person = self.scan()
        person_id = self.library.save_person(person)
        chosen = json.dumps(person["facts"]["birthDate"])
        with closing(self.library.connect()) as db, db:
            db.execute("INSERT INTO selected_values VALUES (?, 'facts', 'birthDate', ?)",
                       (person_id, chosen))
            db.execute("INSERT INTO person_links VALUES (?, ?, 'social', ?)",
                       (person_id, "https://example.org/social", "Social"))
        later = self.scan("1976-05-26", "2026-12-22T10:00:00Z")
        self.assertEqual(self.library.save_person(later), person_id)

        backup = self.root / "backup.sqlite3"
        with patch("famousgopher.data.directories", SimpleNamespace(user_data_path=self.root)), patch(
                "sys.argv", ["famousgopher.data", "backup", str(backup)]):
            main()
        fresh = self.root / "fresh"
        fresh.mkdir()
        shutil.copyfile(backup, fresh / FILENAME)
        restored = Library(fresh)
        self.assertEqual(restored.person(person_id)["facts"]["birthDate"], "1976-05-25")
        self.assertIs(restored.person(person_id)["personal_details"]["Piercings"], False)
        self.assertIn({"label": "Social", "url": "https://example.org/social"},
                      restored.person(person_id)["official_sites"])
        self.assertEqual(len(restored.saved_people()), 1)
        with closing(restored.connect()) as db:
            conflict, = db.execute("SELECT * FROM profile_conflicts")
            self.assertEqual(json.loads(conflict["observed"]), "1976-05-26")
            self.assertEqual(json.loads(conflict["selected"]), "1976-05-25")
            self.assertEqual(conflict["source_id"], CILLIAN_MURPHY)
            self.assertEqual(conflict["url"], person["url"])
            self.assertEqual(conflict["scanned_at"], later["scanned"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM scans").fetchone()[0], 2)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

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

    def test_import_traverses_shared_credits_without_combining_same_names_or_titles(self):
        self.write_dataset("title.basics", [
            ("tconst", "titleType", "primaryTitle", "originalTitle", "isAdult",
             "startYear", "endYear", "runtimeMinutes", "genres"),
            (PEAKY_BLINDERS, "tvSeries", "Peaky Blinders", "Peaky Blinders",
             0, 2013, 2022, 60, "Drama"),
            (INCEPTION, "movie", "Inception", "Inception", 0, 2010, r"\N", 148, "Action"),
            (SAME_TITLE, "movie", "Inception", "Inception", 0, r"\N", r"\N", 90, "Drama"),
        ])
        self.write_dataset("title.principals", [
            ("tconst", "ordering", "nconst", "category", "job", "characters"),
            (PEAKY_BLINDERS, 1, CILLIAN_MURPHY, "actor", r"\N", '["Thomas Shelby"]'),
            (PEAKY_BLINDERS, 2, TOM_HARDY, "actor", r"\N", '["Alfie Solomons"]'),
            (INCEPTION, 1, TOM_HARDY, "actor", r"\N", '["Eames"]'),
            (INCEPTION, 2, CILLIAN_MURPHY, "actor", r"\N", '["Robert Fischer"]'),
            (INCEPTION, 3, CILLIAN_MURPHY, "actor", r"\N", '["Fischer"]'),
            (INCEPTION, 4, SAME_NAME, "writer", r"\N", r"\N"),
            (SAME_TITLE, 1, SAME_NAME, "actor", r"\N", r"\N"),
        ])
        self.write_dataset("name.basics", [
            ("nconst", "primaryName", "birthYear", "deathYear", "primaryProfession", "knownForTitles"),
            (CILLIAN_MURPHY, "Cillian Murphy", 1976, r"\N", "actor", INCEPTION),
            (TOM_HARDY, "Tom Hardy", 1977, r"\N", "actor", PEAKY_BLINDERS),
            (SAME_NAME, "Cillian Murphy", r"\N", r"\N", "actor", SAME_TITLE),
        ])

        self.run_import(PEAKY_BLINDERS)
        person_id = self.library.main_cast(PEAKY_BLINDERS)[0]["id"]
        self.assertEqual(self.library.saved_people(), [])
        self.assertEqual(self.library.save_person(self.scan()), person_id)
        self.run_import(CILLIAN_MURPHY, SAME_TITLE)
        self.run_import(PEAKY_BLINDERS, INCEPTION)

        library = Library(self.root)
        self.assertEqual([row["name"] for row in library.main_cast(PEAKY_BLINDERS)],
                         ["Cillian Murphy", "Tom Hardy"])
        self.assertEqual(library.person_id("imdb.com", CILLIAN_MURPHY), person_id)
        self.assertEqual([row["source_id"] for row in library.credits_for_person(person_id)],
                         [PEAKY_BLINDERS, INCEPTION])
        self.assertEqual([row["name"] for row in library.main_cast(INCEPTION)],
                         ["Tom Hardy", "Cillian Murphy"])
        self.assertEqual(len(library.graph_titles()), 3)
        self.assertEqual(len(library.graph_people()), 3)
        other_id = library.main_cast(SAME_TITLE)[0]["id"]
        self.assertNotEqual(other_id, person_id)
        self.assertEqual(library.main_cast(INCEPTION)[1]["id"], person_id)
        with closing(library.connect()) as db:
            self.assertEqual([tuple(row) for row in db.execute("SELECT * FROM identity_candidates")],
                             [(person_id, other_id)])

        with self.assertRaises(sqlite3.IntegrityError):
            library.store_credits([(INCEPTION, "Wrong", "movie", 2010)],
                                  {CILLIAN_MURPHY: "Cillian Murphy"},
                                  [("tt9999999", CILLIAN_MURPHY, 1)])
        self.assertEqual(library.credits_for_person(person_id)[1]["name"], "Inception")
        self.assertEqual(len(library.main_cast(INCEPTION)), 2)

    def write_dataset(self, name, rows):
        with gzip.open(self.root / f"{name}.tsv.gz", "wt", encoding="utf-8", newline="") as file:
            for row in rows:
                file.write("\t".join(map(str, row)) + "\n")

    def run_import(self, *ids):
        with patch("famousgopher.data.directories", SimpleNamespace(user_data_path=self.root)), patch(
                "sys.argv", ["famousgopher.data", "import-credits", str(self.root), *ids]):
            main()

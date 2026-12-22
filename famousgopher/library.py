"""SQLite storage for saved profiles, source evidence and Graph relationships."""
import json
import sqlite3
from contextlib import closing
from urllib.parse import urlsplit


FILENAME = "library.sqlite3"
IMDB = "imdb.com"

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profiles (
    provider TEXT NOT NULL,
    source_id TEXT NOT NULL,
    person_id INTEGER NOT NULL REFERENCES people(id),
    url TEXT NOT NULL,
    PRIMARY KEY (provider, source_id)
);
CREATE INDEX IF NOT EXISTS profiles_by_person ON profiles(person_id);

CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT NOT NULL,
    scanned_at TEXT NOT NULL,
    FOREIGN KEY (provider, source_id) REFERENCES profiles(provider, source_id)
);
CREATE INDEX IF NOT EXISTS scans_by_profile ON scans(provider, source_id, id);

CREATE TABLE IF NOT EXISTS observations (
    scan_id INTEGER NOT NULL REFERENCES scans(id),
    section TEXT NOT NULL,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (scan_id, section, field)
);
CREATE TABLE IF NOT EXISTS selected_values (
    person_id INTEGER NOT NULL REFERENCES people(id),
    section TEXT NOT NULL,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (person_id, section, field)
);
CREATE TABLE IF NOT EXISTS person_links (
    person_id INTEGER NOT NULL REFERENCES people(id),
    url TEXT NOT NULL,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY (person_id, url)
);
CREATE VIEW IF NOT EXISTS latest_scans AS
    SELECT p.person_id, MAX(s.id) AS scan_id
    FROM scans AS s JOIN profiles AS p USING (provider, source_id)
    GROUP BY p.person_id;
CREATE VIEW IF NOT EXISTS display_names AS
    SELECT p.id, COALESCE(json_extract(v.value, '$'), json_extract(o.value, '$'), p.name) AS name
    FROM people AS p
    LEFT JOIN latest_scans AS s ON s.person_id = p.id
    LEFT JOIN observations AS o
        ON o.scan_id = s.scan_id AND o.section = 'identity' AND o.field = 'name'
    LEFT JOIN selected_values AS v
        ON v.person_id = p.id AND v.section = 'identity' AND v.field = 'name';
CREATE VIEW IF NOT EXISTS profile_conflicts AS
    SELECT p.person_id, s.id AS scan_id, s.provider, s.source_id, s.url, s.scanned_at,
           o.section, o.field, o.value AS observed, v.value AS selected
    FROM observations AS o
    JOIN scans AS s ON s.id = o.scan_id
    JOIN profiles AS p USING (provider, source_id)
    JOIN selected_values AS v
        ON v.person_id = p.person_id AND v.section = o.section AND v.field = o.field
    WHERE o.value != v.value;
CREATE VIEW IF NOT EXISTS identity_candidates AS
    SELECT a.id AS person_id, b.id AS candidate_id
    FROM display_names AS a
    JOIN display_names AS b ON b.id > a.id AND b.name = a.name COLLATE NOCASE;

CREATE TABLE IF NOT EXISTS titles (
    source_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    year INTEGER
);
CREATE TABLE IF NOT EXISTS cast_credits (
    title_id TEXT NOT NULL REFERENCES titles(source_id),
    person_id INTEGER NOT NULL REFERENCES people(id),
    billing INTEGER NOT NULL,
    PRIMARY KEY (title_id, person_id)
);
CREATE INDEX IF NOT EXISTS credits_by_person ON cast_credits(person_id, title_id);
"""


class Library:
    def __init__(self, root):
        self.path = root / FILENAME
        with closing(self.connect()) as db, db:
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA foreign_keys = ON")
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _person_id(db, provider, source_id, url, name):
        profile = db.execute("""
            SELECT person_id FROM profiles WHERE provider = ? AND source_id = ?
        """, (provider, source_id)).fetchone()
        if profile is not None:
            return profile["person_id"]
        person_id = db.execute("INSERT INTO people (name) VALUES (?)", (name,)).lastrowid
        db.execute("""
            INSERT INTO profiles (provider, source_id, person_id, url) VALUES (?, ?, ?, ?)
        """, (provider, source_id, person_id, url))
        return person_id

    def save_person(self, person):
        provider = urlsplit(person["url"]).hostname.removeprefix("www.")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            person_id = self._person_id(db, provider, person["id"], person["url"], person["name"])
            db.execute("""
                UPDATE profiles SET url = ? WHERE provider = ? AND source_id = ?
            """, (person["url"], provider, person["id"]))
            scan_id = db.execute("""
                INSERT INTO scans (provider, source_id, url, scanned_at) VALUES (?, ?, ?, ?)
            """, (provider, person["id"], person["url"], person["scanned"])).lastrowid
            fields = {
                "identity": {"name": person["name"]},
                "personal_details": person["personal_details"],
                "facts": person["facts"],
                "official_sites": {site["url"]: site for site in person["official_sites"]},
            }
            db.executemany("INSERT INTO observations VALUES (?, ?, ?, ?)", (
                (scan_id, section, field, json.dumps(value, ensure_ascii=False, sort_keys=True))
                for section, values in fields.items()
                for field, value in values.items()
            ))
            return person_id

    def saved_people(self):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT p.person_id, s.provider, n.name
                FROM latest_scans AS p JOIN scans AS s ON s.id = p.scan_id
                JOIN display_names AS n ON n.id = p.person_id
                ORDER BY s.id DESC
            """).fetchall()

    def person(self, person_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            scan = db.execute("""
                SELECT s.id, s.source_id, s.url, s.scanned_at
                FROM latest_scans AS p JOIN scans AS s ON s.id = p.scan_id
                WHERE p.person_id = ?
            """, (person_id,)).fetchone()
            fields = {"identity": {}, "personal_details": {}, "facts": {}, "official_sites": {}}
            for row in db.execute("""
                SELECT section, field, value, 0 AS priority, rowid AS position FROM observations
                WHERE scan_id = ?
                UNION ALL
                SELECT section, field, value, 1, rowid FROM selected_values WHERE person_id = ?
                ORDER BY priority, position
            """, (scan["id"], person_id)):
                fields[row["section"]][row["field"]] = json.loads(row["value"])
            for row in db.execute("""
                SELECT url, label FROM person_links WHERE person_id = ? ORDER BY url
            """, (person_id,)):
                fields["official_sites"][row["url"]] = dict(row)
            return {
                "id": scan["source_id"], "url": scan["url"], "scanned": scan["scanned_at"],
                "name": fields["identity"]["name"], "facts": fields["facts"],
                "personal_details": fields["personal_details"],
                "official_sites": list(fields["official_sites"].values()),
            }

    def store_credits(self, titles, names, credits):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.executemany("""
                INSERT INTO titles VALUES (?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    name = excluded.name, kind = excluded.kind, year = excluded.year
            """, titles)
            person_ids = {
                source_id: self._person_id(
                    db, IMDB, source_id, f"https://www.imdb.com/name/{source_id}/", name)
                for source_id, name in names.items()
            }
            db.executemany("DELETE FROM cast_credits WHERE title_id = ?",
                           ((source_id,) for source_id, *_ in titles))
            db.executemany("""
                INSERT INTO cast_credits VALUES (?, ?, ?)
                ON CONFLICT(title_id, person_id) DO UPDATE SET billing = MIN(billing, excluded.billing)
            """, ((title_id, person_ids[source_id], billing)
                  for title_id, source_id, billing in credits))

    def graph_people(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT id, name FROM display_names ORDER BY id").fetchall()

    def graph_titles(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT * FROM titles ORDER BY name, source_id").fetchall()

    def graph_snapshot(self):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            people = db.execute("""
                SELECT n.id, n.name, GROUP_CONCAT(p.provider || '/' || p.source_id, ', ') AS sources
                FROM display_names AS n JOIN profiles AS p ON p.person_id = n.id
                GROUP BY n.id, n.name ORDER BY n.name COLLATE NOCASE, n.id
            """).fetchall()
            titles = db.execute("SELECT * FROM titles ORDER BY name COLLATE NOCASE, source_id").fetchall()
            edges = db.execute("SELECT person_id, title_id FROM cast_credits").fetchall()
            return people, titles, edges

    def person_id(self, provider, source_id):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT person_id FROM profiles WHERE provider = ? AND source_id = ?
            """, (provider, source_id)).fetchone()["person_id"]

    def credits_for_person(self, person_id):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT t.* FROM cast_credits AS c JOIN titles AS t ON t.source_id = c.title_id
                WHERE c.person_id = ? ORDER BY t.year DESC, t.name, t.source_id
            """, (person_id,)).fetchall()

    def main_cast(self, title_id):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT p.id, p.name, c.billing
                FROM cast_credits AS c JOIN display_names AS p ON p.id = c.person_id
                WHERE c.title_id = ? ORDER BY c.billing, p.id
            """, (title_id,)).fetchall()

    def backup(self, destination):
        with closing(self.connect()) as source, closing(sqlite3.connect(destination)) as target:
            source.backup(target)

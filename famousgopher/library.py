"""SQLite storage for saved profiles, source evidence and Graph relationships."""
import json
import sqlite3
from contextlib import closing
from urllib.parse import urlsplit

from .evidence import field_values, mapped_property, normalized


FILENAME = "library.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
CREATE TABLE IF NOT EXISTS normalized_observations (
    scan_id INTEGER NOT NULL,
    section TEXT NOT NULL,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (scan_id, section, field),
    FOREIGN KEY (scan_id, section, field) REFERENCES observations(scan_id, section, field)
);
CREATE TABLE IF NOT EXISTS source_statements (
    scan_id INTEGER NOT NULL REFERENCES scans(id),
    section TEXT NOT NULL,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    normalized TEXT NOT NULL,
    statement TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS statements_by_scan ON source_statements(scan_id, section, field);
CREATE TABLE IF NOT EXISTS selected_values (
    person_id INTEGER NOT NULL REFERENCES people(id),
    section TEXT NOT NULL,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (person_id, section, field)
);
CREATE TABLE IF NOT EXISTS merge_conflicts (
    person_id INTEGER NOT NULL REFERENCES people(id),
    source_person_id INTEGER NOT NULL,
    source_profiles TEXT NOT NULL,
    section TEXT NOT NULL,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (person_id, source_person_id, section, field)
);
CREATE TABLE IF NOT EXISTS person_links (
    person_id INTEGER NOT NULL REFERENCES people(id),
    url TEXT NOT NULL,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY (person_id, url)
);
CREATE TABLE IF NOT EXISTS rejected_links (
    person_id INTEGER NOT NULL REFERENCES people(id),
    url TEXT NOT NULL,
    PRIMARY KEY (person_id, url)
);
CREATE VIEW IF NOT EXISTS latest_scans AS
    SELECT p.person_id, MAX(s.id) AS scan_id
    FROM scans AS s JOIN profiles AS p USING (provider, source_id)
    GROUP BY p.person_id;
CREATE VIEW IF NOT EXISTS earliest_scans AS
    SELECT p.person_id, MIN(s.id) AS scan_id
    FROM scans AS s JOIN profiles AS p USING (provider, source_id)
    GROUP BY p.person_id;
CREATE VIEW IF NOT EXISTS display_names AS
    SELECT p.id, COALESCE(json_extract(v.value, '$'), json_extract(o.value, '$'), p.name) AS name
    FROM people AS p
    LEFT JOIN earliest_scans AS s ON s.person_id = p.id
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
CREATE TABLE IF NOT EXISTS title_popularity (
    title_id TEXT PRIMARY KEY NOT NULL REFERENCES titles(source_id),
    popularity REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS added_graph_titles (
    title_id TEXT PRIMARY KEY NOT NULL REFERENCES titles(source_id)
);
CREATE TABLE IF NOT EXISTS cast_credits (
    title_id TEXT NOT NULL REFERENCES titles(source_id),
    person_id INTEGER NOT NULL REFERENCES people(id),
    billing INTEGER NOT NULL,
    PRIMARY KEY (title_id, person_id)
);
CREATE INDEX IF NOT EXISTS credits_by_person ON cast_credits(person_id, title_id);
CREATE TABLE IF NOT EXISTS screen_credit_reports (
    scan_id INTEGER NOT NULL REFERENCES scans(id),
    title_id TEXT NOT NULL REFERENCES titles(source_id),
    role TEXT NOT NULL,
    credit_id TEXT NOT NULL,
    report TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS screen_credits_by_scan ON screen_credit_reports(scan_id);
CREATE VIEW IF NOT EXISTS people_summary AS
    SELECT n.id, n.name,
           COALESCE(json_extract(v.value, '$'), json_extract(o.value, '$')) AS birth_date,
           (SELECT t.name FROM cast_credits AS c JOIN titles AS t ON t.source_id = c.title_id
            WHERE c.person_id = n.id ORDER BY c.billing, t.name, t.source_id LIMIT 1) AS credit
    FROM display_names AS n
    LEFT JOIN earliest_scans AS s ON s.person_id = n.id
    LEFT JOIN observations AS o ON o.scan_id = s.scan_id AND o.section = 'facts' AND o.field = 'birthDate'
    LEFT JOIN selected_values AS v ON v.person_id = n.id AND v.section = 'facts' AND v.field = 'birthDate';
"""

UPSERT_TITLE = """
    INSERT INTO titles VALUES (?, ?, ?, ?)
    ON CONFLICT(source_id) DO UPDATE SET
        name = excluded.name, kind = excluded.kind, year = COALESCE(excluded.year, titles.year)
"""
UPSERT_CAST_CREDIT = """
    INSERT INTO cast_credits VALUES (?, ?, ?)
    ON CONFLICT(title_id, person_id) DO UPDATE SET billing = MIN(billing, excluded.billing)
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
    def _person_id(db, provider, source_id, url, name, target_id=None):
        profile = db.execute("""
            SELECT person_id FROM profiles WHERE provider = ? AND source_id = ?
        """, (provider, source_id)).fetchone()
        if profile is not None:
            return profile["person_id"]
        person_id = target_id
        if person_id is None:
            person_id = db.execute("INSERT INTO people (name) VALUES (?)", (name,)).lastrowid
        db.execute("""
            INSERT INTO profiles (provider, source_id, person_id, url) VALUES (?, ?, ?, ?)
        """, (provider, source_id, person_id, url))
        return person_id

    def save_person(self, person, target_id=None):
        provider = urlsplit(person["url"]).hostname.removeprefix("www.")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            person_id = self._person_id(db, provider, person["id"], person["url"], person["name"], target_id)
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
                "performer": person.get("performer", {}),
                "source_identifiers": person.get("external_ids", {}),
            }
            db.executemany("INSERT INTO observations VALUES (?, ?, ?, ?)", (
                (scan_id, section, field, json.dumps(value, ensure_ascii=False, sort_keys=True))
                for section, values in fields.items()
                for field, value in values.items()
            ))
            db.executemany("INSERT INTO normalized_observations VALUES (?, ?, ?, ?)", (
                (scan_id, section, field, json.dumps(normalized(field, value), ensure_ascii=False, sort_keys=True))
                for section, values in fields.items() if section != "official_sites"
                for field, value in values.items()
            ))
            db.executemany("INSERT INTO source_statements VALUES (?, ?, ?, ?, ?, ?)", (
                (scan_id, entry["section"], entry["field"], json.dumps(entry["value"], ensure_ascii=False),
                 json.dumps(normalized(entry["field"], entry["value"]), ensure_ascii=False),
                 json.dumps(entry["statement"], ensure_ascii=False))
                for entry in person.get("source_statements", ())
            ))
            credits = person.get("screen_credits", ())
            db.executemany(UPSERT_TITLE, (entry["title"] for entry in credits))
            db.executemany("INSERT INTO screen_credit_reports VALUES (?, ?, ?, ?, ?)", (
                (scan_id, entry["title"][0], entry["role"], entry["report"]["credit_id"],
                 json.dumps(entry["report"], ensure_ascii=False))
                for entry in credits
            ))
            db.executemany(UPSERT_CAST_CREDIT, (
                (entry["title"][0], person_id, index)
                for index, entry in enumerate(credits) if entry["role"] == "cast"
            ))
            return person_id

    def screen_credits(self, person_id):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT c.title_id, c.role, c.credit_id, c.report, s.provider, s.source_id, s.url, s.scanned_at
                FROM profiles AS p JOIN scans AS s USING (provider, source_id)
                JOIN screen_credit_reports AS c ON c.scan_id = s.id
                WHERE p.person_id = ? ORDER BY s.id, c.rowid
            """, (person_id,)).fetchall()

    def choose_value(self, person_id, section, field, value):
        with closing(self.connect()) as db, db:
            db.execute("""
                INSERT INTO selected_values VALUES (?, ?, ?, ?)
                ON CONFLICT(person_id, section, field) DO UPDATE SET value = excluded.value
            """, (person_id, section, field, json.dumps(value, ensure_ascii=False, sort_keys=True)))

    def profile_evidence(self, person_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            observations = db.execute("""
                SELECT o.section AS section, o.field AS field, o.value, n.value AS normalized,
                       s.provider, s.source_id AS source_id, s.url, s.scanned_at AS scanned_at,
                       NULL AS source_profiles, NULL AS statement
                FROM profiles AS p JOIN scans AS s USING (provider, source_id)
                JOIN observations AS o ON o.scan_id = s.id
                JOIN normalized_observations AS n USING (scan_id, section, field)
                WHERE p.person_id = ? AND o.section NOT IN ('official_sites', 'source_identifiers')
                  AND NOT EXISTS (SELECT 1 FROM source_statements AS w WHERE w.scan_id = o.scan_id
                                  AND w.section = o.section AND w.field = o.field)
                UNION ALL
                SELECT w.section, w.field, w.value, w.normalized, s.provider, s.source_id, s.url, s.scanned_at,
                       NULL, w.statement
                FROM profiles AS p JOIN scans AS s USING (provider, source_id)
                JOIN source_statements AS w ON w.scan_id = s.id
                WHERE p.person_id = ? AND w.section NOT IN ('official_sites', 'source_identifiers')
                UNION ALL
                SELECT section, field, value, NULL, NULL, NULL, NULL, NULL, source_profiles, NULL
                FROM merge_conflicts WHERE person_id = ?
                ORDER BY scanned_at DESC, field, source_id
            """, (person_id, person_id, person_id)).fetchall()
        evidence = {}
        for row in observations:
            raw = json.loads(row["value"])
            field = row["field"]
            norm = normalized(field, raw) if row["source_profiles"] is not None else json.loads(row["normalized"])
            key = mapped_property(row["section"], field, norm)
            for value, comparable in zip(field_values(key[1], raw), field_values(key[1], norm), strict=True):
                if value is None or value == "":
                    continue
                group = evidence.setdefault(key, {})
                candidate = group.setdefault(json.dumps(comparable, sort_keys=True), {"value": value, "sources": []})
                candidate["sources"].append({**dict(row), "value": value})
        return evidence

    def linked_person(self, person):
        provider = urlsplit(person["url"]).hostname.removeprefix("www.")
        with closing(self.connect()) as db:
            row = db.execute("""
                SELECT person_id FROM profiles WHERE provider = ? AND source_id = ?
            """, (provider, person["id"])).fetchone()
            return row["person_id"] if row is not None else None

    def people_choices(self):
        with closing(self.connect()) as db:
            return self._people_choices(db)

    def has_other_person(self, person_id):
        with closing(self.connect()) as db:
            return bool(db.execute("SELECT EXISTS (SELECT 1 FROM people WHERE id != ?)",
                                   (person_id,)).fetchone()[0])

    @staticmethod
    def _people_choices(db):
        return db.execute("SELECT * FROM people_summary ORDER BY name COLLATE NOCASE, id").fetchall()

    def identifier_matches(self, person):
        identifiers = json.dumps(person.get("external_ids", {}))
        provider = urlsplit(person["url"]).hostname.removeprefix("www.")
        with closing(self.connect()) as db:
            return {row["person_id"] for row in db.execute("""
                SELECT p.person_id FROM profiles AS p JOIN json_each(?) AS ids
                    ON p.provider = ids.key AND p.source_id = ids.value
                UNION
                SELECT p.person_id FROM profiles AS p JOIN scans AS s USING (provider, source_id)
                JOIN observations AS o ON o.scan_id = s.id AND o.section = 'source_identifiers'
                WHERE o.field = ? AND json_extract(o.value, '$') = ?
            """, (identifiers, provider, person["id"]))}

    def source_matches(self, person):
        links = json.dumps([person["url"], *(site["url"] for site in person["official_sites"])])
        with closing(self.connect()) as db:
            matches = db.execute("""
                SELECT person_id FROM profiles WHERE url IN (SELECT value FROM json_each(?))
                UNION
                SELECT person_id FROM person_links WHERE url IN (SELECT value FROM json_each(?))
                UNION
                SELECT p.person_id FROM profiles AS p JOIN scans AS s USING (provider, source_id)
                JOIN observations AS o ON o.scan_id = s.id AND o.section = 'official_sites'
                WHERE o.field IN (SELECT value FROM json_each(?))
            """, (links,) * 3).fetchall()
        return {row["person_id"] for row in matches}

    def profile_sources(self, person_id):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT provider, source_id, url FROM profiles WHERE person_id = ?
                ORDER BY provider, source_id
            """, (person_id,)).fetchall()

    def links(self, person_id):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT url, kind, label FROM person_links WHERE person_id = ? ORDER BY label, url
            """, (person_id,)).fetchall()

    def link_candidates(self, person_id):
        with closing(self.connect()) as db:
            rows = db.execute("""
                SELECT o.field AS url, o.value, s.provider, s.source_id, s.url AS source_url, s.scanned_at
                FROM profiles AS p JOIN scans AS s USING (provider, source_id)
                JOIN observations AS o ON o.scan_id = s.id AND o.section = 'official_sites'
                WHERE p.person_id = ?
                  AND NOT EXISTS (SELECT 1 FROM person_links WHERE person_id = p.person_id AND url = o.field)
                  AND NOT EXISTS (SELECT 1 FROM rejected_links WHERE person_id = p.person_id AND url = o.field)
                ORDER BY o.field, s.scanned_at DESC, s.id DESC
            """, (person_id,)).fetchall()
        grouped = {}
        for row in rows:
            grouped.setdefault(row["url"], []).append({**dict(row), "label": json.loads(row["value"])["label"]})
        return grouped

    def save_link(self, person_id, url, kind, label, previous_url=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if previous_url is not None and previous_url != url:
                self._remove_link(db, person_id, previous_url)
            db.execute("""
                INSERT INTO person_links VALUES (?, ?, ?, ?)
                ON CONFLICT(person_id, url) DO UPDATE SET kind = excluded.kind, label = excluded.label
            """, (person_id, url, kind, label))
            db.execute("DELETE FROM rejected_links WHERE person_id = ? AND url = ?", (person_id, url))

    @staticmethod
    def _remove_link(db, person_id, url):
        db.execute("DELETE FROM person_links WHERE person_id = ? AND url = ?", (person_id, url))
        db.execute("INSERT INTO rejected_links VALUES (?, ?) ON CONFLICT DO NOTHING", (person_id, url))

    def remove_link(self, person_id, url):
        with closing(self.connect()) as db, db:
            self._remove_link(db, person_id, url)

    def merge_people(self, keep_id, duplicate_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                INSERT INTO selected_values (person_id, section, field, value)
                SELECT ?, o.section, o.field, o.value
                FROM earliest_scans AS s JOIN observations AS o ON o.scan_id = s.scan_id
                WHERE s.person_id = ? AND o.section NOT IN ('official_sites', 'source_identifiers')
                ON CONFLICT(person_id, section, field) DO NOTHING
            """, (keep_id, keep_id))
            db.execute("""
                INSERT INTO merge_conflicts (person_id, source_person_id, source_profiles, section, field, value)
                SELECT kept.person_id, other.person_id,
                       (SELECT json_group_array(json_object('provider', provider, 'source_id', source_id))
                        FROM profiles WHERE person_id = other.person_id),
                       other.section, other.field, other.value
                FROM selected_values AS other JOIN selected_values AS kept USING (section, field)
                WHERE kept.person_id = ? AND other.person_id = ? AND kept.value != other.value
            """, (keep_id, duplicate_id))
            db.execute("UPDATE merge_conflicts SET person_id = ? WHERE person_id = ?",
                       (keep_id, duplicate_id))
            db.execute("""
                INSERT INTO selected_values (person_id, section, field, value)
                SELECT ?, section, field, value FROM selected_values WHERE person_id = ?
                ON CONFLICT(person_id, section, field) DO NOTHING
            """, (keep_id, duplicate_id))
            db.execute("""
                INSERT INTO person_links (person_id, url, kind, label)
                SELECT ?, url, kind, label FROM person_links WHERE person_id = ?
                ON CONFLICT(person_id, url) DO NOTHING
            """, (keep_id, duplicate_id))
            db.execute("""
                INSERT INTO rejected_links
                SELECT ?, url FROM rejected_links WHERE person_id = ? ON CONFLICT DO NOTHING
            """, (keep_id, duplicate_id))
            db.execute("""
                INSERT INTO cast_credits (title_id, person_id, billing)
                SELECT title_id, ?, billing FROM cast_credits WHERE person_id = ?
                ON CONFLICT(title_id, person_id) DO UPDATE SET billing = MIN(billing, excluded.billing)
            """, (keep_id, duplicate_id))
            db.execute("UPDATE profiles SET person_id = ? WHERE person_id = ?", (keep_id, duplicate_id))
            db.execute("DELETE FROM selected_values WHERE person_id = ?", (duplicate_id,))
            db.execute("DELETE FROM person_links WHERE person_id = ?", (duplicate_id,))
            db.execute("DELETE FROM rejected_links WHERE person_id = ?", (duplicate_id,))
            db.execute("DELETE FROM cast_credits WHERE person_id = ?", (duplicate_id,))
            db.execute("DELETE FROM people WHERE id = ?", (duplicate_id,))

    def saved_people(self):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT n.* FROM latest_scans AS p JOIN people_summary AS n ON n.id = p.person_id
                ORDER BY p.scan_id DESC
            """).fetchall()

    def person(self, person_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            scan = db.execute("""
                SELECT s.source_id, s.url, s.scanned_at
                FROM latest_scans AS p JOIN scans AS s ON s.id = p.scan_id
                WHERE p.person_id = ?
            """, (person_id,)).fetchone()
            identity = db.execute("SELECT name FROM display_names WHERE id = ?", (person_id,)).fetchone()
            fields = {"identity": {"name": identity["name"]}, "personal_details": {},
                      "facts": {}, "official_sites": {}, "performer": {}}
            # A principal cast record can have a linked source before its first biographical scan.
            if scan is None:
                source = db.execute("""
                    SELECT source_id, url FROM profiles WHERE person_id = ? ORDER BY provider, source_id LIMIT 1
                """, (person_id,)).fetchone()
                source_id, url, scanned = source["source_id"], source["url"], None
            else:
                source_id, url, scanned = tuple(scan)
            for row in db.execute("""
                SELECT o.section, o.field, o.value, 0 AS priority, o.rowid AS position
                FROM earliest_scans AS earliest JOIN observations AS o ON o.scan_id = earliest.scan_id
                WHERE earliest.person_id = ? AND o.section NOT IN ('official_sites', 'source_identifiers')
                UNION ALL
                SELECT o.section, o.field, o.value, 0, o.rowid
                FROM profiles AS p JOIN scans AS s USING (provider, source_id)
                JOIN observations AS o ON o.scan_id = s.id
                WHERE p.person_id = ? AND o.section = 'official_sites'
                UNION ALL
                SELECT section, field, value, 1, rowid FROM selected_values WHERE person_id = ?
                ORDER BY priority, position
            """, (person_id, person_id, person_id)):
                fields[row["section"]][row["field"]] = json.loads(row["value"])
            for row in db.execute("""
                SELECT url, label FROM person_links WHERE person_id = ? ORDER BY url
            """, (person_id,)):
                fields["official_sites"][row["url"]] = dict(row)
            result = {
                "id": source_id, "url": url, "scanned": scanned,
                "name": fields["identity"]["name"], "facts": fields["facts"],
                "personal_details": fields["personal_details"],
                "official_sites": list(fields["official_sites"].values()),
            }
            if fields["performer"]:
                result["performer"] = fields["performer"]
            return result

    def store_title(self, title, cast, *, popularity=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(UPSERT_TITLE, title)
            db.execute("INSERT OR IGNORE INTO added_graph_titles VALUES (?)", (title[0],))
            if popularity is not None:
                db.execute("""
                    INSERT INTO title_popularity VALUES (?, ?)
                    ON CONFLICT(title_id) DO UPDATE SET popularity = excluded.popularity
                """, (title[0], popularity))
            for source_id, name, url, billing in cast:
                provider = urlsplit(url).hostname.removeprefix("www.")
                person_id = self._person_id(db, provider, source_id, url, name)
                db.execute(UPSERT_CAST_CREDIT, (title[0], person_id, billing))

    def graph_people(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT id, name FROM display_names ORDER BY id").fetchall()

    def graph_titles(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT * FROM titles ORDER BY name, source_id").fetchall()

    def graph_snapshot(self):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            people = self._people_choices(db)
            titles = db.execute("""
                WITH credit_popularity AS (
                    SELECT title_id, MAX(json_extract(report, '$.popularity')) AS popularity
                    FROM screen_credit_reports
                    GROUP BY title_id
                )
                SELECT t.*, COALESCE(p.popularity, c.popularity) AS popularity,
                       c.title_id IS NOT NULL AS from_credits,
                       a.title_id IS NOT NULL AS added
                FROM titles AS t
                LEFT JOIN title_popularity AS p ON p.title_id = t.source_id
                LEFT JOIN credit_popularity AS c ON c.title_id = t.source_id
                LEFT JOIN added_graph_titles AS a ON a.title_id = t.source_id
                ORDER BY t.name COLLATE NOCASE, t.source_id
            """).fetchall()
            edges = db.execute("""
                SELECT person_id, title_id FROM cast_credits ORDER BY billing, person_id, title_id
            """).fetchall()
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

"""SQLite connection, transactions and schema migrations.

Migrations are append only. Each runs in its own transaction, together with the row in schema_version, so a
failing migration leaves the database as it was. A migration is SQL text, or a function that gets the
connection (inside the transaction) for steps that need Python.
"""

from __future__ import annotations

import itertools
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Union

_NOW = "(strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime'))"

_SCHEMA_V1 = f"""
CREATE TABLE customer (
  id INTEGER PRIMARY KEY,
  company TEXT,                              -- Firma
  place TEXT,                                -- Sted
  category TEXT,                             -- Kategori
  full_name TEXT,                            -- Fullt navn
  email TEXT,                                -- E-post
  address TEXT,                              -- Adresse 1
  postcode TEXT,                             -- Postnummer: text, 4 digits with leading zeros
  org_nr TEXT,                               -- Org.nr: text, 9 digits when valid
  gnr_bnr TEXT,                              -- Gnr og bnr as written ("12/3", "12/3/0", "12-3, 14/1")
  gnr INTEGER,                               -- first property parsed from gnr_bnr
  bnr INTEGER,
  kommunenr TEXT,                            -- Kommunenr: text, 4 digits with leading zeros
  phone TEXT,                                -- Telefon - Mobilnr.: text
  lat REAL,                                  -- WGS84 / EUREF89
  lon REAL,
  geocode_source TEXT CHECK (geocode_source IN ('gnr_bnr', 'adresse', 'postnummer', 'manuell')),
  geocode_date TEXT,                         -- when coordinates were last looked up (also when not found)
  geocode_note TEXT,                         -- what was found, or why not
  notes TEXT,
  created TEXT NOT NULL DEFAULT {_NOW},
  updated TEXT NOT NULL DEFAULT {_NOW},
  CHECK ((lat IS NULL) = (lon IS NULL)),
  CHECK (lat IS NULL OR geocode_source IS NOT NULL)
);
CREATE INDEX idx_customer_org_nr ON customer(org_nr);
"""

# 2: settings (map background, optional Google Maps API key). Key/value, values are text.
_V2_SETTINGS = """
CREATE TABLE setting (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO setting (key, value) VALUES ('map_background', 'kartverket'), ('google_maps_api_key', '');
"""

# 3: which fruit the customer grows ("Eple, Pære, Plomme, Kirsebær"; canonical names, comma-separated).
_V3_FRUIT = """
ALTER TABLE customer ADD COLUMN fruit TEXT;
"""

# 4 (v0.2): statuses, tags, contact log, change history, consent, saved selections.
_V4_SQL = """
CREATE TABLE statuses (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL COLLATE NOCASE UNIQUE,
  bg_colour TEXT NOT NULL,                   -- label background, e.g. #E3F1E6
  fg_colour TEXT NOT NULL,                   -- label text, list dot, map pin
  sort_order INTEGER NOT NULL DEFAULT 0
);
ALTER TABLE customer ADD COLUMN status_id INTEGER REFERENCES statuses(id);
ALTER TABLE customer ADD COLUMN consent_mailings INTEGER NOT NULL DEFAULT 0 CHECK (consent_mailings IN (0, 1));
ALTER TABLE customer ADD COLUMN consent_date TEXT;
CREATE INDEX idx_customer_status ON customer(status_id);

CREATE TABLE tag_categories (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL COLLATE NOCASE UNIQUE,
  sort_order INTEGER NOT NULL DEFAULT 0,
  quick_filter INTEGER NOT NULL DEFAULT 0 CHECK (quick_filter IN (0, 1)),  -- criterion in the Utvalg box
  role TEXT UNIQUE CHECK (role IN ('fruit', 'region'))                    -- what the code knows it as
);
CREATE TABLE tag_values (
  id INTEGER PRIMARY KEY,
  category_id INTEGER NOT NULL REFERENCES tag_categories(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0,
  UNIQUE (category_id, name COLLATE NOCASE)
);
CREATE TABLE customer_tags (
  customer_id INTEGER NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
  tag_value_id INTEGER NOT NULL REFERENCES tag_values(id) ON DELETE CASCADE,
  PRIMARY KEY (customer_id, tag_value_id)
) WITHOUT ROWID;
CREATE INDEX idx_customer_tags_value ON customer_tags(tag_value_id);

CREATE TABLE contact_types (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL COLLATE NOCASE UNIQUE,
  sort_order INTEGER NOT NULL DEFAULT 0
);
INSERT INTO contact_types (name, sort_order) VALUES ('Besøk', 1), ('Telefon', 2), ('E-post', 3), ('Møte', 4),
  ('Annet', 5);
CREATE TABLE contact_log (
  id INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
  date TEXT NOT NULL,                        -- YYYY-MM-DD
  type_id INTEGER NOT NULL REFERENCES contact_types(id),
  text TEXT,
  hours REAL CHECK (hours IS NULL OR hours >= 0),
  created_by TEXT,
  created_at TEXT NOT NULL DEFAULT {now}
);
CREATE INDEX idx_contact_log_customer ON contact_log(customer_id, date);

-- No foreign key: the history of a deleted customer is kept (except after a GDPR deletion).
CREATE TABLE change_log (
  id INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL,
  field TEXT NOT NULL,                       -- field key, 'tag', 'created' or 'deleted'
  old_value TEXT,                            -- text snapshots (status and tag names as they were)
  new_value TEXT,
  changed_at TEXT NOT NULL,
  changed_by TEXT
);
CREATE INDEX idx_change_log_customer ON change_log(customer_id, changed_at);

CREATE TABLE saved_selections (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL COLLATE NOCASE UNIQUE,
  spec TEXT NOT NULL,                        -- JSON; refers to statuses and tags by id
  created TEXT NOT NULL DEFAULT {now},
  updated TEXT NOT NULL DEFAULT {now}
);

INSERT OR IGNORE INTO setting (key, value) VALUES ('user_name', ''), ('show_map', '1'),
  ('offer_region_move', '1');
""".replace("{now}", _NOW)

# The statuses every database starts with, with the agreed label colours (background, text).
DEFAULT_STATUSES: tuple[tuple[str, str, str], ...] = (
    ("Medlem", "#E3F1E6", "#1F5A35"),
    ("Støttemedlem", "#E5EDF7", "#284B7A"),
    ("Utmeldt medlem", "#ECEDEB", "#4E5752"),
    ("Rådgivningsenhet", "#FBEFD9", "#7A4E0E"),
)
# Colours for other Kategori values found in the data, in turn.
EXTRA_STATUS_COLOURS: tuple[tuple[str, str], ...] = (
    ("#EEE8F5", "#5A3E7A"), ("#E2F2F1", "#1E5E5A"), ("#F7E6EA", "#7A2E45"), ("#EEF0DC", "#565E1A"),
)


def _v4(conn: sqlite3.Connection) -> None:
    from .validation import split_fruit  # local: validation imports models only

    for statement in _statements(_V4_SQL):
        conn.execute(statement)

    # Kategori -> statuses. Matching ignores case and extra spaces.
    status_ids: dict[str, int] = {}
    for order, (name, bg, fg) in enumerate(DEFAULT_STATUSES, start=1):
        cur = conn.execute("INSERT INTO statuses (name, bg_colour, fg_colour, sort_order) VALUES (?, ?, ?, ?)",
                           (name, bg, fg, order))
        status_ids[name.casefold()] = cur.lastrowid  # type: ignore[assignment]
    colours = itertools.cycle(EXTRA_STATUS_COLOURS)
    found = {" ".join(r[0].split()) for r in conn.execute(
        "SELECT DISTINCT category FROM customer WHERE trim(coalesce(category, '')) <> ''")}
    for order, name in enumerate(sorted(found - {n for n, *_ in DEFAULT_STATUSES}, key=str.casefold),
                                 start=len(DEFAULT_STATUSES) + 1):
        if name.casefold() in status_ids:
            continue
        bg, fg = next(colours)
        cur = conn.execute("INSERT INTO statuses (name, bg_colour, fg_colour, sort_order) VALUES (?, ?, ?, ?)",
                           (name, bg, fg, order))
        status_ids[name.casefold()] = cur.lastrowid  # type: ignore[assignment]
    for customer_id, category in conn.execute("SELECT id, category FROM customer").fetchall():
        key = " ".join((category or "").split()).casefold()
        if key:
            conn.execute("UPDATE customer SET status_id = ? WHERE id = ?", (status_ids[key], customer_id))

    # Tag categories: Region (filled later, after the user has seen a preview) and Frukt.
    conn.execute("INSERT INTO tag_categories (name, sort_order, quick_filter, role) VALUES ('Region', 1, 1, 'region')")
    fruit_cat = conn.execute(
        "INSERT INTO tag_categories (name, sort_order, quick_filter, role) VALUES ('Frukt', 2, 1, 'fruit')").lastrowid
    value_ids: dict[str, int] = {}

    def value_id(name: str) -> int:
        key = name.casefold()
        if key not in value_ids:
            value_ids[key] = conn.execute("INSERT INTO tag_values (category_id, name, sort_order) VALUES (?, ?, ?)",
                                          (fruit_cat, name, len(value_ids) + 1)).lastrowid  # type: ignore[assignment]
        return value_ids[key]

    from .models import FRUITS
    for name in FRUITS:
        value_id(name)
    for customer_id, fruit in conn.execute("SELECT id, fruit FROM customer WHERE fruit IS NOT NULL").fetchall():
        known, other = split_fruit(fruit)
        for name in [*known, *(o[:1].upper() + o[1:] for o in other)]:
            conn.execute("INSERT OR IGNORE INTO customer_tags (customer_id, tag_value_id) VALUES (?, ?)",
                         (customer_id, value_id(name)))

    conn.execute("ALTER TABLE customer DROP COLUMN category")
    conn.execute("ALTER TABLE customer DROP COLUMN fruit")


# 5 (v0.3): route planning (saved routes, travel-time cache), map source, Morell as its own fruit, and the
# Google Maps API-key map removed (only free map sources).
_V5_SQL = """
CREATE TABLE travel_cache (
  from_lat REAL NOT NULL, from_lon REAL NOT NULL,   -- rounded to 5 decimals (about 1 m)
  to_lat REAL NOT NULL, to_lon REAL NOT NULL,
  source TEXT NOT NULL,                              -- 'ors' (estimates are computed, never cached)
  seconds REAL NOT NULL,
  metres REAL NOT NULL,
  fetched_at TEXT NOT NULL,
  PRIMARY KEY (from_lat, from_lon, to_lat, to_lon, source)
) WITHOUT ROWID;
CREATE TABLE route_geometry_cache (
  key TEXT PRIMARY KEY,                              -- source + the rounded points in order
  geometry TEXT NOT NULL,                            -- JSON [[lat, lon], ...]
  fetched_at TEXT NOT NULL
);
CREATE TABLE routes (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  date TEXT NOT NULL,                                -- YYYY-MM-DD
  departure TEXT NOT NULL DEFAULT '08:00',           -- HH:MM
  visit_minutes INTEGER NOT NULL DEFAULT 45,
  start_address TEXT, start_lat REAL, start_lon REAL,
  end_mode TEXT NOT NULL DEFAULT 'start' CHECK (end_mode IN ('start', 'last', 'address')),
  end_address TEXT, end_lat REAL, end_lon REAL,
  created TEXT NOT NULL DEFAULT {now},
  updated TEXT NOT NULL DEFAULT {now}
);
CREATE TABLE route_stops (
  route_id INTEGER NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  customer_id INTEGER NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
  visit_minutes INTEGER,                             -- NULL = the route's default
  locked INTEGER NOT NULL DEFAULT 0 CHECK (locked IN (0, 1)),
  PRIMARY KEY (route_id, position)
);
CREATE INDEX idx_route_stops_customer ON route_stops(customer_id);
INSERT OR IGNORE INTO setting (key, value) VALUES ('map_source', 'kartverket_topo'), ('route_source', 'ors'),
  ('ors_api_key', ''), ('start_address', ''), ('start_lat', ''), ('start_lon', ''), ('visit_minutes', '45'),
  ('departure', '08:00'), ('google_links', 'pc');
""".replace("{now}", _NOW)


def _v5(conn: sqlite3.Connection) -> None:
    for statement in _statements(_V5_SQL):
        conn.execute(statement)
    background = conn.execute("SELECT value FROM setting WHERE key = 'map_background'").fetchone()
    if background and background[0] == "osm":
        conn.execute("UPDATE setting SET value = 'osm' WHERE key = 'map_source'")
    conn.execute("DELETE FROM setting WHERE key IN ('map_background', 'google_maps_api_key')")
    row = conn.execute("SELECT id FROM tag_categories WHERE role = 'fruit'").fetchone()
    if row:
        names = {r[0].casefold() for r in conn.execute("SELECT name FROM tag_values WHERE category_id = ?", (row[0],))}
        if "morell" not in names:
            order = conn.execute("SELECT coalesce(max(sort_order), 0) + 1 FROM tag_values WHERE category_id = ?",
                                 (row[0],)).fetchone()[0]
            conn.execute("INSERT INTO tag_values (category_id, name, sort_order) VALUES (?, 'Morell', ?)",
                         (row[0], order))


Migration = Union[str, Callable[[sqlite3.Connection], None]]

# Append only. Never edit a migration that has shipped; add a new one.
MIGRATIONS: list[Migration] = [_SCHEMA_V1, _V2_SETTINGS, _V3_FRUIT, _v4, _v5]
SCHEMA_VERSION = len(MIGRATIONS)


def _statements(sql: str) -> list[str]:
    """Split a migration script into statements (comments stay in; SQLite ignores them)."""
    out, current = [], []
    for line in sql.splitlines():
        current.append(line)
        text = "\n".join(current)
        if line.rstrip().endswith(";") and sqlite3.complete_statement(text):
            out.append(text.strip())
            current = []
    rest = "\n".join(current).strip()
    if rest:
        out.append(rest)
    return out


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect(db_file: Path | str) -> sqlite3.Connection:
    # Autocommit mode: transactions are explicit via transaction() / migrations.
    conn = sqlite3.connect(db_file, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


_savepoints = itertools.count(1)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """A transaction, or a savepoint when one is already open (so repo functions can nest)."""
    if conn.in_transaction:
        name = f"sp{next(_savepoints)}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield conn
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        conn.execute(f"RELEASE {name}")
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def schema_version(conn: sqlite3.Connection) -> int:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version "
        "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    return conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] or 0


def check_version(current: int) -> None:
    if current > SCHEMA_VERSION:
        raise RuntimeError(
            f"Databasen har skjemaversjon {current}, men programmet kjenner bare "
            f"til versjon {SCHEMA_VERSION}. Bruk en nyere versjon av programmet."
        )


def migrate(conn: sqlite3.Connection, upto: int | None = None) -> int:
    """Apply pending migrations (up to version `upto`, default all), each in its own transaction."""
    current = schema_version(conn)
    check_version(current)
    target = SCHEMA_VERSION if upto is None else upto
    for version, step in enumerate(MIGRATIONS[current:target], start=current + 1):
        conn.execute("BEGIN IMMEDIATE")
        try:
            if callable(step):
                step(conn)
            else:
                for statement in _statements(step):
                    conn.execute(statement)
            conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (?, ?)", (version, now_iso()))
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    return max(current, target)


def pending_version(db_file: Path) -> tuple[int, int] | None:
    """(current, new) schema version when an existing database needs migrating, else None."""
    if not Path(db_file).exists():
        return None
    conn = sqlite3.connect(f"file:{Path(db_file).as_posix()}?mode=ro", uri=True)
    try:
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'").fetchone()
        current = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] or 0 if has_table else 0
    finally:
        conn.close()
    if current == 0 or current >= SCHEMA_VERSION:
        return None
    return current, SCHEMA_VERSION


def open_database(db_file: Path, backups_dir: Path, keep: int) -> sqlite3.Connection:
    """Startup sequence: back up the existing DB (labelled and kept when it is about to be migrated),
    connect, migrate."""
    from . import backup

    pending = pending_version(db_file)
    label = f"{backup.UPGRADE_LABEL}{pending[1]}" if pending else ""
    backup.backup_database(db_file, backups_dir, keep, label=label)
    conn = connect(db_file)
    try:
        migrate(conn)
    except Exception:
        conn.close()
        raise
    return conn

"""Upgrading a v0.1 database (schema 3) to v0.2 (schema 4). Made-up data only."""

import sqlite3

import pytest

from kundedb import backup, db, lookups, repo

from .conftest import make_v01_db

V01_ROWS = [
    {"company": "Testgård AS, Østafjells", "category": "Medlem", "fruit": "Eple, Plomme", "postcode": "1430"},
    {"company": "Bærgård, Østafjells", "category": " medlem ", "fruit": "Kirsebær, bringebær"},
    {"company": "Fjordfrukt, R-Rogaland", "category": "Støttemedlem", "fruit": None},
    {"company": "Gammel AS", "category": "Utmeldt medlem", "fruit": ""},
    {"company": "Rådgiver SA", "category": "Rådgivningsenhet"},
    {"full_name": "Privat Person", "category": "Annet lag"},
    {"full_name": "Uten Kategori", "category": None},
]


def test_fresh_database_gets_defaults(conn):
    assert db.schema_version(conn) == db.SCHEMA_VERSION == 5
    lk = lookups.load(conn)
    assert [s.name for s in lk.statuses] == ["Medlem", "Støttemedlem", "Utmeldt medlem", "Rådgivningsenhet"]
    assert (lk.statuses[0].bg, lk.statuses[0].fg) == ("#E3F1E6", "#1F5A35")
    assert [(c.name, c.role, c.quick_filter) for c in lk.categories] == [("Region", "region", True),
                                                                          ("Frukt", "fruit", True)]
    assert [v.name for v in lk.values_in(lk.category_by_name("Frukt").id)] == ["Eple", "Pære", "Plomme", "Kirsebær",
                                                                                  "Morell"]
    assert [t.name for t in lk.contact_types] == ["Besøk", "Telefon", "E-post", "Møte", "Annet"]
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_v01_database_is_migrated(tmp_path):
    conn = make_v01_db(tmp_path / "old.db", V01_ROWS)
    assert db.schema_version(conn) == 3
    assert db.migrate(conn) == 5
    lk = lookups.load(conn)
    # Kategori -> status, matching ignores case and spaces; unknown names become new statuses
    assert [s.name for s in lk.statuses] == ["Medlem", "Støttemedlem", "Utmeldt medlem", "Rådgivningsenhet",
                                             "Annet lag"]
    by = {c.title: c for c in repo.list_customers(conn)}
    assert lk.status_name(by["Testgård AS, Østafjells"].status_id) == "Medlem"
    assert by["Bærgård, Østafjells"].status_id == by["Testgård AS, Østafjells"].status_id
    assert lk.status_name(by["Privat Person"].status_id) == "Annet lag"
    assert by["Uten Kategori"].status_id is None
    # Frukt -> tags (split, case normalised, unknown kept)
    frukt = lk.category_by_name("Frukt").id
    assert lk.tag_names(by["Testgård AS, Østafjells"].tag_ids, frukt) == ["Eple", "Plomme"]
    assert lk.tag_names(by["Bærgård, Østafjells"].tag_ids, frukt) == ["Kirsebær", "Bringebær"]
    assert by["Fjordfrukt, R-Rogaland"].tag_ids == frozenset()
    # the old columns are gone; Firma is untouched (region moving needs the user's OK)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(customer)")}
    assert not {"category", "fruit"} & columns
    assert {"status_id", "consent_mailings", "consent_date"} <= columns
    assert by["Testgård AS, Østafjells"].postcode == "1430" and not by["Gammel AS"].consent_mailings
    assert repo.get_setting(conn, "offer_region_move") == "1"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()


def test_failed_migration_rolls_back(tmp_path, monkeypatch):
    conn = make_v01_db(tmp_path / "old.db", V01_ROWS)

    def broken(c):
        db._v4(c)
        raise RuntimeError("boom")

    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS[:3], broken, *db.MIGRATIONS[4:]])
    with pytest.raises(RuntimeError):
        db.migrate(conn)
    assert db.schema_version(conn) == 3
    assert "category" in {r[1] for r in conn.execute("PRAGMA table_info(customer)")}
    assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name = 'statuses'").fetchone()[0] == 0


def test_open_database_backs_up_before_upgrade(tmp_path):
    f = tmp_path / "kundedatabase.db"
    make_v01_db(f, V01_ROWS).close()
    assert db.pending_version(f) == (3, 5)
    conn = db.open_database(f, tmp_path / "backups", keep=2)
    conn.close()
    kept = [b for b in backup.list_backups(tmp_path / "backups") if b.kept]
    assert len(kept) == 1 and kept[0].label == "for_v5"
    old = sqlite3.connect(kept[0].path)
    assert old.execute("SELECT max(version) FROM schema_version").fetchone()[0] == 3
    assert old.execute("SELECT count(*) FROM customer WHERE category IS NOT NULL").fetchone()[0] == 6
    old.close()
    # later starts make plain backups, and pruning never removes the upgrade backup
    for _ in range(4):
        db.open_database(f, tmp_path / "backups", keep=2).close()
    backups = backup.list_backups(tmp_path / "backups")
    assert len([b for b in backups if not b.kept]) == 2 and any(b.kept for b in backups)
    assert db.pending_version(f) is None


def test_newer_database_is_refused(tmp_path):
    conn = db.connect(tmp_path / "new.db")
    db.migrate(conn)
    conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (99, 'x')")
    with pytest.raises(RuntimeError, match="nyere versjon"):
        db.migrate(conn)


def test_v02_database_is_migrated_to_v03(tmp_path):
    """Schema 4 (v0.2) -> 5: route tables, map source from the old background setting, Google key removed,
    Morell added to the fruit category."""
    conn = db.connect(tmp_path / "v02.db")
    db.migrate(conn, upto=4)
    conn.execute("UPDATE setting SET value = 'osm' WHERE key = 'map_background'")
    conn.execute("UPDATE setting SET value = 'hemmelig' WHERE key = 'google_maps_api_key'")
    c = repo.save_customer(conn, __import__("kundedb.models", fromlist=["Customer"]).Customer(company="A"))
    assert db.migrate(conn) == 5
    settings = repo.get_settings(conn)
    assert settings["map_source"] == "osm" and "google_maps_api_key" not in settings
    assert "map_background" not in settings and settings["visit_minutes"] == "45" and settings["ors_api_key"] == ""
    lk = lookups.load(conn)
    assert "Morell" in [v.name for v in lk.values_in(lk.category_by_role("fruit").id)]
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"travel_cache", "route_geometry_cache", "routes", "route_stops"} <= tables
    assert repo.get_customer(conn, c.id).company == "A"
    conn.close()

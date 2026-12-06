import pytest

from kundedb import backup, db, repo
from kundedb.models import Customer


def test_backup_names_and_pruning(tmp_path):
    f = tmp_path / "k.db"
    c = db.connect(f)
    db.migrate(c)
    c.close()
    for _ in range(3):
        backup.backup_database(f, tmp_path / "b", keep=2)
    backup.backup_database(f, tmp_path / "b", keep=2, label="for_v9")
    items = backup.list_backups(tmp_path / "b")
    assert len(items) == 3 and sum(b.kept for b in items) == 1
    assert backup.parse_name(tmp_path / "kundedatabase_20261124_112744_for_import.db").label == "for_import"
    assert backup.parse_name(tmp_path / "kundedatabase_20261124_112744_1.db").label == ""
    assert "før oppgradering" in backup.parse_name(tmp_path / "kundedatabase_20261124_112744_for_v4.db").text()


def test_restore_replaces_content_and_backs_up_first(conn, tmp_path):
    db_file = tmp_path / "test.db"  # the conftest connection's file
    repo.save_customer(conn, Customer(company="Før"))
    snapshot = backup.backup_database(db_file, tmp_path / "b", keep=10, conn=conn)
    repo.save_customer(conn, Customer(company="Etter"))
    saved = backup.restore(conn, db_file, snapshot, tmp_path / "b", keep=10)
    assert [c.company for c in repo.list_customers(conn)] == ["Før"]
    assert saved is not None and "gjenoppretting" in saved.name
    # the backup of the current state still has both
    backup.restore(conn, db_file, saved, tmp_path / "b", keep=10)
    assert {c.company for c in repo.list_customers(conn)} == {"Før", "Etter"}


def test_restore_refuses_other_files(conn, tmp_path):
    bad = tmp_path / "x.db"
    bad.write_text("not a database")
    with pytest.raises(backup.RestoreError):
        backup.restore(conn, tmp_path / "test.db", bad, tmp_path / "b", keep=10)
    other = db.connect(tmp_path / "other.db")
    other.execute("CREATE TABLE t (x)")
    other.close()
    with pytest.raises(backup.RestoreError, match="ikke en database fra Kundedatabase"):
        backup.check_backup_file(tmp_path / "other.db")


def test_restore_migrates_an_old_backup(conn, tmp_path):
    from .conftest import make_v01_db

    make_v01_db(tmp_path / "old.db", [{"company": "Gammel", "category": "Medlem", "fruit": "eple"}]).close()
    backup.restore(conn, tmp_path / "test.db", tmp_path / "old.db", tmp_path / "b", keep=10)
    assert db.schema_version(conn) == db.SCHEMA_VERSION
    c = repo.list_customers(conn)[0]
    assert c.company == "Gammel" and c.status_id is not None and c.tag_ids

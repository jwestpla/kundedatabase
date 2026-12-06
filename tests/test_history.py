"""Change history (change_log) written on save, import, tag edits and delete."""

from dataclasses import replace

from kundedb import excel_io, lookups, repo
from kundedb.models import Customer

from .conftest import HEADERS, make_xlsx, tag_id


def fields(conn, cid):
    return [(c.field, c.old_value, c.new_value, c.changed_by) for c in repo.list_changes(conn, cid)]


def test_create_edit_and_no_change(conn):
    c = repo.save_customer(conn, Customer(company="A", phone="1"), user="Kari", now="2026-01-01T10:00:00")
    assert fields(conn, c.id) == [("created", None, "A", "Kari")]
    lk = lookups.load(conn)
    c = repo.save_customer(conn, replace(c, phone="2", status_id=lk.statuses[0].id, consent_mailings=True,
                                         notes="hei"), user="Ola", now="2026-01-02T10:00:00")
    assert set(fields(conn, c.id)[:4]) == {
        ("phone", "1", "2", "Ola"), ("status", None, "Medlem", "Ola"), ("consent", "Nei", "Ja", "Ola"),
        ("notes", None, "hei", "Ola")}
    before = len(repo.list_changes(conn, c.id))
    repo.save_customer(conn, replace(c), user="Ola")
    assert len(repo.list_changes(conn, c.id)) == before
    last = repo.last_change(conn, c.id)
    assert last.changed_by == "Ola" and last.changed_at == "2026-01-02T10:00:00"
    assert repo.last_changes(conn)[c.id].changed_at == "2026-01-02T10:00:00"


def test_tags_and_manual_coordinates_are_logged(conn):
    eple = tag_id(conn, "Frukt", "Eple")
    c = repo.save_customer(conn, Customer(company="A"))
    c = repo.save_customer(conn, replace(c, tag_ids=frozenset({eple}), lat=59.5, lon=10.5, geocode_source="manuell"))
    got = {(f, o, n) for f, o, n, _u in fields(conn, c.id)}
    assert ("tag", None, "Frukt: Eple") in got and ("coordinates", None, "59.500000, 10.500000") in got
    repo.set_tags(conn, c.id, [])
    assert ("tag", "Frukt: Eple", None) in {(f, o, n) for f, o, n, _u in fields(conn, c.id)}


def test_geocode_results_are_not_logged(conn):
    c = repo.save_customer(conn, Customer(company="A", address="Vegen 1"))
    repo.save_geocode(conn, c.id, c.address_key(), 59.6, 10.7, "adresse", "x")
    assert [f for f, *_ in fields(conn, c.id)] == ["created"]


def test_import_updates_are_logged(conn, tmp_path):
    c = repo.save_customer(conn, Customer(company="Testgård AS", full_name="Kari Nordmann", phone="1"))
    row = ["Testgård AS", "Ås", "Medlem", "Kari Nordmann", "", "", "", "", "", "", "2", "eple"]
    excel_io.import_customers(conn, excel_io.read_sheet(make_xlsx(tmp_path / "k.xlsx", [HEADERS, row]),
                                                        lk=lookups.load(conn)), user="Import-Kari")
    got = fields(conn, c.id)
    assert ("phone", "1", "2", "Import-Kari") in got
    assert ("status", None, "Medlem", "Import-Kari") in got
    assert ("tag", None, "Frukt: Eple", "Import-Kari") in got


def test_lookup_edits_are_logged_per_customer(conn):
    eple, epler = tag_id(conn, "Frukt", "Eple"), tag_id(conn, "Frukt", "Epler")
    a = repo.save_customer(conn, Customer(company="A", tag_ids={epler}))
    lookups.merge_values(conn, [epler], eple, user="Kari")
    assert ("tag", "Frukt: Epler", "Frukt: Eple", "Kari") in fields(conn, a.id)
    lk = lookups.load(conn)
    medlem = lk.statuses[0].id
    a = repo.save_customer(conn, replace(repo.get_customer(conn, a.id), status_id=medlem))
    lookups.delete_status(conn, medlem, lk.statuses[1].id, user="Kari")
    assert ("status", "Medlem", "Støttemedlem", "Kari") in fields(conn, a.id)

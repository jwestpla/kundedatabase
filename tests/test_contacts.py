import pytest

from kundedb import contacts, lookups, repo
from kundedb.contacts import Entry, EntryError
from kundedb.models import Customer


def test_log_newest_first_and_cascade(conn):
    c = repo.save_customer(conn, Customer(company="A"))
    besok = lookups.load(conn).contact_types[0].id
    contacts.save_entry(conn, Entry(None, c.id, "2026-01-05", besok, "Første", 1.5, "Kari"))
    e2 = contacts.save_entry(conn, Entry(None, c.id, "2026-03-01", besok, "Andre"))
    contacts.save_entry(conn, Entry(None, c.id, "2026-02-01", besok, "  "))
    got = contacts.list_entries(conn, c.id)
    assert [e.date for e in got] == ["2026-03-01", "2026-02-01", "2026-01-05"]
    assert got[1].text is None and got[2].hours == 1.5 and got[2].created_by == "Kari"
    assert len(contacts.list_entries(conn, c.id, limit=2)) == 2
    contacts.save_entry(conn, Entry(e2.id, c.id, "2026-03-02", besok, "Endret", 2))
    assert contacts.list_entries(conn, c.id)[0].text == "Endret"
    assert contacts.counts(conn) == {c.id: 3}
    repo.delete_customers(conn, [c.id])
    assert contacts.list_entries(conn, c.id) == []


def test_validation():
    with pytest.raises(EntryError):
        contacts._check(Entry(None, 1, "05.01.2026", 1))
    assert contacts.parse_hours("1,5") == 1.5 and contacts.parse_hours("") is None
    with pytest.raises(EntryError):
        contacts.parse_hours("mye")
    assert contacts.format_hours(1.5) == "1,5" and contacts.format_hours(2.0) == "2"

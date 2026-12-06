"""SQL for customers, their tags and the change history. Customers are cleaned with validation.normalize
before they are stored, and every change made through save_customer / delete_customers is written to
change_log (text snapshots: status and tag names as they were at the time).
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Iterable

from . import db, validation
from .models import COLUMNS, DATA_FIELDS, Customer, Lookups

_WRITABLE = tuple(c for c in COLUMNS if c not in ("created", "updated"))
# What the advisor can change; a save that changes none of these is not stored.
EDITABLE = (*DATA_FIELDS, "notes", "lat", "lon", "geocode_source", "status_id", "consent_mailings", "consent_date",
            "tag_ids")
# Fields written to the change history, in display order. Coordinates are one entry.
LOGGED = (*DATA_FIELDS, "status_id", "consent_mailings", "consent_date", "notes")
CREATED, DELETED, TAG, COORDINATES = "created", "deleted", "tag", "coordinates"


def _customer(row: sqlite3.Row, tag_ids: Iterable[int] = ()) -> Customer:
    values = {k: row[k] for k in row.keys()}
    values["consent_mailings"] = bool(values.get("consent_mailings"))
    return Customer(**values, tag_ids=frozenset(tag_ids))


def _tags_by_customer(conn: sqlite3.Connection, customer_id: int | None = None) -> dict[int, set[int]]:
    sql = "SELECT customer_id, tag_value_id FROM customer_tags"
    rows = conn.execute(sql + " WHERE customer_id = ?", (customer_id,)) if customer_id is not None else conn.execute(sql)
    out: dict[int, set[int]] = defaultdict(set)
    for cid, vid in rows:
        out[cid].add(vid)
    return out


def list_customers(conn: sqlite3.Connection) -> list[Customer]:
    tags = _tags_by_customer(conn)
    rows = conn.execute(
        "SELECT * FROM customer ORDER BY coalesce(company, full_name, '') COLLATE NOCASE, full_name COLLATE NOCASE, id"
    ).fetchall()
    return [_customer(r, tags.get(r["id"], ())) for r in rows]


def get_customer(conn: sqlite3.Connection, customer_id: int) -> Customer | None:
    row = conn.execute("SELECT * FROM customer WHERE id = ?", (customer_id,)).fetchone()
    return _customer(row, _tags_by_customer(conn, customer_id).get(customer_id, ())) if row else None


def count_customers(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM customer").fetchone()[0]


def same_data(a: Customer, b: Customer) -> bool:
    """Equal in everything the advisor can edit (data fields, status, consent, tags, notes, coordinates)."""
    return all(getattr(a, k) == getattr(b, k) for k in EDITABLE)


# --- Change history ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    id: int
    customer_id: int
    field: str
    old_value: str | None
    new_value: str | None
    changed_at: str
    changed_by: str | None


def _text(c: Customer, key: str, lookups: Lookups) -> str:
    value = getattr(c, key)
    if key == "status_id":
        return lookups.status_name(value)
    if key == "consent_mailings":
        return "Ja" if value else "Nei"
    return "" if value is None else str(value)


def _coord_text(c: Customer) -> str:
    return f"{c.lat:.6f}, {c.lon:.6f}" if c.has_coordinates else ""


def diff(old: Customer, new: Customer, lookups: Lookups) -> list[tuple[str, str, str]]:
    """(field, old text, new text) for every logged change between two versions of a customer."""
    out = []
    for key in LOGGED:
        a, b = _text(old, key, lookups), _text(new, key, lookups)
        if a != b:
            out.append(("status" if key == "status_id" else "consent" if key == "consent_mailings" else key, a, b))
    if _coord_text(old) != _coord_text(new) and new.geocode_source in ("manuell", None):
        out.append((COORDINATES, _coord_text(old), _coord_text(new)))
    for vid in sorted(old.tag_ids - new.tag_ids, key=lookups.tag_label):
        out.append((TAG, lookups.tag_label(vid), ""))
    for vid in sorted(new.tag_ids - old.tag_ids, key=lookups.tag_label):
        out.append((TAG, "", lookups.tag_label(vid)))
    return out


def log_change(conn: sqlite3.Connection, customer_id: int, field: str, old: str | None, new: str | None,
               user: str, when: str) -> None:
    conn.execute("INSERT INTO change_log (customer_id, field, old_value, new_value, changed_at, changed_by) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (customer_id, field, old or None, new or None, when, user or None))


def list_changes(conn: sqlite3.Connection, customer_id: int) -> list[Change]:
    """Newest first."""
    rows = conn.execute("SELECT * FROM change_log WHERE customer_id = ? ORDER BY changed_at DESC, id DESC",
                        (customer_id,))
    return [Change(**dict(r)) for r in rows]


def last_changes(conn: sqlite3.Connection) -> dict[int, Change]:
    """The newest change per customer."""
    rows = conn.execute(
        "SELECT * FROM change_log WHERE id IN (SELECT max(id) FROM change_log GROUP BY customer_id)")
    return {r["customer_id"]: Change(**dict(r)) for r in rows}


def last_change(conn: sqlite3.Connection, customer_id: int) -> Change | None:
    row = conn.execute("SELECT * FROM change_log WHERE customer_id = ? ORDER BY changed_at DESC, id DESC LIMIT 1",
                       (customer_id,)).fetchone()
    return Change(**dict(row)) if row else None


# --- Customers --------------------------------------------------------------------------------------


def load_lookups(conn: sqlite3.Connection) -> Lookups:
    from . import lookups

    return lookups.load(conn)


def _write_tags(conn: sqlite3.Connection, customer_id: int, old: frozenset[int], new: frozenset[int]) -> None:
    for vid in old - new:
        conn.execute("DELETE FROM customer_tags WHERE customer_id = ? AND tag_value_id = ?", (customer_id, vid))
    for vid in new - old:
        conn.execute("INSERT OR IGNORE INTO customer_tags (customer_id, tag_value_id) VALUES (?, ?)",
                     (customer_id, vid))


def _row_values(c: Customer) -> list:
    return [int(c.consent_mailings) if k == "consent_mailings" else getattr(c, k) for k in _WRITABLE]


def save_customer(conn: sqlite3.Connection, c: Customer, now: str | None = None, user: str = "",
                  lookups: Lookups | None = None) -> Customer:
    """Insert (id None) or update a customer with its tags, write the change history, and return the
    stored record.

    When an address field changes, coordinates that were looked up automatically are cleared so the
    customer is looked up again; coordinates entered by hand ('manuell') are kept. Coordinates the
    caller changed in the same save are kept as given.
    """
    now = now or db.now_iso()
    c = validation.normalize(c)
    with db.transaction(conn):
        if c.id is None:
            values = _row_values(c)
            cur = conn.execute(
                f"INSERT INTO customer ({', '.join(_WRITABLE)}, created, updated) "
                f"VALUES ({', '.join('?' * len(_WRITABLE))}, ?, ?)",
                (*values, now, now),
            )
            new_id = cur.lastrowid
            _write_tags(conn, new_id, frozenset(), c.tag_ids)  # type: ignore[arg-type]
            log_change(conn, new_id, CREATED, None, c.display_name, user, now)  # type: ignore[arg-type]
            return get_customer(conn, new_id)  # type: ignore[arg-type, return-value]

        old = get_customer(conn, c.id)
        if old is None:
            raise LookupError(f"Kunde {c.id} finnes ikke lenger.")
        if old.address_key() != c.address_key():
            untouched = (c.lat, c.lon, c.geocode_source) == (old.lat, old.lon, old.geocode_source)
            if untouched and c.geocode_source != "manuell":
                c = replace(c, lat=None, lon=None, geocode_source=None, geocode_date=None, geocode_note=None)
        if same_data(old, c) and (c.geocode_date, c.geocode_note) == (old.geocode_date, old.geocode_note):
            return old
        lookups = lookups or load_lookups(conn)
        for field, a, b in diff(old, c, lookups):
            log_change(conn, c.id, field, a, b, user, now)
        if same_data(old, c):  # only the lookup note/date changed: not an edit
            now = old.updated or now
        assignments = ", ".join(f"{k} = ?" for k in _WRITABLE)
        conn.execute(f"UPDATE customer SET {assignments}, updated = ? WHERE id = ?",
                     (*_row_values(c), now, c.id))
        _write_tags(conn, c.id, old.tag_ids, c.tag_ids)
        return get_customer(conn, c.id)  # type: ignore[return-value]


def save_geocode(conn: sqlite3.Connection, customer_id: int, address_key: tuple[str, ...],
                 lat: float | None, lon: float | None, source: str | None, note: str,
                 when: str | None = None, replace_manual: bool = False) -> bool:
    """Store a lookup result (lat/lon None = not found). Does not touch `updated` or the change history.

    Not stored (returns False) when the customer was deleted or its address changed while the lookup ran,
    when it has manual coordinates (unless `replace_manual`), and when nothing was found but the customer
    already has coordinates (they are kept).
    """
    current = get_customer(conn, customer_id)
    if current is None or current.address_key() != address_key:
        return False
    if current.geocode_source == "manuell" and not replace_manual:
        return False
    if lat is None and current.has_coordinates:
        return False
    conn.execute(
        "UPDATE customer SET lat = ?, lon = ?, geocode_source = ?, geocode_date = ?, geocode_note = ? WHERE id = ?",
        (lat, lon, source if lat is not None else None, when or db.now_iso(), note, customer_id),
    )
    return True


def set_tags(conn: sqlite3.Connection, customer_id: int, tag_ids: Iterable[int], user: str = "",
             now: str | None = None) -> Customer:
    c = get_customer(conn, customer_id)
    if c is None:
        raise LookupError(f"Kunde {customer_id} finnes ikke lenger.")
    return save_customer(conn, replace(c, tag_ids=frozenset(tag_ids)), now=now, user=user)


def delete_customers(conn: sqlite3.Connection, ids: Iterable[int], user: str = "", erase_history: bool = False,
                     now: str | None = None) -> int:
    """Delete customers with their tags and contact log.

    The change history is kept, with a 'deleted' entry naming the customer; with `erase_history` (GDPR) the
    customer's history is removed too and nothing that identifies the customer is left.
    """
    now = now or db.now_iso()
    count = 0
    with db.transaction(conn):
        for i in list(ids):
            c = get_customer(conn, i)
            if c is None:
                continue
            conn.execute("DELETE FROM customer WHERE id = ?", (i,))
            if erase_history:
                conn.execute("DELETE FROM change_log WHERE customer_id = ?", (i,))
            else:
                log_change(conn, i, DELETED, c.display_name, None, user, now)
            count += 1
    return count


def delete_all(conn: sqlite3.Connection, user: str = "", now: str | None = None) -> int:
    """Only used inside an import transaction ('Erstatt alle'). The history is kept."""
    ids = [r[0] for r in conn.execute("SELECT id FROM customer")]
    return delete_customers(conn, ids, user=user, now=now)


# --- Settings ---------------------------------------------------------------------------------------


def get_settings(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["key"]: r["value"] or "" for r in conn.execute("SELECT key, value FROM setting")}


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
    return (row[0] or default) if row else default


def save_settings(conn: sqlite3.Connection, values: dict[str, str]) -> None:
    with db.transaction(conn):
        for key, value in values.items():
            conn.execute("INSERT INTO setting (key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

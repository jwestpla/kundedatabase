"""The contact log: visits, calls, e-mails and meetings per customer."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import db


@dataclass(frozen=True)
class Entry:
    id: int | None
    customer_id: int
    date: str          # YYYY-MM-DD
    type_id: int
    text: str | None = None
    hours: float | None = None
    created_by: str | None = None
    created_at: str | None = None


class EntryError(Exception):
    """Invalid entry; the message is Norwegian, for the user."""


def list_entries(conn: sqlite3.Connection, customer_id: int, limit: int | None = None) -> list[Entry]:
    """Newest first."""
    sql = "SELECT * FROM contact_log WHERE customer_id = ? ORDER BY date DESC, id DESC"
    params: tuple = (customer_id,)
    if limit is not None:
        sql += " LIMIT ?"
        params += (limit,)
    return [Entry(**dict(r)) for r in conn.execute(sql, params)]


def counts(conn: sqlite3.Connection) -> dict[int, int]:
    return {r[0]: r[1] for r in conn.execute("SELECT customer_id, COUNT(*) FROM contact_log GROUP BY customer_id")}


def _check(e: Entry) -> None:
    from .validation import parse_date

    if parse_date(e.date) != e.date:
        raise EntryError("Datoen må være en gyldig dato (dd.mm.åååå).")
    if e.hours is not None and not (0 <= e.hours <= 1000):
        raise EntryError("Timer må være et tall fra 0 og oppover.")


def save_entry(conn: sqlite3.Connection, e: Entry) -> Entry:
    """Insert (id None) or update an entry."""
    _check(e)
    text = (e.text or "").strip() or None
    with db.transaction(conn):
        if e.id is None:
            new_id = conn.execute(
                "INSERT INTO contact_log (customer_id, date, type_id, text, hours, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (e.customer_id, e.date, e.type_id, text, e.hours, e.created_by or None, db.now_iso())).lastrowid
        else:
            conn.execute("UPDATE contact_log SET date = ?, type_id = ?, text = ?, hours = ? WHERE id = ?",
                         (e.date, e.type_id, text, e.hours, e.id))
            new_id = e.id
    row = conn.execute("SELECT * FROM contact_log WHERE id = ?", (new_id,)).fetchone()
    return Entry(**dict(row))


def delete_entry(conn: sqlite3.Connection, entry_id: int) -> None:
    with db.transaction(conn):
        conn.execute("DELETE FROM contact_log WHERE id = ?", (entry_id,))


def parse_hours(text: str | None) -> float | None:
    """'1,5' -> 1.5; '' -> None. Raises EntryError."""
    text = (text or "").strip().replace(",", ".")
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        raise EntryError(f"«{text}» er ikke et tall (timer, f.eks. 1,5).") from None
    if value < 0:
        raise EntryError("Timer kan ikke være negativt.")
    return value


def format_hours(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:g}".replace(".", ",")

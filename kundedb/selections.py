"""Saved selections ("Lagre utvalg"), stored in the database as JSON that refers to statuses and tags by id."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import db
from .filters import Selection, legacy_selection, load_legacy_filters, tag_category
from .models import Lookups


@dataclass(frozen=True)
class Saved:
    id: int
    name: str
    selection: Selection


class SelectionError(Exception):
    """The message is Norwegian, for the user."""


def list_saved(conn: sqlite3.Connection) -> list[Saved]:
    out = []
    for r in conn.execute("SELECT id, name, spec FROM saved_selections"):
        try:
            data = json.loads(r["spec"])
        except ValueError:
            data = {}
        out.append(Saved(r["id"], r["name"], Selection.from_dict(data if isinstance(data, dict) else {})))
    return sorted(out, key=lambda s: s.name.casefold())


def find(conn: sqlite3.Connection, name: str) -> Saved | None:
    key = " ".join(name.split()).casefold()
    return next((s for s in list_saved(conn) if s.name.casefold() == key), None)


def save(conn: sqlite3.Connection, name: str, selection: Selection, replace: bool = False) -> int:
    """Store under `name`. An existing name raises SelectionError unless `replace`."""
    name = " ".join(name.split())
    if not name:
        raise SelectionError("Utvalget må ha et navn.")
    spec = json.dumps(selection.to_dict(), ensure_ascii=False)
    existing = find(conn, name)
    with db.transaction(conn):
        if existing:
            if not replace:
                raise SelectionError(f"Det finnes allerede et utvalg som heter «{existing.name}».")
            conn.execute("UPDATE saved_selections SET name = ?, spec = ?, updated = ? WHERE id = ?",
                         (name, spec, db.now_iso(), existing.id))
            return existing.id
        return conn.execute("INSERT INTO saved_selections (name, spec) VALUES (?, ?)",
                            (name, spec)).lastrowid  # type: ignore[return-value]


def rename(conn: sqlite3.Connection, selection_id: int, name: str) -> None:
    name = " ".join(name.split())
    if not name:
        raise SelectionError("Utvalget må ha et navn.")
    other = find(conn, name)
    if other and other.id != selection_id:
        raise SelectionError(f"Det finnes allerede et utvalg som heter «{other.name}».")
    with db.transaction(conn):
        conn.execute("UPDATE saved_selections SET name = ?, updated = ? WHERE id = ?",
                     (name, db.now_iso(), selection_id))


def delete(conn: sqlite3.Connection, selection_id: int) -> None:
    with db.transaction(conn):
        conn.execute("DELETE FROM saved_selections WHERE id = ?", (selection_id,))


def replace_tag_ids(conn: sqlite3.Connection, mapping: dict[int, int]) -> int:
    """After merging tags: point criteria at the kept value. Returns the number of selections changed."""
    changed = 0
    for s in list_saved(conn):
        dirty = False
        for c in (*s.selection.quick, *s.selection.advanced.criteria):
            if tag_category(c.field) is not None and any(i in mapping for i in c.ids):
                c.ids = list(dict.fromkeys(mapping.get(i, i) for i in c.ids))
                dirty = True
        if dirty:
            conn.execute("UPDATE saved_selections SET spec = ? WHERE id = ?",
                         (json.dumps(s.selection.to_dict(), ensure_ascii=False), s.id))
            changed += 1
    return changed


def import_legacy_file(conn: sqlite3.Connection, path: Path, lk: Lookups) -> tuple[int, list[str]]:
    """Move v0.1 named filters (utvalg.json) into the database once; the file is renamed afterwards.
    Returns (number imported, notes about criteria that could not be converted)."""
    filters = load_legacy_filters(path)
    if not filters:
        return 0, []
    notes: list[str] = []
    count = 0
    for name, data in filters.items():
        selection, dropped = legacy_selection(data, lk)
        notes += [f"{name}: {d}" for d in dropped]
        if find(conn, name) is None:
            save(conn, name, selection)
            count += 1
    try:
        Path(path).replace(Path(path).with_suffix(".json.flyttet"))
    except OSError:
        pass
    return count, notes

"""Statuses, tag categories, tag values and contact types: loading and editing.

Names are unique ignoring case (within a category for tag values). Errors meant for the user are raised as
LookupEditError with a Norwegian message.
"""

from __future__ import annotations

import sqlite3
from collections import Counter

from . import db
from .models import ContactType, Lookups, Status, TagCategory, TagValue

NEUTRAL_STATUS_COLOURS = ("#ECEDEB", "#4E5752")


class LookupEditError(Exception):
    """A rename/add/delete that can't be done; the message is Norwegian, for the user."""


def _clean(name: str | None) -> str:
    return " ".join((name or "").split())


def _find(conn: sqlite3.Connection, sql: str, params: tuple, name: str, exclude: int | None = None) -> int | None:
    """Id of the row (id, name) from `sql` whose name equals `name` ignoring case (also æøå, which SQLite's
    NOCASE doesn't fold), other than `exclude`."""
    key = name.casefold()
    return next((r[0] for r in conn.execute(sql, params) if r[1].casefold() == key and r[0] != exclude), None)


def _status_id(conn, name, exclude=None):
    return _find(conn, "SELECT id, name FROM statuses", (), name, exclude)


def _category_id(conn, name, exclude=None):
    return _find(conn, "SELECT id, name FROM tag_categories", (), name, exclude)


def _value_id(conn, category_id, name, exclude=None):
    return _find(conn, "SELECT id, name FROM tag_values WHERE category_id = ?", (category_id,), name, exclude)


def load(conn: sqlite3.Connection) -> Lookups:
    statuses = [Status(r["id"], r["name"], r["bg_colour"], r["fg_colour"], r["sort_order"])
                for r in conn.execute("SELECT * FROM statuses")]
    categories = [TagCategory(r["id"], r["name"], r["sort_order"], bool(r["quick_filter"]), r["role"])
                  for r in conn.execute("SELECT * FROM tag_categories")]
    values = [TagValue(r["id"], r["category_id"], r["name"], r["sort_order"])
              for r in conn.execute("SELECT * FROM tag_values")]
    types = [ContactType(r["id"], r["name"], r["sort_order"]) for r in conn.execute("SELECT * FROM contact_types")]
    return Lookups(statuses, categories, values, types)


# --- Statuses ---------------------------------------------------------------------------------------


def status_usage(conn: sqlite3.Connection) -> Counter[int | None]:
    """Customers per status id (None = no status)."""
    return Counter({r[0]: r[1] for r in conn.execute("SELECT status_id, COUNT(*) FROM customer GROUP BY status_id")})


def add_status(conn: sqlite3.Connection, name: str, bg: str = NEUTRAL_STATUS_COLOURS[0],
               fg: str = NEUTRAL_STATUS_COLOURS[1]) -> int:
    name = _clean(name)
    if not name:
        raise LookupEditError("Statusen må ha et navn.")
    if _status_id(conn, name) is not None:
        raise LookupEditError(f"Statusen «{name}» finnes allerede.")
    order = conn.execute("SELECT coalesce(max(sort_order), 0) + 1 FROM statuses").fetchone()[0]
    return conn.execute("INSERT INTO statuses (name, bg_colour, fg_colour, sort_order) VALUES (?, ?, ?, ?)",
                        (name, bg, fg, order)).lastrowid  # type: ignore[return-value]


def update_status(conn: sqlite3.Connection, status_id: int, name: str, bg: str, fg: str) -> None:
    name = _clean(name)
    if not name:
        raise LookupEditError("Statusen må ha et navn.")
    if _status_id(conn, name, status_id) is not None:
        raise LookupEditError(f"Statusen «{name}» finnes allerede.")
    conn.execute("UPDATE statuses SET name = ?, bg_colour = ?, fg_colour = ? WHERE id = ?", (name, bg, fg, status_id))


def move_status(conn: sqlite3.Connection, status_id: int, step: int) -> None:
    """Move a status up (-1) or down (+1) in the list."""
    ids = [r[0] for r in conn.execute("SELECT id FROM statuses ORDER BY sort_order, name")]
    i = ids.index(status_id)
    j = i + step
    if not 0 <= j < len(ids):
        return
    ids[i], ids[j] = ids[j], ids[i]
    with db.transaction(conn):
        for order, sid in enumerate(ids, start=1):
            conn.execute("UPDATE statuses SET sort_order = ? WHERE id = ?", (order, sid))


def delete_status(conn: sqlite3.Connection, status_id: int, move_to: int | None, user: str = "") -> int:
    """Delete a status; its customers get `move_to` (None = no status), logged in their history.
    Returns the number of customers moved."""
    from . import repo

    with db.transaction(conn):
        ids = [r[0] for r in conn.execute("SELECT id FROM customer WHERE status_id = ?", (status_id,))]
        lk = load(conn)
        now = db.now_iso()
        for cid in ids:
            repo.log_change(conn, cid, "status", lk.status_name(status_id), lk.status_name(move_to), user, now)
        conn.execute("UPDATE customer SET status_id = ?, updated = ? WHERE status_id = ?", (move_to, now, status_id))
        conn.execute("DELETE FROM statuses WHERE id = ?", (status_id,))
    return len(ids)


def get_or_add_status(conn: sqlite3.Connection, name: str) -> tuple[int, bool]:
    """(id, created) for a status name (import of an unknown Kategori)."""
    name = _clean(name)
    found = _status_id(conn, name)
    if found is not None:
        return found, False
    return add_status(conn, name), True


# --- Tags -------------------------------------------------------------------------------------------


def tag_usage(conn: sqlite3.Connection) -> Counter[int]:
    """Customers per tag value id."""
    return Counter({r[0]: r[1] for r in conn.execute(
        "SELECT tag_value_id, COUNT(*) FROM customer_tags GROUP BY tag_value_id")})


def add_category(conn: sqlite3.Connection, name: str, quick_filter: bool = False) -> int:
    name = _clean(name)
    if not name:
        raise LookupEditError("Kategorien må ha et navn.")
    if _category_id(conn, name) is not None:
        raise LookupEditError(f"Kategorien «{name}» finnes allerede.")
    order = conn.execute("SELECT coalesce(max(sort_order), 0) + 1 FROM tag_categories").fetchone()[0]
    return conn.execute("INSERT INTO tag_categories (name, sort_order, quick_filter) VALUES (?, ?, ?)",
                        (name, order, int(quick_filter))).lastrowid  # type: ignore[return-value]


def update_category(conn: sqlite3.Connection, category_id: int, name: str, quick_filter: bool) -> None:
    name = _clean(name)
    if not name:
        raise LookupEditError("Kategorien må ha et navn.")
    if _category_id(conn, name, category_id) is not None:
        raise LookupEditError(f"Kategorien «{name}» finnes allerede.")
    conn.execute("UPDATE tag_categories SET name = ?, quick_filter = ? WHERE id = ?",
                 (name, int(quick_filter), category_id))


def delete_category(conn: sqlite3.Connection, category_id: int, user: str = "") -> int:
    """Delete a category with all its values (removed from customers, logged). Returns customers affected."""
    with db.transaction(conn):
        ids = [r[0] for r in conn.execute("SELECT id FROM tag_values WHERE category_id = ?", (category_id,))]
        affected: set[int] = set()
        for vid in ids:
            affected |= _remove_value(conn, vid, user)
        conn.execute("DELETE FROM tag_categories WHERE id = ?", (category_id,))
    return len(affected)


def add_value(conn: sqlite3.Connection, category_id: int, name: str) -> int:
    name = _clean(name)
    if not name:
        raise LookupEditError("Taggen må ha et navn.")
    if _value_id(conn, category_id, name) is not None:
        raise LookupEditError(f"Taggen «{name}» finnes allerede i kategorien.")
    order = conn.execute("SELECT coalesce(max(sort_order), 0) + 1 FROM tag_values WHERE category_id = ?",
                         (category_id,)).fetchone()[0]
    return conn.execute("INSERT INTO tag_values (category_id, name, sort_order) VALUES (?, ?, ?)",
                        (category_id, name, order)).lastrowid  # type: ignore[return-value]


def get_or_add_value(conn: sqlite3.Connection, category_id: int, name: str) -> tuple[int, bool]:
    """(id, created) for a value name in a category, ignoring case."""
    name = _clean(name)
    found = _value_id(conn, category_id, name)
    if found is not None:
        return found, False
    return add_value(conn, category_id, name), True


def rename_value(conn: sqlite3.Connection, value_id: int, name: str) -> None:
    """Rename a tag value. Saved selections refer to it by id and keep working. A name that already exists in
    the category raises LookupEditError (merge instead)."""
    name = _clean(name)
    if not name:
        raise LookupEditError("Taggen må ha et navn.")
    cat = conn.execute("SELECT category_id FROM tag_values WHERE id = ?", (value_id,)).fetchone()
    if cat is None:
        raise LookupEditError("Taggen finnes ikke lenger.")
    if _value_id(conn, cat[0], name, value_id) is not None:
        raise LookupEditError(f"Taggen «{name}» finnes allerede i kategorien. Bruk «Slå sammen» i stedet.")
    conn.execute("UPDATE tag_values SET name = ? WHERE id = ?", (name, value_id))


def merge_values(conn: sqlite3.Connection, source_ids: list[int], target_id: int, user: str = "") -> int:
    """Move customers of the source values to the target value, then delete the sources. Saved selections that
    referred to a source now refer to the target. Logged per customer. Returns customers changed."""
    from . import repo, selections

    sources = [s for s in source_ids if s != target_id]
    if not sources:
        return 0
    with db.transaction(conn):
        lk = load(conn)
        if any(lk.category_of(s) != lk.category_of(target_id) for s in sources):
            raise LookupEditError("Bare tagger i samme kategori kan slås sammen.")
        now = db.now_iso()
        changed: set[int] = set()
        for s in sources:
            for (cid,) in conn.execute("SELECT customer_id FROM customer_tags WHERE tag_value_id = ?", (s,)).fetchall():
                has_target = conn.execute("SELECT 1 FROM customer_tags WHERE customer_id = ? AND tag_value_id = ?",
                                          (cid, target_id)).fetchone()
                repo.log_change(conn, cid, repo.TAG, lk.tag_label(s), "" if has_target else lk.tag_label(target_id),
                                user, now)
                conn.execute("INSERT OR IGNORE INTO customer_tags (customer_id, tag_value_id) VALUES (?, ?)",
                             (cid, target_id))
                changed.add(cid)
            conn.execute("DELETE FROM tag_values WHERE id = ?", (s,))
        selections.replace_tag_ids(conn, {s: target_id for s in sources})
    return len(changed)


def _remove_value(conn: sqlite3.Connection, value_id: int, user: str) -> set[int]:
    from . import repo

    lk = load(conn)
    now = db.now_iso()
    ids = {r[0] for r in conn.execute("SELECT customer_id FROM customer_tags WHERE tag_value_id = ?", (value_id,))}
    for cid in ids:
        repo.log_change(conn, cid, repo.TAG, lk.tag_label(value_id), "", user, now)
    conn.execute("DELETE FROM tag_values WHERE id = ?", (value_id,))
    return ids


def delete_value(conn: sqlite3.Connection, value_id: int, user: str = "") -> int:
    """Delete a tag value (removed from its customers, logged). Returns customers affected."""
    with db.transaction(conn):
        return len(_remove_value(conn, value_id, user))


# --- Contact types ----------------------------------------------------------------------------------


def contact_types(conn: sqlite3.Connection) -> list[ContactType]:
    return load(conn).contact_types


def ensure_role_category(conn: sqlite3.Connection, role: str, name: str) -> int:
    """The id of the category with this role; created (named `name`, or `name (2)` if taken) when missing."""
    row = conn.execute("SELECT id FROM tag_categories WHERE role = ?", (role,)).fetchone()
    if row:
        return row[0]
    candidate, n = name, 2
    while _category_id(conn, candidate) is not None:
        candidate, n = f"{name} ({n})", n + 1
    order = conn.execute("SELECT coalesce(max(sort_order), 0) + 1 FROM tag_categories").fetchone()[0]
    return conn.execute("INSERT INTO tag_categories (name, sort_order, quick_filter, role) VALUES (?, ?, 1, ?)",
                        (candidate, order, role)).lastrowid  # type: ignore[return-value]

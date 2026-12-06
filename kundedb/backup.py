"""Backups of the database: at startup, on request, before an upgrade and before a restore.

Copies are made with SQLite's online backup API, so they are consistent even while the app has the
database open. Plain backups are pruned to the newest `keep`; backups taken before a schema upgrade
(label 'for_v<N>') are never pruned.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

BACKUP_PREFIX = "kundedatabase_"
UPGRADE_LABEL = "for_v"
RESTORE_LABEL = "for_gjenoppretting"


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    when: datetime | None
    label: str

    @property
    def kept(self) -> bool:
        """Not pruned (taken before a schema upgrade)."""
        return self.label.startswith(UPGRADE_LABEL)

    def text(self) -> str:
        when = f"{self.when:%d.%m.%Y %H:%M:%S}" if self.when else self.path.name
        extra = {RESTORE_LABEL: "før gjenoppretting", "for_import": "før import", "manuell": "tatt manuelt"}.get(
            self.label, f"før oppgradering til skjema {self.label[len(UPGRADE_LABEL):]}" if self.kept else self.label)
        return f"{when}" + (f" ({extra})" if extra else "")


def parse_name(path: Path) -> BackupInfo:
    """'kundedatabase_20261206_115019_for_v4.db' -> time and label."""
    stem = path.stem[len(BACKUP_PREFIX):] if path.stem.startswith(BACKUP_PREFIX) else path.stem
    parts = stem.split("_", 2)
    when = None
    label = ""
    if len(parts) >= 2:
        try:
            when = datetime.strptime(f"{parts[0]}_{parts[1]}", "%Y%m%d_%H%M%S")
            label = parts[2] if len(parts) > 2 else ""
        except ValueError:
            label = stem
    # "_1", "_2" are added when two backups get the same second
    if label.rsplit("_", 1)[-1].isdigit():
        label = label.rsplit("_", 1)[0] if "_" in label else ""
    return BackupInfo(path, when, label)


def list_backups(backups_dir: Path) -> list[BackupInfo]:
    """Newest first."""
    if not backups_dir.exists():
        return []
    return sorted((parse_name(p) for p in backups_dir.glob(f"{BACKUP_PREFIX}*.db")),
                  key=lambda b: (b.when or datetime.min, b.path.name), reverse=True)


def backup_database(db_file: Path, backups_dir: Path, keep: int, label: str = "",
                    conn: sqlite3.Connection | None = None) -> Path | None:
    """Copy the database to backups_dir with a timestamped name and prune old plain copies.

    `conn` (optional): copy from this open connection. Returns the backup path, or None if there is no
    database yet.
    """
    if conn is None and not Path(db_file).exists():
        return None
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f"_{label}" if label else ""
    target = backups_dir / f"{BACKUP_PREFIX}{stamp}{suffix}.db"
    n = 1
    while target.exists():
        target = backups_dir / f"{BACKUP_PREFIX}{stamp}{suffix}_{n}.db"
        n += 1
    src = conn if conn is not None else sqlite3.connect(db_file)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        if conn is None:
            src.close()
    prune_backups(backups_dir, keep)
    return target


def prune_backups(backups_dir: Path, keep: int) -> None:
    """Keep the newest `keep` backups; backups taken before an upgrade are never removed."""
    plain = [b for b in list_backups(backups_dir) if not b.kept]
    for old in plain[keep:]:
        old.path.unlink(missing_ok=True)


class RestoreError(Exception):
    """The chosen file can't be restored; the message is Norwegian, for the user."""


def check_backup_file(path: Path) -> int:
    """Schema version of a backup file. Raises RestoreError if it isn't a Kundedatabase database."""
    from . import db

    try:
        conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise RestoreError(f"Filen kan ikke åpnes: {exc}") from exc
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not {"customer", "schema_version"} <= tables:
            raise RestoreError("Filen er ikke en database fra Kundedatabase.")
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RestoreError("Filen er skadet (integritetssjekken feilet).")
        version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] or 0
    except sqlite3.DatabaseError as exc:
        raise RestoreError(f"Filen er ikke en gyldig database: {exc}") from exc
    finally:
        conn.close()
    try:
        db.check_version(version)
    except RuntimeError as exc:
        raise RestoreError(str(exc)) from exc
    return version


def restore(conn: sqlite3.Connection, db_file: Path, backup_file: Path, backups_dir: Path, keep: int) -> Path | None:
    """Replace the open database's content with a backup, after backing up the current content.

    The open connection stays usable; an older backup is migrated to the current schema. Returns the
    backup of the current database.
    """
    from . import db

    check_backup_file(backup_file)
    saved = backup_database(db_file, backups_dir, keep, label=RESTORE_LABEL, conn=conn)
    src = sqlite3.connect(f"file:{Path(backup_file).as_posix()}?mode=ro", uri=True)
    try:
        src.backup(conn)
    finally:
        src.close()
    conn.execute("PRAGMA foreign_keys = ON")
    db.migrate(conn)
    return saved

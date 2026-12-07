"""Kommune names from kommunenr, using the bundled kundedb/data/kommuner.csv (made by
tools/make_kommuner_csv.py). Old numbers (since 2018) are mapped to today's municipality, so customers with a
pre-reform kommunenr still get the right kommune. Pure; the file is read once.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent / "data" / "kommuner.csv"


@dataclass(frozen=True)
class Kommune:
    nr: str      # today's kommunenr
    name: str
    fylke: str
    label: str   # name, with the county when two municipalities share the name ("Våler (Østfold)")


@lru_cache(maxsize=1)
def _load() -> tuple[dict[str, Kommune], dict[str, str]]:
    current: dict[str, tuple[str, str]] = {}
    old: dict[str, str] = {}
    with DATA_FILE.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter=";"):
            nr, now = row["kommunenr"], row["gjeldende_nr"]
            if nr == now:
                current[nr] = (row["navn"], row["fylke"])
            else:
                old[nr] = now
    counts: dict[str, int] = {}
    for name, _f in current.values():
        counts[name] = counts.get(name, 0) + 1
    kommuner = {nr: Kommune(nr, name, fylke, f"{name} ({fylke})" if counts[name] > 1 else name)
                for nr, (name, fylke) in current.items()}
    return kommuner, old


def lookup(kommunenr: str | None) -> Kommune | None:
    """Today's municipality for a kommunenr (old numbers included); None when unknown or empty."""
    nr = (kommunenr or "").strip()
    if nr.isdigit() and len(nr) < 4:
        nr = nr.zfill(4)
    kommuner, old = _load()
    return kommuner.get(nr) or kommuner.get(old.get(nr, ""))


def name(kommunenr: str | None) -> str:
    k = lookup(kommunenr)
    return k.label if k else ""


def all_kommuner() -> list[Kommune]:
    return sorted(_load()[0].values(), key=lambda k: k.label.casefold())


def by_label(label: str) -> Kommune | None:
    key = label.strip().casefold()
    return next((k for k in _load()[0].values() if k.label.casefold() == key), None)

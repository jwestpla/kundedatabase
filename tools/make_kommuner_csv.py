"""Build kundedb/data/kommuner.csv: today's municipalities, plus older numbers (since 2018) mapped to today's.

    .venv/bin/python tools/make_kommuner_csv.py

Sources (public, no key): Kartverket kommuneinfo API (current kommuner and fylker) and SSB Klass 131 code
changes. Run again after a municipal reform. The app itself never goes online for this.

Columns: kommunenr;navn;fylke;gjeldende_nr  (gjeldende_nr = kommunenr for today's municipalities; for an old
number, today's number when the old one went into exactly one municipality).
"""

from __future__ import annotations

import csv
import json
import sys
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "kundedb" / "data" / "kommuner.csv"
KOMMUNER = "https://api.kartverket.no/kommuneinfo/v1/kommuner"
FYLKER = "https://api.kartverket.no/kommuneinfo/v1/fylker"
CHANGES = "https://data.ssb.no/api/klass/v1/classifications/131/changes?from=2018-01-01&to={to}"


def get(url: str):
    import ssl

    import certifi

    context = ssl.create_default_context(cafile=certifi.where())
    with urlopen(Request(url, headers={"Accept": "application/json", "User-Agent": "Kundedatabase-build"}),
                 timeout=30, context=context) as r:
        return json.load(r)


def main() -> int:
    kommuner = get(KOMMUNER)
    fylker = {f["fylkesnummer"]: f["fylkesnavn"] for f in get(FYLKER)}
    current = {k["kommunenummer"]: k["kommunenavnNorsk"] for k in kommuner}
    changes = get(CHANGES.format(to=date.today().isoformat())).get("codeChanges", [])
    successors: dict[str, set[str]] = {}
    for ch in changes:
        if ch["oldCode"] != ch["newCode"]:
            successors.setdefault(ch["oldCode"], set()).add(ch["newCode"])

    def resolve(code: str, seen: frozenset = frozenset()) -> set[str]:
        if code in current and code not in successors:
            return {code}
        out: set[str] = set()
        for nxt in successors.get(code, ()):
            if nxt not in seen:
                out |= resolve(nxt, seen | {code})
        return out or ({code} if code in current else set())

    rows = [(n, name, fylker.get(n[:2], ""), n) for n, name in current.items()]
    old_names = {ch["oldCode"]: ch["oldName"].split(" - ")[0] for ch in changes}
    for old in sorted(set(successors) - set(current)):
        target = resolve(old)
        if len(target) == 1:
            new = next(iter(target))
            rows.append((old, old_names.get(old, current[new]), fylker.get(new[:2], ""), new))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["kommunenr", "navn", "fylke", "gjeldende_nr"])
        for row in sorted(rows):
            w.writerow(row)
    print(f"Skrev {OUT}: {len(current)} kommuner + {len(rows) - len(current)} eldre nummer")
    return 0


if __name__ == "__main__":
    sys.exit(main())

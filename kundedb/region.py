"""Finding a region at the end of Firma ("Hansen Gård, Østafjells") so it can be moved to a Region tag. Pure.

Nothing is changed here; the UI shows the candidates as a preview and applies only what the user accepts.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .models import Customer

MAX_REGION_LENGTH = 40


@dataclass
class Candidate:
    customer_id: int
    company: str        # Firma as stored
    new_company: str    # Firma without the suffix
    region: str         # the suffix, as written
    selected: bool      # proposed (the suffix is used by several customers, or is a known region)


def split_suffix(company: str | None) -> tuple[str, str] | None:
    """('Hansen Gård', 'Østafjells') from 'Hansen Gård, Østafjells'; None without a usable suffix."""
    text = " ".join((company or "").split())
    if "," not in text:
        return None
    head, _, tail = text.rpartition(",")
    head, tail = head.strip(), tail.strip()
    if not head or not tail or len(tail) > MAX_REGION_LENGTH or any(ch.isdigit() for ch in tail.replace("R-", "")):
        return None
    return head, tail


def candidates(customers: list[Customer], known_regions: list[str] = ()) -> list[Candidate]:  # type: ignore[assignment]
    """All customers whose Firma ends with ', <something>', sorted by region then Firma. A suffix used by at
    least two customers, or equal to an existing region, is pre-selected."""
    found = [(c, split_suffix(c.company)) for c in customers]
    found = [(c, s) for c, s in found if s is not None]
    counts = Counter(s[1].casefold() for _c, s in found)
    known = {k.casefold() for k in known_regions}
    out = [Candidate(c.id, c.company, s[0], s[1], counts[s[1].casefold()] >= 2 or s[1].casefold() in known)  # type: ignore[arg-type, union-attr]
           for c, s in found]
    return sorted(out, key=lambda x: (not x.selected, x.region.casefold(), x.new_company.casefold()))


def strip_known_region(company: str | None, known_regions: list[str]) -> tuple[str | None, str | None]:
    """(Firma without the suffix, region) when Firma ends with ', <a known region>' (import); else (company, None)."""
    split = split_suffix(company)
    if split is None:
        return company, None
    key = split[1].casefold()
    region = next((r for r in known_regions if r.casefold() == key), None)
    return (split[0], region) if region else (company, None)

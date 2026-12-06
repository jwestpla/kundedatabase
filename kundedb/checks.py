"""Kontroll: data quality checks over all customers. Pure."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

from .filters import fold
from .models import Customer, Lookups
from .validation import digits_only, is_four_digits, is_valid_email, is_valid_org_nr


@dataclass(frozen=True)
class Check:
    key: str
    label: str
    description: str


CHECKS: tuple[Check, ...] = (
    Check("missing_email", "Mangler e-post", "E-post er tom."),
    Check("invalid_email", "Ugyldig e-post", "E-post er fylt ut, men ser ikke ut som en e-postadresse."),
    Check("missing_phone", "Mangler mobilnr.", "Telefon - Mobilnr. er tom."),
    Check("missing_coords", "Mangler koordinater", "Kunden vises ikke på kartet."),
    Check("invalid_postcode", "Ugyldig postnummer", "Postnummer er fylt ut, men har ikke 4 siffer."),
    Check("invalid_kommunenr", "Ugyldig kommunenr", "Kommunenr er fylt ut, men har ikke 4 siffer."),
    Check("invalid_org_nr", "Ugyldig org.nr", "Org.nr er fylt ut, men er ikke 9 siffer med riktig kontrollsiffer."),
    Check("duplicate_org_nr", "Samme org.nr", "Flere kunder har samme org.nr."),
    Check("duplicate_name", "Mulige duplikater", "Flere kunder har samme Firma, eller samme Fullt navn."),
    Check("no_status", "Uten status", "Kunden har ingen status."),
    Check("no_tags", "Uten tagger", "Kunden har ingen tagger."),
)
CHECK_BY_KEY = {c.key: c for c in CHECKS}

_SIMPLE: dict[str, Callable[[Customer, Lookups], bool]] = {
    "missing_email": lambda c, lk: not (c.email or "").strip(),
    "invalid_email": lambda c, lk: bool((c.email or "").strip()) and not is_valid_email(c.email),
    "missing_phone": lambda c, lk: not (c.phone or "").strip(),
    "missing_coords": lambda c, lk: not c.has_coordinates,
    "invalid_postcode": lambda c, lk: bool((c.postcode or "").strip()) and not is_four_digits(c.postcode),
    "invalid_kommunenr": lambda c, lk: bool((c.kommunenr or "").strip()) and not is_four_digits(c.kommunenr),
    "invalid_org_nr": lambda c, lk: bool((c.org_nr or "").strip()) and not is_valid_org_nr(c.org_nr),
    "no_status": lambda c, lk: c.status_id not in lk.status_by_id,
    "no_tags": lambda c, lk: not any(t in lk.value_by_id for t in c.tag_ids),
}


def _duplicates(customers: list[Customer], keys: Callable[[Customer], list[str]]) -> set[int]:
    groups: dict[str, set[int]] = defaultdict(set)
    for c in customers:
        for k in keys(c):
            if k:
                groups[k].add(c.id)  # type: ignore[arg-type]
    return {i for ids in groups.values() if len(ids) > 1 for i in ids}


def run(customers: list[Customer], lk: Lookups) -> dict[str, set[int]]:
    """Customer ids per check key."""
    out = {key: {c.id for c in customers if test(c, lk)} for key, test in _SIMPLE.items()}
    out["duplicate_org_nr"] = _duplicates(customers, lambda c: [digits_only(c.org_nr)])
    out["duplicate_name"] = _duplicates(customers, lambda c: [f"f:{fold(c.company)}" if fold(c.company) else "",
                                                              f"n:{fold(c.full_name)}" if fold(c.full_name) else ""])
    return {c.key: out[c.key] for c in CHECKS}  # type: ignore[misc]


def customers_with_issues(results: dict[str, set[int]]) -> set[int]:
    return set().union(*results.values()) if results else set()


def issues_for(customer_id: int, results: dict[str, set[int]]) -> list[Check]:
    return [CHECK_BY_KEY[k] for k, ids in results.items() if customer_id in ids]

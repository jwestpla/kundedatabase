"""Quick search, criteria and the current selection of customers ("utvalg"). Pure (no database, no tkinter).

A criterion is [felt] [operator] [verdi]:
  text fields     inneholder, er lik, starter med, er ikke, er tom, er ikke tom, en av (comma separated)
  Status          er / er ikke (one of the chosen statuses), er tom (no status), er ikke tom
  Kommune         er / er ikke (one of the chosen municipalities, by today's kommunenr), er tom (unknown)
  Tagg: <kategori> har tagg / har ikke tagg (any of the chosen values), er tom (no value in the category),
                  er ikke tom

Text comparisons ignore case and extra spaces. Status and tag criteria store ids, so renaming a status or a
tag doesn't break them; names are only shown. Criteria that need a value but have none (or only deleted
ids) are ignored, so a half-filled row doesn't change the result.

The selection shown in the list is: status (from the status list) AND the quick criteria (Utvalg box) AND
the advanced criteria (Flere kriterier…, combined with OG/ELLER) AND the quick search.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import kommuner
from .models import FIELD_LABELS, GEOCODE_SOURCES, OTHER_LABELS, Customer, Lookups, ROLE_FRUIT
from .validation import fruit_names

CONTAINS, EQUALS, STARTS, NOT_EQUALS, EMPTY, NOT_EMPTY, ONE_OF = (
    "inneholder", "er lik", "starter med", "er ikke", "er tom", "er ikke tom", "en av")
TEXT_OPERATORS: tuple[str, ...] = (CONTAINS, EQUALS, STARTS, NOT_EQUALS, EMPTY, NOT_EMPTY, ONE_OF)
IS, IS_NOT = "er", "er ikke"
STATUS_OPERATORS: tuple[str, ...] = (IS, IS_NOT, EMPTY, NOT_EMPTY)
HAS_TAG, HAS_NOT_TAG = "har tagg", "har ikke tagg"
TAG_OPERATORS: tuple[str, ...] = (HAS_TAG, HAS_NOT_TAG, EMPTY, NOT_EMPTY)
NO_VALUE: frozenset[str] = frozenset({EMPTY, NOT_EMPTY})
AND, OR = "OG", "ELLER"

STATUS = "status"
KOMMUNE = "kommune"  # derived from kommunenr; ids are today's kommunenr as int (4020)
ID_FIELDS = (STATUS, KOMMUNE)
TAG_PREFIX = "tag:"
NO_STATUS = "none"  # Selection.status: customers without a status

# Text fields offered in the filter builder: (key, label)
TEXT_FIELDS: tuple[tuple[str, str], ...] = (
    *FIELD_LABELS.items(),
    ("notes", OTHER_LABELS["notes"]),
    ("coordinates", OTHER_LABELS["coordinates"]),
    ("geocode_source", OTHER_LABELS["geocode_source"]),
)
LABEL_BY_FIELD = dict(TEXT_FIELDS)


def fold(text: str | None) -> str:
    return " ".join((text or "").split()).casefold()


def tag_field(category_id: int) -> str:
    return f"{TAG_PREFIX}{category_id}"


def tag_category(field_key: str) -> int | None:
    if field_key.startswith(TAG_PREFIX) and field_key[len(TAG_PREFIX):].isdigit():
        return int(field_key[len(TAG_PREFIX):])
    return None


def field_options(lk: Lookups) -> list[tuple[str, str]]:
    """All fields a criterion can use: (key, label)."""
    return [*TEXT_FIELDS, (STATUS, OTHER_LABELS["status"]), (KOMMUNE, "Kommune"),
            *((tag_field(c.id), f"Tagg: {c.name}") for c in lk.categories)]


def operators_for(field_key: str) -> tuple[str, ...]:
    if field_key in ID_FIELDS:
        return STATUS_OPERATORS
    if tag_category(field_key) is not None:
        return TAG_OPERATORS
    return TEXT_OPERATORS


def field_text(c: Customer, key: str) -> str:
    """The value a text criterion looks at, as text."""
    if key == "coordinates":
        return f"{c.lat:.6f}, {c.lon:.6f}" if c.has_coordinates else ""
    if key == "geocode_source":
        return GEOCODE_SOURCES.get(c.geocode_source or "", "")
    value = getattr(c, key, None)
    return "" if value is None else str(value)


def kommune_id(c: Customer) -> int | None:
    k = kommuner.lookup(c.kommunenr)
    return int(k.nr) if k else None


def _items(value: str) -> set[str]:
    return {fold(v) for v in (value or "").split(",") if fold(v)}


@dataclass
class Criterion:
    field: str
    operator: str = CONTAINS
    value: str = ""                                    # text fields
    ids: list[int] = field(default_factory=list)       # status / tag criteria

    def live_ids(self, lk: Lookups) -> set[int]:
        """The chosen ids that still exist."""
        cat = tag_category(self.field)
        if self.field == STATUS:
            return {i for i in self.ids if i in lk.status_by_id}
        if self.field == KOMMUNE:
            return {i for i in self.ids if kommuner.lookup(str(i))}
        if cat is not None:
            return {i for i in self.ids if lk.category_of(i) == cat}
        return set()

    def complete(self, lk: Lookups) -> bool:
        cat = tag_category(self.field)
        if self.field in ID_FIELDS or cat is not None:
            if self.operator not in operators_for(self.field):
                return False
            if cat is not None and cat not in lk.category_by_id:
                return False
            return self.operator in NO_VALUE or bool(self.live_ids(lk))
        if self.field not in LABEL_BY_FIELD or self.operator not in TEXT_OPERATORS:
            return False
        if self.operator in NO_VALUE:
            return True
        if self.operator == ONE_OF:
            return bool(_items(self.value))
        return bool(fold(self.value))

    def matches(self, c: Customer, lk: Lookups) -> bool:
        op = self.operator
        if self.field == STATUS:
            if op == EMPTY:
                return c.status_id is None or c.status_id not in lk.status_by_id
            if op == NOT_EMPTY:
                return c.status_id in lk.status_by_id
            hit = c.status_id in self.live_ids(lk)
            return hit if op == IS else not hit
        if self.field == KOMMUNE:
            kid = kommune_id(c)
            if op in NO_VALUE:
                return (kid is None) == (op == EMPTY)
            hit = kid in self.live_ids(lk)
            return hit if op == IS else not hit
        cat = tag_category(self.field)
        if cat is not None:
            if op in NO_VALUE:
                has_any = any(lk.category_of(t) == cat for t in c.tag_ids)
                return has_any if op == NOT_EMPTY else not has_any
            hit = bool(c.tag_ids & self.live_ids(lk))
            return hit if op == HAS_TAG else not hit
        text = fold(field_text(c, self.field))
        value = fold(self.value)
        if op == CONTAINS:
            return value in text
        if op == EQUALS:
            return text == value
        if op == STARTS:
            return text.startswith(value)
        if op == NOT_EQUALS:
            return text != value
        if op == EMPTY:
            return not text
        if op == NOT_EMPTY:
            return bool(text)
        if op == ONE_OF:
            return text in _items(self.value)
        raise ValueError(op)

    def describe(self, lk: Lookups) -> str:
        """'Tagg: Frukt har tagg Eple eller Pære' (for lists and tooltips)."""
        label = dict(field_options(lk)).get(self.field, self.field)
        if self.operator in NO_VALUE:
            return f"{label} {self.operator}"
        if self.field == STATUS:
            names = [lk.status_name(i) for i in self.ids if i in lk.status_by_id]
        elif self.field == KOMMUNE:
            names = [kommuner.name(str(i)) for i in self.ids if kommuner.lookup(str(i))]
        elif tag_category(self.field) is not None:
            names = [lk.value_by_id[i].name for i in self.ids if i in lk.value_by_id]
        else:
            return f"{label} {self.operator} «{self.value}»"
        return f"{label} {self.operator} {' eller '.join(names) or '(slettet)'}"

    def to_dict(self) -> dict:
        d: dict = {"field": self.field, "operator": self.operator}
        if self.field in ID_FIELDS or tag_category(self.field) is not None:
            d["ids"] = list(self.ids)
        else:
            d["value"] = self.value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Criterion:
        ids = [int(i) for i in d.get("ids", []) if isinstance(i, int) or str(i).isdigit()]
        return cls(str(d.get("field", "")), str(d.get("operator", CONTAINS)), str(d.get("value", "")), ids)


@dataclass
class FilterSpec:
    criteria: list[Criterion] = field(default_factory=list)
    combine: str = AND

    def active(self, lk: Lookups) -> list[Criterion]:
        return [c for c in self.criteria if c.complete(lk)]

    def is_empty(self, lk: Lookups) -> bool:
        return not self.active(lk)

    def matches(self, c: Customer, lk: Lookups) -> bool:
        """True when the customer meets the criteria. No (complete) criteria: nothing matches."""
        active = self.active(lk)
        if not active:
            return False
        test = all if self.combine == AND else any
        return test(crit.matches(c, lk) for crit in active)

    def to_dict(self) -> dict:
        return {"combine": self.combine, "criteria": [c.to_dict() for c in self.criteria]}

    @classmethod
    def from_dict(cls, data: dict) -> FilterSpec:
        criteria = [Criterion.from_dict(c) for c in data.get("criteria", []) if isinstance(c, dict)]
        combine = data.get("combine") if data.get("combine") in (AND, OR) else AND
        return cls(criteria, combine)


@dataclass
class Selection:
    """Everything that decides which customers are in the list (except the quick search and Kontroll)."""
    status: int | str | None = None                     # None = all, NO_STATUS, or a status id
    quick: list[Criterion] = field(default_factory=list)
    advanced: FilterSpec = field(default_factory=FilterSpec)

    def matches(self, c: Customer, lk: Lookups) -> bool:
        if self.status == NO_STATUS:
            if c.status_id in lk.status_by_id:
                return False
        elif self.status is not None and c.status_id != self.status:
            return False
        if not all(q.matches(c, lk) for q in self.quick if q.complete(lk)):
            return False
        return self.advanced.is_empty(lk) or self.advanced.matches(c, lk)

    def is_empty(self, lk: Lookups) -> bool:
        return (self.status is None and not any(q.complete(lk) for q in self.quick)
                and self.advanced.is_empty(lk))

    def describe(self, lk: Lookups) -> list[str]:
        out = []
        if self.status == NO_STATUS:
            out.append("Uten status")
        elif self.status is not None:
            out.append(f"Status er {lk.status_name(self.status) or '(slettet)'}")
        out += [q.describe(lk) for q in self.quick if q.complete(lk)]
        active = self.advanced.active(lk)
        if active:
            joiner = " OG " if self.advanced.combine == AND else " ELLER "
            out.append(joiner.join(c.describe(lk) for c in active))
        return out

    def to_dict(self) -> dict:
        return {"version": 2, "status": self.status, "quick": [q.to_dict() for q in self.quick],
                "advanced": self.advanced.to_dict()}

    @classmethod
    def from_dict(cls, data: dict) -> Selection:
        status = data.get("status")
        if not (status is None or status == NO_STATUS or isinstance(status, int)):
            status = None
        quick = [Criterion.from_dict(q) for q in data.get("quick", []) if isinstance(q, dict)]
        advanced = FilterSpec.from_dict(data.get("advanced", {}) if isinstance(data.get("advanced"), dict) else {})
        return cls(status, quick, advanced)

    def tag_ids(self) -> set[int]:
        return {i for c in (*self.quick, *self.advanced.criteria) if tag_category(c.field) is not None for i in c.ids}


def search_matches(c: Customer, query: str, lk: Lookups | None = None) -> bool:
    """Quick search: every word must appear somewhere in the customer's fields (incl. notes, status, tags)."""
    words = fold(query).split()
    if not words:
        return True
    parts = [fold(field_text(c, key)) for key, _ in TEXT_FIELDS]
    parts.append(fold(kommuner.name(c.kommunenr)))
    if lk is not None:
        parts.append(fold(lk.status_name(c.status_id)))
        parts += [fold(lk.value_by_id[t].name) for t in c.tag_ids if t in lk.value_by_id]
    haystack = " ".join(parts)
    return all(w in haystack for w in words)


# --- v0.1 named filters (utvalg.json) ---------------------------------------------------------------


def legacy_selection(data: dict, lk: Lookups) -> tuple[Selection, list[str]]:
    """A v0.1 FilterSpec dict as a Selection (advanced criteria). Kategori becomes Status and Frukt becomes the
    fruit tag category, matched by name. Returns the selection and notes about criteria that were dropped."""
    notes: list[str] = []
    criteria: list[Criterion] = []
    fruit = lk.category_by_role(ROLE_FRUIT)
    for d in data.get("criteria", []):
        if not isinstance(d, dict):
            continue
        key, op, value = str(d.get("field", "")), str(d.get("operator", "")), str(d.get("value", ""))
        if key == "category":
            if op in NO_VALUE:
                criteria.append(Criterion(STATUS, op))
                continue
            names = value.split(",") if op == ONE_OF else [value]
            ids = [s.id for n in names if (s := lk.status_by_name(n))]
            if ids and op in (EQUALS, ONE_OF, CONTAINS, NOT_EQUALS):
                criteria.append(Criterion(STATUS, IS_NOT if op == NOT_EQUALS else IS, ids=ids))
            else:
                notes.append(f"Kategori {op} «{value}»")
        elif key == "fruit" and fruit is not None:
            if op in NO_VALUE:
                criteria.append(Criterion(tag_field(fruit.id), op))
                continue
            ids = [v.id for n in fruit_names(value) if (v := lk.value_by_name(fruit.id, n))]
            if ids and op in (CONTAINS, ONE_OF, EQUALS, NOT_EQUALS):
                criteria.append(Criterion(tag_field(fruit.id), HAS_NOT_TAG if op == NOT_EQUALS else HAS_TAG,
                                          ids=ids))
            else:
                notes.append(f"Frukt {op} «{value}»")
        elif key in LABEL_BY_FIELD:
            criteria.append(Criterion(key, op, value))
        else:
            notes.append(f"{key} {op} «{value}»")
    combine = data.get("combine") if data.get("combine") in (AND, OR) else AND
    return Selection(advanced=FilterSpec(criteria, combine)), notes


def load_legacy_filters(path: Path) -> dict[str, dict]:
    """Raw v0.1 filters by name. A missing or unreadable file gives none."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    filters = data.get("filters", {}) if isinstance(data, dict) else {}
    return {str(name): spec for name, spec in filters.items() if isinstance(spec, dict)}

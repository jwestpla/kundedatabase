"""The customer record, the lookups (statuses, tags) and the Norwegian names of the fields."""

from __future__ import annotations

from dataclasses import dataclass, field, fields

# The text fields in Excel column order (without Kategori, which is the status). The labels are the exact
# Excel headers and the UI labels.
FIELD_LABELS: dict[str, str] = {
    "company": "Firma",
    "place": "Sted",
    "full_name": "Fullt navn",
    "email": "E-post",
    "address": "Adresse 1",
    "postcode": "Postnummer",
    "org_nr": "Org.nr",
    "gnr_bnr": "Gnr og bnr",
    "kommunenr": "Kommunenr",
    "phone": "Telefon - Mobilnr.",
}
DATA_FIELDS: tuple[str, ...] = tuple(FIELD_LABELS)

# The Excel header of the status column. The user's original sheet called it Kategori; the app says Status.
STATUS_HEADER = "Kategori"
STATUS_LABEL = "Status"
CONSENT_HEADER = "Samtykke e-post"
CONSENT_DATE_HEADER = "Samtykkedato"

# The fruit types known by name (several spellings are read, see validation.split_fruit). Used for the tag
# category with role 'fruit' and to read old Frukt cells.
FRUITS: tuple[str, ...] = ("Eple", "Pære", "Plomme", "Kirsebær", "Morell")

# Tag category roles: what the code needs to know about a category, independent of its (renamable) name.
ROLE_FRUIT = "fruit"    # values are read like the old Frukt column (plurals, English names)
ROLE_REGION = "region"  # ", <region>" at the end of Firma is moved into this category

# A change in any of these means stored (looked-up) coordinates may be wrong.
ADDRESS_FIELDS: tuple[str, ...] = ("address", "postcode", "place", "kommunenr", "gnr_bnr")

GEOCODE_SOURCES: dict[str, str] = {
    "gnr_bnr": "Gnr/bnr",
    "adresse": "Adresse",
    "postnummer": "Postnummer/sted",
    "manuell": "Manuell",
}

OTHER_LABELS: dict[str, str] = {
    "status": STATUS_LABEL,
    "notes": "Notater",
    "coordinates": "Koordinater",
    "geocode_source": "Koordinatkilde",
    "geocode_date": "Koordinater hentet",
    "geocode_note": "Kartoppslag",
    "consent": "Samtykke e-post",
    "consent_date": "Samtykkedato",
    "tags": "Tagger",
    "created": "Opprettet",
    "updated": "Endret",
}

# Short labels used on the customer card and in the change history.
SHORT_LABELS: dict[str, str] = {**FIELD_LABELS, "phone": "Mobil", "postcode": "Postnr", **{
    k: v for k, v in OTHER_LABELS.items() if k not in FIELD_LABELS}, "tag": "Tagg", "deleted": "Slettet"}


@dataclass
class Customer:
    id: int | None = None
    company: str | None = None
    place: str | None = None
    full_name: str | None = None
    email: str | None = None
    address: str | None = None
    postcode: str | None = None
    org_nr: str | None = None
    gnr_bnr: str | None = None
    kommunenr: str | None = None
    phone: str | None = None
    status_id: int | None = None
    consent_mailings: bool = False
    consent_date: str | None = None
    gnr: int | None = None
    bnr: int | None = None
    lat: float | None = None
    lon: float | None = None
    geocode_source: str | None = None
    geocode_date: str | None = None
    geocode_note: str | None = None
    notes: str | None = None
    created: str | None = None
    updated: str | None = None
    # Not a column: the ids of the customer's tag values (table customer_tags).
    tag_ids: frozenset[int] = field(default_factory=frozenset)

    @property
    def display_name(self) -> str:
        if self.company and self.full_name:
            return f"{self.company} ({self.full_name})"
        return self.company or self.full_name or (f"Kunde {self.id}" if self.id else "Ny kunde")

    @property
    def title(self) -> str:
        """Firma, or Fullt navn when there is no Firma (list rows, card header)."""
        return self.company or self.full_name or (f"Kunde {self.id}" if self.id else "Ny kunde")

    @property
    def has_coordinates(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def geocode_failed(self) -> bool:
        """Looked up for the current address without a result."""
        return not self.has_coordinates and self.geocode_date is not None

    def address_key(self) -> tuple[str, ...]:
        return tuple(" ".join((getattr(self, k) or "").split()).casefold() for k in ADDRESS_FIELDS)

    def data(self) -> dict[str, str | None]:
        return {k: getattr(self, k) for k in DATA_FIELDS}


# Database columns of the customer table (everything except id and tag_ids).
COLUMNS: tuple[str, ...] = tuple(f.name for f in fields(Customer) if f.name not in ("id", "tag_ids"))


@dataclass(frozen=True)
class Status:
    id: int
    name: str
    bg: str  # label background
    fg: str  # label text, list dot and map colour
    sort_order: int = 0


@dataclass(frozen=True)
class TagCategory:
    id: int
    name: str
    sort_order: int = 0
    quick_filter: bool = False  # shown as a criterion in the "Utvalg av kunder" box
    role: str | None = None     # ROLE_FRUIT / ROLE_REGION / None


@dataclass(frozen=True)
class TagValue:
    id: int
    category_id: int
    name: str
    sort_order: int = 0


@dataclass(frozen=True)
class ContactType:
    id: int
    name: str
    sort_order: int = 0


class Lookups:
    """A snapshot of statuses, tag categories, tag values and contact types (all small), with name lookups.

    Code refers to them by id; names are only for display and for reading Excel/legacy data.
    """

    def __init__(self, statuses: list[Status], categories: list[TagCategory], values: list[TagValue],
                 contact_types: list[ContactType] = ()):  # type: ignore[assignment]
        self.statuses = sorted(statuses, key=lambda s: (s.sort_order, s.name.casefold()))
        self.categories = sorted(categories, key=lambda c: (c.sort_order, c.name.casefold()))
        self.status_by_id = {s.id: s for s in self.statuses}
        self.category_by_id = {c.id: c for c in self.categories}
        order = {c.id: i for i, c in enumerate(self.categories)}
        self.values = sorted(values, key=lambda v: (order.get(v.category_id, 999), v.sort_order, v.name.casefold()))
        self.value_by_id = {v.id: v for v in self.values}
        self.contact_types = sorted(contact_types, key=lambda t: (t.sort_order, t.name.casefold()))
        self.contact_type_by_id = {t.id: t for t in self.contact_types}

    def status_name(self, status_id: int | None) -> str:
        s = self.status_by_id.get(status_id)  # type: ignore[arg-type]
        return s.name if s else ""

    def status_by_name(self, name: str | None) -> Status | None:
        key = " ".join((name or "").split()).casefold()
        return next((s for s in self.statuses if s.name.casefold() == key), None) if key else None

    def values_in(self, category_id: int) -> list[TagValue]:
        return [v for v in self.values if v.category_id == category_id]

    def category_of(self, value_id: int) -> int | None:
        v = self.value_by_id.get(value_id)
        return v.category_id if v else None

    def category_by_role(self, role: str) -> TagCategory | None:
        return next((c for c in self.categories if c.role == role), None)

    def category_by_name(self, name: str | None) -> TagCategory | None:
        key = " ".join((name or "").split()).casefold()
        return next((c for c in self.categories if c.name.casefold() == key), None) if key else None

    def value_by_name(self, category_id: int, name: str | None) -> TagValue | None:
        key = " ".join((name or "").split()).casefold()
        return next((v for v in self.values if v.category_id == category_id and v.name.casefold() == key), None)

    def tag_label(self, value_id: int) -> str:
        """'Frukt: Eple'."""
        v = self.value_by_id.get(value_id)
        if v is None:
            return "(slettet tagg)"
        c = self.category_by_id.get(v.category_id)
        return f"{c.name}: {v.name}" if c else v.name

    def tags_by_category(self, tag_ids) -> list[tuple[TagCategory, list[TagValue]]]:
        """The customer's tags grouped by category, in display order."""
        out = []
        for cat in self.categories:
            vals = [v for v in self.values if v.category_id == cat.id and v.id in tag_ids]
            if vals:
                out.append((cat, vals))
        return out

    def tag_names(self, tag_ids, category_id: int) -> list[str]:
        return [v.name for v in self.values if v.category_id == category_id and v.id in tag_ids]

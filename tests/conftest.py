from pathlib import Path

import pytest

from kundedb import db


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.db")
    db.migrate(c)
    yield c
    c.close()


def make_xlsx(path: Path, rows: list[list], title: str = "Ark1", extra_sheets: dict[str, list[list]] | None = None):
    """Write rows (first row usually the headers) to a new .xlsx. Made-up data only."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(row)
    for name, sheet_rows in (extra_sheets or {}).items():
        extra = wb.create_sheet(name)
        for row in sheet_rows:
            extra.append(row)
    wb.save(path)
    return path


HEADERS = ["Firma", "Sted", "Kategori", "Fullt navn", "E-post", "Adresse 1", "Postnummer", "Org.nr",
           "Gnr og bnr", "Kommunenr", "Telefon - Mobilnr.", "Frukt"]
OLD_HEADERS = HEADERS[:11]  # the user's original Excel format (no Frukt column)

# The columns of a v0.2 export (no coordinates or notes): the 11 originals, one per tag category, consent.
EXPORT_HEADERS = [*OLD_HEADERS, "Region", "Frukt", "Samtykke e-post", "Samtykkedato"]


def lookups(conn):
    from kundedb import lookups as lk

    return lk.load(conn)


def tag_id(conn, category: str, value: str) -> int:
    """Id of a tag value (created when missing)."""
    from kundedb import lookups as lk

    cat = lk.load(conn).category_by_name(category)
    return lk.get_or_add_value(conn, cat.id, value)[0]


def make_v01_db(path: Path, rows: list[dict]):
    """A database as v0.1.0 left it (schema 3: Kategori and Frukt as text columns). Made-up data only."""
    c = db.connect(path)
    db.migrate(c, upto=3)
    for row in rows:
        keys = ", ".join(row)
        c.execute(f"INSERT INTO customer ({keys}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    return c

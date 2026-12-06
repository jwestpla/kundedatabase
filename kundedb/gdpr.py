"""Everything stored about one customer, for an access request (GDPR art. 15): as JSON or Excel."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import contacts, lookups, repo
from .excel_io import cell_values, export_columns
from .models import GEOCODE_SOURCES, OTHER_LABELS, SHORT_LABELS


def collect(conn: sqlite3.Connection, customer_id: int) -> dict:
    """All data about the customer, with Norwegian keys."""
    c = repo.get_customer(conn, customer_id)
    if c is None:
        raise LookupError(f"Kunde {customer_id} finnes ikke lenger.")
    lk = lookups.load(conn)
    values = cell_values(c, lk)
    fields = {header: values[key] for key, header in export_columns(lk)}
    fields.update({"Koordinatkilde": GEOCODE_SOURCES.get(c.geocode_source or "", ""),
                   OTHER_LABELS["geocode_date"]: c.geocode_date or "", OTHER_LABELS["geocode_note"]: c.geocode_note or "",
                   OTHER_LABELS["created"]: c.created or "", OTHER_LABELS["updated"]: c.updated or ""})
    log = [{"Dato": e.date, "Type": (lk.contact_type_by_id.get(e.type_id).name if e.type_id in lk.contact_type_by_id
                                     else ""),
            "Tekst": e.text or "", "Timer": e.hours, "Registrert av": e.created_by or "", "Registrert": e.created_at}
           for e in contacts.list_entries(conn, customer_id)]
    history = [{"Tidspunkt": h.changed_at, "Av": h.changed_by or "", "Felt": SHORT_LABELS.get(h.field, h.field),
                "Før": h.old_value or "", "Etter": h.new_value or ""} for h in repo.list_changes(conn, customer_id)]
    return {"Kunde": fields, "Tagger": {cat.name: [v.name for v in vals]
                                        for cat, vals in lk.tags_by_category(c.tag_ids)},
            "Kontaktlogg": log, "Endringshistorikk": history}


def write_json(path: Path | str, data: dict) -> Path:
    path = Path(path)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


def write_xlsx(path: Path | str, data: dict) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Kunde"
    ws.append(["Felt", "Verdi"])
    for key, value in data["Kunde"].items():
        ws.append([key, "" if value is None else value])
    ws.append([])
    for cat, values in data["Tagger"].items():
        ws.append([f"Tagg: {cat}", ", ".join(values)])
    for name in ("Kontaktlogg", "Endringshistorikk"):
        rows = data[name]
        sheet = wb.create_sheet(name)
        headers = list(rows[0]) if rows else (["Dato", "Type", "Tekst", "Timer"] if name == "Kontaktlogg" else
                                              ["Tidspunkt", "Av", "Felt", "Før", "Etter"])
        sheet.append(headers)
        for row in rows:
            sheet.append(["" if row.get(h) is None else row.get(h) for h in headers])
    for sheet in wb.worksheets:
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for col in sheet.columns:
            width = max((len(str(c.value or "")) for c in col), default=8)
            sheet.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 60)
    path = Path(path)
    wb.save(path)
    return path

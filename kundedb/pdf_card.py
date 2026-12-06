"""Kundekort: one A4 page per customer (fields, status, tags, consent, the last log entries, notes), using
reportlab. Several customers go in one PDF, one page each; a page that would overflow is shrunk to fit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from .contacts import Entry, format_hours
from .geocode import format_coordinates
from .models import FIELD_LABELS, GEOCODE_SOURCES, Customer, Lookups
from .validation import format_date

LAST_ENTRIES = 5
GREEN = "#2E6B45"
GREY = "#5C6862"
BORDER = "#DDE1DA"


@dataclass
class Card:
    customer: Customer
    entries: list[Entry]  # newest first; only the first LAST_ENTRIES are printed


def _p(text: str, style) -> object:
    from reportlab.platypus import Paragraph

    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def _story(card: Card, lk: Lookups, styles: dict, width: float) -> list:
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import Spacer, Table, TableStyle

    c = card.customer
    status = lk.status_by_id.get(c.status_id)  # type: ignore[arg-type]
    out: list = [_p(c.title, styles["title"])]
    sub = " · ".join(filter(None, (c.full_name if c.company else "", status.name if status else "Uten status")))
    out += [_p(sub, styles["sub"]), Spacer(1, 4 * mm)]

    def section(title: str) -> None:
        out.append(_p(title, styles["h"]))

    def grid(rows: list[tuple[str, str]]) -> None:
        data = [[_p(k, styles["label"]), _p(v, styles["value"])] for k, v in rows]
        if not data:
            data = [[_p("–", styles["label"]), _p("", styles["value"])]]
        t = Table(data, colWidths=[38 * mm, width - 38 * mm])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                               ("TOPPADDING", (0, 0), (-1, -1), 2), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out.append(t)
        out.append(Spacer(1, 3 * mm))

    section("Kunde")
    grid([(FIELD_LABELS["company"], c.company or ""), (FIELD_LABELS["full_name"], c.full_name or ""),
          (FIELD_LABELS["org_nr"], c.org_nr or ""), ("Status", status.name if status else "")])
    section("Adresse og eiendom")
    coords = (f"{format_coordinates(c.lat, c.lon)} ({GEOCODE_SOURCES.get(c.geocode_source or '', '')})"  # type: ignore[arg-type]
              if c.has_coordinates else "Mangler")
    grid([(FIELD_LABELS["address"], c.address or ""),
          ("Postnr og sted", " ".join(filter(None, (c.postcode, c.place)))),
          (FIELD_LABELS["kommunenr"], c.kommunenr or ""), (FIELD_LABELS["gnr_bnr"], c.gnr_bnr or ""),
          ("Koordinater", coords)])
    section("Kontakt")
    consent = "Ja" + (f" ({format_date(c.consent_date)})" if c.consent_date else "") if c.consent_mailings else "Nei"
    grid([("Mobil", c.phone or ""), (FIELD_LABELS["email"], c.email or ""), ("Samtykke e-post", consent)])
    section("Tagger")
    grid([(cat.name, ", ".join(v.name for v in vals)) for cat, vals in lk.tags_by_category(c.tag_ids)])
    section(f"Kontaktlogg (siste {LAST_ENTRIES})")
    entries = card.entries[:LAST_ENTRIES]
    if entries:
        rows = [[_p(h, styles["label"]) for h in ("Dato", "Type", "Tekst", "Timer")]]
        for e in entries:
            t = lk.contact_type_by_id.get(e.type_id)
            rows.append([_p(format_date(e.date), styles["value"]), _p(t.name if t else "", styles["value"]),
                         _p(e.text or "", styles["value"]), _p(format_hours(e.hours), styles["value"])])
        t = Table(rows, colWidths=[24 * mm, 22 * mm, width - 62 * mm, 16 * mm], repeatRows=1)
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4,
                                                                         colors.HexColor(BORDER)),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out.append(t)
    else:
        out.append(_p("Ingen oppføringer.", styles["value"]))
    out.append(Spacer(1, 3 * mm))
    section("Notater")
    out.append(_p(c.notes or "", styles["value"]))
    return out


def write_cards(path: Path | str, cards: list[Card], lk: Lookups, made_by: str = "") -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepInFrame, PageBreak, SimpleDocTemplate

    margin = 16 * mm
    width, height = A4[0] - 2 * margin, A4[1] - 2 * margin - 8 * mm
    styles = {
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=18, leading=22),
        "sub": ParagraphStyle("sub", fontName="Helvetica", fontSize=10.5, leading=14, textColor=colors.HexColor(GREY)),
        "h": ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=2, spaceAfter=3,
                            textColor=colors.HexColor(GREEN)),
        "label": ParagraphStyle("label", fontName="Helvetica", fontSize=9.5, leading=12,
                                textColor=colors.HexColor(GREY)),
        "value": ParagraphStyle("value", fontName="Helvetica", fontSize=10, leading=13),
    }
    footer = f"Kundekort · {date.today():%d.%m.%Y}" + (f" · {made_by}" if made_by else "")

    def on_page(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor(GREY))
        canvas.drawString(margin, 9 * mm, footer)
        canvas.drawRightString(A4[0] - margin, 9 * mm, f"Side {doc.page}")
        canvas.restoreState()

    story: list = []
    for i, card in enumerate(cards):
        if i:
            story.append(PageBreak())
        story.append(KeepInFrame(width, height, _story(card, lk, styles, width), mode="shrink"))
    path = Path(path)
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=margin + 6 * mm, title="Kundekort", author=made_by or "Kundedatabase")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return path

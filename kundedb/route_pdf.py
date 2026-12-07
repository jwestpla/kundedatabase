"""Kjøreliste (PDF): the route on A4 – order, arrival, Firma, name, address, phone and a note per stop, the totals,
and the Google Maps links as clickable links with QR codes (scan with the phone). reportlab only."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from .routes import LinkPart, RoutePlan, Schedule, duration_text

GREEN = "#2E6B45"
GREY = "#5C6862"
BORDER = "#DDE1DA"
NOTE_CHARS = 160


def write_driving_list(path: Path | str, plan: RoutePlan, sched: Schedule, links: list[LinkPart], source: str,
                       made_by: str = "") -> Path:
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    margin = 14 * mm
    width = A4[0] - 2 * margin
    st = {
        "title": ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=16, leading=20),
        "sub": ParagraphStyle("s", fontName="Helvetica", fontSize=10, leading=13, textColor=colors.HexColor(GREY)),
        "h": ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=colors.HexColor(GREEN),
                            spaceBefore=6, spaceAfter=3),
        "cell": ParagraphStyle("c", fontName="Helvetica", fontSize=9, leading=11.5),
        "bold": ParagraphStyle("b", fontName="Helvetica-Bold", fontSize=9.5, leading=12),
        "small": ParagraphStyle("sm", fontName="Helvetica", fontSize=8, leading=10, textColor=colors.HexColor(GREY)),
    }

    def p(text: str, style: str = "cell") -> Paragraph:
        return Paragraph(escape(text or "").replace("\n", "<br/>"), st[style])

    day = date.fromisoformat(plan.date)
    end = plan.end_place()
    story: list = [p(f"Kjøreliste – {plan.name}" if plan.name else "Kjøreliste", "title"),
                   p(f"{day:%d.%m.%Y}, avreise {plan.departure} fra {plan.start.label if plan.start else 'første kunde'}"
                     f" · slutt: {end.label if end else 'hos siste kunde'}", "sub"), Spacer(1, 4 * mm)]
    rows = [[p(h, "bold") for h in ("Nr", "Ankomst", "Firma / navn", "Adresse og telefon", "Notat")]]
    for k, s in enumerate(sched.stops, start=1):
        c = s.stop.customer
        note = " ".join((c.notes or "").split())
        if len(note) > NOTE_CHARS:
            note = note[:NOTE_CHARS - 1] + "…"
        drive = f"{duration_text(s.drive_s)} kjøring" if s.drive_s else ""
        rows.append([p(str(k), "bold"), p(f"{s.arrival:%H:%M}\n–{s.departure:%H:%M}"),
                     Paragraph(f"<b>{escape(c.company or c.full_name or '')}</b>"
                               + (f"<br/>{escape(c.full_name)}" if c.company and c.full_name else ""), st["cell"]),
                     p("\n".join(x for x in (c.address, " ".join(filter(None, (c.postcode, c.place))),
                                             f"Tlf. {c.phone}" if c.phone else "") if x)),
                     Paragraph(escape(note) + (f"<br/><font color='{GREY}' size='7.5'>{escape(drive)}</font>"
                                               if drive else ""), st["cell"])])
    table = Table(rows, colWidths=[9 * mm, 19 * mm, 48 * mm, 52 * mm, width - 128 * mm], repeatRows=1)
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor(BORDER)),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F6F3"))]))
    story += [table, Spacer(1, 3 * mm)]
    story.append(p(f"Totalt: {len(sched.stops)} stopp · {sched.drive_m / 1000:.0f} km · "
                   f"{duration_text(sched.drive_s)} kjøring · ferdig ca. {sched.finish:%H:%M}", "bold"))
    story.append(p(f"Kjøretider: {source}.", "small"))
    if links:
        story.append(p("Åpne ruten i Google Maps", "h"))
        cells = []
        for part in links:
            qr = QrCodeWidget(part.url)
            x0, y0, x1, y1 = qr.getBounds()
            size = 30 * mm
            drawing = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
            drawing.add(qr)
            link = Paragraph(f'<a href="{escape(part.url)}" color="{GREEN}"><u>{escape(part.label)}</u></a>', st["cell"])
            cells.append([drawing, link])
        grid = [sum(cells[i:i + 3], []) for i in range(0, len(cells), 3)]
        for row in grid:
            row += [""] * (6 - len(row))
        qr_table = Table(grid, colWidths=[32 * mm, width / 3 - 32 * mm] * 3)
        qr_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story.append(KeepTogether([qr_table, p("Skann QR-koden med mobilen, eller klikk på lenken. Google Maps "
                                               "regner ut kjøretiden og navigerer.", "small")]))
    footer = f"Kundedatabase · {date.today():%d.%m.%Y}" + (f" · {made_by}" if made_by else "")

    def on_page(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor(GREY))
        canvas.drawString(margin, 8 * mm, footer)
        canvas.drawRightString(A4[0] - margin, 8 * mm, f"Side {doc.page}")
        canvas.restoreState()

    path = Path(path)
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=margin + 4 * mm, title="Kjøreliste", author=made_by or "Kundedatabase")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return path

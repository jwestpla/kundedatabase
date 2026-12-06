import json

from kundedb import contacts, gdpr, lookups, pdf_card, repo
from kundedb.contacts import Entry
from kundedb.models import Customer

from .conftest import tag_id


def _customer(conn):
    lk = lookups.load(conn)
    c = repo.save_customer(conn, Customer(company="Testgård AS", full_name="Kari Testesen", phone="912 34 567",
                                          email="kari@example.com", status_id=lk.statuses[0].id, consent_mailings=True,
                                          consent_date="2026-11-24", notes="Lang tekst " * 400,
                                          tag_ids={tag_id(conn, "Frukt", "Eple"), tag_id(conn, "Region", "Øst")}),
                           user="Kari")
    for day in range(1, 8):
        contacts.save_entry(conn, Entry(None, c.id, f"2026-01-0{day}", lk.contact_types[0].id, f"Besøk {day}", 1.5))
    return c


def test_pdf_has_one_page_per_customer(conn, tmp_path):
    c = _customer(conn)
    b = repo.save_customer(conn, Customer(full_name="Ola Uten Noe"))
    lk = lookups.load(conn)
    cards = [pdf_card.Card(x, contacts.list_entries(conn, x.id)) for x in (c, b)]
    path = pdf_card.write_cards(tmp_path / "kort.pdf", cards, lk, made_by="Kari")
    data = path.read_bytes()
    assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") >= 1
    pages = data.count(b"/Type /Page") - data.count(b"/Type /Pages")
    assert pages == 2  # the long notes are shrunk onto the customer's page


def test_gdpr_export(conn, tmp_path):
    c = _customer(conn)
    data = gdpr.collect(conn, c.id)
    assert data["Kunde"]["Firma"] == "Testgård AS" and data["Kunde"]["Kategori"] == "Medlem"
    assert data["Kunde"]["Samtykke e-post"] == "Ja" and data["Tagger"] == {"Region": ["Øst"], "Frukt": ["Eple"]}
    assert len(data["Kontaktlogg"]) == 7 and data["Endringshistorikk"][0]["Felt"] == "Opprettet"
    back = json.loads(gdpr.write_json(tmp_path / "k.json", data).read_text(encoding="utf-8"))
    assert back["Kunde"]["Fullt navn"] == "Kari Testesen"
    from openpyxl import load_workbook

    wb = load_workbook(gdpr.write_xlsx(tmp_path / "k.xlsx", data))
    assert wb.sheetnames == ["Kunde", "Kontaktlogg", "Endringshistorikk"]
    assert wb["Kontaktlogg"].max_row == 8

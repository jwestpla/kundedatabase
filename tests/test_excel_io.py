import pytest

from kundedb import excel_io, repo
from kundedb.excel_io import MERGE, REPLACE, ExcelError, import_customers, read_sheet
from kundedb.models import Customer

from .conftest import EXPORT_HEADERS, HEADERS, OLD_HEADERS, lookups, make_xlsx, tag_id

ROW_A = ["Testgård AS", "Ås", "Frukt", "Kari Nordmann", "kari@example.com", "Gardsvegen 1", 1430, 923609016,
         "12/3", 3218, 91234567]
ROW_B = ["", "Oslo", "Bær", "Ola Nordmann", "ola@example", "Bakken 2", 150.0, None, "12-3, 14/1", 301.0,
         "+47 912 34 568"]


def test_read_sheet_converts_numbers_and_pads(tmp_path):
    sheet = read_sheet(make_xlsx(tmp_path / "k.xlsx", [HEADERS, ROW_A, ROW_B]))
    assert sheet.header_row == 1
    assert sheet.missing == []
    c = excel_io.row_to_customer(sheet.rows[1][1]).customer
    assert c.postcode == "0150"
    assert c.kommunenr == "0301"
    assert c.org_nr is None
    assert c.phone == "+47 912 34 568"
    assert (c.gnr, c.bnr) == (12, 3)
    a = excel_io.row_to_customer(sheet.rows[0][1]).customer
    assert a.org_nr == "923609016" and a.phone == "91234567" and a.postcode == "1430"


def test_tolerant_headers_on_a_later_row(conn, tmp_path):
    headers = ["  FIRMA ", "sted", "Kategori", "fullt  navn", "E-POST", "adresse 1", "Postnummer ", "Org.nr.",
               "Gnr og bnr", "kommunenr", "Telefon-mobilnr", " frukt", "Egen kolonne"]
    path = make_xlsx(tmp_path / "k.xlsx", [["Kundeliste 2026"], [], headers, [*ROW_A, "eple", "x"]])
    sheet = read_sheet(path, lk=lookups(conn))
    assert sheet.header_row == 3
    assert sheet.missing == []
    assert sheet.unknown_headers == ["Egen kolonne"]
    assert read_sheet(path).unknown_headers == ["frukt", "Egen kolonne"]  # tag columns need the lookups
    assert read_sheet(make_xlsx(tmp_path / "old.xlsx", [OLD_HEADERS, ROW_A])).missing == []
    assert sheet.rows[0][0] == 4  # Excel row number


def test_missing_columns_and_other_sheet(tmp_path):
    path = make_xlsx(tmp_path / "k.xlsx", [["Hei"]], extra_sheets={"Kunder": [["Firma", "Postnr"], ["A", 7]]})
    with pytest.raises(ExcelError):
        read_sheet(path)
    sheet = read_sheet(path, "Kunder")
    assert sheet.sheets == ["Ark1", "Kunder"]
    assert "Fullt navn" in sheet.missing
    assert excel_io.row_to_customer(sheet.rows[0][1]).customer.postcode == "0007"


def test_not_an_excel_file(tmp_path):
    bad = tmp_path / "x.xlsx"
    bad.write_text("not excel")
    with pytest.raises(ExcelError):
        read_sheet(bad)


def test_merge_by_org_nr_then_name(conn, tmp_path):
    repo.save_customer(conn, Customer(company="Testgård AS", full_name="Gammel Kontakt", org_nr="923609016",
                                      notes="viktig"))
    repo.save_customer(conn, Customer(full_name="Ola Nordmann", place="Oslo", phone="1"))
    sheet = read_sheet(make_xlsx(tmp_path / "k.xlsx", [HEADERS, ROW_A, ROW_B, ["Ny AS", "", "", "Per"]]))
    s = import_customers(conn, sheet, MERGE)
    assert (s.new, s.updated, s.unchanged, s.skipped, s.errors) == (1, 2, 0, 0, [])
    customers = {c.company or c.full_name: c for c in repo.list_customers(conn)}
    assert len(customers) == 3
    a = customers["Testgård AS"]
    assert a.full_name == "Kari Nordmann" and a.notes == "viktig"  # notes column not in file: kept
    assert customers["Ola Nordmann"].phone == "+47 912 34 568"
    assert any("ola@example" in w for w in s.warnings)
    # Kategori -> status (unknown names become new statuses, reported)
    lk = lookups(conn)
    assert lk.status_name(a.status_id) == "Frukt" and s.new_statuses == ["Frukt", "Bær"]

    again = import_customers(conn, sheet, MERGE)
    assert (again.new, again.updated, again.unchanged) == (0, 0, 3)


def test_empty_cells_do_not_erase(conn, tmp_path):
    repo.save_customer(conn, Customer(company="A", full_name="B", phone="123"))
    sheet = read_sheet(make_xlsx(tmp_path / "k.xlsx", [HEADERS, ["A", "Ås", "", "B", "", "", "", "", "", "", "", ""]]))
    s = import_customers(conn, sheet, MERGE)
    assert s.updated == 1
    c = repo.list_customers(conn)[0]
    assert c.phone == "123" and c.place == "Ås"


def test_name_match_does_not_cross_different_org_nr(conn, tmp_path):
    repo.save_customer(conn, Customer(company="Testgård AS", full_name="Kari Nordmann", org_nr="974760673"))
    sheet = read_sheet(make_xlsx(tmp_path / "k.xlsx", [HEADERS, ROW_A]))
    s = import_customers(conn, sheet, MERGE)
    assert s.new == 1 and repo.count_customers(conn) == 2


def test_duplicate_rows_in_file_merge_and_skips(conn, tmp_path):
    sheet = read_sheet(make_xlsx(tmp_path / "k.xlsx", [HEADERS, ROW_A, ROW_A, ["", "Bare sted"]]))
    s = import_customers(conn, sheet, MERGE)
    assert (s.new, s.unchanged, s.skipped) == (1, 1, 1)


def test_ambiguous_match_is_an_error(conn, tmp_path):
    repo.save_customer(conn, Customer(full_name="Ola Nordmann", place="x"))
    repo.save_customer(conn, Customer(full_name="Ola Nordmann", place="y"))
    sheet = read_sheet(make_xlsx(tmp_path / "k.xlsx", [HEADERS, ROW_B]))
    s = import_customers(conn, sheet, MERGE)
    assert len(s.errors) == 1 and "samme Firma og Fullt navn" in s.errors[0]


def test_replace(conn, tmp_path):
    repo.save_customer(conn, Customer(company="Gammel"))
    sheet = read_sheet(make_xlsx(tmp_path / "k.xlsx", [HEADERS, ROW_A, ROW_B]))
    s = import_customers(conn, sheet, REPLACE)
    assert (s.deleted, s.new) == (1, 2)
    assert "Gammel" not in {c.company for c in repo.list_customers(conn)}
    assert "Slettet før import: 1" in s.text()


def test_bad_coordinates_are_errors(conn, tmp_path):
    sheet = read_sheet(make_xlsx(tmp_path / "k.xlsx", [["Firma", "Breddegrad", "Lengdegrad"], ["A", "59,6", ""],
                                                        ["B", "abc", "10"], ["C", "59,6", "10,7"]]))
    s = import_customers(conn, sheet, MERGE)
    assert s.new == 1 and len(s.errors) == 2
    c = repo.list_customers(conn)[0]
    assert (c.lat, c.lon, c.geocode_source) == (59.6, 10.7, "manuell")


def test_export_round_trip(conn, tmp_path):
    lk = lookups(conn)
    a = repo.save_customer(conn, Customer(company="A", postcode="0150", kommunenr="0301", org_nr="923609016",
                                          notes="notat", status_id=lk.statuses[1].id, consent_mailings=True,
                                          consent_date="2026-11-24",
                                          tag_ids=frozenset({tag_id(conn, "Frukt", "Eple"),
                                                             tag_id(conn, "Frukt", "Plomme"),
                                                             tag_id(conn, "Region", "Sogn og Fjordane")})))
    repo.save_customer(conn, Customer(company="B"))
    repo.save_geocode(conn, a.id, a.address_key(), 59.9, 10.75, "gnr_bnr", "x")
    lk = lookups(conn)
    path = excel_io.export_customers(tmp_path / "ut.xlsx", repo.list_customers(conn), lk)
    sheet = read_sheet(path, lk=lk)
    inc = excel_io.row_to_customer(sheet.rows[0][1], lk)
    c = inc.customer
    assert (c.postcode, c.kommunenr, c.org_nr, c.notes) == ("0150", "0301", "923609016", "notat")
    assert (c.lat, c.lon, c.geocode_source) == (59.9, 10.75, "gnr_bnr")
    assert inc.status == "Støttemedlem" and inc.consent is True and inc.consent_date == "2026-11-24"
    assert sorted(inc.tags.values()) == [["Eple", "Plomme"], ["Sogn og Fjordane"]]
    s = import_customers(conn, sheet, MERGE)
    assert (s.new, s.updated, s.unchanged, s.errors) == (0, 0, 2, [])
    assert s.new_statuses == [] and s.new_tags == []


def test_status_and_tag_columns_merge(conn, tmp_path):
    rows = [HEADERS, [*ROW_A[:2], "Medlem", *ROW_A[3:], "Plommer og kirsebær, EPLE"],
            [*ROW_B[:2], "støttemedlem", *ROW_B[3:], "moreller / bringebær"]]
    s = import_customers(conn, read_sheet(make_xlsx(tmp_path / "k.xlsx", rows), lk=lookups(conn)), MERGE)
    assert s.new == 2 and s.new_statuses == [] and s.new_tags == ["Frukt: Bringebær"]
    lk = lookups(conn)
    frukt = lk.category_by_name("Frukt").id
    by_name = {c.full_name: c for c in repo.list_customers(conn)}
    kari, ola = by_name["Kari Nordmann"], by_name["Ola Nordmann"]
    assert lk.tag_names(kari.tag_ids, frukt) == ["Eple", "Plomme", "Kirsebær"]
    assert lk.tag_names(ola.tag_ids, frukt) == ["Morell", "Bringebær"]  # moreller = Morell, not Kirsebær
    assert lk.status_name(ola.status_id) == "Støttemedlem"
    # an old 11-column file without Kategori values does not touch status or tags
    old_row = [*ROW_A[:2], "", *ROW_A[3:]]
    again = import_customers(conn, read_sheet(make_xlsx(tmp_path / "old.xlsx", [OLD_HEADERS, old_row]),
                                              lk=lk), MERGE)
    assert again.unchanged == 1
    assert repo.get_customer(conn, kari.id).tag_ids == kari.tag_ids
    # the file's values win for the categories in the file; other categories are kept
    region = tag_id(conn, "Region", "Østafjells")
    repo.set_tags(conn, kari.id, kari.tag_ids | {region})
    import_customers(conn, read_sheet(make_xlsx(tmp_path / "k2.xlsx", [HEADERS, [*ROW_A, "pære"]]),
                                      lk=lookups(conn)), MERGE)
    lk = lookups(conn)
    tags = repo.get_customer(conn, kari.id).tag_ids
    assert lk.tag_names(tags, frukt) == ["Pære"] and region in tags


def test_region_suffix_in_firma_becomes_a_tag_on_import(conn, tmp_path):
    region = tag_id(conn, "Region", "Østafjells")
    old = repo.save_customer(conn, Customer(company="Testgård AS", full_name="Kari Nordmann", tag_ids={region}))
    row = ["Testgård AS, Østafjells", *ROW_A[1:8], "", "", ""]
    row[7] = None  # no org.nr: matched on Firma + Fullt navn
    s = import_customers(conn, read_sheet(make_xlsx(tmp_path / "k.xlsx", [OLD_HEADERS, row]), lk=lookups(conn)),
                         MERGE)
    assert (s.new, s.updated, s.regions_from_company) == (0, 1, 1)
    c = repo.get_customer(conn, old.id)
    assert c.company == "Testgård AS" and region in c.tag_ids
    # an unknown suffix is left alone
    row[0] = "Annen AS, Ukjent"
    import_customers(conn, read_sheet(make_xlsx(tmp_path / "k2.xlsx", [OLD_HEADERS, row]), lk=lookups(conn)), MERGE)
    assert "Annen AS, Ukjent" in {c.company for c in repo.list_customers(conn)}


def test_consent_columns(conn, tmp_path):
    rows = [["Firma", "Samtykke e-post", "Samtykkedato"], ["A", "Ja", "24.11.2026"], ["B", "nei", ""],
            ["C", "kanskje", ""], ["D", "", "32.13.2026"]]
    s = import_customers(conn, read_sheet(make_xlsx(tmp_path / "k.xlsx", rows)), MERGE)
    assert s.new == 2 and len(s.errors) == 2
    by = {c.company: c for c in repo.list_customers(conn)}
    assert by["A"].consent_mailings and by["A"].consent_date == "2026-11-24"
    assert not by["B"].consent_mailings


def test_export_options_and_text_cells(conn, tmp_path):
    from openpyxl import load_workbook

    repo.save_customer(conn, Customer(company="A", postcode="0150", kommunenr="0301", org_nr="923609016",
                                      phone="04712345", notes="n", tag_ids={tag_id(conn, "Frukt", "Eple")},
                                      lat=59.9, lon=10.7, geocode_source="manuell"))
    customers = repo.list_customers(conn)
    lk = lookups(conn)
    path = excel_io.export_customers(tmp_path / "a.xlsx", customers, lk, coordinates=False, notes=False)
    ws = load_workbook(path).active
    assert [c.value for c in ws[1]] == EXPORT_HEADERS
    assert ws[1][0].font.bold and ws.auto_filter.ref == "A1:O2"
    row = {h: c for h, c in zip(EXPORT_HEADERS, ws[2])}
    for header in ("Postnummer", "Kommunenr", "Org.nr", "Telefon - Mobilnr.", "Frukt"):
        assert row[header].number_format == "@" and isinstance(row[header].value, str)
    assert row["Postnummer"].value == "0150" and row["Telefon - Mobilnr."].value == "04712345"
    assert row["Frukt"].value == "Eple" and row["Samtykke e-post"].value == "Nei"
    ws = load_workbook(excel_io.export_customers(tmp_path / "b.xlsx", customers, lk, coordinates=True,
                                                 notes=False)).active
    assert [c.value for c in ws[1]][15:] == ["Breddegrad", "Lengdegrad", "Koordinatkilde"]
    assert ws["P2"].value == 59.9

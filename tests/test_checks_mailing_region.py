from kundedb import checks, mailing, region
from kundedb.models import Customer, Lookups, Status, TagCategory, TagValue

LK = Lookups([Status(1, "Medlem", "#fff", "#000")], [TagCategory(10, "Frukt")], [TagValue(11, 10, "Eple")])


def test_kontroll_checks():
    people = [
        Customer(id=1, company="A", email="a@b.no", phone="1", lat=1, lon=1, postcode="1430", kommunenr="3218",
                 org_nr="923609016", status_id=1, tag_ids=frozenset({11})),
        Customer(id=2, company=" a ", email="feil", postcode="143", kommunenr="32", org_nr="923609017"),
        Customer(id=3, full_name="Ola", org_nr="923 609 016", status_id=99, tag_ids=frozenset({999})),
    ]
    r = checks.run(people, LK)
    assert r["missing_email"] == {3} and r["invalid_email"] == {2}
    assert r["missing_phone"] == {2, 3} and r["missing_coords"] == {2, 3}
    assert r["invalid_postcode"] == {2} and r["invalid_kommunenr"] == {2} and r["invalid_org_nr"] == {2}
    assert r["duplicate_org_nr"] == {1, 3} and r["duplicate_name"] == {1, 2}
    assert r["no_status"] == {2, 3} and r["no_tags"] == {2, 3}  # deleted status/tag ids count as none
    assert checks.customers_with_issues(r) == {1, 2, 3}
    assert [c.key for c in checks.issues_for(1, r)] == ["duplicate_org_nr", "duplicate_name"]
    assert list(r) == [c.key for c in checks.CHECKS]


def test_email_list_skips_and_reports():
    people = [Customer(id=1, email="a@b.no", consent_mailings=True), Customer(id=2, email="c@d.no"),
              Customer(id=3, consent_mailings=True), Customer(id=4, email="feil", consent_mailings=True),
              Customer(id=5, email=" A@b.no ", consent_mailings=True), Customer(id=6, email="e@f.no",
                                                                                consent_mailings=True)]
    out = mailing.email_list(people)
    assert out.text == "a@b.no; e@f.no"
    assert ([c.id for c in out.no_consent], [c.id for c in out.no_email], [c.id for c in out.invalid]) == (
        [2], [3], [4])
    assert out.skipped == 3 and out.duplicates == 1
    assert out.summary() == ("2 adresse(r) kopiert; hoppet over 3: 1 uten samtykke, 1 uten e-post, "
                             "1 med ugyldig e-post; 1 like adresser tatt med én gang.")
    text, missing = mailing.phone_list([Customer(phone="912 34 567"), Customer(), Customer(phone="912  34 567"),
                                        Customer(phone="+47 1")])
    assert (text, missing) == ("912 34 567\n+47 1", 1)
    assert mailing.mailto_url(Customer(email="kari+x@b.no")) == "mailto:kari+x@b.no"
    assert mailing.mailto_url(Customer()) is None


def test_region_candidates_preview():
    people = [Customer(id=1, company="Testgård AS, Østafjells"), Customer(id=2, company="Bær, østafjells"),
              Customer(id=3, company="Frukt, R-Rogaland"), Customer(id=4, company="Solo AS, Vestfold"),
              Customer(id=5, company="Uten region"), Customer(id=6, company="Gate 12, 1430"),
              Customer(id=7, company=", Bare region")]
    got = {c.customer_id: (c.new_company, c.region, c.selected) for c in region.candidates(people, ["R-Rogaland"])}
    assert got == {1: ("Testgård AS", "Østafjells", True), 2: ("Bær", "østafjells", True),
                   3: ("Frukt", "R-Rogaland", True), 4: ("Solo AS", "Vestfold", False)}
    assert region.strip_known_region("Gård AS, ØSTAFJELLS", ["Østafjells"]) == ("Gård AS", "Østafjells")
    assert region.strip_known_region("Gård AS, Annet", ["Østafjells"]) == ("Gård AS, Annet", None)

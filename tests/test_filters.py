from kundedb.filters import (
    AND, CONTAINS, EMPTY, EQUALS, HAS_NOT_TAG, HAS_TAG, IS, IS_NOT, NO_STATUS, NOT_EMPTY, NOT_EQUALS, ONE_OF, OR,
    STARTS, STATUS, Criterion, FilterSpec, Selection, legacy_selection, search_matches, tag_field,
)
from kundedb.models import Customer, Lookups, Status, TagCategory, TagValue

LK = Lookups(
    [Status(1, "Medlem", "#fff", "#000", 1), Status(2, "Støttemedlem", "#fff", "#000", 2)],
    [TagCategory(10, "Region", 1, True, "region"), TagCategory(20, "Frukt", 2, True, "fruit")],
    [TagValue(11, 10, "Østafjells"), TagValue(12, 10, "Rogaland"), TagValue(21, 20, "Eple"),
     TagValue(22, 20, "Plomme"), TagValue(23, 20, "Kirsebær"), TagValue(24, 20, "Morell")],
)
A = Customer(id=1, company="Testgård AS", status_id=1, postcode="1430", place="Ås", notes="Har tunnel",
             tag_ids=frozenset({11, 21}))
B = Customer(id=2, full_name="Ola Nordmann", status_id=2, postcode="0150", lat=59.9, lon=10.7,
             geocode_source="adresse", tag_ids=frozenset({12, 21, 22}))
C = Customer(id=3, company="Uten noe")
ALL = (A, B, C)
REGION, FRUKT = tag_field(10), tag_field(20)


def hits(spec):
    return [c.id for c in ALL if spec.matches(c, LK)]


def test_text_operators():
    assert hits(FilterSpec([Criterion("company", CONTAINS, "TESTGÅRD")])) == [1]
    assert hits(FilterSpec([Criterion("postcode", STARTS, "14")])) == [1]
    assert hits(FilterSpec([Criterion("postcode", NOT_EQUALS, "1430")])) == [2, 3]
    assert hits(FilterSpec([Criterion("company", EMPTY)])) == [2]
    assert hits(FilterSpec([Criterion("company", NOT_EMPTY)])) == [1, 3]
    assert hits(FilterSpec([Criterion("postcode", ONE_OF, "0150, 9999")])) == [2]
    assert hits(FilterSpec([Criterion("coordinates", EMPTY)])) == [1, 3]
    assert hits(FilterSpec([Criterion("geocode_source", EQUALS, "Adresse")])) == [2]


def test_status_operators():
    assert hits(FilterSpec([Criterion(STATUS, IS, ids=[1])])) == [1]
    assert hits(FilterSpec([Criterion(STATUS, IS, ids=[1, 2])])) == [1, 2]
    assert hits(FilterSpec([Criterion(STATUS, IS_NOT, ids=[1])])) == [2, 3]
    assert hits(FilterSpec([Criterion(STATUS, EMPTY)])) == [3]
    assert hits(FilterSpec([Criterion(STATUS, NOT_EMPTY)])) == [1, 2]
    # a deleted status id is ignored: the criterion is incomplete
    assert FilterSpec([Criterion(STATUS, IS, ids=[99])]).is_empty(LK)


def test_tag_operators():
    assert hits(FilterSpec([Criterion(FRUKT, HAS_TAG, ids=[21])])) == [1, 2]
    assert hits(FilterSpec([Criterion(FRUKT, HAS_TAG, ids=[22, 23])])) == [2]
    assert hits(FilterSpec([Criterion(FRUKT, HAS_NOT_TAG, ids=[22])])) == [1, 3]
    assert hits(FilterSpec([Criterion(REGION, EMPTY)])) == [3]
    assert hits(FilterSpec([Criterion(REGION, NOT_EMPTY)])) == [1, 2]
    # ids from another category don't count
    assert FilterSpec([Criterion(REGION, HAS_TAG, ids=[21])]).is_empty(LK)
    both = FilterSpec([Criterion(FRUKT, HAS_TAG, ids=[21]), Criterion(REGION, HAS_TAG, ids=[12])], AND)
    assert hits(both) == [2]


def test_renamed_tag_keeps_working():
    spec = FilterSpec([Criterion(FRUKT, HAS_TAG, ids=[22])])
    renamed = Lookups(LK.statuses, LK.categories, [v if v.id != 22 else TagValue(22, 20, "Plommer") for v in LK.values])
    assert [c.id for c in ALL if spec.matches(c, renamed)] == [2]
    assert "Plommer" in spec.criteria[0].describe(renamed)


def test_combine_and_incomplete_rows():
    rows = [Criterion(STATUS, IS, ids=[1]), Criterion("postcode", EQUALS, "0150")]
    assert hits(FilterSpec(rows, AND)) == []
    assert hits(FilterSpec(rows, OR)) == [1, 2]
    assert hits(FilterSpec([Criterion(STATUS, IS, ids=[1]), Criterion("place", CONTAINS, " ")])) == [1]
    assert hits(FilterSpec([Criterion("place", CONTAINS, "")])) == []
    assert FilterSpec([Criterion("place", ONE_OF, " , ")]).is_empty(LK)


def test_selection_combines_status_quick_and_advanced():
    def sel(**kw):
        return [c.id for c in ALL if Selection(**kw).matches(c, LK)]

    assert sel() == [1, 2, 3]
    assert sel(status=2) == [2]
    assert sel(status=NO_STATUS) == [3]
    assert sel(quick=[Criterion(FRUKT, HAS_TAG, ids=[21])]) == [1, 2]
    assert sel(quick=[Criterion(FRUKT, HAS_TAG, ids=[21]), Criterion(REGION, HAS_TAG, ids=[11])]) == [1]
    adv = FilterSpec([Criterion("postcode", EQUALS, "0150"), Criterion("company", EMPTY)], OR)
    assert sel(quick=[Criterion(FRUKT, HAS_TAG, ids=[21])], advanced=adv) == [2]
    s = Selection(status=1, quick=[Criterion(FRUKT, HAS_TAG, ids=[21])], advanced=adv)
    assert Selection.from_dict(s.to_dict()) == s
    assert s.describe(LK)[0] == "Status er Medlem"


def test_search_includes_status_and_tags():
    assert search_matches(A, "")
    assert search_matches(A, "testgård tunnel")
    assert not search_matches(A, "testgård ola")
    assert search_matches(B, "0150")
    assert search_matches(B, "plomme rogaland", LK)
    assert search_matches(B, "støttemedlem", LK)
    assert not search_matches(A, "plomme", LK)


def test_legacy_filters_are_converted():
    data = {"combine": "ELLER", "criteria": [
        {"field": "category", "operator": "er lik", "value": "medlem"},
        {"field": "fruit", "operator": "en av", "value": "plommer, moreller"},
        {"field": "postcode", "operator": "starter med", "value": "14"},
        {"field": "category", "operator": "starter med", "value": "M"},
    ]}
    selection, notes = legacy_selection(data, LK)
    crits = selection.advanced.criteria
    assert selection.advanced.combine == OR
    assert crits[0] == Criterion(STATUS, IS, ids=[1])
    assert crits[1] == Criterion(FRUKT, HAS_TAG, ids=[22, 24])
    assert crits[2] == Criterion("postcode", STARTS, "14")
    assert notes == ["Kategori starter med «M»"]


def test_kommune_field_uses_todays_number():
    from kundedb.filters import KOMMUNE

    a = Customer(id=1, kommunenr="4020")
    old = Customer(id=2, kommunenr="0821")  # Bø i Telemark, now Midt-Telemark
    other = Customer(id=3, kommunenr="3218")
    unknown = Customer(id=4)
    people = (a, old, other, unknown)

    def ids(op, *nrs):
        spec = FilterSpec([Criterion(KOMMUNE, op, ids=list(nrs))])
        return [c.id for c in people if spec.matches(c, LK)]

    assert ids(IS, 4020) == [1, 2]
    assert ids(IS_NOT, 4020) == [3, 4]
    assert ids(EMPTY) == [4] and ids(NOT_EMPTY) == [1, 2, 3]
    assert FilterSpec([Criterion(KOMMUNE, IS, ids=[9999])]).is_empty(LK)
    assert "Midt-Telemark" in Criterion(KOMMUNE, IS, ids=[4020]).describe(LK)
    assert search_matches(old, "midt-telemark", LK)
    combined = Selection(status=None, quick=[Criterion(KOMMUNE, IS, ids=[4020])],
                         advanced=FilterSpec([Criterion(FRUKT, HAS_TAG, ids=[21])]))
    assert [c.id for c in (replace_tags(a, {21}), replace_tags(old, {22})) if combined.matches(c, LK)] == [1]


def replace_tags(c, tags):
    from dataclasses import replace

    return replace(c, tag_ids=frozenset(tags))

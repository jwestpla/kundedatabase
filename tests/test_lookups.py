import pytest

from kundedb import lookups, repo, selections
from kundedb.filters import HAS_TAG, Criterion, Selection, tag_field
from kundedb.lookups import LookupEditError
from kundedb.models import Customer

from .conftest import tag_id


def test_statuses_add_rename_order_delete(conn):
    sid = lookups.add_status(conn, "  Nytt   lag ")
    lk = lookups.load(conn)
    assert lk.status_by_id[sid].name == "Nytt lag" and lk.statuses[-1].id == sid
    with pytest.raises(LookupEditError):
        lookups.add_status(conn, "medlem")
    with pytest.raises(LookupEditError):
        lookups.update_status(conn, sid, "STØTTEMEDLEM", "#fff", "#000")  # æøå compared ignoring case too
    lookups.update_status(conn, sid, "Laget", "#FFFFFF", "#000000")
    lookups.move_status(conn, sid, -1)
    assert [s.name for s in lookups.load(conn).statuses][-2] == "Laget"
    c = repo.save_customer(conn, Customer(company="A", status_id=sid))
    assert lookups.status_usage(conn)[sid] == 1
    assert lookups.delete_status(conn, sid, None) == 1
    assert repo.get_customer(conn, c.id).status_id is None and sid not in lookups.load(conn).status_by_id


def test_tag_values_rename_merge_delete_with_counts(conn):
    lk = lookups.load(conn)
    frukt = lk.category_by_name("Frukt").id
    eple, epler = tag_id(conn, "Frukt", "Eple"), tag_id(conn, "Frukt", "epler")
    a = repo.save_customer(conn, Customer(company="A", tag_ids={eple}))
    b = repo.save_customer(conn, Customer(company="B", tag_ids={epler}))
    c = repo.save_customer(conn, Customer(company="C", tag_ids={eple, epler}))
    assert lookups.tag_usage(conn)[eple] == 2 and lookups.tag_usage(conn)[epler] == 2
    with pytest.raises(LookupEditError, match="Slå sammen"):
        lookups.rename_value(conn, epler, "EPLE")
    sid = selections.save(conn, "Eplekunder", Selection(quick=[Criterion(tag_field(frukt), HAS_TAG, ids=[epler])]))
    assert lookups.merge_values(conn, [epler], eple) == 2
    assert lookups.tag_usage(conn)[eple] == 3
    assert {repo.get_customer(conn, x.id).tag_ids for x in (a, b, c)} == {frozenset({eple})}
    saved = selections.list_saved(conn)[0]
    assert saved.id == sid and saved.selection.quick[0].ids == [eple]  # the saved selection follows the merge
    lookups.rename_value(conn, eple, "Epler")
    assert lookups.load(conn).value_by_id[eple].name == "Epler"
    assert lookups.delete_value(conn, eple) == 3
    assert repo.get_customer(conn, a.id).tag_ids == frozenset()


def test_merge_across_categories_is_refused(conn):
    with pytest.raises(LookupEditError):
        lookups.merge_values(conn, [tag_id(conn, "Region", "Vest")], tag_id(conn, "Frukt", "Eple"))


def test_categories(conn):
    cid = lookups.add_category(conn, "Produksjon", quick_filter=False)
    vid = lookups.add_value(conn, cid, "Økologisk")
    with pytest.raises(LookupEditError):
        lookups.add_value(conn, cid, "økologisk")
    assert lookups.get_or_add_value(conn, cid, " ØKOLOGISK ") == (vid, False)
    c = repo.save_customer(conn, Customer(company="A", tag_ids={vid}))
    lookups.update_category(conn, cid, "Drift", True)
    lk = lookups.load(conn)
    assert lk.category_by_id[cid].name == "Drift" and lk.category_by_id[cid].quick_filter
    assert lookups.delete_category(conn, cid) == 1
    assert repo.get_customer(conn, c.id).tag_ids == frozenset()
    with pytest.raises(LookupEditError):
        lookups.update_category(conn, lk.category_by_name("Frukt").id, "region", True)

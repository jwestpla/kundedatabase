import json

import pytest

from kundedb import lookups, selections
from kundedb.filters import HAS_TAG, IS, STATUS, Criterion, FilterSpec, Selection, tag_field

from .conftest import tag_id


def test_save_load_rename_delete(conn):
    lk = lookups.load(conn)
    sel = Selection(status=lk.statuses[0].id,
                    quick=[Criterion(tag_field(lk.category_by_name("Frukt").id), HAS_TAG, ids=[tag_id(conn, "Frukt", "Eple")])],
                    advanced=FilterSpec([Criterion("postcode", "starter med", "14")]))
    sid = selections.save(conn, " Epler  i Ås ", sel)
    assert selections.list_saved(conn)[0].name == "Epler i Ås"
    assert selections.find(conn, "epler i ås").selection == sel
    with pytest.raises(selections.SelectionError):
        selections.save(conn, "EPLER I ÅS", sel)
    selections.save(conn, "Epler i Ås", Selection(), replace=True)
    assert selections.find(conn, "Epler i Ås").selection == Selection()
    selections.rename(conn, sid, "Nytt navn")
    selections.delete(conn, sid)
    assert selections.list_saved(conn) == []


def test_legacy_file_is_moved_into_the_database(conn, tmp_path):
    path = tmp_path / "utvalg.json"
    path.write_text(json.dumps({"version": 1, "filters": {"Medlemmer": {"combine": "OG", "criteria": [
        {"field": "category", "operator": "er lik", "value": "Medlem"}]}}}), encoding="utf-8")
    count, notes = selections.import_legacy_file(conn, path, lookups.load(conn))
    assert (count, notes) == (1, [])
    crit = selections.find(conn, "Medlemmer").selection.advanced.criteria[0]
    assert crit.field == STATUS and crit.operator == IS and len(crit.ids) == 1
    assert not path.exists() and path.with_suffix(".json.flyttet").exists()
    assert selections.import_legacy_file(conn, path, lookups.load(conn)) == (0, [])

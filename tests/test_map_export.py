import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime

from kundedb import map_export
from kundedb.map_export import NO_CATEGORY, build_pins, kml, leaflet_html, write_map_file
from kundedb.models import Customer, Lookups, Status, TagCategory, TagValue

EVIL = '</script><script>alert("x")</script> & <b>'
LK = Lookups([Status(1, "Medlem", "#E3F1E6", "#1F5A35", 1), Status(2, "Støttemedlem", "#E5EDF7", "#284B7A", 2)],
             [TagCategory(20, "Frukt", 1)], [TagValue(21, 20, "Eple"), TagValue(22, 20, "Plomme")])
CUSTOMERS = [
    Customer(id=1, company="Testgård AS", full_name="Kari Testesen", status_id=1, tag_ids=frozenset({21, 22}),
             lat=59.9, lon=10.7,
             phone="91234567", email="kari@example.com", address="Testvegen 1", postcode="0150", place="Oslo"),
    Customer(id=2, full_name=EVIL, status_id=1, lat=60.0, lon=10.8),
    Customer(id=3, company="Bærgård", status_id=2, lat=61.0, lon=7.0),
    Customer(id=4, company="Uten kat", lat=62.0, lon=8.0),
    Customer(id=5, company="Mangler Koordinater", status_id=1),
]


def test_pins_colours_and_missing():
    pins, missing, legend = build_pins(CUSTOMERS, LK)
    assert [c.id for c in missing] == [5]
    assert len(pins) == 4
    by_title = {p.title: p for p in pins}
    assert by_title["Testgård AS"].colour == by_title[EVIL].colour == "#1F5A35"
    assert by_title["Bærgård"].colour == "#284B7A"
    assert by_title["Uten kat"].category == NO_CATEGORY and by_title["Uten kat"].colour == map_export.NO_CATEGORY_COLOUR
    assert [label for label, _ in legend.values()] == ["Medlem", "Støttemedlem", NO_CATEGORY]
    assert by_title["Testgård AS"].name == "Kari Testesen"
    assert by_title["Testgård AS"].address == "Testvegen 1, 0150 Oslo"
    assert by_title["Testgård AS"].tags == "Frukt: Eple, Plomme"
    assert by_title["Testgård AS"].google.endswith("query=59.900000,10.700000")


def _data(html: str) -> dict:
    m = re.search(r"const DATA = (.*?);\n", html)
    return json.loads(m.group(1).replace("<\\/", "</"))


def test_leaflet_html_is_safe_and_complete():
    pins, missing, legend = build_pins(CUSTOMERS, LK)
    html = leaflet_html(pins, missing, legend, "osm", title="Kart <test>")
    assert "</script><script>alert" not in html  # cannot break out of the script element
    assert "<title>Kart &lt;test&gt;</title>" in html
    assert "integrity=" in html and "leaflet@1.9.4" in html
    data = _data(html)
    assert len(data["pins"]) == 4 and data["missing"] == ["Mangler Koordinater"]
    assert any(p["title"] == EVIL for p in data["pins"])  # the text is kept, just inert
    assert "innerHTML" not in html
    assert 'base["OpenStreetMap"].addTo(map)' in html


def test_leaflet_uses_only_free_sources():
    pins, missing, legend = build_pins(CUSTOMERS, LK)
    html = leaflet_html(pins, missing, legend, "kartverket_grey")
    assert 'base["Kartverket gråtone"].addTo(map)' in html
    assert "cache.kartverket.no/v1/wmts/1.0.0/topograatone/default/webmercator/{z}/{y}/{x}.png" in html
    assert "googleapis" not in html and "mt0.google" not in html


def test_kml_is_valid_xml_with_styles():
    pins, _missing, legend = build_pins(CUSTOMERS, LK)
    text = kml(pins, legend)
    root = ET.fromstring(text.encode("utf-8"))
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    marks = root.findall(".//k:Placemark", ns)
    assert len(marks) == 4
    assert {f.find("k:name", ns).text for f in root.findall(".//k:Folder", ns)} == {"Medlem", "Støttemedlem",
                                                                                      NO_CATEGORY}
    names = [m.find("k:name", ns).text for m in marks]
    assert EVIL in names  # escaped in the file, read back intact
    coords = [m.find(".//k:coordinates", ns).text for m in marks]
    assert "10.700000,59.900000,0" in coords  # lon,lat
    assert "Frukt: Eple, Plomme" in text
    assert map_export._kml_colour("#1f77b4") == "ffb4771f"


def test_write_map_file_keeps_newest(tmp_path):
    for second in range(12):
        write_map_file(tmp_path, "<html></html>", datetime(2026, 1, 1, 12, 0, second))
    files = sorted(p.name for p in tmp_path.glob("kart_*.html"))
    assert len(files) == map_export.KEEP_MAP_FILES and files[-1] == "kart_20260101_120011.html"

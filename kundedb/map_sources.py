"""The free background maps, in fallback order. Pure.

Verified 2026-12-06 against https://cache.kartverket.no/v1/wmts/1.0.0/WMTSCapabilities.xml: the layers
`topo` and `topograatone` have the TileMatrixSet `webmercator` (EPSG:3857, TileMatrix 0–18) with the
ResourceURL template .../{layer}/default/{TileMatrixSet}/{TileMatrix}/{TileRow}/{TileCol}.png, i.e.
{z}/{y}/{x}. OpenStreetMap standard tiles are the last fallback (its tile policy: identify the app, few
parallel downloads). No unofficial (e.g. Google) tile URLs.
"""

from __future__ import annotations

from dataclasses import dataclass

KARTVERKET = "https://cache.kartverket.no/v1/wmts/1.0.0/{layer}/default/webmercator/{{z}}/{{y}}/{{x}}.png"


@dataclass(frozen=True)
class MapSource:
    key: str
    label: str
    url: str          # {z}/{x}/{y} placeholders
    attribution: str  # plain text, shown on the map
    attribution_html: str
    max_zoom: int


SOURCES: dict[str, MapSource] = {
    s.key: s for s in (
        MapSource("kartverket_topo", "Kartverket topo", KARTVERKET.format(layer="topo"), "© Kartverket",
                  '&copy; <a href="https://www.kartverket.no/">Kartverket</a>', 18),
        MapSource("kartverket_grey", "Kartverket gråtone", KARTVERKET.format(layer="topograatone"), "© Kartverket",
                  '&copy; <a href="https://www.kartverket.no/">Kartverket</a>', 18),
        MapSource("osm", "OpenStreetMap", "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                  "© OpenStreetMap-bidragsytere",
                  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-bidragsytere', 19),
    )
}
DEFAULT = "kartverket_topo"


def get(key: str | None) -> MapSource:
    return SOURCES.get(key or "", SOURCES[DEFAULT])


def fallback_order(first: str | None) -> list[MapSource]:
    """The chosen source first, then the others in the default order."""
    chosen = get(first)
    return [chosen, *(s for s in SOURCES.values() if s.key != chosen.key)]


def by_label(label: str) -> MapSource | None:
    return next((s for s in SOURCES.values() if s.label == label), None)

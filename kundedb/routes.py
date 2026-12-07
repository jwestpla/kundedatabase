"""Route planning: the route model, the travel-time cache, the schedule (arrival times), Google Maps links,
saving routes, exports (Excel, GPX, KML) and "mark as visited". No tkinter; no network (routing_service does
that, in a worker thread).

Threads: SQLite is used from the main thread only. A travel-time table is made in three steps:
plan_matrix() (main: what the cache has, what is missing) → fetch_missing() (worker: OpenRouteService) →
finish_matrix() (main: store new pairs). The table is keyed by (rounded) coordinates, so reordering the stops
needs nothing new; TravelTable.matrix(points) gives the index-based matrix for the current order, with the
straight-line estimate for any pair it doesn't have.
"""

from __future__ import annotations

import json
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from . import db, routing_service
from .models import Customer, Lookups
from .route_opt import Problem, optimise, route_cost
from .routing_service import ESTIMATE_LABEL, ORS_LABEL, Point, RoutingError  # noqa: F401 (RoutingError re-exported)

CACHE_DAYS = 30
ROUND = 5            # decimals of the cache key (about 1 m)
ORS = "ors"
END_START, END_LAST, END_ADDRESS = "start", "last", "address"
END_LABELS = {END_START: "Tilbake til start", END_LAST: "Slutt hos siste kunde", END_ADDRESS: "Annen adresse"}
GOOGLE_WAYPOINTS_PC, GOOGLE_WAYPOINTS_MOBILE = 9, 3


def _key(p: Point) -> tuple[float, float]:
    return round(p[0], ROUND), round(p[1], ROUND)


# --- Model ----------------------------------------------------------------------------------------------


@dataclass
class Place:
    label: str
    lat: float
    lon: float

    @property
    def point(self) -> Point:
        return self.lat, self.lon


@dataclass
class PlanStop:
    customer: Customer
    visit_minutes: int | None = None   # None = the route's default
    locked: bool = False

    @property
    def point(self) -> Point:
        return self.customer.lat, self.customer.lon  # type: ignore[return-value]


@dataclass
class RoutePlan:
    name: str = ""
    date: str = field(default_factory=lambda: date.today().isoformat())
    departure: str = "08:00"
    visit_minutes: int = 45
    start: Place | None = None
    end_mode: str = END_START
    end: Place | None = None
    stops: list[PlanStop] = field(default_factory=list)   # in the current order
    id: int | None = None

    def end_place(self) -> Place | None:
        if self.end_mode == END_START:
            return self.start
        if self.end_mode == END_ADDRESS:
            return self.end
        return None

    def points(self) -> list[Point]:
        """Matrix nodes: [start], stops…, [end address]. Without a start, node 0 is a 'start anywhere' dummy."""
        pts: list[Point] = [self.start.point if self.start else (0.0, 0.0)]
        pts += [s.point for s in self.stops]
        if self.end_mode == END_ADDRESS and self.end is not None:
            pts.append(self.end.point)
        return pts

    def visit(self, stop: PlanStop) -> int:
        return self.visit_minutes if stop.visit_minutes is None else stop.visit_minutes

    def departure_time(self) -> datetime:
        try:
            h, m = (int(x) for x in self.departure.split(":"))
            return datetime.combine(date.fromisoformat(self.date), datetime.min.time()).replace(hour=h, minute=m)
        except (ValueError, TypeError):
            return datetime.combine(date.today(), datetime.min.time()).replace(hour=8)


# --- Travel times and the cache -------------------------------------------------------------------------


@dataclass
class TravelMatrix:
    """Index-based: seconds[i][j] between points[i] and points[j]."""
    points: list[Point]
    seconds: list[list[float]]
    metres: list[list[float]]
    estimated: set[tuple[int, int]] = field(default_factory=set)  # pairs filled with the straight-line estimate

    def is_estimate(self, i: int, j: int) -> bool:
        return (i, j) in self.estimated


@dataclass
class TravelTable:
    """Driving times by (rounded) coordinates, from OpenRouteService (and its cache)."""
    pairs: dict[tuple[tuple[float, float], tuple[float, float]], tuple[float, float]] = field(default_factory=dict)
    note: str = ""          # why some or all are estimates (no key, quota used up, offline …)

    def matrix(self, points: list[Point], free_start: bool = False) -> TravelMatrix:
        """The matrix for `points` in this order. With free_start, node 0 is a dummy 'start anywhere' (no cost to
        leave from or come back to it)."""
        n = len(points)
        keys = [_key(p) for p in points]
        seconds = [[0.0] * n for _ in range(n)]
        metres = [[0.0] * n for _ in range(n)]
        estimated: set[tuple[int, int]] = set()
        for i in range(n):
            for j in range(n):
                if i == j or keys[i] == keys[j] or (free_start and 0 in (i, j)):
                    continue
                value = self.pairs.get((keys[i], keys[j]))
                if value is None:
                    value = routing_service.estimate(points[i], points[j])
                    estimated.add((i, j))
                seconds[i][j], metres[i][j] = value
        return TravelMatrix(points, seconds, metres, estimated)

    def source_label(self, points: list[Point], free_start: bool = False) -> str:
        m = self.matrix(points, free_start)
        n = len(points) - (1 if free_start else 0)
        pairs = n * (n - 1)
        if pairs <= 0 or not m.estimated:
            return ORS_LABEL
        if len(m.estimated) >= pairs:
            return ESTIMATE_LABEL
        return f"{ORS_LABEL} (noen {ESTIMATE_LABEL.lower()})"


def prune_cache(conn: sqlite3.Connection, days: int = CACHE_DAYS) -> None:
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with db.transaction(conn):
        conn.execute("DELETE FROM travel_cache WHERE fetched_at < ?", (cutoff,))
        conn.execute("DELETE FROM route_geometry_cache WHERE fetched_at < ?", (cutoff,))


def plan_matrix(conn: sqlite3.Connection, points: list[Point], use_service: bool,
                days: int = CACHE_DAYS) -> tuple[dict[tuple[int, int], tuple[float, float]], list[int]]:
    """(cached pairs, rows to fetch). Rows to fetch are the origins with a pair missing from the cache."""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    keys = [_key(p) for p in points]
    known: dict[tuple[int, int], tuple[float, float]] = {}
    wanted = {(a, b) for a in set(keys) for b in set(keys) if a != b}
    found: dict[tuple, tuple[float, float]] = {}
    if wanted:
        lats = sorted({k[0] for k in keys})
        rows = conn.execute(
            f"SELECT from_lat, from_lon, to_lat, to_lon, seconds, metres FROM travel_cache WHERE source = ? "
            f"AND fetched_at >= ? AND from_lat IN ({', '.join('?' * len(lats))})", (ORS, cutoff, *lats))
        for r in rows:
            pair = ((r[0], r[1]), (r[2], r[3]))
            if pair in wanted:
                found[pair] = (r[4], r[5])
    missing_rows: set[int] = set()
    for i, a in enumerate(keys):
        for j, b in enumerate(keys):
            if i == j or a == b:
                continue
            if (a, b) in found:
                known[(i, j)] = found[(a, b)]
            elif use_service:
                missing_rows.add(i)
    return known, sorted(missing_rows)


def fetch_missing(service: routing_service.OpenRouteService | None, points: list[Point], rows: list[int]
                  ) -> tuple[dict[int, list[tuple[float, float] | None]], RoutingError | None]:
    """Worker thread: fetch the missing rows. Returns what was fetched and the error that stopped it (if any)."""
    if service is None or not rows:
        return {}, None
    try:
        return service.matrix_rows(points, rows), None
    except RoutingError as exc:
        return {}, exc


def finish_matrix(conn: sqlite3.Connection, points: list[Point], known: dict[tuple[int, int], tuple[float, float]],
                  fetched: dict[int, list[tuple[float, float] | None]], error: RoutingError | None,
                  note_if_no_service: str = "") -> TravelTable:
    """Main thread: store fetched pairs in the cache and return the table (cached + fetched)."""
    now = db.now_iso()
    table = TravelTable()
    for (i, j), value in known.items():
        table.pairs[(_key(points[i]), _key(points[j]))] = value
    rows_to_store = []
    for i, row in fetched.items():
        for j, value in enumerate(row):
            a, b = _key(points[i]), _key(points[j])
            if i == j or value is None or a == b:
                continue
            table.pairs[(a, b)] = value
            rows_to_store.append((*a, *b, ORS, value[0], value[1], now))
    if rows_to_store:
        with db.transaction(conn):
            conn.executemany("INSERT OR REPLACE INTO travel_cache (from_lat, from_lon, to_lat, to_lon, source, seconds, "
                             "metres, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows_to_store)
    n = len({_key(p) for p in points})
    complete = len(table.pairs) >= n * (n - 1)
    table.note = str(error) if error else ("" if complete else note_if_no_service)
    return table


def geometry_key(points: list[Point]) -> str:
    return ORS + ":" + ";".join(f"{a:.5f},{b:.5f}" for a, b in (_key(p) for p in points))


def cached_geometry(conn: sqlite3.Connection, points: list[Point], days: int = CACHE_DAYS) -> list[Point] | None:
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    row = conn.execute("SELECT geometry FROM route_geometry_cache WHERE key = ? AND fetched_at >= ?",
                       (geometry_key(points), cutoff)).fetchone()
    return [tuple(p) for p in json.loads(row[0])] if row else None  # type: ignore[misc]


def store_geometry(conn: sqlite3.Connection, points: list[Point], line: list[Point]) -> None:
    with db.transaction(conn):
        conn.execute("INSERT OR REPLACE INTO route_geometry_cache (key, geometry, fetched_at) VALUES (?, ?, ?)",
                     (geometry_key(points), json.dumps([[round(a, 6), round(b, 6)] for a, b in line]), db.now_iso()))


# --- Order and schedule ---------------------------------------------------------------------------------


def plan_matrix_of(plan: RoutePlan, table: TravelTable) -> TravelMatrix:
    return table.matrix(plan.points(), free_start=plan.start is None)


def problem(plan: RoutePlan, m: TravelMatrix) -> Problem:
    """The solver problem for the plan's stops (nodes 1..n), with locks at their current positions."""
    n = len(plan.stops)
    if plan.end_mode == END_START:
        end = 0
    elif plan.end_mode == END_ADDRESS and plan.end is not None:
        end = n + 1
    else:
        end = None
    locked = {pos: pos + 1 for pos, s in enumerate(plan.stops) if s.locked}
    return Problem(m.seconds, start=0, stops=list(range(1, n + 1)), end=end, locked=locked)


def fastest_order(plan: RoutePlan, table: TravelTable, time_limit: float = 2.0) -> list[int]:
    """Indexes into plan.stops in the fastest order (locked stops keep their positions)."""
    return [node - 1 for node in optimise(problem(plan, plan_matrix_of(plan, table)), time_limit=time_limit)]


def drive_seconds(plan: RoutePlan, table: TravelTable, order: list[int] | None = None) -> float:
    """Total driving time of the plan's current order (or of `order`, indexes into plan.stops)."""
    p = problem(plan, plan_matrix_of(plan, table))
    nodes = [i + 1 for i in (order if order is not None else range(len(plan.stops)))]
    return route_cost(p, nodes)


@dataclass
class ScheduledStop:
    stop: PlanStop
    arrival: datetime
    departure: datetime
    drive_s: float
    drive_m: float
    estimated: bool


@dataclass
class Schedule:
    stops: list[ScheduledStop]
    drive_s: float
    drive_m: float
    finish: datetime
    last_leg_s: float = 0.0
    last_leg_m: float = 0.0


def schedule(plan: RoutePlan, table: TravelTable) -> Schedule:
    """Arrival and departure per stop in the current order, and the totals (the way to the end included)."""
    m = plan_matrix_of(plan, table)
    t = plan.departure_time()
    prev = 0
    total_s = total_m = 0.0
    out = []
    for k, stop in enumerate(plan.stops, start=1):
        s, d = m.seconds[prev][k], m.metres[prev][k]
        arrival = t + timedelta(seconds=s)
        t = arrival + timedelta(minutes=plan.visit(stop))
        out.append(ScheduledStop(stop, arrival, t, s, d, m.is_estimate(prev, k)))
        total_s += s
        total_m += d
        prev = k
    end = problem(plan, m).end
    last_s = last_m = 0.0
    if end is not None and plan.stops:
        last_s, last_m = m.seconds[prev][end], m.metres[prev][end]
        total_s += last_s
        total_m += last_m
        t += timedelta(seconds=last_s)
    return Schedule(out, total_s, total_m, t, last_s, last_m)


def duration_text(seconds: float) -> str:
    """'3 t 40 min', '25 min'."""
    minutes = int(round(seconds / 60))
    h, mins = divmod(minutes, 60)
    return f"{h} t {mins} min" if h else f"{mins} min"


def difference_text(current_s: float, fastest_s: float) -> str:
    """'Din rekkefølge: 3 t 40 min (+12 min mot raskeste)'."""
    diff = int(round((current_s - fastest_s) / 60))
    if diff <= 0:
        return f"Raskeste rekkefølge: {duration_text(current_s)} kjøring"
    return f"Din rekkefølge: {duration_text(current_s)} (+{diff} min mot raskeste)"


# --- Google Maps links (free, no key) -------------------------------------------------------------------


@dataclass
class LinkPart:
    label: str
    url: str


def google_links(points: list[Point], stop_numbers: list[int | None], per_link: int = GOOGLE_WAYPOINTS_PC
                 ) -> list[LinkPart]:
    """Directions links through `points` in order. A link holds origin + at most `per_link` waypoints +
    destination; longer routes are split, each part starting where the previous one ended.
    `stop_numbers[i]` is the stop number of points[i] (None for start/end), for the labels."""
    if len(points) < 2:
        return []
    step = per_link + 1
    parts = []
    i = 0
    while i < len(points) - 1:
        j = min(i + step, len(points) - 1)
        seg = points[i:j + 1]
        params = {"api": "1", "origin": _ll(seg[0]), "destination": _ll(seg[-1]), "travelmode": "driving"}
        if len(seg) > 2:
            params["waypoints"] = "|".join(_ll(p) for p in seg[1:-1])
        numbers = [n for n in stop_numbers[i + (1 if i else 0): j + 1] if n is not None]
        if i == 0 and stop_numbers[0] is not None:
            numbers = [stop_numbers[0], *numbers]
        rng = (f"stopp {numbers[0]}–{numbers[-1]}" if len(numbers) > 1 else f"stopp {numbers[0]}") if numbers \
            else "til slutt"
        parts.append(LinkPart(rng, "https://www.google.com/maps/dir/?" + urlencode(params, safe=",|")))
        i = j
    if len(parts) > 1:
        for k, part in enumerate(parts, start=1):
            part.label = f"Del {k}: {part.label}"
    else:
        parts[0].label = "Hele ruten"
    return parts


def _ll(p: Point) -> str:
    return f"{p[0]:.6f},{p[1]:.6f}"


def plan_points(plan: RoutePlan) -> tuple[list[Point], list[int | None]]:
    """The points of the route in driving order, with stop numbers (None for start/end)."""
    pts: list[Point] = []
    nums: list[int | None] = []
    if plan.start:
        pts.append(plan.start.point)
        nums.append(None)
    for k, s in enumerate(plan.stops, start=1):
        pts.append(s.point)
        nums.append(k)
    end = plan.end_place()
    if end is not None and plan.stops:
        pts.append(end.point)
        nums.append(None)
    return pts, nums


# --- Saving routes --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SavedRoute:
    id: int
    name: str
    date: str
    stops: int
    updated: str


def save_route(conn: sqlite3.Connection, plan: RoutePlan) -> int:
    start, end = plan.start, plan.end if plan.end_mode == END_ADDRESS else None
    existing = {r[0] for r in conn.execute("SELECT id FROM customer")}
    stops = [s for s in plan.stops if s.customer.id in existing]  # a customer may have been deleted meanwhile
    values = (plan.name.strip() or f"Rute {plan.date}", plan.date, plan.departure, plan.visit_minutes,
              start.label if start else None, start.lat if start else None, start.lon if start else None,
              plan.end_mode, end.label if end else None, end.lat if end else None, end.lon if end else None)
    with db.transaction(conn):
        if plan.id is None:
            plan.id = conn.execute(
                "INSERT INTO routes (name, date, departure, visit_minutes, start_address, start_lat, start_lon, "
                "end_mode, end_address, end_lat, end_lon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values).lastrowid
        else:
            conn.execute("UPDATE routes SET name = ?, date = ?, departure = ?, visit_minutes = ?, start_address = ?, "
                         "start_lat = ?, start_lon = ?, end_mode = ?, end_address = ?, end_lat = ?, end_lon = ?, "
                         "updated = ? WHERE id = ?", (*values, db.now_iso(), plan.id))
            conn.execute("DELETE FROM route_stops WHERE route_id = ?", (plan.id,))
        conn.executemany("INSERT INTO route_stops (route_id, position, customer_id, visit_minutes, locked) "
                         "VALUES (?, ?, ?, ?, ?)",
                         [(plan.id, k, s.customer.id, s.visit_minutes, int(s.locked)) for k, s in enumerate(stops)])
    return plan.id  # type: ignore[return-value]


def list_routes(conn: sqlite3.Connection) -> list[SavedRoute]:
    rows = conn.execute("SELECT r.id, r.name, r.date, r.updated, (SELECT COUNT(*) FROM route_stops s "
                        "WHERE s.route_id = r.id) FROM routes r ORDER BY r.date DESC, r.id DESC")
    return [SavedRoute(r[0], r[1], r[2], r[4], r[3]) for r in rows]


def load_route(conn: sqlite3.Connection, route_id: int, customers: dict[int, Customer]) -> RoutePlan | None:
    """A saved route; stops whose customer was deleted or has no coordinates any more are left out."""
    r = conn.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
    if r is None:
        return None
    start = Place(r["start_address"] or "Start", r["start_lat"], r["start_lon"]) if r["start_lat"] is not None else None
    end = Place(r["end_address"] or "Slutt", r["end_lat"], r["end_lon"]) if r["end_lat"] is not None else None
    stops = []
    for s in conn.execute("SELECT * FROM route_stops WHERE route_id = ? ORDER BY position", (route_id,)):
        c = customers.get(s["customer_id"])
        if c is not None and c.has_coordinates:
            stops.append(PlanStop(c, s["visit_minutes"], bool(s["locked"])))
    return RoutePlan(r["name"], r["date"], r["departure"], r["visit_minutes"], start, r["end_mode"], end, stops,
                     r["id"])


def delete_route(conn: sqlite3.Connection, route_id: int) -> None:
    with db.transaction(conn):
        conn.execute("DELETE FROM routes WHERE id = ?", (route_id,))


def mark_visited(conn: sqlite3.Connection, plan: RoutePlan, lk: Lookups, user: str = "") -> int:
    """A 'Besøk' contact log entry (on the route's date) for every stop. Returns the number written."""
    from . import contacts

    visit_type = next((t for t in lk.contact_types if t.name.casefold() == "besøk"), None) or lk.contact_types[0]
    text = f"Besøk (rute «{plan.name}»)" if plan.name else "Besøk (rute)"
    with db.transaction(conn):
        for stop in plan.stops:
            contacts.save_entry(conn, contacts.Entry(None, stop.customer.id, plan.date, visit_type.id, text,  # type: ignore[arg-type]
                                                     round(plan.visit(stop) / 60, 2), user))
    return len(plan.stops)


# --- Exports --------------------------------------------------------------------------------------------


def _address(c: Customer) -> str:
    town = " ".join(filter(None, (c.postcode, c.place)))
    return ", ".join(filter(None, (c.address, town)))


def export_rows(plan: RoutePlan, sched: Schedule) -> list[dict[str, object]]:
    rows = []
    for k, s in enumerate(sched.stops, start=1):
        c = s.stop.customer
        rows.append({"Nr": k, "Ankomst": s.arrival.strftime("%H:%M"), "Avreise": s.departure.strftime("%H:%M"),
                     "Firma": c.company or "", "Navn": c.full_name or "", "Adresse": _address(c),
                     "Telefon": c.phone or "", "Kjøring (min)": round(s.drive_s / 60),
                     "Km": round(s.drive_m / 1000, 1), "Besøk (min)": plan.visit(s.stop),
                     "Breddegrad": c.lat, "Lengdegrad": c.lon, "Notat": (c.notes or "").replace("\n", " ")})
    return rows


def export_excel(path: Path | str, plan: RoutePlan, sched: Schedule, links: list[LinkPart]) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Rute"
    rows = export_rows(plan, sched)
    headers = list(rows[0]) if rows else ["Nr", "Firma"]
    ws.append([f"{plan.name or 'Rute'} – {date.fromisoformat(plan.date):%d.%m.%Y}, avreise {plan.departure}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"Start: {plan.start.label if plan.start else '–'}    Slutt: "
               f"{(plan.end_place().label if plan.end_place() else 'hos siste kunde')}"])
    ws.append([])
    ws.append(headers)
    for cell in ws[4]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append([row[h] for h in headers])
    ws.append([])
    ws.append(["Totalt", f"{len(rows)} stopp", f"{duration_text(sched.drive_s)} kjøring",
               f"{sched.drive_m / 1000:.0f} km", f"ferdig {sched.finish:%H:%M}"])
    for part in links:
        ws.append([part.label, part.url])
    for col in ws.columns:
        width = max((len(str(c.value or "")) for c in col[3:]), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 8), 50)
    path = Path(path)
    wb.save(path)
    return path


def export_gpx(plan: RoutePlan, line: list[Point] | None = None) -> str:
    """GPX 1.1: one waypoint per stop (numbered), a route (rte) in driving order, and the road line as a track."""
    ns = "http://www.topografix.com/GPX/1/1"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}gpx", version="1.1", creator="Kundedatabase")
    meta = ET.SubElement(root, f"{{{ns}}}metadata")
    ET.SubElement(meta, f"{{{ns}}}name").text = plan.name or f"Rute {plan.date}"
    pts, nums = plan_points(plan)
    stops = iter(plan.stops)
    named = []
    for k, (p, n) in enumerate(zip(pts, nums)):
        if n is None:
            named.append((p, "Start" if k == 0 else "Slutt", ""))
        else:
            c = next(stops).customer
            named.append((p, f"{n}. {c.title}", _address(c)))
    for p, name, desc in named:
        wpt = ET.SubElement(root, f"{{{ns}}}wpt", lat=f"{p[0]:.6f}", lon=f"{p[1]:.6f}")
        ET.SubElement(wpt, f"{{{ns}}}name").text = name
        if desc:
            ET.SubElement(wpt, f"{{{ns}}}desc").text = desc
    rte = ET.SubElement(root, f"{{{ns}}}rte")
    ET.SubElement(rte, f"{{{ns}}}name").text = plan.name or f"Rute {plan.date}"
    for p, name, _desc in named:
        pt = ET.SubElement(rte, f"{{{ns}}}rtept", lat=f"{p[0]:.6f}", lon=f"{p[1]:.6f}")
        ET.SubElement(pt, f"{{{ns}}}name").text = name
    if line and len(line) > 1:
        trk = ET.SubElement(root, f"{{{ns}}}trk")
        ET.SubElement(trk, f"{{{ns}}}name").text = "Kjørerute"
        seg = ET.SubElement(trk, f"{{{ns}}}trkseg")
        for lat, lon in line:
            ET.SubElement(seg, f"{{{ns}}}trkpt", lat=f"{lat:.6f}", lon=f"{lon:.6f}")
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def export_kml(plan: RoutePlan, line: list[Point] | None = None) -> str:
    """KML 2.2 for Google My Maps / Google Earth: numbered placemarks and the route line."""
    ns = "http://www.opengis.net/kml/2.2"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}kml")
    doc = ET.SubElement(root, f"{{{ns}}}Document")
    ET.SubElement(doc, f"{{{ns}}}name").text = plan.name or f"Rute {plan.date}"
    style = ET.SubElement(doc, f"{{{ns}}}Style", id="linje")
    ls = ET.SubElement(style, f"{{{ns}}}LineStyle")
    ET.SubElement(ls, f"{{{ns}}}color").text = "ff456b2e"  # #2E6B45 as aabbggrr
    ET.SubElement(ls, f"{{{ns}}}width").text = "4"
    pts, nums = plan_points(plan)
    stops = iter(plan.stops)
    for k, (p, n) in enumerate(zip(pts, nums)):
        mark = ET.SubElement(doc, f"{{{ns}}}Placemark")
        if n is None:
            ET.SubElement(mark, f"{{{ns}}}name").text = "Start" if k == 0 else "Slutt"
        else:
            c = next(stops).customer
            ET.SubElement(mark, f"{{{ns}}}name").text = f"{n}. {c.title}"
            ET.SubElement(mark, f"{{{ns}}}description").text = "\n".join(
                x for x in (c.full_name, _address(c), f"Tlf. {c.phone}" if c.phone else "") if x)
        point = ET.SubElement(mark, f"{{{ns}}}Point")
        ET.SubElement(point, f"{{{ns}}}coordinates").text = f"{p[1]:.6f},{p[0]:.6f},0"
    path_points = line if line and len(line) > 1 else pts
    mark = ET.SubElement(doc, f"{{{ns}}}Placemark")
    ET.SubElement(mark, f"{{{ns}}}name").text = "Kjørerute"
    ET.SubElement(mark, f"{{{ns}}}styleUrl").text = "#linje"
    ls = ET.SubElement(mark, f"{{{ns}}}LineString")
    ET.SubElement(ls, f"{{{ns}}}tessellate").text = "1"
    ET.SubElement(ls, f"{{{ns}}}coordinates").text = " ".join(f"{lon:.6f},{lat:.6f},0" for lat, lon in path_points)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


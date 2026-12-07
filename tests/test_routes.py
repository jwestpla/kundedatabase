"""Route planning: travel-time cache, schedule, Google Maps links, saving, exports, mark as visited. FAKE data,
and all network calls mocked."""

import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from kundedb import contacts, lookups, repo, routes, routing_service
from kundedb.models import Customer
from kundedb.routes import END_ADDRESS, END_LAST, END_START, Place, PlanStop, RoutePlan
from kundedb.routing_service import OpenRouteService, RoutingError

# Fake farms around Bø i Telemark (made-up names)
PTS = [(59.41, 9.07), (59.45, 9.02), (59.38, 9.15), (59.50, 9.10), (59.35, 9.00)]


def customers(conn, n=4):
    out = []
    for i in range(n):
        c = repo.save_customer(conn, Customer(company=f"Testgård {i + 1}", full_name=f"Ola Prøve {i + 1}",
                                              place="Bø", phone=f"9000000{i}"))
        repo.save_geocode(conn, c.id, c.address_key(), *PTS[i + 1], "adresse", "test")
        out.append(repo.get_customer(conn, c.id))
    return out


def fake_ors(calls, quota=("2000", "1999"), status=200):
    """A post() that answers like OpenRouteService with the straight-line estimate × 1.1 (so it differs)."""

    def post(url, body, headers):
        calls.append((url, body, headers))
        assert headers["Authorization"] == "nøkkel" and "nøkkel" not in url
        if status != 200:
            return status, {}, {"error": {"message": "Quota exceeded"} if status == 429 else "Access denied"}
        hdr = {"x-ratelimit-limit": quota[0], "x-ratelimit-remaining": quota[1]}
        if url.endswith("/geojson"):
            coords = body["coordinates"]
            return 200, hdr, {"features": [{"geometry": {"coordinates": coords}}]}
        locs = [(lat, lon) for lon, lat in body["locations"]]
        dur, dist = [], []
        for i in body["sources"]:
            row_d, row_m = [], []
            for j in body["destinations"]:
                s, m = routing_service.estimate(locs[i], locs[j])
                row_d.append(s * 1.1)
                row_m.append(m * 1.1)
            dur.append(row_d)
            dist.append(row_m)
        return 200, hdr, {"durations": dur, "distances": dist}

    return post


class NoWait:
    def wait(self):
        pass


def ors(calls, **kw):
    return OpenRouteService("nøkkel", post=fake_ors(calls, **kw), limiter=NoWait())


def plan_for(cs, end_mode=END_START):
    return RoutePlan("Testrute", "2026-12-09", "08:00", 45, Place("Kontoret", *PTS[0]), end_mode,
                     Place("Hjem", 59.30, 9.20) if end_mode == END_ADDRESS else None, [PlanStop(c) for c in cs])


def build(conn, plan, service):
    pts = plan.points()
    known, rows = routes.plan_matrix(conn, pts, service is not None)
    fetched, err = routes.fetch_missing(service, pts, rows)
    return routes.finish_matrix(conn, pts, known, fetched, err, "Ingen nøkkel")


def test_matrix_uses_cache_on_the_second_run(conn):
    plan = plan_for(customers(conn))
    calls = []
    t1 = build(conn, plan, ors(calls))
    m1 = t1.matrix(plan.points())
    assert len(calls) == 1 and m1.estimated == set() and t1.source_label(plan.points()) == "OpenRouteService"
    assert m1.seconds[0][1] == pytest.approx(routing_service.estimate(PTS[0], PTS[1])[0] * 1.1)
    m2 = build(conn, plan, ors(calls)).matrix(plan.points())
    assert len(calls) == 1 and m2.seconds == m1.seconds  # all from the cache
    # a reordered plan needs nothing new
    plan.stops.reverse()
    build(conn, plan, ors(calls))
    assert len(calls) == 1
    # old cache rows expire
    conn.execute("UPDATE travel_cache SET fetched_at = ?", ((datetime.now() - timedelta(days=31)).isoformat(),))
    build(conn, plan, ors(calls))
    assert len(calls) == 2


def test_without_key_or_on_quota_error_estimates_are_used(conn):
    plan = plan_for(customers(conn))
    t = build(conn, plan, None)
    assert t.source_label(plan.points()) == "Omtrentlig (luftlinje)" and t.note == "Ingen nøkkel"
    assert t.matrix(plan.points()).seconds[0][1] == pytest.approx(routing_service.estimate(PTS[0], PTS[1])[0])
    t = build(conn, plan, ors([], status=429))
    assert t.source_label(plan.points()) == "Omtrentlig (luftlinje)" and "kvoten" in t.note


def test_ors_errors_quota_and_batching():
    calls = []
    s = ors(calls)
    assert s.test().text() == "1999 av 2000 forespørsler igjen i dag (for denne tjenesten)."
    with pytest.raises(RoutingError) as e:
        ors([], status=403).test()
    assert e.value.kind == "key"
    with pytest.raises(RoutingError) as e:
        ors([], status=429).test()
    assert e.value.kind == "quota"
    with pytest.raises(RoutingError):
        OpenRouteService("  ")
    # 70 points: each request may have at most 3 500 pairs -> 50 source rows per request
    calls.clear()
    pts = [(59 + i / 100, 9.0) for i in range(70)]
    rows = s.matrix_rows(pts, list(range(70)))
    assert len(rows) == 70 and all(len(b["sources"]) * len(b["destinations"]) <= 3500 for _u, b, _h in calls)
    assert len(calls) == 2
    # directions: at most 50 waypoints per request, parts joined without duplicate points
    calls.clear()
    line = s.directions([(59 + i / 100, 9.0) for i in range(120)])
    assert all(len(b["coordinates"]) <= 50 for _u, b, _h in calls) and len(calls) == 3 and len(line) == 120


def test_offline_raises(monkeypatch):
    monkeypatch.setenv("KUNDEDB_OFFLINE", "1")
    with pytest.raises(RoutingError) as e:
        routing_service.http_post_json("https://api.openrouteservice.org/x", {}, {})
    assert e.value.kind == "offline"


def test_estimate():
    s, m = routing_service.estimate((59.0, 10.0), (60.0, 10.0))  # one degree of latitude ≈ 111.2 km
    assert m == pytest.approx(111_195 * 1.3, rel=0.01) and s == pytest.approx(m / (60 / 3.6))


def test_schedule_fastest_order_and_locks(conn):
    cs = customers(conn)
    plan = plan_for(cs)
    m = build(conn, plan, None)
    order = routes.fastest_order(plan, m)
    fastest = routes.drive_seconds(plan, m, order)
    assert fastest <= routes.drive_seconds(plan, m) + 1e-6
    plan.stops = [plan.stops[i] for i in order]
    plan.stops[1].visit_minutes = 90
    sched = routes.schedule(plan, m)
    first_leg = m.matrix(plan.points()).seconds[0][1]
    assert sched.stops[0].arrival == datetime(2026, 12, 9, 8, 0) + timedelta(seconds=first_leg)
    assert sched.stops[1].departure - sched.stops[1].arrival == timedelta(minutes=90)
    assert sched.stops[2].departure - sched.stops[2].arrival == timedelta(minutes=45)
    assert sched.drive_s == pytest.approx(fastest) and sched.last_leg_s > 0
    # a locked stop keeps its position when re-optimising
    plan.stops[0], plan.stops[3] = plan.stops[3], plan.stops[0]
    plan.stops[0].locked = True
    m = build(conn, plan, None)
    order = routes.fastest_order(plan, m)
    assert order[0] == 0
    assert "mot raskeste" in routes.difference_text(fastest + 12 * 60, fastest)
    assert routes.difference_text(fastest, fastest).startswith("Raskeste")
    assert routes.duration_text(3 * 3600 + 40 * 60) == "3 t 40 min" and routes.duration_text(25 * 60) == "25 min"


def test_open_end_and_end_address(conn):
    cs = customers(conn)
    open_plan = plan_for(cs, END_LAST)
    m = build(conn, open_plan, None)
    assert routes.schedule(open_plan, m).last_leg_s == 0
    addr = plan_for(cs, END_ADDRESS)
    m = build(conn, addr, None)
    assert len(addr.points()) == len(cs) + 2 and routes.schedule(addr, m).last_leg_s > 0
    # without a start address the route starts at the first stop: no cost before it
    free = plan_for(cs, END_LAST)
    free.start = None
    sched = routes.schedule(free, build(conn, free, None))
    assert sched.stops[0].drive_s == 0 and sched.stops[0].arrival == datetime(2026, 12, 9, 8, 0)


def test_google_links_split_at_nine_waypoints():
    pts = [(59.0 + i / 100, 9.0) for i in range(22)]          # start, 20 stops, end
    nums = [None, *range(1, 21), None]
    parts = routes.google_links(pts, nums)
    assert [p.label for p in parts] == ["Del 1: stopp 1–10", "Del 2: stopp 11–20", "Del 3: til slutt"]
    for k, part in enumerate(parts):
        q = parse_qs(urlsplit(part.url).query)
        assert q["api"] == ["1"] and q["travelmode"] == ["driving"]
        assert len(q.get("waypoints", [""])[0].split("|")) <= 9
    q1, q2 = (parse_qs(urlsplit(p.url).query) for p in parts[:2])
    assert q1["origin"] == ["59.000000,9.000000"] and q2["origin"] == q1["destination"]  # parts join up
    mobile = routes.google_links(pts, nums, per_link=3)
    assert all(len(parse_qs(urlsplit(p.url).query).get("waypoints", [""])[0].split("|")) <= 3 for p in mobile)
    assert routes.google_links(pts[:5], [None, 1, 2, 3, None])[0].label == "Hele ruten"
    assert routes.google_links(pts[:1], [None]) == []


def test_save_load_delete_routes(conn):
    cs = customers(conn)
    plan = plan_for(cs, END_ADDRESS)
    plan.stops[2].locked = True
    plan.stops[1].visit_minutes = 30
    rid = routes.save_route(conn, plan)
    by_id = {c.id: c for c in repo.list_customers(conn)}
    back = routes.load_route(conn, rid, by_id)
    assert [s.customer.id for s in back.stops] == [c.id for c in cs]
    assert back.stops[2].locked and back.stops[1].visit_minutes == 30 and back.end.label == "Hjem"
    assert routes.list_routes(conn)[0].stops == 4
    repo.delete_customers(conn, [cs[0].id])
    assert len(routes.load_route(conn, rid, {c.id: c for c in repo.list_customers(conn)}).stops) == 3
    plan.name = "Endret"
    routes.save_route(conn, plan)  # update in place
    assert [r.name for r in routes.list_routes(conn)] == ["Endret"]
    routes.delete_route(conn, rid)
    assert routes.list_routes(conn) == []


def test_mark_visited_writes_besok_entries(conn):
    cs = customers(conn, 3)
    plan = plan_for(cs)
    assert routes.mark_visited(conn, plan, lookups.load(conn), user="Kari") == 3
    e = contacts.list_entries(conn, cs[0].id)[0]
    lk = lookups.load(conn)
    assert e.date == "2026-12-09" and lk.contact_type_by_id[e.type_id].name == "Besøk" and e.hours == 0.75


def test_gpx_and_kml_exports(conn, tmp_path):
    plan = plan_for(customers(conn))
    gpx = ET.fromstring(routes.export_gpx(plan, line=[PTS[0], PTS[1], PTS[2]]).encode())
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    names = [w.find("g:name", ns).text for w in gpx.findall("g:wpt", ns)]
    assert names == ["Start", "1. Testgård 1", "2. Testgård 2", "3. Testgård 3", "4. Testgård 4", "Slutt"]
    assert len(gpx.findall(".//g:rtept", ns)) == 6 and len(gpx.findall(".//g:trkpt", ns)) == 3
    kml = ET.fromstring(routes.export_kml(plan).encode())
    k = {"k": "http://www.opengis.net/kml/2.2"}
    assert [p.find("k:name", k).text for p in kml.findall(".//k:Placemark", k)][-1] == "Kjørerute"
    assert kml.find(".//k:LineString/k:coordinates", k).text.startswith("9.070000,59.410000,0")
    m = build(conn, plan, None)
    path = routes.export_excel(tmp_path / "rute.xlsx", plan, routes.schedule(plan, m),
                               routes.google_links(*routes.plan_points(plan)))
    from openpyxl import load_workbook

    ws = load_workbook(path).active
    assert ws["A4"].value == "Nr" and ws["D5"].value == "Testgård 1" and ws.max_row >= 10


def test_driving_list_pdf(conn, tmp_path):
    from kundedb import route_pdf

    plan = plan_for(customers(conn))
    plan.stops[0].customer.notes = "Lang merknad " * 40
    table = build(conn, plan, None)
    links = routes.google_links(*routes.plan_points(plan))
    path = route_pdf.write_driving_list(tmp_path / "kjoreliste.pdf", plan, routes.schedule(plan, table), links,
                                        table.source_label(plan.points()), made_by="Kari")
    data = path.read_bytes()
    assert data.startswith(b"%PDF") and b"/URI" in data and b"google.com/maps/dir" in data

"""Driving times between points: OpenRouteService (free account, API key) or a straight-line estimate.

OpenRouteService (https://api.openrouteservice.org, profile driving-car):
  matrix      POST /v2/matrix/driving-car            {"locations": [[lon, lat], …], "sources", "destinations",
                                                       "metrics": ["duration", "distance"]}
  directions  POST /v2/directions/driving-car/geojson {"coordinates": [[lon, lat], …]}
Limits per request (hosted API, docs "Hosted API Restrictions", checked 2026-12-06): matrix at most 3 500
origin × destination pairs; directions at most 50 waypoints. The daily/minute quotas of the free plan are on the
account page; every response carries x-ratelimit-limit / x-ratelimit-remaining, which "Test nøkkel" shows.
Requests are spaced (≤ 35 per minute) and batched.

The key goes in the Authorization header, never in a URL, so it can't end up in a log. Error texts are Norwegian
and never contain the key.

Network code only runs in OpenRouteService (called from a worker thread); the estimate is pure.
"""

from __future__ import annotations

import json
import math
import socket
import ssl
from dataclasses import dataclass
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import __version__

BASE_URL = "https://api.openrouteservice.org"
MATRIX_PATH = "/v2/matrix/driving-car"
DIRECTIONS_PATH = "/v2/directions/driving-car/geojson"
MAX_MATRIX_PAIRS = 3500
MAX_WAYPOINTS = 50
TIMEOUT_S = 25
REQUESTS_PER_SECOND = 35 / 60

ESTIMATE_FACTOR = 1.3   # road distance ≈ 1.3 × straight line
ESTIMATE_KMH = 60.0
ESTIMATE_LABEL = "Omtrentlig (luftlinje)"
ORS_LABEL = "OpenRouteService"

Point = tuple[float, float]  # (lat, lon)


class RoutingError(Exception):
    """Travel times could not be fetched. `kind`: 'key', 'quota', 'network', 'offline' or 'other'. The message is
    Norwegian, for the user."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind


@dataclass
class Quota:
    limit: int | None = None
    remaining: int | None = None

    def text(self) -> str:
        if self.remaining is None:
            return "OpenRouteService svarte, men oppga ikke kvoten."
        return f"{self.remaining} av {self.limit} forespørsler igjen i dag (for denne tjenesten)." if self.limit \
            else f"{self.remaining} forespørsler igjen."


# --- Estimate -------------------------------------------------------------------------------------------


def haversine_m(a: Point, b: Point) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def estimate(a: Point, b: Point) -> tuple[float, float]:
    """(seconds, metres): straight line × 1.3 at 60 km/h."""
    metres = haversine_m(a, b) * ESTIMATE_FACTOR
    return metres / (ESTIMATE_KMH / 3.6), metres


# --- HTTP -----------------------------------------------------------------------------------------------

PostJson = Callable[[str, dict, dict], tuple[int, dict, object]]


def _context() -> ssl.SSLContext:
    from .geocode import _context as geocode_context

    return geocode_context()


def http_post_json(url: str, body: dict, headers: dict) -> tuple[int, dict, object]:
    """(status, lower-case headers, parsed JSON or text). Network failures raise RoutingError('network')."""
    from .config import offline

    if offline():
        raise RoutingError("Nettverk er slått av.", "offline")
    data = json.dumps(body).encode("utf-8")
    request = Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json, application/geo+json",
        "User-Agent": f"Kundedatabase/{__version__}", **headers})
    try:
        with urlopen(request, timeout=TIMEOUT_S, context=_context()) as response:
            status, raw, hdrs = response.status, response.read(), dict(response.headers)
    except HTTPError as exc:
        status, raw, hdrs = exc.code, exc.read() or b"", dict(exc.headers or {})
    except URLError as exc:
        if isinstance(exc.reason, ssl.SSLCertVerificationError):
            raise RoutingError("Den sikre forbindelsen til OpenRouteService kunne ikke bekreftes (sertifikatfeil).",
                               "network") from exc
        raise RoutingError("Fikk ikke kontakt med OpenRouteService. Sjekk internettforbindelsen.", "network") from exc
    except (socket.timeout, TimeoutError, ConnectionError) as exc:
        raise RoutingError("OpenRouteService svarte ikke i tide. Prøv igjen senere.", "network") from exc
    text = raw.decode("utf-8", "replace")
    try:
        parsed: object = json.loads(text) if text else None
    except ValueError:
        parsed = text
    return status, {k.lower(): v for k, v in hdrs.items()}, parsed


def _error_message(parsed: object) -> str:
    if isinstance(parsed, dict):
        err = parsed.get("error")
        if isinstance(err, dict):
            return str(err.get("message", ""))
        if isinstance(err, str):
            return err
        return str(parsed.get("message", ""))
    return str(parsed or "")[:200]


def _check(status: int, parsed: object) -> None:
    if 200 <= status < 300:
        return
    detail = _error_message(parsed)
    low = detail.casefold()
    if status == 401 or (status == 403 and "quota" not in low and "limit" not in low):
        raise RoutingError("OpenRouteService godtok ikke nøkkelen. Sjekk den under Innstillinger → Ruteplanlegging.",
                           "key")
    if status in (403, 429):
        raise RoutingError("Gratiskvoten hos OpenRouteService er brukt opp for nå (per minutt eller per dag). "
                           "Programmet bruker omtrentlige tider til den fornyes.", "quota")
    if status == 404 or "routable point" in low:
        raise RoutingError("Ett av punktene ligger for langt fra en kjørbar vei.", "other")
    if status >= 500:
        raise RoutingError(f"OpenRouteService har problemer (feil {status}). Prøv igjen senere.", "network")
    raise RoutingError(f"OpenRouteService svarte med feil {status}: {detail}".strip(), "other")


def _quota(headers: dict) -> Quota:
    def num(name: str) -> int | None:
        try:
            return int(str(headers.get(name, "")).strip())
        except ValueError:
            return None

    return Quota(num("x-ratelimit-limit"), num("x-ratelimit-remaining"))


# --- OpenRouteService -----------------------------------------------------------------------------------


class OpenRouteService:
    def __init__(self, api_key: str, post: PostJson = http_post_json, limiter=None):
        from .geocode import RateLimiter

        self.api_key = api_key.strip()
        self.post = post
        self.limiter = limiter or RateLimiter(REQUESTS_PER_SECOND)
        self.quota = Quota()
        if not self.api_key:
            raise RoutingError("Ingen nøkkel til OpenRouteService er lagt inn.", "key")

    def _call(self, path: str, body: dict) -> object:
        self.limiter.wait()
        status, headers, parsed = self.post(BASE_URL + path, body, {"Authorization": self.api_key})
        quota = _quota(headers)
        if quota.remaining is not None:
            self.quota = quota
        _check(status, parsed)
        return parsed

    @staticmethod
    def _loc(p: Point) -> list[float]:
        return [round(p[1], 6), round(p[0], 6)]  # ORS wants [lon, lat]

    def matrix_rows(self, points: list[Point], rows: list[int]) -> dict[int, list[tuple[float, float] | None]]:
        """Driving (seconds, metres) from each point in `rows` to every point; None where no road route exists.
        Batched so a request never has more than MAX_MATRIX_PAIRS pairs."""
        n = len(points)
        if n == 0 or not rows:
            return {}
        per_request = max(1, MAX_MATRIX_PAIRS // n)
        if n > MAX_MATRIX_PAIRS:
            raise RoutingError("For mange punkter for én avstandstabell.", "other")
        out: dict[int, list[tuple[float, float] | None]] = {}
        locations = [self._loc(p) for p in points]
        for i in range(0, len(rows), per_request):
            chunk = rows[i:i + per_request]
            data = self._call(MATRIX_PATH, {"locations": locations, "sources": chunk,
                                            "destinations": list(range(n)), "metrics": ["duration", "distance"],
                                            "units": "m"})
            if not isinstance(data, dict) or "durations" not in data:
                raise RoutingError("Uventet svar fra OpenRouteService (avstandstabell).", "other")
            durations, distances = data["durations"], data.get("distances") or [[None] * n] * len(chunk)
            for k, row in enumerate(chunk):
                out[row] = [(float(d), float(m)) if d is not None and m is not None else None
                            for d, m in zip(durations[k], distances[k])]
        return out

    def directions(self, points: list[Point]) -> list[Point]:
        """The road line through the points in order, as (lat, lon). Long routes go in parts of MAX_WAYPOINTS."""
        line: list[Point] = []
        i = 0
        while i < len(points) - 1:
            part = points[i:i + MAX_WAYPOINTS]
            data = self._call(DIRECTIONS_PATH, {"coordinates": [self._loc(p) for p in part], "instructions": False})
            try:
                coords = data["features"][0]["geometry"]["coordinates"]  # type: ignore[index]
            except (KeyError, IndexError, TypeError):
                raise RoutingError("Uventet svar fra OpenRouteService (rute).", "other") from None
            seg = [(float(c[1]), float(c[0])) for c in coords]
            line.extend(seg if not line else seg[1:])
            i += MAX_WAYPOINTS - 1
        return line

    def test(self) -> Quota:
        """A tiny request (2 × 2 matrix in Oslo) to check the key; returns the remaining quota."""
        self.matrix_rows([(59.9139, 10.7522), (59.9111, 10.7337)], [0])
        return self.quota

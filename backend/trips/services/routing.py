"""
routing.py - get 3 different driving routes between two places

Two providers, same output shape (RouteData):
  * OSRM  - free, no key, but it is a CAR router (I scale its times for trucks).
  * HERE  - real TRUCK routing, needs a free API key.

Which one is used is decided in settings.py (HERE if HERE_API_KEY is set).

Why not OpenRouteService? Its public API only returns alternative routes for trips
under 100 km, and truck trips are hundreds of miles.

Getting 3 *different* routes is harder than it sounds - providers often return
only 1 or 2. So this file:
  1. asks the provider for alternatives,
  2. throws away routes that mostly overlap an existing one,
  3. if we still have fewer than 3, forces new routes by adding a "via" point
     off to the side of the best route and routing through it.
"""

import logging
import time
from dataclasses import dataclass

import requests
from django.conf import settings

from . import geo
from .errors import RoutingError

METERS_PER_MILE = 1609.344
WANTED_ROUTES = 3
# a route that shares more than 90% of its road with another is a duplicate
MAX_OVERLAP = 0.90
MAX_DETOUR_FACTOR = 1.6     # ignore detours that take 60% longer than the fastest route
TIMEOUT = 20                # seconds to wait for one answer
ATTEMPTS = 2                # how many times to try a request before giving up
RETRY_PAUSE_S = 1.5         # wait a little longer before each retry
# "busy / broken" answers worth retrying
RETRY_STATUSES = (429, 500, 502, 503, 504)

# Messages written with logger.warning appear in the terminal running Django,
# so when something fails I can see WHICH service and WHY.
logger = logging.getLogger(__name__)


@dataclass
class RouteData:
    coords: list            # [(lat, lon), ...] full detail
    distance_miles: float
    # driving time in seconds (already adjusted for trucks)
    duration_s: float
    via: list               # main roads, e.g. ["I 35", "I 70"] (may be empty)
    provider: str


# ---------------------------------------------------------------------------
# Small helper: call an API and turn every kind of failure into a RoutingError
# ---------------------------------------------------------------------------
def _get_json(url, params, attempts=ATTEMPTS):
    """
    GET a URL and return its JSON.
    The free public routing servers are sometimes busy, so a failed or "server busy"
    answer is retried before we give up.
    """
    for attempt in range(1, attempts + 1):
        is_last = attempt == attempts

        try:
            response = requests.get(url, params=params, timeout=TIMEOUT)
        except requests.RequestException as error:
            logger.warning(
                "Routing request failed (try %s of %s): %s", attempt, attempts, error)
            if is_last:
                raise RoutingError(
                    "The routing service could not be reached. The free public server is "
                    "sometimes overloaded, so please try again in a moment."
                )
            time.sleep(RETRY_PAUSE_S * attempt)
            continue

        if response.status_code in RETRY_STATUSES and not is_last:
            logger.warning("Routing server answered HTTP %s (try %s of %s)",
                           response.status_code, attempt, attempts)
            time.sleep(RETRY_PAUSE_S * attempt)
            continue

        try:
            data = response.json()
        except ValueError:
            raise RoutingError(
                f"The routing service returned an unreadable answer (HTTP {response.status_code}).")

        if response.status_code != 200:
            message = data.get("message") or data.get("title") or data.get(
                "error_description") or response.status_code
            raise RoutingError(f"Routing failed: {message}")
        return data


# ---------------------------------------------------------------------------
# Provider 1: OSRM
# ---------------------------------------------------------------------------
def _osrm_via_names(route):
    """Find the roads we drive the most distance on (e.g. interstates)."""
    distance_by_road = {}
    for leg in route.get("legs", []):
        for step in leg.get("steps", []):
            road = (step.get("ref") or step.get(
                "name") or "").split(";")[0].strip()
            if road:
                distance_by_road[road] = distance_by_road.get(
                    road, 0) + step.get("distance", 0)
    # Ignore short stretches (a 2 km side street isn't what the route is "via").
    total = sum(distance_by_road.values())
    main_roads = [road for road, d in distance_by_road.items()
                  if d >= total * 0.10]
    return sorted(main_roads, key=distance_by_road.get, reverse=True)[:3]


def _osrm_fetch(origin, dest, via=None):
    # OSRM wants "lon,lat" pairs separated by semicolons (note: lon first!)
    stops = [origin] + ([via] if via else []) + [dest]
    coordinate_text = ";".join(f"{lon},{lat}" for lat, lon in stops)

    url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coordinate_text}"
    params = {
        "alternatives": "false" if via else 3,
        "overview": "full",
        "geometries": "geojson",
        "steps": "true",        # lets us name the main roads, but makes the answer much bigger
    }
    try:
        data = _get_json(url, params, attempts=1)
    except RoutingError as error:
        # The public server struggles with big answers. Ask again for the lighter
        # version (no road names) before giving up.
        logger.warning(
            "OSRM failed with steps, retrying without them: %s", error)
        params["steps"] = "false"
        data = _get_json(url, params)
    if data.get("code") != "Ok":
        raise RoutingError(
            f"No drivable route found ({data.get('code', 'unknown error')}).")

    routes = []
    for item in data["routes"]:
        coords = [(lat, lon) for lon, lat in item["geometry"]
                  ["coordinates"]]   # flip to (lat, lon)
        routes.append(RouteData(
            coords=coords,
            distance_miles=item["distance"] / METERS_PER_MILE,
            # OSRM times are for a car. Trucks are slower, so scale them up.
            duration_s=item["duration"] * settings.CAR_TO_TRUCK_TIME_FACTOR,
            via=_osrm_via_names(item),
            provider="osrm",
        ))
    return routes


# ---------------------------------------------------------------------------
# Provider 2: HERE (truck routing)
# ---------------------------------------------------------------------------
def _here_fetch(origin, dest, via=None):
    import flexpolyline    # HERE sends lines in a compact encoded format; this decodes it

    params = {
        "apiKey": settings.HERE_API_KEY,
        "transportMode": "truck",
        "origin": f"{origin[0]},{origin[1]}",
        "destination": f"{dest[0]},{dest[1]}",
        "return": "polyline,summary",
        # "alternatives" = EXTRA routes on top of the best one, so 2 extras = 3 routes
        "alternatives": 0 if via else WANTED_ROUTES - 1,
    }
    if via:
        params["via"] = f"{via[0]},{via[1]}"

    data = _get_json("https://router.hereapi.com/v8/routes", params)

    routes = []
    for item in data.get("routes", []):
        coords, length_m, duration_s = [], 0.0, 0.0
        for section in item["sections"]:
            # Every route is split in "sections" (more than one when we use a via point).
            for lat, lon, *_ in flexpolyline.decode(section["polyline"]):
                # skip the duplicate at joins
                if not coords or coords[-1] != (lat, lon):
                    coords.append((lat, lon))
            length_m += section["summary"]["length"]
            duration_s += section["summary"]["duration"]
        routes.append(RouteData(
            coords=coords,
            distance_miles=length_m / METERS_PER_MILE,
            duration_s=duration_s,
            via=[],
            provider="here",
        ))
    return routes


def _fetch(origin, dest, via=None):
    if settings.ROUTING_PROVIDER == "here":
        if not settings.HERE_API_KEY:
            raise RoutingError(
                "ROUTING_PROVIDER is 'here' but HERE_API_KEY is empty.")
        return _here_fetch(origin, dest, via)
    return _osrm_fetch(origin, dest, via)


# ---------------------------------------------------------------------------
# Making sure we end up with 3 DIFFERENT routes
# ---------------------------------------------------------------------------
def _add_if_distinct(routes, candidate):
    """Append candidate only if it doesn't mostly follow a route we already have."""
    if all(geo.overlap_fraction(candidate.coords, r.coords) < MAX_OVERLAP for r in routes):
        routes.append(candidate)


def _detour_waypoints(coords):
    """
    Points to the left and right of the middle of a route.
    Routing "through" one of them forces a different road choice.
    Offset = 12% of the trip length, between 3 and 60 miles.
    """
    cum = geo.cumulative_miles(coords)
    total = cum[-1]
    sideways_miles = min(max(total * 0.12, 3), 60)

    waypoints = []
    for fraction in (0.5, 0.33, 0.67):
        here = fraction * total
        before = geo.point_at_mile(coords, cum, max(here - 2, 0))
        after = geo.point_at_mile(coords, cum, min(here + 2, total))
        # which way the road runs here
        heading = geo.bearing_degrees(*before, *after)
        middle = geo.point_at_mile(coords, cum, here)
        for side in (90, -90):                               # turn 90 degrees left / right
            waypoints.append(geo.destination_point(
                *middle, (heading + side) % 360, sideways_miles))
    return waypoints


def get_routes(origin, dest):
    """
    origin and dest are (lat, lon) tuples.
    Returns (routes, warnings): up to 3 RouteData sorted fastest first.
    """
    warnings = []

    found = _fetch(origin, dest)
    if not found:
        raise RoutingError("No drivable route found between these places.")

    routes = []
    for candidate in sorted(found, key=lambda r: r.duration_s):
        _add_if_distinct(routes, candidate)

    # Not enough variety? Force some by routing through a point beside the road.
    if len(routes) < WANTED_ROUTES:
        fastest = routes[0]
        for waypoint in _detour_waypoints(fastest.coords):
            if len(routes) >= WANTED_ROUTES:
                break
            try:
                extra_routes = _fetch(origin, dest, via=waypoint)
            except RoutingError:
                # this waypoint didn't work (e.g. no road nearby), try the next
                continue
            for candidate in extra_routes:
                if candidate.duration_s <= fastest.duration_s * MAX_DETOUR_FACTOR:
                    _add_if_distinct(routes, candidate)

    if len(routes) < WANTED_ROUTES:
        warnings.append(
            f"Only {len(routes)} clearly different route(s) exist between these places."
        )

    routes.sort(key=lambda r: r.duration_s)
    return routes[:WANTED_ROUTES], warnings

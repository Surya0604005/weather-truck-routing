"""
planner.py - the "conductor" that runs the whole trip analysis

Order of work for plan_trip():
    1. geocode origin + destination        (geocoding.py)
    2. get up to 3 routes                  (routing.py)
    3. place checkpoints along each route and work out the truck's ETA at each
    4. fetch the weather forecast for each checkpoint AT ITS ETA   (weather.py)
    5. classify the risk at each checkpoint                        (risk.py)
    6. add up the miles per risk level and rank the routes         (recommend.py)

Everything is turned into plain dicts/lists/numbers at the end, so Django REST
framework can send it straight to the browser as JSON.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import geo, geocoding, recommend, routing, weather
from .errors import InvalidTripInput
from .risk import RiskLevel, assess_checkpoint

MAX_DAYS_AHEAD = 14               # Open-Meteo forecasts ~16 days; stay safely inside that
LAST_FORECAST_DAY_OFFSET = 15
HEATMAP_HOURS = 48
MAP_SIMPLIFY_TOLERANCE = 0.0004   # degrees (~45 m) - see geo.simplify_path
MAX_HEATMAP_POINTS = 70


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _as_utc(moment):
    """Make sure a datetime has a timezone (assume UTC if it has none) and is in UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(moment):
    """datetime -> '2026-11-28T09:00:00Z' (the browser understands this)."""
    return _as_utc(moment).isoformat().replace("+00:00", "Z")


def _check_departure_window(departure):
    now = datetime.now(timezone.utc)
    if departure < now - timedelta(hours=24):
        raise InvalidTripInput("Departure time is in the past. Pick a time from now onwards.")
    if departure > now + timedelta(days=MAX_DAYS_AHEAD):
        raise InvalidTripInput(f"Weather forecasts only reach about {MAX_DAYS_AHEAD} days ahead. Pick an earlier departure.")


def _last_forecast_date():
    return (datetime.now(timezone.utc) + timedelta(days=LAST_FORECAST_DAY_OFFSET)).date()


# ---------------------------------------------------------------------------
# Checkpoints
# ---------------------------------------------------------------------------
@dataclass
class Checkpoint:
    index: int
    mile: float                  # miles from the start of the route
    lat: float
    lon: float
    eta: datetime                # when the truck is expected to be here
    covered_miles: float         # how much road this checkpoint represents
    wind_mph: float = 0.0
    rain_in_hr: float = 0.0
    snow_in_hr: float = 0.0
    level: int = 0               # RiskLevel as a number 0-4
    reasons: list = field(default_factory=list)

    def to_dict(self):
        return {
            "index": self.index,
            "mile": round(self.mile, 1),
            "lat": round(self.lat, 4),
            "lon": round(self.lon, 4),
            "eta": _iso(self.eta),
            "covered_miles": round(self.covered_miles, 1),
            "wind_mph": round(self.wind_mph, 1),
            "rain_in_hr": round(self.rain_in_hr, 3),
            "snow_in_hr": round(self.snow_in_hr, 3),
            "level": self.level,
            "level_label": RiskLevel(self.level).label,
            "reasons": self.reasons,
        }


def build_checkpoints(route, interval_miles, departure):
    """
    Returns (checkpoints, total_miles) for one route.
    ETA assumes the truck drives at a constant average speed for the whole route:
        ETA = departure + (miles so far / total miles) * total driving time
    """
    cum = geo.cumulative_miles(route.coords)
    total = cum[-1]
    marks = geo.checkpoint_miles(total, interval_miles)
    covered = geo.miles_covered(marks)

    checkpoints = []
    for i, (mile, cover) in enumerate(zip(marks, covered)):
        lat, lon = geo.point_at_mile(route.coords, cum, mile)
        fraction = mile / total if total > 0 else 0.0
        eta = departure + timedelta(seconds=route.duration_s * fraction)
        checkpoints.append(Checkpoint(i, mile, lat, lon, eta, cover))
    return checkpoints, total


# ---------------------------------------------------------------------------
# Main entry point #1: plan a trip
# ---------------------------------------------------------------------------
def plan_trip(origin, destination, departure, load_lbs, interval_miles):
    departure = _as_utc(departure)
    _check_departure_window(departure)

    # 1. places -> coordinates
    start = geocoding.geocode(origin)
    end = geocoding.geocode(destination)

    # 2. routes
    routes, warnings = routing.get_routes((start["lat"], start["lon"]), (end["lat"], end["lon"]))
    if routing_uses_car_times(routes):
        warnings.append(
            "Travel times come from a car router and are scaled up for trucks. "
            "Add a HERE API key for true truck routing."
        )

    # 3. checkpoints + ETAs for every route
    per_route = [build_checkpoints(route, interval_miles, departure) for route in routes]

    # 4. ONE batched weather lookup for every checkpoint of every route
    all_checkpoints = [cp for checkpoints, _ in per_route for cp in checkpoints]
    last_eta = max(cp.eta for cp in all_checkpoints)
    series_list = weather.fetch_hourly(
        [(cp.lat, cp.lon) for cp in all_checkpoints],
        departure.date(),
        min(last_eta.date(), _last_forecast_date()),
    )

    # 5. weather at each checkpoint's ETA -> risk
    for cp, series in zip(all_checkpoints, series_list):
        cp.wind_mph, cp.rain_in_hr, cp.snow_in_hr = series.value_at(cp.eta)
        result = assess_checkpoint(cp.wind_mph, cp.rain_in_hr, cp.snow_in_hr, load_lbs)
        cp.level = int(result.level)
        cp.reasons = result.reasons

    # 6. statistics + ranking
    names = [f"Route {chr(65 + i)}" for i in range(len(routes))]       # Route A, B, C
    stats_list = [
        recommend.build_stats([(cp.level, cp.covered_miles) for cp in checkpoints], route.duration_s)
        for route, (checkpoints, _) in zip(routes, per_route)
    ]
    order = recommend.rank_routes(stats_list)          # e.g. [1, 0, 2] = B is best, then A, then C
    best = order[0]

    if stats_list[best].no_travel_miles > 0:
        warnings.append(
            "Every route has stretches rated No Travel at this departure time. "
            "Consider leaving at a different time."
        )

    # 7. build the JSON answer
    route_dicts = []
    for i, (route, (checkpoints, total_miles)) in enumerate(zip(routes, per_route)):
        stats = stats_list[i]
        path = geo.simplify_path(route.coords, MAP_SIMPLIFY_TOLERANCE)
        route_dicts.append({
            "id": i,
            "name": names[i],
            "via": route.via,
            "distance_miles": round(total_miles, 1),
            "duration_s": round(route.duration_s),
            "arrival": _iso(departure + timedelta(seconds=route.duration_s)),
            "path": [[round(lat, 5), round(lon, 5)] for lat, lon in path],
            "checkpoints": [cp.to_dict() for cp in checkpoints],
            "stats": {
                "miles_by_level": [round(stats.miles_by_level[lvl], 1) for lvl in range(5)],
                "severe_miles": round(stats.severe_miles, 1),
                "high_miles": round(stats.high_miles, 1),
                "no_travel_miles": round(stats.no_travel_miles, 1),
                "avg_risk": round(stats.avg_risk, 2),
                "worst_level": stats.worst_level,
                "worst_label": RiskLevel(stats.worst_level).label,
            },
            "rank": order.index(i) + 1,
            "recommended": i == best,
        })

    corridor = geo.corridor_points([r.coords for r in routes], 15.0, MAX_HEATMAP_POINTS)

    return {
        "origin": start,
        "destination": end,
        "departure": _iso(departure),
        "load_lbs": load_lbs,
        "interval_miles": interval_miles,
        "routing_provider": routes[0].provider,
        "recommended_route_id": best,
        "explanation": recommend.explain_choice(order, stats_list, names),
        "warnings": warnings,
        "routes": route_dicts,
        "corridor": [[lat, lon] for lat, lon in corridor],     # the heatmap grid
    }


def routing_uses_car_times(routes):
    return bool(routes) and routes[0].provider == "osrm"


# ---------------------------------------------------------------------------
# Main entry point #2: the heatmap
# ---------------------------------------------------------------------------
def plan_heatmap(points, departure, load_lbs):
    """
    For every grid point, the risk level for each of the next 48 hours after departure.

    The browser gets ALL 49 hours in one response, so moving the time slider never
    needs another request - that's what keeps it smooth.
    """
    departure = _as_utc(departure)
    _check_departure_window(departure)

    start_hour = departure.replace(minute=0, second=0, microsecond=0)
    last_day = min((start_hour + timedelta(hours=HEATMAP_HOURS)).date(), _last_forecast_date())
    series_list = weather.fetch_hourly(points, start_hour.date(), last_day)

    rows = []
    for (lat, lon), series in zip(points, series_list):
        levels = []
        for hour in range(HEATMAP_HOURS + 1):                    # 0..48 inclusive
            wind, rain, snow = series.value_at(start_hour + timedelta(hours=hour))
            levels.append(int(assess_checkpoint(wind, rain, snow, load_lbs).level))
        rows.append({"lat": lat, "lon": lon, "levels": levels})

    return {"start": _iso(start_hour), "hours": HEATMAP_HOURS, "points": rows}

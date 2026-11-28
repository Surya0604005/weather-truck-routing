"""
Full-stack test: HTTP request -> view -> planner -> geocoding + routing + weather -> JSON.

Only the internet is faked: requests.get is replaced by a function that answers
in the same JSON shapes the real services use (Nominatim, OSRM, Open-Meteo, HERE).
That means every parser in the project runs for real, just on pretend data.
"""

from datetime import date, datetime, timedelta, timezone
from unittest import mock

import flexpolyline
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

DALLAS = (32.78, -96.80)
DENVER = (39.74, -104.99)


def line(points, per_leg=80):
    """Straight lines through the given (lat, lon) points, with many points in between."""
    path = []
    for (la1, lo1), (la2, lo2) in zip(points, points[1:]):
        for i in range(per_leg):
            t = i / per_leg
            path.append((la1 + t * (la2 - la1), lo1 + t * (lo2 - lo1)))
    path.append(points[-1])
    return path


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http error")


def parse_osrm_stops(url):
    """'.../driving/-96.8,32.78;-100,36;-104.99,39.74' -> [(32.78, -96.8), ...]"""
    stops_text = url.split("/driving/")[1]
    return [tuple(float(x) for x in reversed(pair.split(","))) for pair in stops_text.split(";")]


def make_fake_internet(osrm_alternatives_count=1):
    def fake_get(url, params=None, headers=None, timeout=None):
        params = params or {}

        if "nominatim" in url:
            lat, lon = DALLAS if "Dallas" in params["q"] else DENVER
            return FakeResponse([{"display_name": params["q"] + ", USA", "lat": str(lat), "lon": str(lon)}])

        if "/route/v1/driving/" in url:
            stops = parse_osrm_stops(url)
            path = line(stops)
            route = {
                "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in path]},
                "distance": 1_060_000 * (1 + 0.1 * (len(stops) - 2)),      # metres
                "duration": 36_000 * (1 + 0.1 * (len(stops) - 2)),         # seconds
                "legs": [{"steps": [
                    {"ref": "I 35E", "name": "", "distance": 500_000},
                    {"ref": "", "name": "Local Street", "distance": 2_000},
                    {"ref": "US 287;US 87", "name": "", "distance": 400_000},
                ]}],
            }
            return FakeResponse({"code": "Ok", "routes": [route] * 1})

        if "api.open-meteo.com" in url:
            lats, lons = params["latitude"].split(","), params["longitude"].split(",")
            days = (date.fromisoformat(params["end_date"]) - date.fromisoformat(params["start_date"])).days + 1
            hours = days * 24
            assert params["wind_speed_unit"] == "mph"
            entries = [{"hourly": {
                params["hourly"].split(",")[0]: [12.0] * hours,
                "rain": [0.5] * hours,            # 0.5 mm/h = 0.02 in/h -> Low
                "showers": [0.0] * hours,
                "snowfall": [0.0] * hours,
            }} for _ in lats]
            return FakeResponse(entries if len(entries) > 1 else entries[0])

        raise AssertionError(f"unexpected URL in test: {url}")

    return fake_get


class FullStackTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.body = {
            "origin": "Dallas, TX", "destination": "Denver, CO",
            "departure": (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat(),
            "load_lbs": 42000, "interval_miles": 25,
        }

    def test_osrm_flow_end_to_end(self):
        with mock.patch("requests.get", side_effect=make_fake_internet()):
            response = self.client.post("/api/plan/", self.body, content_type="application/json")

        self.assertEqual(response.status_code, 200, response.content)
        result = response.json()

        # OSRM gave only one route, so the detour logic must have produced the other two
        self.assertEqual(len(result["routes"]), 3)
        self.assertEqual(result["routing_provider"], "osrm")
        self.assertEqual(result["origin"]["label"], "Dallas, TX, USA")

        route = result["routes"][0]
        self.assertEqual(route["via"], ["I 35E", "US 287"])          # picked the roads with most distance
        self.assertGreater(route["distance_miles"], 600)
        self.assertEqual(route["stats"]["worst_label"], "Low")
        # 1,060 km at 36,000 s scaled by the truck factor 1.15 -> about 11.5 h
        self.assertAlmostEqual(route["duration_s"], 36_000 * 1.15, delta=60)

        first = route["checkpoints"][0]
        self.assertEqual(first["wind_mph"], 12.0)
        self.assertAlmostEqual(first["rain_in_hr"], 0.5 / 25.4, places=3)
        self.assertTrue(any("car router" in w for w in result["warnings"]))

        # Simplifying: the straight route (A) collapses to its 2 end points, while a
        # detour route keeps the bend. Either way far fewer than the 81 raw points.
        self.assertEqual(len(route["path"]), 2)
        detour = result["routes"][1]
        self.assertGreater(len(detour["path"]), 2)
        self.assertLess(len(detour["path"]), 20)

    def test_heatmap_flow_end_to_end(self):
        plan_body = self.body
        with mock.patch("requests.get", side_effect=make_fake_internet()):
            plan = self.client.post("/api/plan/", plan_body, content_type="application/json").json()
            heat = self.client.post("/api/heatmap/", {
                "points": plan["corridor"], "departure": plan["departure"], "load_lbs": plan["load_lbs"],
            }, content_type="application/json")

        self.assertEqual(heat.status_code, 200, heat.content)
        data = heat.json()
        self.assertEqual(len(data["points"]), len(plan["corridor"]))
        self.assertEqual(len(data["points"][0]["levels"]), 49)

    def test_unknown_place_gives_a_404_with_a_helpful_message(self):
        def nothing_found(url, params=None, headers=None, timeout=None):
            return FakeResponse([] if "nominatim" in url else {"results": []})

        with mock.patch("requests.get", side_effect=nothing_found):
            response = self.client.post("/api/plan/", self.body, content_type="application/json")
        self.assertEqual(response.status_code, 404)
        self.assertIn("Could not find", response.json()["error"])

    def test_routing_outage_gives_a_502(self):
        base = make_fake_internet()

        def routing_down(url, params=None, headers=None, timeout=None):
            if "/route/v1/" in url:
                import requests
                raise requests.ConnectionError("down")
            return base(url, params, headers, timeout)

        with mock.patch("requests.get", side_effect=routing_down):
            response = self.client.post("/api/plan/", self.body, content_type="application/json")
        self.assertEqual(response.status_code, 502)

    @override_settings(ROUTING_PROVIDER="here", HERE_API_KEY="test-key")
    def test_here_provider_parsing(self):
        base = make_fake_internet()
        seen_params = {}

        def with_here(url, params=None, headers=None, timeout=None):
            if "router.hereapi.com" not in url:
                return base(url, params, headers, timeout)
            seen_params.update(params)
            stops = [DALLAS, DENVER]
            if "via" in params:
                stops = [DALLAS, tuple(float(x) for x in params["via"].split(",")), DENVER]
            # HERE splits a route into sections, one per leg (so two sections when there's a via)
            # Total trip: 36,000 s, or 10% longer when it detours through a via point.
            total_seconds = 36_000 * (1.1 if "via" in params else 1.0)
            sections = []
            for a, b in zip(stops, stops[1:]):
                sections.append({
                    "polyline": flexpolyline.encode(line([a, b])),
                    "summary": {"length": 530_000, "duration": total_seconds / (len(stops) - 1)},
                })
            return FakeResponse({"routes": [{"sections": sections}]})

        with mock.patch("requests.get", side_effect=with_here):
            response = self.client.post("/api/plan/", self.body, content_type="application/json")

        self.assertEqual(response.status_code, 200, response.content)
        result = response.json()
        self.assertEqual(result["routing_provider"], "here")
        self.assertEqual(len(result["routes"]), 3)
        self.assertEqual(seen_params["transportMode"], "truck")
        self.assertFalse(any("car router" in w for w in result["warnings"]))     # truck times: no scaling warning
        self.assertEqual(result["routes"][0]["duration_s"], 36_000)                # used as given

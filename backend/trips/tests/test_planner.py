"""
End-to-end test of planner.py with FAKE routes and FAKE weather.

Three routes run side by side from the same start to the same end:
  Route A  (lon -97)  calm
  Route B  (lon -96)  40 mph wind
  Route C  (lon -95)  50 mph wind
So the recommendation must depend on the truck's load:
  45,000 lb: B is Severe (load rule), C is No Travel -> A wins, C is last
"""

import unittest
from datetime import datetime, time, timedelta, timezone
from unittest import mock

from trips.services import planner
from trips.services.errors import InvalidTripInput
from trips.services.routing import RouteData
from trips.services.weather import HourlySeries

ORIGIN = {"label": "Start", "lat": 32.0, "lon": -97.0}
DEST = {"label": "End", "lat": 34.0, "lon": -97.0}


def road(lon):
    return [(32.0 + i * 0.02, lon) for i in range(101)]          # ~138 miles north


def fake_routes():
    routes = [
        RouteData(road(-97.0), 138, 3 * 3600, ["I 35"], "test"),
        RouteData(road(-96.0), 138, 3.2 * 3600, ["US 75"], "test"),
        RouteData(road(-95.0), 138, 3.4 * 3600, ["US 69"], "test"),
    ]
    return routes, []


def fake_fetch_hourly(points, start_date, end_date):
    """Wind depends on how far east the point is. Everything else is dry."""
    start = datetime.combine(start_date, time(0), tzinfo=timezone.utc)
    result = []
    for _, lon in points:
        wind = 5 if lon < -96.5 else (40 if lon < -95.5 else 50)
        result.append(HourlySeries(start, [wind] * 120, [0.0] * 120, [0.0] * 120))
    return result


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.departure = datetime.now(timezone.utc) + timedelta(hours=2)
        patches = [
            # "a" is the origin text and anything else is the destination, so the
            # fake keeps working when one test calls plan() more than once.
            mock.patch.object(planner.geocoding, "geocode", side_effect=lambda text: ORIGIN if text == "a" else DEST),
            mock.patch.object(planner.routing, "get_routes", side_effect=lambda *args: fake_routes()),
            mock.patch.object(planner.weather, "fetch_hourly", side_effect=fake_fetch_hourly),
        ]
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def plan(self, load_lbs=45_000, interval=25):
        return planner.plan_trip("a", "b", self.departure, load_lbs, interval)

    def test_heavy_load_prefers_the_calm_route(self):
        result = self.plan(load_lbs=45_000)
        self.assertEqual(result["recommended_route_id"], 0)
        by_id = {r["id"]: r for r in result["routes"]}
        self.assertEqual(by_id[0]["rank"], 1)
        self.assertEqual(by_id[2]["rank"], 3)

        # Route B: 40 mph + 45,000 lb -> load rule makes it Severe
        self.assertEqual(by_id[1]["stats"]["worst_label"], "Severe")
        # Route C: 50 mph + 45,000 lb -> No Travel
        self.assertGreater(by_id[2]["stats"]["no_travel_miles"], 0)
        self.assertEqual(by_id[0]["stats"]["worst_label"], "Low")

    def test_light_load_changes_the_risk_levels(self):
        result = self.plan(load_lbs=10_000)
        by_id = {r["id"]: r for r in result["routes"]}
        self.assertEqual(by_id[1]["stats"]["worst_label"], "High")      # 40 mph, no load rule
        self.assertEqual(by_id[2]["stats"]["worst_label"], "Severe")    # 50 mph, load under 30,000
        self.assertEqual(by_id[2]["stats"]["no_travel_miles"], 0)

    def test_weather_is_fetched_in_one_batch(self):
        self.plan()
        self.assertEqual(self.mocks[2].call_count, 1)

    def test_checkpoints_and_etas(self):
        route = self.plan(interval=25)["routes"][0]
        checkpoints = route["checkpoints"]
        self.assertEqual(checkpoints[0]["mile"], 0)
        self.assertAlmostEqual(checkpoints[-1]["mile"], route["distance_miles"], delta=0.2)
        # miles covered adds up to the whole trip
        self.assertAlmostEqual(sum(c["covered_miles"] for c in checkpoints), route["distance_miles"], delta=0.5)
        # ETAs only increase, first is departure, last is arrival
        etas = [c["eta"] for c in checkpoints]
        self.assertEqual(etas, sorted(etas))
        self.assertEqual(etas[-1], route["arrival"])

    def test_smaller_interval_gives_more_checkpoints(self):
        ten = len(self.plan(interval=10)["routes"][0]["checkpoints"])
        fifty = len(self.plan(interval=50)["routes"][0]["checkpoints"])
        self.assertGreater(ten, fifty)

    def test_response_has_everything_the_ui_needs(self):
        result = self.plan()
        for key in ("origin", "destination", "routes", "explanation", "corridor",
                    "recommended_route_id", "warnings", "departure"):
            self.assertIn(key, result)
        self.assertGreater(len(result["corridor"]), 3)
        self.assertEqual(len(result["routes"]), 3)
        self.assertEqual(len(result["routes"][0]["stats"]["miles_by_level"]), 5)

    def test_past_departure_is_rejected(self):
        self.departure = datetime.now(timezone.utc) - timedelta(days=3)
        with self.assertRaises(InvalidTripInput):
            self.plan()

    def test_far_future_departure_is_rejected(self):
        self.departure = datetime.now(timezone.utc) + timedelta(days=30)
        with self.assertRaises(InvalidTripInput):
            self.plan()

    def test_naive_datetime_is_treated_as_utc(self):
        naive = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)
        result = planner.plan_trip("a", "b", naive, 20_000, 50)
        self.assertTrue(result["departure"].endswith("Z"))


class HeatmapTests(unittest.TestCase):
    def test_returns_49_hours_per_point_with_correct_levels(self):
        departure = datetime.now(timezone.utc) + timedelta(hours=1)
        points = [(33.0, -97.0), (33.0, -96.0), (33.0, -95.0)]       # calm, 40 mph, 50 mph
        with mock.patch.object(planner.weather, "fetch_hourly", side_effect=fake_fetch_hourly):
            result = planner.plan_heatmap(points, departure, load_lbs=45_000)

        self.assertEqual(result["hours"], 48)
        self.assertEqual(len(result["points"]), 3)
        calm, severe, no_travel = result["points"]
        self.assertEqual(len(calm["levels"]), 49)
        self.assertEqual(set(calm["levels"]), {0})
        self.assertEqual(set(severe["levels"]), {3})          # 40 mph + >40,000 lb
        self.assertEqual(set(no_travel["levels"]), {4})       # 50 mph + >30,000 lb
        # the slider starts on the departure hour
        self.assertTrue(result["start"].endswith(":00:00Z"))


if __name__ == "__main__":
    unittest.main()

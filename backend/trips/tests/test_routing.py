"""Tests for routing.py - the logic that makes sure we get 3 DIFFERENT routes.
The provider call (_fetch) is replaced with a fake, so no internet is needed."""

import unittest
from unittest import mock

from trips.services import routing
from trips.services.routing import RouteData

ORIGIN, DEST = (32.0, -97.0), (33.5, -97.0)        # ~103 miles due north


def make_route(coords, duration_s):
    return RouteData(coords=coords, distance_miles=100, duration_s=duration_s, via=[], provider="test")


BASE = make_route([ORIGIN, DEST], 6000)


def fake_via_route(via):
    """A route that goes origin -> via -> destination (a visible detour)."""
    return make_route([ORIGIN, via, DEST], 7000)


class GetRoutesTests(unittest.TestCase):
    def test_three_distinct_routes_from_provider_are_kept_sorted(self):
        east = make_route([ORIGIN, (32.75, -95.5), DEST], 7000)
        west = make_route([ORIGIN, (32.75, -98.5), DEST], 6500)
        with mock.patch.object(routing, "_fetch", return_value=[east, BASE, west]):
            routes, warnings = routing.get_routes(ORIGIN, DEST)
        self.assertEqual([r.duration_s for r in routes], [6000, 6500, 7000])
        self.assertEqual(warnings, [])

    def test_duplicate_routes_are_dropped(self):
        copy = make_route(list(BASE.coords), 6100)
        with mock.patch.object(routing, "_fetch", side_effect=lambda o, d, via=None: [BASE, copy] if not via else [fake_via_route(via)]):
            routes, _ = routing.get_routes(ORIGIN, DEST)
        # the copy must not appear; the rest comes from detours
        self.assertEqual(sum(1 for r in routes if r.coords == BASE.coords or r.coords == copy.coords), 1)

    def test_detours_fill_in_missing_routes(self):
        def fake_fetch(origin, dest, via=None):
            return [BASE] if via is None else [fake_via_route(via)]

        with mock.patch.object(routing, "_fetch", side_effect=fake_fetch):
            routes, warnings = routing.get_routes(ORIGIN, DEST)
        self.assertEqual(len(routes), 3)
        self.assertEqual(warnings, [])
        self.assertEqual(routes[0].duration_s, 6000)             # fastest first

    def test_warns_when_fewer_than_three_exist(self):
        def fake_fetch(origin, dest, via=None):
            if via is None:
                return [BASE]
            raise routing.RoutingError("no road near that point")

        with mock.patch.object(routing, "_fetch", side_effect=fake_fetch):
            routes, warnings = routing.get_routes(ORIGIN, DEST)
        self.assertEqual(len(routes), 1)
        self.assertEqual(len(warnings), 1)

    def test_absurdly_long_detours_are_ignored(self):
        def fake_fetch(origin, dest, via=None):
            if via is None:
                return [BASE]
            return [make_route([ORIGIN, via, DEST], 6000 * 3)]      # 3x slower

        with mock.patch.object(routing, "_fetch", side_effect=fake_fetch):
            routes, _ = routing.get_routes(ORIGIN, DEST)
        self.assertEqual(len(routes), 1)

    def test_empty_provider_answer_is_an_error(self):
        with mock.patch.object(routing, "_fetch", return_value=[]):
            with self.assertRaises(routing.RoutingError):
                routing.get_routes(ORIGIN, DEST)


class DetourWaypointTests(unittest.TestCase):
    def test_waypoints_are_beside_the_road_not_on_it(self):
        waypoints = routing._detour_waypoints([ORIGIN, DEST])
        self.assertEqual(len(waypoints), 6)
        for lat, lon in waypoints:
            self.assertGreater(abs(lon - (-97.0)), 0.05)       # moved sideways
        # a left and a right waypoint exist
        self.assertTrue(any(lon > -97 for _, lon in waypoints))
        self.assertTrue(any(lon < -97 for _, lon in waypoints))


if __name__ == "__main__":
    unittest.main()

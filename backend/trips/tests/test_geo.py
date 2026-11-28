"""Tests for geo.py (distances, checkpoints, overlap, simplifying)."""

import unittest

from trips.services import geo


def straight_north(lat_start, lat_end, lon, points=50):
    """A straight north-going path with `points` points - handy test road."""
    step = (lat_end - lat_start) / (points - 1)
    return [(lat_start + i * step, lon) for i in range(points)]


class DistanceTests(unittest.TestCase):
    def test_one_degree_of_latitude_is_about_69_miles(self):
        self.assertAlmostEqual(geo.haversine_miles(0, 0, 1, 0), 69.09, delta=0.1)

    def test_cumulative_starts_at_zero_and_grows(self):
        cum = geo.cumulative_miles(straight_north(30, 31, -97, points=11))
        self.assertEqual(cum[0], 0.0)
        self.assertEqual(cum, sorted(cum))
        self.assertAlmostEqual(cum[-1], 69.09, delta=0.2)

    def test_point_at_mile_halfway(self):
        path = straight_north(30, 31, -97)
        cum = geo.cumulative_miles(path)
        lat, lon = geo.point_at_mile(path, cum, cum[-1] / 2)
        self.assertAlmostEqual(lat, 30.5, places=2)
        self.assertAlmostEqual(lon, -97, places=4)

    def test_point_at_mile_clamps_to_the_ends(self):
        path = straight_north(30, 31, -97)
        cum = geo.cumulative_miles(path)
        self.assertEqual(geo.point_at_mile(path, cum, -5), path[0])
        self.assertEqual(geo.point_at_mile(path, cum, 9999), path[-1])


class CheckpointTests(unittest.TestCase):
    def test_marks_include_start_and_destination(self):
        self.assertEqual(geo.checkpoint_miles(60, 25), [0, 25, 50, 60])

    def test_exact_multiple_has_no_duplicate_end(self):
        self.assertEqual(geo.checkpoint_miles(50, 25), [0, 25, 50])
        self.assertEqual(geo.checkpoint_miles(100, 50), [0, 50, 100])

    def test_mark_just_before_the_end_is_replaced(self):
        # 50.4 is less than 1 mile past the 50 mark, so the last mark becomes 50.4
        self.assertEqual(geo.checkpoint_miles(50.4, 25), [0, 25, 50.4])

    def test_short_trip(self):
        self.assertEqual(geo.checkpoint_miles(8, 25), [0, 8])

    def test_ten_mile_spacing_count(self):
        # 0,10,...,90 and 100 -> 11 checkpoints
        self.assertEqual(len(geo.checkpoint_miles(100, 10)), 11)

    def test_covered_miles_add_up_to_the_trip_length(self):
        marks = geo.checkpoint_miles(60, 25)
        covered = geo.miles_covered(marks)
        self.assertAlmostEqual(sum(covered), 60)
        self.assertEqual(covered, [12.5, 25, 17.5, 5])


class OverlapTests(unittest.TestCase):
    def test_same_road_overlaps_completely(self):
        road = straight_north(30, 31, -97)
        self.assertEqual(geo.overlap_fraction(road, road), 1.0)

    def test_roads_far_apart_do_not_overlap(self):
        a = straight_north(30, 31, -97)
        b = straight_north(30, 31, -95)     # ~120 miles east
        self.assertEqual(geo.overlap_fraction(a, b), 0.0)


class SimplifyTests(unittest.TestCase):
    def test_straight_line_collapses_to_two_points(self):
        path = straight_north(30, 31, -97, points=200)
        self.assertEqual(len(geo.simplify_path(path)), 2)

    def test_corner_is_kept(self):
        path = [(0, 0), (0, 0.5), (0, 1), (0.5, 1), (1, 1)]     # goes east, then north
        simplified = geo.simplify_path(path, tolerance_deg=0.01)
        self.assertEqual(simplified, [(0, 0), (0, 1), (1, 1)])

    def test_short_paths_are_returned_unchanged(self):
        self.assertEqual(geo.simplify_path([(1, 1), (2, 2)]), [(1, 1), (2, 2)])


class DetourTests(unittest.TestCase):
    def test_bearing_north_and_east(self):
        self.assertAlmostEqual(geo.bearing_degrees(0, 0, 1, 0), 0, places=3)
        self.assertAlmostEqual(geo.bearing_degrees(0, 0, 0, 1), 90, places=3)

    def test_walking_north_increases_latitude(self):
        lat, lon = geo.destination_point(30, -97, 0, 69.09)
        self.assertAlmostEqual(lat, 31, delta=0.01)
        self.assertAlmostEqual(lon, -97, delta=0.01)


class CorridorTests(unittest.TestCase):
    def test_never_returns_more_than_max_points(self):
        long_road = straight_north(25, 48, -97, points=400)
        points = geo.corridor_points([long_road], spacing_miles=5, max_points=40)
        self.assertLessEqual(len(points), 40)
        self.assertGreater(len(points), 5)

    def test_shared_road_is_not_duplicated(self):
        road = straight_north(30, 32, -97)
        one = geo.corridor_points([road], 15, 70)
        two = geo.corridor_points([road, road], 15, 70)
        self.assertEqual(len(one), len(two))


if __name__ == "__main__":
    unittest.main()

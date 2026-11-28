"""Tests for recommend.py (route statistics + ranking). This is Step 2."""

import unittest

from trips.services.recommend import build_stats, explain_choice, rank_routes
from trips.services.risk import RiskLevel

L, M, H, S, N = (RiskLevel.LOW, RiskLevel.MODERATE, RiskLevel.HIGH,
                 RiskLevel.SEVERE, RiskLevel.NO_TRAVEL)


def stats(segments, duration_s=3600):
    """Shortcut: build stats from [(level, miles), ...]."""
    return build_stats(segments, duration_s)


class BuildStatsTests(unittest.TestCase):
    def test_miles_are_grouped_by_level(self):
        s = stats([(L, 50), (M, 20), (H, 10), (S, 5), (N, 15)])
        self.assertEqual(s.miles_by_level, {0: 50, 1: 20, 2: 10, 3: 5, 4: 15})
        self.assertEqual(s.total_miles, 100)

    def test_severe_miles_include_no_travel(self):
        s = stats([(S, 5), (N, 15)])
        self.assertEqual(s.severe_miles, 20)
        self.assertEqual(s.no_travel_miles, 15)

    def test_high_miles_are_only_high(self):
        s = stats([(H, 10), (S, 5)])
        self.assertEqual(s.high_miles, 10)

    def test_average_risk_is_weighted_by_miles(self):
        # 75 miles of Low (0) and 25 miles of Severe (3) -> 75/100 = 0.75
        s = stats([(L, 75), (S, 25)])
        self.assertAlmostEqual(s.avg_risk, 0.75)

    def test_worst_level(self):
        self.assertEqual(stats([(L, 10), (H, 10)]).worst_level, 2)
        self.assertEqual(stats([]).worst_level, 0)

    def test_empty_route_has_zero_average(self):
        self.assertEqual(stats([]).avg_risk, 0.0)


class RankingTests(unittest.TestCase):
    def test_fewest_severe_miles_wins_over_everything(self):
        a = stats([(S, 30), (L, 70)], duration_s=1000)     # fastest, but severe
        b = stats([(S, 10), (H, 90)], duration_s=9000)     # slow, lots of High, little Severe
        self.assertEqual(rank_routes([a, b]), [1, 0])

    def test_high_miles_break_a_severe_tie(self):
        a = stats([(H, 40), (L, 60)])
        b = stats([(H, 10), (L, 90)])
        self.assertEqual(rank_routes([a, b]), [1, 0])

    def test_average_risk_breaks_a_severe_and_high_tie(self):
        a = stats([(M, 50), (L, 50)])      # avg 0.5
        b = stats([(M, 10), (L, 90)])      # avg 0.1
        self.assertEqual(rank_routes([a, b]), [1, 0])

    def test_travel_time_is_the_last_tiebreaker(self):
        a = stats([(L, 100)], duration_s=7200)
        b = stats([(L, 100)], duration_s=3600)
        self.assertEqual(rank_routes([a, b]), [1, 0])

    def test_no_travel_route_loses_even_with_fewer_severe_miles(self):
        # A has 10 No Travel miles (severe_miles = 10). B has 20 plain Severe miles.
        # By severe miles alone A would win, but No Travel means "do not drive there".
        a = stats([(N, 10), (L, 90)])
        b = stats([(S, 20), (L, 80)])
        self.assertEqual(rank_routes([a, b]), [1, 0])

    def test_perfect_tie_is_stable(self):
        a = stats([(L, 100)])
        b = stats([(L, 100)])
        self.assertEqual(rank_routes([a, b]), [0, 1])

    def test_three_routes(self):
        a = stats([(S, 20), (L, 80)], 3000)
        b = stats([(L, 100)], 4000)
        c = stats([(H, 50), (L, 50)], 3500)
        self.assertEqual(rank_routes([a, b, c]), [1, 2, 0])


class ExplainTests(unittest.TestCase):
    NAMES = ["Route A", "Route B", "Route C"]

    def test_severe_difference_is_explained(self):
        a = stats([(S, 30), (L, 70)], 3000)
        b = stats([(L, 100)], 4200)
        text = explain_choice(rank_routes([a, b]), [a, b], self.NAMES)
        self.assertIn("Route B is recommended", text)
        self.assertIn("Severe-or-worse", text)
        self.assertIn("longer than the fastest route (Route A)", text)

    def test_time_only_difference(self):
        a = stats([(L, 100)], 3600)
        b = stats([(L, 100)], 3000)
        text = explain_choice(rank_routes([a, b]), [a, b], self.NAMES)
        self.assertIn("weather risk is the same", text)
        self.assertNotIn("longer than the fastest", text)     # winner IS the fastest

    def test_single_route(self):
        a = stats([(L, 100)])
        self.assertIn("only route", explain_choice([0], [a], self.NAMES))


if __name__ == "__main__":
    unittest.main()

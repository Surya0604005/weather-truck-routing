"""
Tests for the risk engine (Step 1).

Run from the backend/ folder with:
    python -m unittest trips.tests.test_risk -v

I test the numbers right ON each boundary (24.9, 25, 34.9, 35 ...) because
that is where "off by one" bugs hide.
"""

import unittest

from trips.services.risk import (
    RiskLevel,
    assess_checkpoint,
    classify_rain,
    classify_snow,
    classify_wind,
)

L, M, H, S, N = (
    RiskLevel.LOW,
    RiskLevel.MODERATE,
    RiskLevel.HIGH,
    RiskLevel.SEVERE,
    RiskLevel.NO_TRAVEL,
)


class ClassifyTests(unittest.TestCase):
    # Each row is (input value, expected level).
    # subTest makes a failing row show up by name instead of stopping the test.

    def test_wind_boundaries(self):
        rows = [(0, L), (24.9, L), (25, M), (34.9, M), (35, H),
                (44.9, H), (45, S), (54.9, S), (55, N), (80, N)]
        for value, expected in rows:
            with self.subTest(wind=value):
                self.assertEqual(classify_wind(value), expected)

    def test_rain_boundaries(self):
        # 1.00 exactly is Severe because the PDF says No Travel is "> 1.00"
        rows = [(0, L), (0.09, L), (0.10, M), (0.24, M), (0.25, H),
                (0.49, H), (0.50, S), (1.00, S), (1.01, N)]
        for value, expected in rows:
            with self.subTest(rain=value):
                self.assertEqual(classify_rain(value), expected)

    def test_snow_boundaries(self):
        # 3.0 exactly is Severe because the PDF says No Travel is "> 3.0"
        rows = [(0, L), (0.4, L), (0.5, M), (0.9, M), (1.0, H),
                (1.9, H), (2.0, S), (3.0, S), (3.1, N)]
        for value, expected in rows:
            with self.subTest(snow=value):
                self.assertEqual(classify_snow(value), expected)


class LoadRuleTests(unittest.TestCase):
    def test_55_mph_is_no_travel_for_any_load(self):
        self.assertEqual(assess_checkpoint(55, 0, 0, 0).level, N)
        self.assertEqual(assess_checkpoint(70, 0, 0, 5_000).level, N)

    def test_45_to_54_wind_with_heavy_load_is_no_travel(self):
        # More than 30,000 lb -> No Travel
        self.assertEqual(assess_checkpoint(50, 0, 0, 30_001).level, N)
        # Exactly 30,000 lb does NOT trigger the rule -> stays Severe
        self.assertEqual(assess_checkpoint(50, 0, 0, 30_000).level, S)
        # Light load -> Severe from the wind table
        self.assertEqual(assess_checkpoint(50, 0, 0, 10_000).level, S)

    def test_35_to_44_wind_with_very_heavy_load_is_severe(self):
        # More than 40,000 lb -> Severe
        self.assertEqual(assess_checkpoint(40, 0, 0, 40_001).level, S)
        # Exactly 40,000 lb does NOT trigger the rule -> stays High
        self.assertEqual(assess_checkpoint(40, 0, 0, 40_000).level, H)
        self.assertEqual(assess_checkpoint(40, 0, 0, 20_000).level, H)

    def test_load_rules_do_not_affect_calm_wind(self):
        # A heavy truck in 20 mph wind is still Low
        self.assertEqual(assess_checkpoint(20, 0, 0, 80_000).level, L)

    def test_load_rule_reason_is_reported(self):
        result = assess_checkpoint(40, 0, 0, 45_000)
        self.assertTrue(any("Load rule" in r for r in result.reasons))


class OverallRiskTests(unittest.TestCase):
    def test_all_clear_is_low(self):
        result = assess_checkpoint(10, 0, 0, 20_000)
        self.assertEqual(result.level, L)
        self.assertEqual(result.reasons, [])

    def test_worst_condition_wins(self):
        # wind Low, rain Moderate, snow High -> overall High
        result = assess_checkpoint(10, 0.15, 1.5, 20_000)
        self.assertEqual(result.level, H)
        self.assertEqual(result.wind_level, L)
        self.assertEqual(result.rain_level, M)
        self.assertEqual(result.snow_level, H)

    def test_heavy_rain_alone_can_be_no_travel(self):
        self.assertEqual(assess_checkpoint(5, 1.5, 0, 20_000).level, N)

    def test_negative_input_is_rejected(self):
        with self.assertRaises(ValueError):
            assess_checkpoint(-5, 0, 0, 20_000)

    def test_levels_compare_like_numbers(self):
        # The recommendation step (Step 2) relies on this.
        self.assertTrue(N > S > H > M > L)
        self.assertEqual(N.label, "No Travel")


if __name__ == "__main__":
    unittest.main()

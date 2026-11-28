"""Tests for weather.py - unit conversion, picking the right hour, and caching.
requests.get is faked, so no internet is needed."""

import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from django.core.cache import cache

from trips.services import weather
from trips.services.errors import WeatherError


def fake_location(wind, rain_mm, showers_mm, snow_cm, hours=3):
    return {"hourly": {
        "wind_speed_10m": wind[:hours],
        "rain": rain_mm[:hours],
        "showers": showers_mm[:hours],
        "snowfall": snow_cm[:hours],
    }}


def fake_response(payload, status=200):
    response = mock.Mock()
    response.status_code = status
    response.json.return_value = payload
    return response


class WeatherTests(unittest.TestCase):
    def setUp(self):
        cache.clear()

    def test_units_are_converted_to_inches(self):
        payload = fake_location([10, 20, 30], [2.54, 0, None], [2.54, 0, 0], [2.54, 0, None])
        with mock.patch.object(weather.requests, "get", return_value=fake_response(payload)):
            [series] = weather.fetch_hourly([(32.0, -97.0)], date(2026, 12, 1), date(2026, 12, 1))
        self.assertAlmostEqual(series.rain_in_hr[0], 0.2)       # 2.54 + 2.54 mm = 0.2 in
        self.assertAlmostEqual(series.snow_in_hr[0], 1.0)       # 2.54 cm = 1.0 in
        self.assertEqual(series.rain_in_hr[2], 0.0)             # null -> 0
        self.assertEqual(series.wind_mph, [10, 20, 30])

    def test_value_at_picks_the_nearest_hour_and_clamps(self):
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)
        series = weather.HourlySeries(start, [1, 2, 3], [0, 0, 0], [0, 0, 0])
        self.assertEqual(series.value_at(start + timedelta(hours=1, minutes=10))[0], 2)
        self.assertEqual(series.value_at(start + timedelta(hours=1, minutes=40))[0], 3)
        self.assertEqual(series.value_at(start - timedelta(hours=5))[0], 1)      # before the data
        self.assertEqual(series.value_at(start + timedelta(hours=99))[0], 3)     # after the data

    def test_many_points_use_one_request_and_second_call_uses_cache(self):
        payload = [fake_location([5, 5, 5], [0] * 3, [0] * 3, [0] * 3)] * 3
        with mock.patch.object(weather.requests, "get", return_value=fake_response(payload)) as get:
            points = [(32.0, -97.0), (33.0, -97.0), (34.0, -97.0)]
            weather.fetch_hourly(points, date(2026, 12, 1), date(2026, 12, 1))
            weather.fetch_hourly(points, date(2026, 12, 1), date(2026, 12, 1))
        self.assertEqual(get.call_count, 1)

    def test_api_error_becomes_weather_error(self):
        bad = fake_response({"error": True, "reason": "date out of range"}, status=400)
        with mock.patch.object(weather.requests, "get", return_value=bad):
            with self.assertRaises(WeatherError) as caught:
                weather.fetch_hourly([(32.0, -97.0)], date(2026, 12, 1), date(2026, 12, 1))
        self.assertIn("date out of range", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

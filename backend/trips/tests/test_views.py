"""Tests for the API endpoints (views.py). The planner is faked here."""

from datetime import datetime, timedelta, timezone
from unittest import mock

from django.test import SimpleTestCase

from trips.services.errors import GeocodingError, RoutingError


def good_body():
    departure = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    return {"origin": "Dallas, TX", "destination": "Denver, CO",
            "departure": departure, "load_lbs": 35000, "interval_miles": 25}


class ApiTests(SimpleTestCase):
    def test_health(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_plan_success_passes_clean_values_to_the_planner(self):
        with mock.patch("trips.views.planner.plan_trip", return_value={"routes": []}) as plan:
            response = self.client.post("/api/plan/", good_body(), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        kwargs = plan.call_args.kwargs
        self.assertEqual(kwargs["origin"], "Dallas, TX")
        self.assertEqual(kwargs["load_lbs"], 35000)
        self.assertEqual(kwargs["interval_miles"], 25)

    def test_interval_defaults_to_25(self):
        body = good_body()
        del body["interval_miles"]
        with mock.patch("trips.views.planner.plan_trip", return_value={}) as plan:
            self.client.post("/api/plan/", body, content_type="application/json")
        self.assertEqual(plan.call_args.kwargs["interval_miles"], 25)

    def test_bad_input_returns_400_with_field_details(self):
        body = good_body()
        body["load_lbs"] = -5
        body["interval_miles"] = 15           # only 10 / 25 / 50 are allowed
        response = self.client.post("/api/plan/", body, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        details = response.json()["details"]
        self.assertIn("load_lbs", details)
        self.assertIn("interval_miles", details)

    def test_missing_fields_return_400(self):
        response = self.client.post("/api/plan/", {}, content_type="application/json")
        self.assertEqual(response.status_code, 400)

    def test_service_errors_use_their_own_status_codes(self):
        cases = [(GeocodingError("Could not find 'xyz'"), 404), (RoutingError("down"), 502)]
        for error, expected_status in cases:
            with self.subTest(error=type(error).__name__):
                with mock.patch("trips.views.planner.plan_trip", side_effect=error):
                    response = self.client.post("/api/plan/", good_body(), content_type="application/json")
                self.assertEqual(response.status_code, expected_status)
                self.assertEqual(response.json()["error"], str(error))

    def test_heatmap_success(self):
        body = {"points": [[33.0, -97.0], [34.0, -97.5]], "departure": good_body()["departure"], "load_lbs": 20000}
        with mock.patch("trips.views.planner.plan_heatmap", return_value={"points": []}) as heat:
            response = self.client.post("/api/heatmap/", body, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(heat.call_args.kwargs["points"], [(33.0, -97.0), (34.0, -97.5)])

    def test_heatmap_rejects_impossible_coordinates(self):
        body = {"points": [[95.0, -97.0]], "departure": good_body()["departure"], "load_lbs": 20000}
        response = self.client.post("/api/heatmap/", body, content_type="application/json")
        self.assertEqual(response.status_code, 400)

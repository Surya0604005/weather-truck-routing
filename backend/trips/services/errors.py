"""
Custom errors for the trip planner.

Each error carries the HTTP status code the API should answer with, so the view
only needs ONE `except TripError` block instead of one per problem.
"""


class TripError(Exception):
    status_code = 400


class InvalidTripInput(TripError):
    status_code = 400          # the user typed something we can't use


class GeocodingError(TripError):
    status_code = 404          # place name could not be found


class RoutingError(TripError):
    status_code = 502          # the routing service failed (bad gateway)


class WeatherError(TripError):
    status_code = 502          # the weather service failed


class WeatherRateLimited(WeatherError):
    """The free weather service says we used up its daily/hourly allowance."""

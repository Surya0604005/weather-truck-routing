"""
weather.py - hourly wind / rain / snow forecasts from Open-Meteo (free, no key)

Open-Meteo gives forecasts for every hour of the next ~16 days at any coordinate.
I ask for many points in ONE request (much faster than one request per checkpoint)
and remember the answers in the cache for 30 minutes.

Unit handling (the risk rules use mph and inches per hour):
  * wind:  Open-Meteo can return mph directly (wind_speed_unit=mph)
  * rain:  comes in millimetres  -> divide by 25.4 for inches
  * snow:  comes in centimetres  -> divide by 2.54 for inches
"""

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
# renamed so it can't clash with the `time` module (sleep)
from datetime import time as day_time

import requests
from django.conf import settings
from django.core.cache import cache

from .errors import WeatherError

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
POINTS_PER_REQUEST = 50
CACHE_SECONDS = 30 * 60
TIMEOUT = 20
ATTEMPTS = 3
RETRY_PAUSE_S = 1.0
RETRY_STATUSES = (429, 500, 502, 503, 504)

# warnings show up in the Django terminal
logger = logging.getLogger(__name__)
MM_PER_INCH = 25.4
CM_PER_INCH = 2.54


@dataclass
class HourlySeries:
    """Hour-by-hour weather for ONE location. Index 0 = midnight UTC of `start`."""
    start: datetime
    wind_mph: list
    rain_in_hr: list
    snow_in_hr: list

    def value_at(self, when):
        """(wind, rain, snow) for the hour closest to `when`."""
        hours_since_start = (when - self.start).total_seconds() / 3600
        # round to nearest hour
        index = int(hours_since_start + 0.5)
        index = max(0, min(index, len(self.wind_mph) - 1)
                    )        # stay inside the data
        return self.wind_mph[index], self.rain_in_hr[index], self.snow_in_hr[index]


def _numbers(values):
    """The API sometimes sends null for a missing hour; treat that as 0."""
    return [0.0 if v is None else float(v) for v in values]


def _parse_location(entry, start):
    """Convert one location's JSON from Open-Meteo into an HourlySeries."""
    hourly = entry["hourly"]
    wind = _numbers(hourly[settings.WIND_METRIC])
    # Rain can be "rain" (big weather systems) or "showers" (small storms) - add both.
    rain_mm = [r + s for r,
               s in zip(_numbers(hourly["rain"]), _numbers(hourly["showers"]))]
    snow_cm = _numbers(hourly["snowfall"])
    return HourlySeries(
        start=start,
        wind_mph=wind,
        rain_in_hr=[mm / MM_PER_INCH for mm in rain_mm],
        snow_in_hr=[cm / CM_PER_INCH for cm in snow_cm],
    )


def _request_chunk(chunk, start_date, end_date):
    """One HTTP request for up to 50 points. Returns a list of HourlySeries in the same order."""
    params = {
        "latitude": ",".join(str(lat) for lat, _ in chunk),
        "longitude": ",".join(str(lon) for _, lon in chunk),
        "hourly": f"{settings.WIND_METRIC},rain,showers,snowfall",
        "wind_speed_unit": "mph",
        "timezone": "GMT",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
    }
    # Try a few times: a dropped connection or a "busy" answer often works on the next try.
    for attempt in range(1, ATTEMPTS + 1):
        is_last = attempt == ATTEMPTS
        try:
            response = requests.get(
                OPEN_METEO_URL, params=params, timeout=TIMEOUT)
            data = response.json()
        except (requests.RequestException, ValueError) as error:
            logger.warning(
                "Weather request failed (try %s of %s): %s", attempt, ATTEMPTS, error)
            if is_last:
                raise WeatherError(
                    "The weather service could not be reached. Please try again in a moment.")
            time.sleep(RETRY_PAUSE_S * attempt)
            continue

        if response.status_code in RETRY_STATUSES and not is_last:
            logger.warning("Weather service answered HTTP %s (try %s of %s)",
                           response.status_code, attempt, ATTEMPTS)
            time.sleep(RETRY_PAUSE_S * attempt)
            continue
        break

    if response.status_code != 200:
        reason = data.get("reason", "unknown problem") if isinstance(
            data, dict) else "unknown problem"
        raise WeatherError(f"Weather service error: {reason}")

    # One location -> a dict. Several locations -> a list of dicts.
    entries = data if isinstance(data, list) else [data]
    if len(entries) != len(chunk):
        raise WeatherError(
            "The weather service returned data for the wrong number of places.")

    start = datetime.combine(start_date, day_time(0), tzinfo=timezone.utc)
    try:
        return [_parse_location(entry, start) for entry in entries]
    except KeyError:
        raise WeatherError(
            "The weather service returned data in an unexpected format.")


def _cache_key(point, start_date, end_date):
    return f"wx:{settings.WIND_METRIC}:{point[0]}:{point[1]}:{start_date}:{end_date}"


def fetch_hourly(points, start_date, end_date):
    """
    points: list of (lat, lon). start_date / end_date: datetime.date (UTC days).
    Returns a list of HourlySeries, one per point, same order.
    """
    # Round to 2 decimals (~1 km). Nearby checkpoints then share one cached answer,
    # and the forecast grid is coarser than that anyway.
    rounded = [(round(lat, 2), round(lon, 2)) for lat, lon in points]

    found = {}
    missing = []
    # unique points, order kept
    for point in dict.fromkeys(rounded):
        cached = cache.get(_cache_key(point, start_date, end_date))
        if cached is not None:
            found[point] = cached
        else:
            missing.append(point)

    chunks = [missing[i:i + POINTS_PER_REQUEST]
              for i in range(0, len(missing), POINTS_PER_REQUEST)]
    if chunks:
        # Download the chunks side by side instead of one after another.
        with ThreadPoolExecutor(max_workers=4) as pool:
            all_series = list(
                pool.map(lambda c: _request_chunk(c, start_date, end_date), chunks))
        for chunk, series_list in zip(chunks, all_series):
            for point, series in zip(chunk, series_list):
                cache.set(_cache_key(point, start_date, end_date),
                          series, CACHE_SECONDS)
                found[point] = series

    return [found[point] for point in rounded]

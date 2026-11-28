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
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from datetime import time as day_time   # renamed so it can't clash with the `time` module (sleep)

import requests
from django.conf import settings
from django.core.cache import cache

from .errors import WeatherError, WeatherRateLimited

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
POINTS_PER_REQUEST = 50
CACHE_SECONDS = 2 * 60 * 60     # forecasts only change hourly, so 2 h is safe and saves API calls
TIMEOUT = 20
ATTEMPTS = 3
RETRY_PAUSE_S = 1.0
RETRY_STATUSES = (429, 500, 502, 503, 504)

logger = logging.getLogger(__name__)   # warnings show up in the Django terminal
MM_PER_INCH = 25.4
CM_PER_INCH = 2.54
WEATHERAPI_URL = "https://api.weatherapi.com/v1/forecast.json"
SNOW_TO_WATER_RATIO = 10      # roughly 10 inches of snow melt into 1 inch of water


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
        index = int(hours_since_start + 0.5)                       # round to nearest hour
        index = max(0, min(index, len(self.wind_mph) - 1))        # stay inside the data
        return self.wind_mph[index], self.rain_in_hr[index], self.snow_in_hr[index]


def _numbers(values):
    """The API sometimes sends null for a missing hour; treat that as 0."""
    return [0.0 if v is None else float(v) for v in values]


def _parse_location(entry, start):
    """Convert one location's JSON from Open-Meteo into an HourlySeries."""
    hourly = entry["hourly"]
    wind = _numbers(hourly[settings.WIND_METRIC])
    # Rain can be "rain" (big weather systems) or "showers" (small storms) - add both.
    rain_mm = [r + s for r, s in zip(_numbers(hourly["rain"]), _numbers(hourly["showers"]))]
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
            response = requests.get(OPEN_METEO_URL, params=params, timeout=TIMEOUT)
            data = response.json()
        except (requests.RequestException, ValueError) as error:
            logger.warning("Weather request failed (try %s of %s): %s", attempt, ATTEMPTS, error)
            if is_last:
                raise WeatherError("The weather service could not be reached. Please try again in a moment.")
            time.sleep(RETRY_PAUSE_S * attempt)
            continue

        # "Daily/hourly limit exceeded" will not fix itself in a few seconds, so don't retry.
        if response.status_code == 429 and _is_long_limit(data):
            raise WeatherRateLimited(
                "The free weather service has reached its daily limit. It is shared with other "
                "apps on the same server. Please try again tomorrow."
            )

        if response.status_code in RETRY_STATUSES and not is_last:
            logger.warning("Weather service answered HTTP %s (try %s of %s)", response.status_code, attempt, ATTEMPTS)
            time.sleep(RETRY_PAUSE_S * attempt)
            continue
        break

    if response.status_code != 200:
        reason = data.get("reason", "unknown problem") if isinstance(data, dict) else "unknown problem"
        raise WeatherError(f"Weather service error: {reason}")

    # One location -> a dict. Several locations -> a list of dicts.
    entries = data if isinstance(data, list) else [data]
    if len(entries) != len(chunk):
        raise WeatherError("The weather service returned data for the wrong number of places.")

    start = datetime.combine(start_date, day_time(0), tzinfo=timezone.utc)
    try:
        return [_parse_location(entry, start) for entry in entries]
    except KeyError:
        raise WeatherError("The weather service returned data in an unexpected format.")


def _is_long_limit(data):
    """True when Open-Meteo's 429 message is about the DAILY or HOURLY limit."""
    reason = data.get("reason", "") if isinstance(data, dict) else ""
    return any(word in reason.lower() for word in ("daily", "hourly"))


def _fetch_open_meteo(points, start_date, end_date):
    """Main source: Open-Meteo. Returns one HourlySeries per point, same order."""
    chunks = [points[i:i + POINTS_PER_REQUEST] for i in range(0, len(points), POINTS_PER_REQUEST)]
    # Download the chunks side by side instead of one after another.
    with ThreadPoolExecutor(max_workers=4) as pool:
        per_chunk = list(pool.map(lambda c: _request_chunk(c, start_date, end_date), chunks))
    return [series for chunk_result in per_chunk for series in chunk_result]


def _weatherapi_series(point, start_date, end_date):
    """
    Backup source: WeatherAPI.com (one request per location).
    It gives mph and inches directly, but rain and snow are mixed, so:
      snow  = snow_cm / 2.54
      rain  = total precipitation - the water that the snow is worth
    """
    today = datetime.now(timezone.utc).date()
    days = max(1, min(14, (end_date - today).days + 2))
    params = {"key": settings.WEATHERAPI_KEY, "q": f"{point[0]},{point[1]}",
              "days": days, "aqi": "no", "alerts": "no"}
    try:
        response = requests.get(WEATHERAPI_URL, params=params, timeout=TIMEOUT)
        data = response.json()
    except (requests.RequestException, ValueError):
        raise WeatherError("The backup weather service could not be reached.")
    if response.status_code != 200:
        problem = data.get("error", {}).get("message", "unknown problem") if isinstance(data, dict) else "unknown problem"
        raise WeatherError(f"Backup weather service error: {problem}")

    use_gusts = settings.WIND_METRIC == "wind_gusts_10m"
    try:
        by_epoch = {}     # unix time of the hour -> (wind, rain, snow)
        for day in data["forecast"]["forecastday"]:
            for hour in day["hour"]:
                snow_in = (hour.get("snow_cm") or 0) / CM_PER_INCH
                rain_in = max(0.0, (hour.get("precip_in") or 0) - snow_in / SNOW_TO_WATER_RATIO)
                wind = hour.get("gust_mph" if use_gusts else "wind_mph") or 0
                by_epoch[hour["time_epoch"]] = (float(wind), rain_in, snow_in)
    except (KeyError, TypeError):
        raise WeatherError("The backup weather service returned data in an unexpected format.")
    if not by_epoch:
        raise WeatherError("The backup weather service returned no forecast.")

    # Line the hours up with the same layout Open-Meteo uses: index 0 = midnight UTC of start_date.
    epochs = sorted(by_epoch)
    start = datetime.combine(start_date, day_time(0), tzinfo=timezone.utc)
    first_epoch = int(start.timestamp())
    winds, rains, snows = [], [], []
    for i in range((end_date - start_date).days * 24 + 24):
        wanted = first_epoch + 3600 * i
        position = bisect_left(epochs, wanted)
        nearest = min(epochs[max(0, position - 1):position + 1], key=lambda e: abs(e - wanted))
        wind, rain, snow = by_epoch[nearest]       # hours we don't have borrow the closest one
        winds.append(wind)
        rains.append(rain)
        snows.append(snow)
    return HourlySeries(start, winds, rains, snows)


def _fetch_weatherapi(points, start_date, end_date):
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(lambda p: _weatherapi_series(p, start_date, end_date), points))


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
    for point in dict.fromkeys(rounded):               # unique points, order kept
        cached = cache.get(_cache_key(point, start_date, end_date))
        if cached is not None:
            found[point] = cached
        else:
            missing.append(point)

    if missing:
        try:
            fetched = _fetch_open_meteo(missing, start_date, end_date)
        except WeatherRateLimited:
            if not settings.WEATHERAPI_KEY:
                raise                      # no backup configured: show the friendly message
            logger.warning("Open-Meteo daily limit reached; using WeatherAPI.com for %s points", len(missing))
            fetched = _fetch_weatherapi(missing, start_date, end_date)
        for point, series in zip(missing, fetched):
            cache.set(_cache_key(point, start_date, end_date), series, CACHE_SECONDS)
            found[point] = series

    return [found[point] for point in rounded]

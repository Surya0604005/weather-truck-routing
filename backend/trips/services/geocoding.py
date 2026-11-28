"""
geocoding.py - turn "Dallas, TX" into coordinates

Primary: Nominatim (OpenStreetMap) - handles full addresses, no key needed.
Backup:  Open-Meteo geocoding - city names only, but very reliable.
You can also type coordinates directly, like "32.78, -96.80".
"""

import hashlib
import re

import requests
from django.conf import settings
from django.core.cache import cache

from .errors import GeocodingError

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OPEN_METEO_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
TIMEOUT = 10
CACHE_SECONDS = 24 * 60 * 60

# Matches things like "32.78, -96.80"
COORDINATE_PATTERN = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def _from_coordinates(text):
    """If the text is 'lat, lon', return a result straight away; otherwise None."""
    match = COORDINATE_PATTERN.match(text)
    if not match:
        return None
    lat, lon = float(match.group(1)), float(match.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise GeocodingError(f"'{text}' is not a valid latitude, longitude pair.")
    return {"label": f"{lat:.4f}, {lon:.4f}", "lat": lat, "lon": lon}


def _nominatim(text):
    response = requests.get(
        NOMINATIM_URL,
        params={"q": text, "format": "jsonv2", "limit": 1},
        headers={"User-Agent": settings.NOMINATIM_USER_AGENT},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    results = response.json()
    if not results:
        return None
    best = results[0]
    return {"label": best["display_name"], "lat": float(best["lat"]), "lon": float(best["lon"])}


def _open_meteo(text):
    # This API only understands plain place names ("Dallas"), not "Dallas, TX",
    # so I only send the part before the first comma.
    name = text.split(",")[0].strip()
    response = requests.get(
        OPEN_METEO_GEOCODE_URL,
        params={"name": name, "count": 1, "language": "en", "format": "json"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    results = response.json().get("results") or []
    if not results:
        return None
    best = results[0]
    label = ", ".join(part for part in (best.get("name"), best.get("admin1"), best.get("country")) if part)
    return {"label": label, "lat": float(best["latitude"]), "lon": float(best["longitude"])}


def geocode(text):
    """Returns {"label", "lat", "lon"} or raises GeocodingError."""
    text = (text or "").strip()
    if not text:
        raise GeocodingError("Please enter a place name.")

    direct = _from_coordinates(text)
    if direct:
        return direct

    # Place names contain spaces and commas, which some cache backends reject in a key.
    # A hash of the text is always a safe key.
    cache_key = "geo:" + hashlib.md5(text.lower().encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached:
        return cached

    result = None
    # Try each service in order; if one is down, quietly move on to the next.
    for lookup in (_nominatim, _open_meteo):
        try:
            result = lookup(text)
        except (requests.RequestException, ValueError, KeyError):
            result = None
        if result:
            break

    if not result:
        raise GeocodingError(f"Could not find '{text}'. Try adding the state, like 'Dallas, TX'.")

    cache.set(cache_key, result, CACHE_SECONDS)
    return result

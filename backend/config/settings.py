"""
Django settings for the weather-aware truck routing project.

Anything that is different between my laptop and the server comes from
environment variables (see .env.example), so the same code runs everywhere.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Reads backend/.env if it exists. If it doesn't, this quietly does nothing.
load_dotenv(BASE_DIR / ".env")


def env_list(name, default=""):
    """Turn 'a, b, c' from an env var into ['a', 'b', 'c']."""
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core Django settings
# ---------------------------------------------------------------------------
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = os.getenv("DJANGO_DEBUG", "1") == "1"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
# Render tells us its public hostname through this variable, so add it automatically.
if os.getenv("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",      # DRF imports it, even though I don't use logins
    "corsheaders",              # lets the React app (another domain) call this API
    "rest_framework",
    "trips",                    # my app
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",   # must sit above CommonMiddleware
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# I don't store anything in a database (no models), but Django wants this setting.
DATABASES = {
    "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en-us"

# ---------------------------------------------------------------------------
# Cache - used to remember weather and geocoding answers so repeat requests are fast.
# "Local memory" is fine for one server process. On a bigger setup I'd use Redis.
# ---------------------------------------------------------------------------
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# ---------------------------------------------------------------------------
# Django REST framework: JSON in, JSON out, no login needed.
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "UNAUTHENTICATED_USER": None,
}

# ---------------------------------------------------------------------------
# CORS - which websites may call the API from a browser
# ---------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:5173")

# ---------------------------------------------------------------------------
# My own settings for the routing / weather services
# ---------------------------------------------------------------------------
HERE_API_KEY = os.getenv("HERE_API_KEY", "")
# Use HERE (real truck routing) when a key exists, otherwise the free OSRM server.
ROUTING_PROVIDER = (
    os.getenv("ROUTING_PROVIDER") or ("here" if HERE_API_KEY else "osrm")
).lower()
OSRM_BASE_URL = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org")
CAR_TO_TRUCK_TIME_FACTOR = float(os.getenv("CAR_TO_TRUCK_TIME_FACTOR", "1.15"))

NOMINATIM_USER_AGENT = os.getenv(
    "NOMINATIM_USER_AGENT", "weather-truck-routing-demo/1.0"
)

WIND_METRIC = os.getenv("WIND_METRIC", "wind_speed_10m")
# Optional backup weather source, used only when Open-Meteo's free daily limit is reached.
# Free key (no card) from https://www.weatherapi.com
WEATHERAPI_KEY = os.getenv("WEATHERAPI_KEY", "")

# ---------------------------------------------------------------------------
# Logging - print my app's messages (like "weather request failed") in the terminal
# ---------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"trips": {"handlers": ["console"], "level": "INFO"}},
}

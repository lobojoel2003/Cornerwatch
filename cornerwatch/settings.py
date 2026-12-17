"""Django settings for Cornerwatch.

Every deployment-specific value is read from the environment so the same
image runs in development, CI and production. See ``.env.example`` for the
full list with descriptions.
"""

from __future__ import annotations

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be an integer, got {value!r}") from exc


def env_float(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be a number, got {value!r}") from exc


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


# --------------------------------------------------------------------------
# Core
# --------------------------------------------------------------------------

DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or env_bool("CORNERWATCH_TESTING"):
        SECRET_KEY = "insecure-development-key-do-not-use-in-production"  # noqa: S105
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is off.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    "django.contrib.humanize",
    "monuments",
    "projects",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "cornerwatch.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "cornerwatch.context_processors.cornerwatch",
            ],
        },
    },
]

WSGI_APPLICATION = "cornerwatch.wsgi.application"
ASGI_APPLICATION = "cornerwatch.asgi.application"

# --------------------------------------------------------------------------
# Database (PostGIS is required: matching and vector tiles run in the database)
# --------------------------------------------------------------------------

DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL", "postgis://cornerwatch:cornerwatch@localhost:5432/cornerwatch"),
        conn_max_age=env_int("DATABASE_CONN_MAX_AGE", 60),
        conn_health_checks=True,
    )
}
if not DATABASES["default"]["ENGINE"].endswith("postgis"):
    raise ImproperlyConfigured("Cornerwatch requires PostGIS: use a postgis:// DATABASE_URL.")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Optional explicit library paths for unusual GDAL/GEOS installs.
if env("GDAL_LIBRARY_PATH"):
    GDAL_LIBRARY_PATH = env("GDAL_LIBRARY_PATH")
if env("GEOS_LIBRARY_PATH"):
    GEOS_LIBRARY_PATH = env("GEOS_LIBRARY_PATH")

# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

# --------------------------------------------------------------------------
# Internationalization
# --------------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("CORNERWATCH_TIME_ZONE", "America/Los_Angeles")
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------
# Static and uploaded files
# --------------------------------------------------------------------------

STATIC_URL = "/static/"
STATIC_ROOT = Path(env("DJANGO_STATIC_ROOT", str(BASE_DIR / "staticfiles")))
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/files/"
MEDIA_ROOT = Path(env("DJANGO_MEDIA_ROOT", str(BASE_DIR / "media")))

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG or env_bool("CORNERWATCH_TESTING")
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# In development, serve static files straight from the source folders.
WHITENOISE_USE_FINDERS = DEBUG
WHITENOISE_AUTOREFRESH = DEBUG

FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FILES = 50

# --------------------------------------------------------------------------
# Email
# --------------------------------------------------------------------------

EMAIL_BACKEND = env(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend"
    if DEBUG
    else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = env_int("EMAIL_PORT", 25)
EMAIL_HOST_USER = env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", False)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 20)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Cornerwatch <cornerwatch@localhost>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# --------------------------------------------------------------------------
# Security hardening for production (behind a TLS-terminating proxy)
# --------------------------------------------------------------------------

SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False  # the offline field form reads it to replay queued uploads
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

if env_bool("DJANGO_SECURE", not DEBUG):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 60 * 60 * 24 * 30)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = env_bool("DJANGO_HSTS_PRELOAD", False)
    SECURE_REDIRECT_EXEMPT = [r"^healthz$"]

# HSTS for every subdomain and browser preloading commit a whole agency domain to
# HTTPS; they are opt-in (see the variables above) rather than deploy-check failures.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {"handlers": ["console"], "level": env("CORNERWATCH_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
    },
}

# --------------------------------------------------------------------------
# Cornerwatch
# --------------------------------------------------------------------------

CORNERWATCH = {
    # Name printed on requests, emails and page headers.
    "AGENCY_NAME": env("CORNERWATCH_AGENCY_NAME", "County Surveyor's Office"),
    # Public base URL used for links in emails, e.g. https://cornerwatch.example.gov
    "SITE_URL": env("CORNERWATCH_SITE_URL", "http://localhost:8000").rstrip("/"),
    # The monument-preservation law quoted in requests and on the acknowledgment page.
    "STATUTE": env("CORNERWATCH_STATUTE", "California Business and Professions Code section 8771"),
    # Reply-to address for perpetuation requests and reminders.
    "COORDINATOR_EMAIL": env("CORNERWATCH_COORDINATOR_EMAIL"),
    # Monuments within this distance of a work zone are treated as inside it.
    "MATCH_BUFFER_FT": env_float("CORNERWATCH_MATCH_BUFFER_FT", 25.0),
    # Paving lists are often street centerlines. Lines are buffered by this
    # half-width (feet) to become work zones.
    "LINE_BUFFER_FT": env_float("CORNERWATCH_LINE_BUFFER_FT", 30.0),
    # Point projects (for example a single utility vault) use this radius.
    "POINT_BUFFER_FT": env_float("CORNERWATCH_POINT_BUFFER_FT", 50.0),
    # Ties needed before a monument counts as referenced.
    "MIN_TIES": env_int("CORNERWATCH_MIN_TIES", 2),
    # Countdown thresholds, in days before the construction start date.
    "CRITICAL_DAYS": env_int("CORNERWATCH_CRITICAL_DAYS", 14),
    "WARNING_DAYS": env_int("CORNERWATCH_WARNING_DAYS", 45),
    # Optional raster basemap (XYZ template). Empty means the map shows your
    # imported reference layers only, which works offline and needs no
    # third-party tile service.
    "BASEMAP_TILES": env("CORNERWATCH_BASEMAP_TILES"),
    "BASEMAP_ATTRIBUTION": env("CORNERWATCH_BASEMAP_ATTRIBUTION"),
    # Initial map view when there is no data yet: lon, lat, zoom.
    "MAP_CENTER": [
        env_float("CORNERWATCH_MAP_CENTER_LON", -120.99),
        env_float("CORNERWATCH_MAP_CENTER_LAT", 37.64),
    ],
    "MAP_ZOOM": env_float("CORNERWATCH_MAP_ZOOM", 11.0),
    # Upload limits (megabytes).
    "MAX_RECORD_MB": env_int("CORNERWATCH_MAX_RECORD_MB", 25),
    "MAX_PHOTO_MB": env_int("CORNERWATCH_MAX_PHOTO_MB", 15),
    "MAX_IMPORT_MB": env_int("CORNERWATCH_MAX_IMPORT_MB", 100),
    # Days a signed acknowledgment link in a request email stays valid.
    "ACK_LINK_DAYS": env_int("CORNERWATCH_ACK_LINK_DAYS", 120),
}

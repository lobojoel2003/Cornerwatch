"""Settings for the test suite: same as production apart from these overrides."""

import os
import tempfile

os.environ.setdefault("CORNERWATCH_TESTING", "1")
os.environ.setdefault("DJANGO_SECURE", "0")

from cornerwatch.settings import *  # noqa: F403

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
MEDIA_ROOT = tempfile.mkdtemp(prefix="cornerwatch-test-media-")
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CORNERWATCH = {**CORNERWATCH, "SITE_URL": "https://cornerwatch.test"}  # noqa: F405
STATIC_ROOT = tempfile.mkdtemp(prefix="cornerwatch-test-static-")

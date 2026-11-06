"""Test settings: in-memory SQLite and a throw-away key that production settings refuse. The real password hasher runs."""
import os
import tempfile

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-key-not-a-secret-0123456789abcdef0123456789abcdef")
os.environ.setdefault("CLINIXMR_STORAGE_ROOT", tempfile.mkdtemp(prefix="clinixmr-test-storage-"))
from .base import *  # noqa: E402,F401,F403

DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.ScryptPasswordHasher"]

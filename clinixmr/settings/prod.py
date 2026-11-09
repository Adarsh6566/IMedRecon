"""Production settings. Fail closed: anything missing or unsafe raises at start-up. Deployment readiness is NOT claimed (see docs/platform/P1_SETUP.md, open items)."""
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS, SECRET_KEY, env_bool, postgres_from_env

DEBUG = False
if len(SECRET_KEY) < 50 or SECRET_KEY.startswith("django-insecure") or SECRET_KEY.startswith("test-only"):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be a unique secret of at least 50 characters")
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("CLINIXMR_ALLOWED_HOSTS must list the exact host names")
if not CSRF_TRUSTED_ORIGINS or any(not o.startswith("https://") for o in CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured("CLINIXMR_CSRF_TRUSTED_ORIGINS must list https:// origins")
from .base import PRIVATE_STORAGE_ROOT  # noqa: E402
import os as _os  # noqa: E402
if not _os.environ.get("CLINIXMR_STORAGE_ROOT") or not _os.path.isabs(PRIVATE_STORAGE_ROOT):
    raise ImproperlyConfigured("CLINIXMR_STORAGE_ROOT must be an absolute path to a private directory outside the code tree")
if WORKER_ISOLATION != "process":  # noqa: F821
    raise ImproperlyConfigured("CLINIXMR_WORKER_ISOLATION must be 'process' in production")
DATABASES = {"default": postgres_from_env()}
if DATABASES["default"]["OPTIONS"]["sslmode"] not in ("require", "verify-ca", "verify-full"):
    raise ImproperlyConfigured("CLINIXMR_DB_SSLMODE must be require, verify-ca or verify-full")

SILENCED_SYSTEM_CHECKS = ["security.W021"]       # HSTS preload is a deliberate decision for the deployment owner, not made here
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_NAME = "__Host-clinixmr_sid"
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False
if env_bool("CLINIXMR_BEHIND_PROXY"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")      # only when the reverse proxy strips and sets this header

"""Local development on localhost. PostgreSQL when CLINIXMR_DB_NAME is set, otherwise a local SQLite file for convenience. Never use for anything but localhost."""
from .base import *  # noqa: F401,F403
from .base import BASE_DIR, env, env_bool, env_list, postgres_from_env

DEBUG = env_bool("CLINIXMR_DEBUG", True)
ALLOWED_HOSTS = env_list("CLINIXMR_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")
SESSION_COOKIE_SECURE = False             # plain http on localhost
CSRF_COOKIE_SECURE = False
DATABASES = {"default": postgres_from_env() if env("CLINIXMR_DB_NAME") else {"ENGINE": "django.db.backends.sqlite3", "NAME": env("CLINIXMR_SQLITE_PATH") or BASE_DIR / "dev.sqlite3"}}
if DATABASES["default"]["ENGINE"].endswith("postgresql"):
    DATABASES["default"]["OPTIONS"]["sslmode"] = env("CLINIXMR_DB_SSLMODE", "prefer")

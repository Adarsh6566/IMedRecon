"""Test settings against a real PostgreSQL server (CI service container, or any server you point the variables at).

    CLINIXMR_SETTINGS=clinixmr.settings.ci_postgres CLINIXMR_DB_NAME=imedrecon CLINIXMR_DB_USER=... CLINIXMR_DB_PASSWORD=... CLINIXMR_DB_HOST=localhost python manage.py test clinixmr

Django creates and drops a separate `test_<name>` database, so the role needs CREATEDB. The application's production role must NOT be a superuser and does not need it.
"""
import os

from .test import *  # noqa: F401,F403  (sets the throw-away test key before base is read)
from .base import postgres_from_env  # noqa: E402

DATABASES = {"default": postgres_from_env()}
DATABASES["default"]["OPTIONS"]["sslmode"] = os.environ.get("CLINIXMR_DB_SSLMODE", "prefer")      # a CI service container has no TLS
DATABASES["default"]["CONN_MAX_AGE"] = 0

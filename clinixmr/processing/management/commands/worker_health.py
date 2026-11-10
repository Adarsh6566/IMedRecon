"""Container health check for the worker: the heartbeat file written by the worker's heartbeat thread is fresh, and the database answers.

    python manage.py worker_health [--max-age 45]       # exit status 0 healthy, 1 not
"""
import os
import time

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Exit 0 if the worker process is alive (fresh heartbeat) and the database answers."

    def add_arguments(self, parser):
        parser.add_argument("--max-age", type=int, default=45)

    def handle(self, *args, max_age, **options):
        path = os.environ.get("CLINIXMR_HEARTBEAT_FILE")
        try:
            age = time.time() - os.stat(path).st_mtime if path else None
        except OSError:
            age = None
        try:
            connection.ensure_connection()
        except Exception:                                             # noqa: BLE001
            raise SystemExit(1)
        if age is None or age > max_age:
            raise SystemExit(1)
        self.stdout.write("ok")

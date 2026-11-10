"""Apply the least-privilege grants of clinixmr.dbroles to the web and worker database roles (PostgreSQL). Run by the migrate job, as the table-owner role, after `migrate`, because new
tables need grants:

    python manage.py apply_db_grants --web-role clinixmr_web --worker-role clinixmr_worker

The roles must already exist (created by the database provisioning, see deploy/). Idempotent.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from clinixmr import dbroles


class Command(BaseCommand):
    help = "Execute the least-privilege GRANT statements as the current (owner) database user."

    def add_arguments(self, parser):
        parser.add_argument("--web-role", default="clinixmr_web")
        parser.add_argument("--worker-role", default="clinixmr_worker")

    def handle(self, *args, web_role, worker_role, **options):
        if connection.vendor != "postgresql":
            raise CommandError("database roles exist on PostgreSQL only")
        statements = dbroles.grant_statements(web_role, worker_role)
        with connection.cursor() as cur:
            for sql in statements:
                cur.execute(sql)
        self.stdout.write("applied %d statements for %s and %s" % (len(statements), web_role, worker_role))

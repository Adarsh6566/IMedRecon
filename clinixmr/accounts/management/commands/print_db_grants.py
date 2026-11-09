"""Print the SQL that gives the web and worker database roles their least-privilege grants (clinixmr.dbroles). Run the output as the table-owner role, once per deployment and after
each migration that adds tables:

    python manage.py print_db_grants --web-role clinixmr_web --worker-role clinixmr_worker | psql ...
"""
from django.core.management.base import BaseCommand

from clinixmr import dbroles


class Command(BaseCommand):
    help = "Print least-privilege GRANT statements for the web and worker roles (PostgreSQL)."

    def add_arguments(self, parser):
        parser.add_argument("--web-role", default="clinixmr_web")
        parser.add_argument("--worker-role", default="clinixmr_worker")

    def handle(self, *args, web_role, worker_role, **options):
        for sql in dbroles.grant_statements(web_role, worker_role):
            self.stdout.write(sql + ";")

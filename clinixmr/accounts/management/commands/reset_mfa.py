"""Operator reset of a user's second factor (lost authenticator and no recovery codes). Needs shell access to the server; it is audited and forces a new password and enrolment.

    python manage.py reset_mfa --username alice --reason "identity verified by telephone, ticket 123"

This is NOT the architecture's second-administrator approval flow (not built): it is the break-glass path for the person who operates the server.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from clinixmr.accounts import mfa


class Command(BaseCommand):
    help = "Remove a user's authenticator and recovery codes, end their sessions, and force a password change and re-enrolment."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--reason", required=True, help="short free text; recorded as a reason code only (no names), keep it generic")

    def handle(self, *args, username, reason, **options):
        user = get_user_model().objects.filter(username=username.strip().lower()).first()
        if user is None:
            raise CommandError("no such user")
        mfa.operator_reset(user, reason=reason[:60])
        self.stdout.write("second factor removed for %s; they must set a new password and authenticator at next sign-in" % user.username)

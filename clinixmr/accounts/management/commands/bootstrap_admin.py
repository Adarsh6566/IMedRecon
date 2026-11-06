"""Create the first administrator. The password comes from the CLINIXMR_BOOTSTRAP_PASSWORD environment variable or an interactive prompt, never from the command line
(arguments end up in shell history and process listings). The account must change its password at first sign-in."""
import getpass
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from clinixmr.accounts.models import Role
from clinixmr.audit import services as audit


class Command(BaseCommand):
    help = "Create the first administrator account (no clinical data access until granted case membership)."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--display-name", default="")

    def handle(self, *args, username, display_name, **options):
        User = get_user_model()
        if User.objects.filter(username=username.strip().lower()).exists():
            raise CommandError("that user already exists")
        password = os.environ.get("CLINIXMR_BOOTSTRAP_PASSWORD") or getpass.getpass("Password: ")
        try:
            validate_password(password, User(username=username, display_name=display_name or username))
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages))
        user = User.objects.create_user(username, password, role=Role.ADMIN, display_name=display_name or username, must_change_password=True)
        audit.record("user.created", user=str(user.pk), role=user.role, via="bootstrap")
        self.stdout.write("created administrator %s (password change required at first sign-in)" % user.username)

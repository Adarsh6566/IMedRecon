"""Re-encrypt every stored TOTP secret under the current (first) field key and the current format, after a key rotation or the move from format v1 to v2.

    python manage.py rotate_field_keys --check      # report only: how many tokens are old-format or under an old key; exit status 1 if any
    python manage.py rotate_field_keys              # rewrite them

Procedure for a rotation: put the NEW key first in CLINIXMR_FIELD_KEYS and keep the old one after it; deploy; run this command; when --check is clean, remove the old key.
Each token is decrypted with whichever configured key opens it, encrypted under the current one, decrypted again and compared, and only then written (conditionally on the row not
having changed meanwhile). A token that cannot be decrypted is reported and left untouched: nothing is deleted and no authenticator is silently invalidated.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from clinixmr.accounts import crypto
from clinixmr.accounts.models import MfaDevice


class Command(BaseCommand):
    help = "Re-encrypt stored TOTP secrets under the current field key and format."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="report only; exit 1 when anything needs rewriting or cannot be read")

    def handle(self, *args, check, **options):
        old = done = bad = 0
        for device in MfaDevice.objects.select_related("user").iterator():
            for field in ("secret_enc", "pending_secret_enc"):
                token = getattr(device, field)
                if not token or not crypto.needs_rewrite(token):
                    continue
                old += 1
                if check:
                    continue
                context = str(device.user_id).encode("ascii")
                try:
                    fresh = crypto.reencrypt(token, context)
                except crypto.DecryptionError:
                    bad += 1
                    self.stderr.write("cannot decrypt %s of user %s with any configured key; left unchanged" % (field, device.user_id))
                    continue
                with transaction.atomic():
                    done += MfaDevice.objects.filter(pk=device.pk, **{field: token}).update(**{field: fresh})
        # tokens that cannot be read at all are counted by a --check too
        if check:
            for device in MfaDevice.objects.select_related("user").iterator():
                for field in ("secret_enc", "pending_secret_enc"):
                    token = getattr(device, field)
                    if token:
                        try:
                            crypto.decrypt(token, str(device.user_id).encode("ascii"))
                        except crypto.DecryptionError:
                            bad += 1
        self.stdout.write("needing rewrite: %d; rewritten: %d; unreadable: %d" % (old, done, bad))
        if check and (old or bad):
            raise CommandError("%d token(s) need rewriting, %d unreadable" % (old, bad))
        if bad:
            raise CommandError("%d token(s) could not be decrypted" % bad)

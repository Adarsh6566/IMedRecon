"""Adversarial self-test of the decoder's filesystem boundary, run against THIS deployment (inside the worker container: the real file store, the real secrets, the real database address).

    python manage.py sandbox_selftest             # the decoder child must be unable to reach any of it: exit 0 only if every probe is refused by the kernel
    python manage.py sandbox_selftest --control   # the same probes WITHOUT the policy: they must succeed, which proves the probes can see a hole

The worker runs the first form at start-up and refuses to start (when CLINIXMR_FS_ISOLATION=required) if any probe gets through.
"""
import glob
import json
import os
import socket

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def targets():
    """(storage_root, secret file paths, (db host, port) or None, scratch root) of this deployment."""
    secrets = set()
    for name, value in os.environ.items():
        if name.endswith("_FILE") and value and os.path.isfile(value):
            secrets.add(value)
    for pattern in ("/run/appsecrets/*", "/run/secrets/*"):
        secrets.update(p for p in glob.glob(pattern) if os.path.isfile(p))
    db = settings.DATABASES.get("default", {})
    tcp = None
    if db.get("HOST") and "postgresql" in db.get("ENGINE", ""):
        try:
            host = socket.gethostbyname(db["HOST"])          # resolved HERE: the restricted child cannot read /etc/resolv.conf, so a name would fail for the wrong reason
        except OSError:
            host = None
        tcp = (host, int(db.get("PORT") or 5432)) if host else None
    return str(settings.PRIVATE_STORAGE_ROOT), sorted(secrets), tcp, settings.WORK_ROOT


def run_selftest(engines, control=False):
    storage_root, secret_paths, tcp, work_root = targets()
    if work_root:
        os.makedirs(work_root, exist_ok=True)
    return engines.selftest(storage_root, secret_paths, tcp=tcp, work_root=work_root, control=control)


class Command(BaseCommand):
    help = "Try to break the decoder's filesystem boundary from inside a restricted child; exit non-zero if anything gets through."

    def add_arguments(self, parser):
        parser.add_argument("--control", action="store_true", help="run WITHOUT the policy; the probes are then expected to succeed")
        parser.add_argument("--json", action="store_true", dest="as_json")

    def handle(self, *args, control, as_json=False, **options):
        from clinixmr.clinical.isolated import IsolatedEngines
        engines = IsolatedEngines(fs_mode="off" if control else settings.FS_ISOLATION)
        report = run_selftest(engines, control=control)
        if as_json:
            self.stdout.write(json.dumps(report, sort_keys=True, default=str))
        else:
            for name, value in sorted(report["results"].items()):
                self.stdout.write("  %-52s %s" % (name, value))
            self.stdout.write("controls: %s" % ", ".join(report["controls"]))
            self.stdout.write("not enforced: %s" % "; ".join(report["not_enforced"]))
        if report["problems"]:
            for p in report["problems"]:
                self.stderr.write("PROBLEM: %s" % p)
            raise CommandError("%d problem(s): the decoder boundary does not hold" % len(report["problems"]))
        if not as_json:
            self.stdout.write("OK: %s" % ("control run (policy off): the probes can see holes" if control else "every probe was refused by the kernel"))

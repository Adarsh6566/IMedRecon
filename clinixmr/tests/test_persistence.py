import json
import os
import subprocess
import sys
import tempfile
import unittest

from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from clinixmr.accounts.models import Role, User
from clinixmr.audit import services as audit
from clinixmr.audit.models import AuditError, AuditEvent
from clinixmr.dbguards import guards_suspended
from clinixmr.cases import services
from clinixmr.cases.models import Case, CaseAccess

from .helpers import make_case, make_user

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


class Models(TestCase):
    def setUp(self):
        self.coord = make_user("pat", Role.COORDINATOR)
        self.admin = make_user("root", Role.ADMIN)

    def test_records_are_persisted_and_read_back(self):
        case = make_case(self.coord, "PERSIST-1")
        fresh = Case.objects.get(pk=case.pk)
        self.assertEqual((fresh.label, fresh.status, fresh.created_by_id), ("PERSIST-1", "open", self.coord.pk))
        self.assertTrue(CaseAccess.objects.filter(case=fresh, user=self.coord, granted_by=self.coord).exists())
        user = User.objects.get(username="pat")
        self.assertEqual((user.role, user.display_name, user.is_active), ("coordinator", "Pat", True))
        self.assertTrue(user.password.startswith("scrypt$"))

    def test_migrations_are_complete(self):
        call_command("makemigrations", "--check", "--dry-run", verbosity=0)         # exits non-zero (SystemExit) if a model change has no migration

    def test_label_is_unique_ignoring_case_in_the_database(self):
        make_case(self.coord, "Unique-1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Case.objects.create(label="UNIQUE-1", created_by=self.coord)

    def test_membership_is_unique_per_user_and_case(self):
        case = make_case(self.coord, "M-1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CaseAccess.objects.create(case=case, user=self.coord, granted_by=self.admin)
        a, created = services.grant_access(self.admin, case, self.coord)
        self.assertFalse(created)

    def test_database_constraints_reject_bad_values(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.coord.pk).update(role="superuser")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.coord.pk).update(can_approve=True)           # only reviewers
        case = make_case(self.coord, "C-1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Case.objects.filter(pk=case.pk).update(status="deleted")

    def test_deleting_a_user_removes_their_memberships_but_not_the_case(self):
        other = make_user("quinn", Role.COORDINATOR)
        case = make_case(self.coord, "D-1")
        services.grant_access(self.admin, case, other)
        other.delete()
        self.assertEqual(list(case.access.values_list("user__username", flat=True)), ["pat"])

    def test_the_creator_of_a_case_cannot_be_deleted_out_from_under_it(self):
        from django.db.models import ProtectedError
        make_case(self.coord, "D-2")
        with self.assertRaises(ProtectedError):
            self.coord.delete()

    def test_a_rename_is_persisted_and_audited(self):
        case = make_case(self.coord, "R-1")
        services.update_case(self.coord, case, "R-2", "archived")
        self.assertEqual(Case.objects.values_list("label", "status").get(pk=case.pk), ("R-2", "archived"))
        self.assertEqual(AuditEvent.objects.filter(type="case.updated").latest("seq").payload, {"fields": ["label", "status"]})


class AuditTrail(TestCase):
    def setUp(self):
        self.coord = make_user("pat", Role.COORDINATOR)
        case = make_case(self.coord, "A-1")
        services.update_case(self.coord, case, "A-1", "archived")
        services.update_case(self.coord, case, "A-1", "open")

    def test_actions_are_chained_and_verifiable(self):
        self.assertGreaterEqual(AuditEvent.objects.count(), 2)
        self.assertTrue(audit.verify_chain())
        seqs = list(AuditEvent.objects.values_list("seq", flat=True))
        self.assertEqual(seqs, sorted(seqs))

    def test_tampering_is_detected(self):
        ev = AuditEvent.objects.order_by("seq").first()
        with guards_suspended(), connection.cursor() as cur:                    # the database refuses this (see test_security_db); the chain must still notice if it were done
            cur.execute("UPDATE audit_auditevent SET payload = %s WHERE seq = %s", [json.dumps({"forged": True}), ev.seq])
        self.assertFalse(audit.verify_chain())

    def test_deleting_an_event_is_detected(self):
        first = AuditEvent.objects.order_by("seq").first()
        with guards_suspended(), connection.cursor() as cur:
            cur.execute("DELETE FROM audit_auditevent WHERE seq = %s", [first.seq])
        self.assertFalse(audit.verify_chain())

    def test_the_application_cannot_update_or_delete_events(self):
        ev = AuditEvent.objects.first()
        ev.type = "other"
        with self.assertRaises(AuditError):
            ev.save()
        with self.assertRaises(AuditError):
            ev.delete()
        with self.assertRaises(AuditError):
            AuditEvent.objects.all().update(type="x")
        with self.assertRaises(AuditError):
            AuditEvent.objects.all().delete()

    def test_content_bearing_payload_keys_are_refused(self):
        for key in ("label", "filename", "content", "password", "note", "value", "name"):
            with self.assertRaises(ValueError):
                audit.record("x", **{key: "anything"})


class AcrossProcesses(unittest.TestCase):
    """Real persistence: a file database created by one process is read by another."""

    def run_manage(self, db, *args, extra_env=None):
        env = dict(os.environ, DJANGO_SECRET_KEY="process-test-key-" + "x" * 40, DJANGO_SETTINGS_MODULE="clinixmr.settings.dev", CLINIXMR_SETTINGS="clinixmr.settings.dev", CLINIXMR_SQLITE_PATH=db, CLINIXMR_DEBUG="0")
        env.update(extra_env or {})
        env.pop("CLINIXMR_DB_NAME", None)
        return subprocess.run([sys.executable, os.path.join(ROOT, "manage.py"), *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)

    def test_bootstrap_then_restart_keeps_the_data(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "t.sqlite3")
            r = self.run_manage(db, "migrate", "--noinput")
            self.assertEqual(r.returncode, 0, r.stderr)
            r = self.run_manage(db, "bootstrap_admin", "first.admin", extra_env={"CLINIXMR_BOOTSTRAP_PASSWORD": "bootstrap long passphrase 31"})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("passphrase", r.stdout + r.stderr)
            code = "from django.contrib.auth import get_user_model as g; u=g().objects.get(username='first.admin'); print(u.role, u.must_change_password, u.password.startswith('scrypt$'))"
            r = self.run_manage(db, "shell", "-c", code)
            self.assertEqual(r.stdout.strip().splitlines()[-1].split(), ["admin", "True", "True"], r.stderr)
            again = self.run_manage(db, "bootstrap_admin", "first.admin", extra_env={"CLINIXMR_BOOTSTRAP_PASSWORD": "bootstrap long passphrase 31"})
            self.assertNotEqual(again.returncode, 0)
            weak = self.run_manage(db, "bootstrap_admin", "second.admin", extra_env={"CLINIXMR_BOOTSTRAP_PASSWORD": "password"})
            self.assertNotEqual(weak.returncode, 0)

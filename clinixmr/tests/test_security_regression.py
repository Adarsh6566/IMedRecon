"""Cross-cutting security regressions. Each test names the property that must keep holding when someone adds a route, a setting or a job type later."""
import json
import os
import re
import subprocess
import sys

from django.conf import settings
from django.test import Client, SimpleTestCase, TestCase, override_settings

from clinixmr.accounts.models import Role
from clinixmr.audit import services as audit
from clinixmr.audit.models import AuditEvent

from .helpers import make_user, sign_in
from .test_routes import ROUTES, concrete

ENROLMENT_PATHS = {"account/mfa/enrol/", "account/mfa/", "logout/", "account/password/", "login/", "mfa/verify/"}


@override_settings(MFA_REQUIRED=True)
class MandatoryMfaClosesEveryRoute(TestCase):
    def test_a_signed_in_user_without_an_authenticator_can_reach_nothing_but_enrolment(self):
        c = sign_in(Client(), make_user("noauth", Role.ADMIN))
        checked = 0
        for route, p in ROUTES:
            if route in ENROLMENT_PATHS or getattr(p.callback, "is_public", False):
                continue
            for method in ("get", "post"):
                r = getattr(c, method)(concrete(route))
                self.assertEqual((r.status_code, r["Location"]), (302, "/account/mfa/enrol/"), "%s %s" % (method.upper(), route))
            checked += 1
        self.assertGreaterEqual(checked, 10)

    def test_the_exemptions_are_exactly_the_enrolment_logout_and_password_pages(self):
        exempt = {route for route, p in ROUTES if getattr(p.callback, "allow_during_mfa_enrolment", False) or getattr(p.callback, "allow_during_password_change", False)}
        self.assertEqual(exempt, {"logout/", "account/password/", "account/mfa/", "account/mfa/enrol/"})


class AuditIntegrity(TestCase):
    def test_secrets_cannot_be_written_to_the_audit_trail_under_any_obvious_key(self):
        for key in ("password", "token", "secret", "code", "otp", "recovery_code", "key", "note", "content", "text", "value", "name", "filename", "label"):
            with self.assertRaises(ValueError, msg=key):
                audit.record("x.y", **{key: "v"})

    def test_every_audit_type_in_the_code_base_carries_only_ids_and_facts(self):
        """Static check over the source: audit.record(...) calls never pass a keyword that is on the forbidden list (the runtime check would catch it too, but only when executed)."""
        bad = []
        for dirpath, _, files in os.walk(os.path.join(settings.BASE_DIR, "clinixmr")):
            if os.sep + "tests" in dirpath or "migrations" in dirpath:
                continue
            for f in files:
                if f.endswith(".py"):
                    src = open(os.path.join(dirpath, f), encoding="utf-8").read()
                    for call in re.findall(r"audit\.record\(([^)]*)\)", src):
                        for kw in re.findall(r"\b(\w+)=", call):
                            if kw in audit.FORBIDDEN_PAYLOAD_KEYS:
                                bad.append((f, kw))
        self.assertEqual(bad, [])

    def test_the_chain_stays_valid_across_normal_operation_and_breaks_on_any_edit(self):
        from clinixmr.dbguards import guards_suspended
        from django.db import connection
        make_user("chain", Role.ADMIN)
        for i in range(3):
            audit.record("test.event", n=i)
        self.assertTrue(audit.verify_chain())
        seq = AuditEvent.objects.order_by("seq")[1].seq
        with guards_suspended(), connection.cursor() as cur:
            cur.execute("UPDATE audit_auditevent SET type = 'tampered' WHERE seq = %s", [seq])
        self.assertFalse(audit.verify_chain())


class WorkerIsolationDefaults(SimpleTestCase):
    def test_the_default_is_a_separate_restricted_process(self):
        self.assertEqual(settings.WORKER_ISOLATION, "process")

    def test_the_web_process_never_imports_the_sandbox_child_or_the_isolated_reader(self):
        code = ("import os,sys,django;os.environ['DJANGO_SETTINGS_MODULE']='clinixmr.settings.test';django.setup();"
                "from django.urls import get_resolver;get_resolver().url_patterns;import importlib;"
                "[importlib.import_module(m) for m in ('clinixmr.web.views','clinixmr.processing.views','clinixmr.documents.views','clinixmr.accounts.views')];"
                "print(json.dumps(sorted(m for m in sys.modules if m.startswith(('clinixmr.clinical.isolated','clinixmr.clinical.sandbox','clinixmr.clinical.worker','imedrecon')))))")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(settings.BASE_DIR), os.path.join(str(settings.BASE_DIR), "src")]), DJANGO_SECRET_KEY="t" * 60)
        out = subprocess.run([sys.executable, "-c", "import json;" + code], cwd=str(settings.BASE_DIR), env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-800:])
        self.assertEqual(json.loads(out.stdout.strip().splitlines()[-1]), [])

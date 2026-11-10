import ast
import importlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, SimpleTestCase, TestCase

from clinixmr.accounts.models import Role

from .helpers import make_user, sign_in

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GOOD = {"DJANGO_SECRET_KEY": "k" * 12 + "unique-production-secret-0123456789-abcdefghijklmnop", "CLINIXMR_ALLOWED_HOSTS": "app.example.org",
        "CLINIXMR_CSRF_TRUSTED_ORIGINS": "https://app.example.org", "CLINIXMR_DB_NAME": "imedrecon", "CLINIXMR_DB_USER": "imedrecon_app", "CLINIXMR_DB_PASSWORD": "db-secret-value",
        "CLINIXMR_DB_HOST": "db.internal", "CLINIXMR_DB_SSLMODE": "verify-full", "CLINIXMR_MFA_REQUIRED": "true", "CLINIXMR_FS_ISOLATION": "required", "CLINIXMR_FIELD_KEYS": "BwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyAhIiMkJSY",
        "CLINIXMR_STORAGE_ROOT": os.path.join(os.path.abspath(os.sep), "srv", "clinixmr-private")}


def load_prod(**env):
    full = dict(GOOD)
    full.update(env)
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLINIXMR_", "DJANGO_SECRET"))}
    clean.update({k: v for k, v in full.items() if v is not None})
    for name in ("clinixmr.settings.prod", "clinixmr.settings.base"):
        sys.modules.pop(name, None)
    with mock.patch.dict(os.environ, clean, clear=True):
        return importlib.import_module("clinixmr.settings.prod")


class ProductionSettingsFailClosed(SimpleTestCase):
    def tearDown(self):
        for name in ("clinixmr.settings.prod", "clinixmr.settings.base"):
            sys.modules.pop(name, None)

    def test_a_complete_environment_loads_with_every_protection_on(self):
        s = load_prod()
        self.assertFalse(s.DEBUG)
        self.assertTrue(s.SESSION_COOKIE_SECURE and s.CSRF_COOKIE_SECURE and s.SECURE_SSL_REDIRECT)
        self.assertTrue(s.SESSION_COOKIE_NAME.startswith("__Host-"))
        self.assertGreaterEqual(s.SECURE_HSTS_SECONDS, 31536000)
        self.assertEqual(s.DATABASES["default"]["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(s.DATABASES["default"]["OPTIONS"]["sslmode"], "verify-full")
        self.assertEqual(s.ALLOWED_HOSTS, ["app.example.org"])

    def test_missing_or_unsafe_values_stop_the_start_up(self):
        for label, env in (("no secret", {"DJANGO_SECRET_KEY": None}), ("short secret", {"DJANGO_SECRET_KEY": "short"}), ("insecure prefix", {"DJANGO_SECRET_KEY": "django-insecure-" + "a" * 60}),
                           ("test key", {"DJANGO_SECRET_KEY": "test-only-key-" + "a" * 60}), ("no hosts", {"CLINIXMR_ALLOWED_HOSTS": None}), ("wildcard host", {"CLINIXMR_ALLOWED_HOSTS": "*"}),
                           ("no origins", {"CLINIXMR_CSRF_TRUSTED_ORIGINS": None}), ("http origin", {"CLINIXMR_CSRF_TRUSTED_ORIGINS": "http://app.example.org"}),
                           ("no storage root", {"CLINIXMR_STORAGE_ROOT": None}), ("relative storage root", {"CLINIXMR_STORAGE_ROOT": "private"}), ("no db name", {"CLINIXMR_DB_NAME": None}), ("no db password", {"CLINIXMR_DB_PASSWORD": None}), ("no tls to the database", {"CLINIXMR_DB_SSLMODE": "disable"}),
                           ("mfa not required", {"CLINIXMR_MFA_REQUIRED": "false"}), ("mfa unset", {"CLINIXMR_MFA_REQUIRED": None}), ("no field keys", {"CLINIXMR_FIELD_KEYS": None}),
                           ("short field key", {"CLINIXMR_FIELD_KEYS": "c2hvcnQ"}), ("field key is not base64", {"CLINIXMR_FIELD_KEYS": "!!!not base64!!!"}),
                           ("field key equals the secret key", {"CLINIXMR_FIELD_KEYS": "k" * 12 + "unique-production-secret-0123456789-abcdefghijklmnop"}),
                           ("field key listed twice", {"CLINIXMR_FIELD_KEYS": "BwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyAhIiMkJSY,BwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyAhIiMkJSY"}),
                           ("worker isolation off", {"CLINIXMR_WORKER_ISOLATION": "none"}), ("filesystem isolation auto", {"CLINIXMR_FS_ISOLATION": "auto"}), ("filesystem isolation off", {"CLINIXMR_FS_ISOLATION": "off"}),
                           ("filesystem isolation unset", {"CLINIXMR_FS_ISOLATION": None}), ("filesystem isolation misspelt", {"CLINIXMR_FS_ISOLATION": "yes"})):
            with self.subTest(label), self.assertRaises(ImproperlyConfigured):
                load_prod(**env)

    def test_the_database_password_is_not_in_the_settings_source(self):
        for name in ("base.py", "prod.py", "dev.py", "test.py"):
            src = open(os.path.join(ROOT, "clinixmr", "settings", name), encoding="utf-8").read()
            self.assertNotRegex(src, r"SECRET_KEY\s*=\s*[\"']")
            self.assertNotRegex(src, r"\"PASSWORD\"\s*:\s*[\"']")

    def test_django_deploy_check_is_clean_for_production_settings(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLINIXMR_", "DJANGO_"))}
        env.update(GOOD, CLINIXMR_SETTINGS="clinixmr.settings.prod")
        with tempfile.TemporaryDirectory() as root:                       # the real storage directory is created at start-up; use a writable absolute one
            env["CLINIXMR_STORAGE_ROOT"] = os.path.join(root, "private")
            r = subprocess.run([sys.executable, os.path.join(ROOT, "manage.py"), "check", "--deploy", "--fail-level", "WARNING"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class ProjectSecurityDefaults(TestCase):
    def test_settings(self):
        self.assertEqual(settings.PASSWORD_HASHERS[0], "django.contrib.auth.hashers.ScryptPasswordHasher")
        self.assertTrue(settings.CSRF_USE_SESSIONS and settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual((settings.SESSION_COOKIE_SAMESITE, settings.SESSION_COOKIE_AGE, settings.SESSION_ABSOLUTE_SECONDS), ("Lax", 1800, 43200))
        self.assertIn("MinimumLengthValidator", str(settings.AUTH_PASSWORD_VALIDATORS))
        self.assertFalse(settings.DEBUG)

    def test_response_headers(self):
        anon = Client().get("/login/")
        authed = sign_in(Client(), make_user("hdr", Role.VIEWER)).get("/")
        for r in (anon, authed):
            csp = r["Content-Security-Policy"]
            self.assertNotIn("unsafe-inline", csp)
            self.assertNotIn("unsafe-eval", csp)
            self.assertIn("frame-ancestors 'none'", csp)
            self.assertIn("default-src 'self'", csp)
            self.assertEqual(r["X-Content-Type-Options"], "nosniff")
            self.assertEqual(r["Referrer-Policy"], "same-origin")
            self.assertEqual(r["X-Frame-Options"], "DENY")
            self.assertEqual(r["Cache-Control"], "no-store")
            self.assertIn("camera=()", r["Permissions-Policy"])
            self.assertEqual(r["Cross-Origin-Opener-Policy"], "same-origin")

    def test_templates_have_no_inline_script_style_or_handlers(self):
        for dirpath, _, files in os.walk(os.path.join(ROOT, "clinixmr", "web", "templates")):
            for f in files:
                text = open(os.path.join(dirpath, f), encoding="utf-8").read()
                self.assertNotRegex(text, r"<script|\sstyle\s*=|\son[a-z]+\s*=|javascript:", f)
                self.assertNotRegex(text, r"\|\s*safe\b|mark_safe|autoescape\s+off", f)

    def test_signed_in_pages_are_not_cacheable(self):
        c = sign_in(Client(), make_user("cache", Role.COORDINATOR))
        for path in ("/", "/cases/", "/cases/new/", "/account/password/"):
            self.assertEqual(c.get(path)["Cache-Control"], "no-store", path)

    def test_error_pages_do_not_echo_the_request(self):
        c = sign_in(Client(), make_user("err", Role.VIEWER))
        r = c.get("/cases/00000000-0000-0000-0000-00000000dead/")
        self.assertEqual(r.status_code, 404)
        self.assertNotIn(b"dead", r.content)


class PipelineBoundary(SimpleTestCase):
    """The web platform does not duplicate or reach into the intelligence pipeline: only clinixmr.clinical imports imedrecon, and imedrecon never imports Django or clinixmr."""

    def imports(self, path):
        tree = ast.parse(open(path, encoding="utf-8").read())
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.level == 0:
                mods.add(n.module or "")
        return mods

    def test_the_web_process_never_loads_the_pipeline_or_a_decoder(self):
        """Start the web application (settings, URL table, every view module) in a fresh interpreter and look at what got imported."""
        code = ("import os, sys, django; django.setup(); from django.urls import get_resolver; get_resolver().url_patterns; "
                "import clinixmr.processing.views, clinixmr.documents.views, clinixmr.cases.views, clinixmr.documents.services; "
                "bad = sorted(m for m in sys.modules if m.startswith(('imedrecon.ingest', 'imedrecon.reconcile', 'imedrecon.app', 'imedrecon.timeline', 'clinixmr.clinical.worker', "
                "'clinixmr.clinical.artifacts', 'clinixmr.processing.runner'))); print('LOADED', bad)")
        env = {k: v for k, v in os.environ.items() if k not in ("DJANGO_SETTINGS_MODULE",)}
        env.update(DJANGO_SETTINGS_MODULE="clinixmr.settings.test", PYTHONPATH=os.path.join(ROOT, "src") + os.pathsep + ROOT)
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "LOADED []")

    def test_only_the_clinical_adapter_imports_imedrecon(self):
        for dirpath, _, files in os.walk(os.path.join(ROOT, "clinixmr")):
            for f in files:
                if f.endswith(".py"):
                    path = os.path.join(dirpath, f)
                    uses = any(m == "imedrecon" or m.startswith("imedrecon.") for m in self.imports(path))
                    if uses:
                        self.assertTrue(path.replace("\\", "/").endswith(("clinixmr/clinical/service.py", "clinixmr/clinical/worker.py", "clinixmr/clinical/artifacts.py", "clinixmr/clinical/testing.py")), path)

    def test_the_intelligence_package_does_not_depend_on_the_web_platform(self):
        for dirpath, _, files in os.walk(os.path.join(ROOT, "src", "imedrecon")):
            for f in files:
                if f.endswith(".py"):
                    bad = {m for m in self.imports(os.path.join(dirpath, f)) if m.split(".")[0] in ("django", "clinixmr", "psycopg")}
                    self.assertFalse(bad, (f, bad))

    def test_the_pipeline_is_reachable_through_the_adapter(self):
        from clinixmr.clinical import service
        info = service.pipeline_info()
        self.assertEqual(info["schema_version"], __import__("imedrecon").SCHEMA_VERSION)
        self.assertFalse(info["analysis_available"])


class SecretsFromFiles(SimpleTestCase):
    def tearDown(self):
        for name in ("clinixmr.settings.prod", "clinixmr.settings.base"):
            sys.modules.pop(name, None)

    def write(self, text, mode=0o600):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        path = os.path.join(d, "secret")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(path, mode)
        return path

    def test_secrets_can_come_from_files_instead_of_the_environment(self):
        s = load_prod(DJANGO_SECRET_KEY=None, DJANGO_SECRET_KEY_FILE=self.write(GOOD["DJANGO_SECRET_KEY"] + "\n"),
                      CLINIXMR_DB_PASSWORD=None, CLINIXMR_DB_PASSWORD_FILE=self.write("pw-from-file"))
        self.assertEqual(s.SECRET_KEY, GOOD["DJANGO_SECRET_KEY"])
        self.assertEqual(s.DATABASES["default"]["PASSWORD"], "pw-from-file")

    def test_both_forms_at_once_an_empty_or_missing_file_or_a_directory_are_refused(self):
        for label, env in (("both", {"DJANGO_SECRET_KEY_FILE": self.write("x" * 60)}), ("empty", {"DJANGO_SECRET_KEY": None, "DJANGO_SECRET_KEY_FILE": self.write("  \n")}),
                           ("missing", {"DJANGO_SECRET_KEY": None, "DJANGO_SECRET_KEY_FILE": os.path.join(tempfile.gettempdir(), "no-such-secret-file")}),
                           ("directory", {"DJANGO_SECRET_KEY": None, "DJANGO_SECRET_KEY_FILE": tempfile.gettempdir()})):
            with self.subTest(label), self.assertRaises(ImproperlyConfigured):
                load_prod(**env)

    @unittest.skipIf(os.name == "nt", "file modes are POSIX")
    def test_a_secret_file_readable_by_others_is_refused(self):
        with self.assertRaises(ImproperlyConfigured):
            load_prod(DJANGO_SECRET_KEY=None, DJANGO_SECRET_KEY_FILE=self.write(GOOD["DJANGO_SECRET_KEY"], 0o644))

    def test_a_secret_file_value_is_still_validated(self):
        with self.assertRaises(ImproperlyConfigured):
            load_prod(DJANGO_SECRET_KEY=None, DJANGO_SECRET_KEY_FILE=self.write("short"))

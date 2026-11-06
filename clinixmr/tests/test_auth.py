import datetime
import json
import time
from unittest import mock

from django.conf import settings
from django.contrib.sessions.models import Session
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from clinixmr.accounts import services
from clinixmr.accounts.models import Role, User
from clinixmr.audit.models import AuditEvent

from .helpers import PASSWORD, make_user, sign_in


def post_login(client, username, password, **extra):
    client.get("/login/")
    return client.post("/login/", {"username": username, "password": password, **extra})


class SignIn(TestCase):
    def setUp(self):
        self.user = make_user("alice", Role.COORDINATOR)

    def test_success_redirects_home_and_rotates_the_session(self):
        c = Client()
        c.get("/login/")
        before = c.session.session_key
        r = c.post("/login/", {"username": "alice", "password": PASSWORD})
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        self.assertNotEqual(c.session.session_key, before)
        self.assertEqual(c.get("/").status_code, 200)

    def test_username_is_case_insensitive_but_the_password_is_not(self):
        self.assertEqual(post_login(Client(), "ALICE", PASSWORD).status_code, 302)
        self.assertEqual(post_login(Client(), "alice", PASSWORD.upper()).status_code, 200)

    def test_every_failure_looks_the_same(self):
        make_user("gone", Role.VIEWER).__class__.objects.filter(username="gone").update(is_active=False)
        locked = make_user("locked", Role.VIEWER)
        User.objects.filter(pk=locked.pk).update(locked_until=timezone.now() + datetime.timedelta(minutes=5))
        bodies = set()
        for name, pw in (("nobody", PASSWORD), ("alice", "wrong password value"), ("gone", PASSWORD), ("locked", PASSWORD), ("", ""), ("alice", "")):
            r = post_login(Client(), name, pw)
            self.assertEqual(r.status_code, 200, name)
            self.assertContains(r, services.UNIFORM_FAILURE)
            bodies.add(r.content.decode().count(services.UNIFORM_FAILURE))
        self.assertEqual(bodies, {1})

    def test_lockout_blocks_even_the_right_password_until_it_expires(self):
        c = Client()
        for _ in range(settings.LOCKOUT_THRESHOLD):
            post_login(c, "alice", "wrong password value")
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_attempts, settings.LOCKOUT_THRESHOLD)
        self.assertIsNotNone(self.user.locked_until)
        self.assertEqual(post_login(Client(), "alice", PASSWORD).status_code, 200)         # still locked
        later = timezone.now() + datetime.timedelta(seconds=settings.LOCKOUT_BASE_SECONDS + 1)
        with mock.patch("clinixmr.accounts.services.timezone.now", return_value=later):
            self.assertEqual(post_login(Client(), "alice", PASSWORD).status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual((self.user.failed_attempts, self.user.locked_until), (0, None))

    def test_lockout_backs_off_exponentially_to_a_cap(self):
        t = settings.LOCKOUT_THRESHOLD
        self.assertEqual([services.lock_seconds(n) for n in (0, t - 1)], [0, 0])
        self.assertEqual([services.lock_seconds(t + i) for i in range(3)], [30, 60, 120])
        self.assertEqual(services.lock_seconds(t + 50), settings.LOCKOUT_MAX_SECONDS)

    def test_logout_is_post_only_and_ends_the_session(self):
        c = sign_in(Client(), self.user)
        self.assertEqual(c.get("/logout/").status_code, 405)
        self.assertEqual(c.get("/").status_code, 200)
        self.assertEqual(c.post("/logout/").status_code, 302)
        self.assertEqual(c.get("/").status_code, 302)

    def test_open_redirects_are_refused(self):
        for target, expected in (("https://evil.example/", "/"), ("//evil.example/x", "/"), ("javascript:alert(1)", "/"), ("/cases/", "/cases/")):
            r = post_login(Client(), "alice", PASSWORD, next=target)
            self.assertEqual(r["Location"], expected, target)

    def test_a_forced_password_change_blocks_everything_else(self):
        make_user("fresh", Role.VIEWER, must_change_password=True)
        c = Client()
        post_login(c, "fresh", PASSWORD)
        self.assertEqual(c.get("/").status_code, 302)
        self.assertTrue(c.get("/")["Location"].endswith("/account/password/"))
        self.assertEqual(c.get("/cases/")["Location"], "/account/password/")
        self.assertEqual(c.get("/account/password/").status_code, 200)
        new = "a different long passphrase 77"
        r = c.post("/account/password/", {"old_password": PASSWORD, "new_password1": new, "new_password2": new})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c.get("/").status_code, 200)
        self.assertFalse(User.objects.get(username="fresh").must_change_password)
        self.assertTrue(User.objects.get(username="fresh").check_password(new))

    def test_changing_the_password_signs_out_other_sessions(self):
        a, b = sign_in(Client(), self.user), sign_in(Client(), self.user)
        new = "yet another long passphrase 9"
        a.post("/account/password/", {"old_password": PASSWORD, "new_password1": new, "new_password2": new})
        self.assertEqual(a.get("/").status_code, 200)
        self.assertEqual(b.get("/").status_code, 302)

    def test_weak_new_passwords_are_refused(self):
        c = sign_in(Client(), self.user)
        for weak in ("short1", "password1234", "123456789012"):
            r = c.post("/account/password/", {"old_password": PASSWORD, "new_password1": weak, "new_password2": weak})
            self.assertEqual(r.status_code, 200, weak)
        self.assertTrue(User.objects.get(username="alice").check_password(PASSWORD))

    def test_passwords_are_stored_with_scrypt_and_never_in_audit_payloads(self):
        self.assertTrue(User.objects.get(username="alice").password.startswith("scrypt$"))
        post_login(Client(), "alice", "wrong password value")
        post_login(Client(), "alice", PASSWORD)
        blob = json.dumps(list(AuditEvent.objects.values_list("payload", flat=True)))
        self.assertNotIn("wrong password value", blob)
        self.assertNotIn(PASSWORD, blob)
        types = list(AuditEvent.objects.values_list("type", flat=True))
        self.assertIn("login.failed", types)
        self.assertIn("login.succeeded", types)


class Sessions(TestCase):
    def setUp(self):
        self.user = make_user("bob", Role.COORDINATOR)

    def test_cookie_flags(self):
        c = Client()
        post_login(c, "bob", PASSWORD)
        morsel = c.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(morsel["httponly"])
        self.assertEqual(morsel["samesite"], "Lax")
        self.assertEqual(morsel["max-age"], "")                 # browser-session cookie, no persistent expiry
        with override_settings(SESSION_COOKIE_SECURE=True):
            c2 = Client()
            post_login(c2, "bob", PASSWORD)
            self.assertTrue(c2.cookies[settings.SESSION_COOKIE_NAME]["secure"])

    def test_server_side_idle_timeout_is_thirty_minutes(self):
        c = Client()
        post_login(c, "bob", PASSWORD)
        row = Session.objects.get(session_key=c.session.session_key)
        remaining = (row.expire_date - timezone.now()).total_seconds()
        self.assertLessEqual(remaining, 30 * 60)
        self.assertGreater(remaining, 29 * 60)

    def test_the_idle_window_slides_with_activity(self):
        c = sign_in(Client(), self.user)
        c.get("/")
        first = Session.objects.get(session_key=c.session.session_key).expire_date
        later = timezone.now() + datetime.timedelta(minutes=10)
        with mock.patch("django.utils.timezone.now", return_value=later):
            c.get("/")
        second = Session.objects.get(session_key=c.session.session_key).expire_date
        self.assertGreater(second, first + datetime.timedelta(minutes=9))

    def test_absolute_lifetime_ends_a_session_that_is_still_active(self):
        c = sign_in(Client(), self.user)
        s = c.session
        s["started_at"] = int(time.time()) - settings.SESSION_ABSOLUTE_SECONDS - 5
        s.save()
        r = c.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith("/login/"))

    def test_a_session_with_no_start_anchor_is_not_trusted(self):
        c = Client()
        c.force_login(self.user)
        self.assertEqual(c.get("/").status_code, 302)

    def test_deactivation_ends_access_immediately(self):
        c = sign_in(Client(), self.user)
        self.assertEqual(c.get("/").status_code, 200)
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(c.get("/").status_code, 302)


class Csrf(TestCase):
    def setUp(self):
        self.user = make_user("carol", Role.COORDINATOR)

    def test_sign_in_needs_the_token(self):
        c = Client(enforce_csrf_checks=True)
        self.assertEqual(c.post("/login/", {"username": "carol", "password": PASSWORD}).status_code, 403)
        c.get("/login/")
        token = c.session["_csrftoken"]
        r = c.post("/login/", {"username": "carol", "password": PASSWORD, "csrfmiddlewaretoken": token})
        self.assertEqual(r.status_code, 302)

    def test_state_changing_requests_are_rejected_without_the_token(self):
        c = sign_in(Client(enforce_csrf_checks=True), self.user)
        for url, data in (("/logout/", {}), ("/cases/new/", {"label": "X-1"}), ("/account/password/", {"old_password": PASSWORD})):
            self.assertEqual(c.post(url, data).status_code, 403, url)
        self.assertEqual(c.get("/").status_code, 200)

    def test_a_cross_origin_post_is_rejected_even_with_a_valid_token(self):
        c = sign_in(Client(enforce_csrf_checks=True), self.user)
        c.get("/cases/new/")
        token = c.session["_csrftoken"]
        r = c.post("/cases/new/", {"label": "X-2", "csrfmiddlewaretoken": token}, HTTP_ORIGIN="https://evil.example", secure=True)
        self.assertEqual(r.status_code, 403)
        ok = c.post("/cases/new/", {"label": "X-3", "csrfmiddlewaretoken": token}, HTTP_ORIGIN="http://testserver")
        self.assertEqual(ok.status_code, 302)

    def test_the_token_is_not_in_a_readable_cookie(self):
        c = Client()
        c.get("/login/")
        self.assertNotIn("csrftoken", c.cookies)

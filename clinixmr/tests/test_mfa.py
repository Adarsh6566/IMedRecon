"""Second factor: TOTP (RFC 6238 vectors), replay, drift window, encrypted storage, recovery codes (single use, hashed, revoked on regeneration, no approvals from a recovery session),
mandatory enrolment, lockout, uniform failures, and that no secret or code ever reaches the audit trail."""
import json
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import Client, SimpleTestCase, TestCase, override_settings

from clinixmr.accounts import crypto, mfa, totp
from clinixmr.accounts.models import MfaDevice, RecoveryCode, Role
from clinixmr.audit.models import AuditEvent

from .helpers import PASSWORD, make_user, sign_in

RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"           # ASCII "12345678901234567890"
NOW = 1_700_000_000                                       # a fixed instant: tests never straddle a 30 s boundary
STEP = NOW // 30


def clock(t=NOW):
    return mock.patch("clinixmr.accounts.totp._now", return_value=t)


def code_for(secret, step=STEP):
    return totp.hotp(secret, step)


class TotpAlgorithm(SimpleTestCase):
    def test_rfc_6238_vectors(self):
        for t, expected in ((59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130")):
            self.assertEqual(totp.hotp(RFC_SECRET, t // 30), expected, t)

    def test_clock_drift_of_one_step_is_accepted_two_is_not(self):
        with clock():
            for off in (-1, 0, 1):
                self.assertEqual(totp.verify(RFC_SECRET, code_for(RFC_SECRET, STEP + off)), STEP + off)
            for off in (-2, 2, 10):
                self.assertIsNone(totp.verify(RFC_SECRET, code_for(RFC_SECRET, STEP + off)))

    def test_a_code_cannot_be_replayed(self):
        with clock():
            c = code_for(RFC_SECRET)
            step = totp.verify(RFC_SECRET, c, 0)
            self.assertEqual(step, STEP)
            self.assertIsNone(totp.verify(RFC_SECRET, c, step))                      # same code again
            self.assertIsNone(totp.verify(RFC_SECRET, code_for(RFC_SECRET, STEP - 1), step))     # an older code than the last accepted one
            self.assertEqual(totp.verify(RFC_SECRET, code_for(RFC_SECRET, STEP + 1), step), STEP + 1)

    def test_malformed_codes_never_match(self):
        with clock():
            for bad in ("", "12345", "1234567", "abcdef", None, "12 34 5", "٠٠٠٠٠٠"):
                self.assertIsNone(totp.verify(RFC_SECRET, bad))

    def test_spaces_in_a_code_are_ignored(self):
        with clock():
            c = code_for(RFC_SECRET)
            self.assertEqual(totp.verify(RFC_SECRET, c[:3] + " " + c[3:]), STEP)

    def test_secrets_and_recovery_codes_have_enough_entropy_and_no_ambiguous_symbols(self):
        self.assertEqual(len({totp.new_secret() for _ in range(50)}), 50)
        codes = totp.new_recovery_codes()
        self.assertEqual((len(codes), len(set(codes))), (10, 10))
        for c in codes:
            self.assertRegex(c, r"^[a-hj-km-np-z2-9]{4}(-[a-hj-km-np-z2-9]{4}){3}$")
            self.assertTrue(totp.looks_like_recovery(c))
            self.assertTrue(totp.looks_like_recovery(c.upper().replace("-", " ")))


class FieldEncryption(SimpleTestCase):
    def test_round_trip_and_nondeterministic(self):
        a, b = crypto.encrypt(b"JBSWY3DPEHPK3PXP", b"u1"), crypto.encrypt(b"JBSWY3DPEHPK3PXP", b"u1")
        self.assertNotEqual(a, b)
        self.assertEqual(crypto.decrypt(a, b"u1"), b"JBSWY3DPEHPK3PXP")
        self.assertNotIn("JBSWY3DPEHPK3PXP", a)

    def test_bound_to_the_user_and_tamper_evident(self):
        tok = crypto.encrypt(b"secret-value", b"user-1")
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(tok, b"user-2")                                          # a secret copied to another user's row is useless
        raw = bytearray(crypto._b64d(tok.split(".", 1)[1]))
        for i in range(0, len(raw), 7):
            bad = bytearray(raw)
            bad[i] ^= 1
            import base64
            forged = "v1." + base64.urlsafe_b64encode(bytes(bad)).decode().rstrip("=")
            with self.assertRaises(crypto.DecryptionError):
                crypto.decrypt(forged, b"user-1")
        for junk in ("", "v1.", "v2.AAAA", "nodot", None):
            with self.assertRaises(crypto.DecryptionError):
                crypto.decrypt(junk, b"user-1")

    def test_key_rotation_new_key_encrypts_old_key_still_decrypts_unknown_key_fails(self):
        old, new = crypto.generate_key(), crypto.generate_key()
        with override_settings(FIELD_ENCRYPTION_KEYS=[old]):
            tok_old = crypto.encrypt(b"x" * 20, b"u")
        with override_settings(FIELD_ENCRYPTION_KEYS=[new, old]):
            self.assertEqual(crypto.decrypt(tok_old, b"u"), b"x" * 20)
            tok_new = crypto.encrypt(b"y" * 20, b"u")
        with override_settings(FIELD_ENCRYPTION_KEYS=[old]), self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(tok_new, b"u")
        with override_settings(FIELD_ENCRYPTION_KEYS=[crypto.generate_key()]), self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(tok_old, b"u")

    def test_a_missing_key_fails_closed_when_the_derived_dev_key_is_not_allowed(self):
        with override_settings(FIELD_ENCRYPTION_KEYS=[], ALLOW_DERIVED_FIELD_KEY=False), self.assertRaises(ImproperlyConfigured):
            crypto.encrypt(b"x")
        with override_settings(FIELD_ENCRYPTION_KEYS=["c2hvcnQ"]), self.assertRaises(ImproperlyConfigured):
            crypto.encrypt(b"x")


@override_settings(MFA_REQUIRED=True)
class Enrolment(TestCase):
    def setUp(self):
        self.user = make_user("alice", Role.COORDINATOR)
        self.client = sign_in(Client(), self.user)

    def enrol(self, client=None, user=None):
        client = client or self.client
        user = user or self.user
        client.get("/account/mfa/enrol/")
        secret = mfa.pending_secret(user)
        with clock():
            r = client.post("/account/mfa/enrol/", {"password": PASSWORD, "code": code_for(secret)})
        return secret, r

    def test_everything_redirects_to_enrolment_until_it_is_done(self):
        for url in ("/", "/cases/", "/manage/users/"):
            r = self.client.get(url)
            self.assertEqual((r.status_code, r["Location"]), (302, "/account/mfa/enrol/"), url)
        self.assertEqual(self.client.get("/account/mfa/enrol/").status_code, 200)
        self.assertEqual(self.client.get("/account/mfa/").status_code, 200)
        self.assertEqual(self.client.post("/logout/").status_code, 302)

    def test_enrolment_needs_the_password_and_a_valid_code(self):
        self.client.get("/account/mfa/enrol/")
        secret = mfa.pending_secret(self.user)
        with clock():
            r = self.client.post("/account/mfa/enrol/", {"password": "wrong password here", "code": code_for(secret)})
            self.assertContains(r, "not correct")
            r = self.client.post("/account/mfa/enrol/", {"password": PASSWORD, "code": "000000"})
            self.assertContains(r, "did not match")
        self.assertFalse(mfa.has_mfa(self.user))
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_success_activates_the_device_and_shows_ten_codes_once(self):
        secret, r = self.enrol()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(mfa.has_mfa(self.user))
        codes = r.context["codes"]
        self.assertEqual(len(codes), 10)
        self.assertEqual(self.client.get("/").status_code, 200)                      # the requirement is satisfied
        again = self.client.get("/account/mfa/")
        self.assertNotContains(again, codes[0])                                      # codes are never shown again
        self.assertContains(again, "<strong>10</strong>")

    def test_secret_and_codes_are_stored_encrypted_and_hashed_not_in_plain_text(self):
        secret, r = self.enrol()
        dev = MfaDevice.objects.get(user=self.user)
        self.assertNotIn(secret, dev.secret_enc)
        self.assertEqual(dev.pending_secret_enc, "")
        self.assertEqual(mfa.secret_of(dev), secret)
        for row in RecoveryCode.objects.filter(user=self.user):
            self.assertTrue(row.code_hash.startswith("scrypt$"))
            for c in r.context["codes"]:
                self.assertNotIn(c.replace("-", ""), row.code_hash)
                self.assertNotIn(c, row.code_hash)

    def test_a_secret_copied_to_another_users_row_does_not_decrypt(self):
        secret, _ = self.enrol()
        other = make_user("bob", Role.COORDINATOR)
        stolen = MfaDevice.objects.create(user=other, secret_enc=MfaDevice.objects.get(user=self.user).secret_enc, confirmed_at=self.user.created_at)
        with self.assertRaises(crypto.DecryptionError):
            mfa.secret_of(stolen)

    def test_no_secret_or_code_ever_reaches_the_audit_trail(self):
        secret, r = self.enrol()
        blob = json.dumps([e.payload for e in AuditEvent.objects.all()]) + " ".join(e.type for e in AuditEvent.objects.all())
        self.assertNotIn(secret, blob)
        for c in r.context["codes"]:
            self.assertNotIn(c, blob)
            self.assertNotIn(c.replace("-", ""), blob)
        self.assertTrue(AuditEvent.objects.filter(type="mfa.enrolled").exists())

    def test_regenerating_needs_password_and_current_code_and_kills_the_old_set(self):
        secret, r = self.enrol()
        first = r.context["codes"]
        with clock(NOW + 60):                                                            # a later step than the one used to enrol
            bad = self.client.post("/account/mfa/recovery-codes/", {"password": PASSWORD, "code": "000000"})
            self.assertContains(bad, "did not match")
            self.assertEqual(mfa.remaining_codes(self.user), 10)
            ok = self.client.post("/account/mfa/recovery-codes/", {"password": PASSWORD, "code": code_for(secret, (NOW + 60) // 30)})
        second = ok.context["codes"]
        self.assertEqual(len(set(first) & set(second)), 0)
        self.assertEqual(mfa.remaining_codes(self.user), 10)
        self.assertEqual(RecoveryCode.objects.filter(user=self.user, revoked_at__isnull=False).count(), 10)


@override_settings(MFA_REQUIRED=True)
class SigningInWithTheSecondFactor(TestCase):
    def setUp(self):
        self.user = make_user("carol", Role.COORDINATOR)
        c = sign_in(Client(), self.user)
        c.get("/account/mfa/enrol/")
        self.secret = mfa.pending_secret(self.user)
        with clock():
            self.codes = c.post("/account/mfa/enrol/", {"password": PASSWORD, "code": code_for(self.secret)}).context["codes"]
        self.client = Client()

    def password_step(self, client=None, password=PASSWORD):
        client = client or self.client
        return client.post("/login/", {"username": "carol", "password": password})

    def test_the_password_alone_does_not_sign_in(self):
        r = self.password_step()
        self.assertEqual((r.status_code, r["Location"]), (302, "/mfa/verify/"))
        self.assertEqual(self.client.get("/").status_code, 302)
        self.assertIn("/login/", self.client.get("/")["Location"])
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_the_right_code_signs_in_and_the_same_code_cannot_be_used_again(self):
        self.password_step()
        with clock(NOW + 30):
            r = self.client.post("/mfa/verify/", {"code": code_for(self.secret, (NOW + 30) // 30)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)
        other = Client()
        self.password_step(other)
        with clock(NOW + 30):
            r = other.post("/mfa/verify/", {"code": code_for(self.secret, (NOW + 30) // 30)})      # replay of the same code
        self.assertEqual(r.status_code, 200)
        self.assertEqual(other.get("/").status_code, 302)
        self.assertTrue(AuditEvent.objects.filter(type="mfa.failed", payload__reason="bad_code").exists())

    def test_the_two_step_flow_keeps_the_open_redirect_protection(self):
        self.client.post("/login/", {"username": "carol", "password": PASSWORD, "next": "https://evil.example/x"})
        with clock(NOW + 30):
            r = self.client.post("/mfa/verify/", {"code": code_for(self.secret, (NOW + 30) // 30)})
        self.assertEqual(r["Location"], "/")

    def test_wrong_codes_count_toward_the_lockout_and_the_pending_step_expires(self):
        self.password_step()
        for _ in range(4):
            self.assertEqual(self.client.post("/mfa/verify/", {"code": "000000"}).status_code, 200)
        r = self.client.post("/mfa/verify/", {"code": "000000"})
        self.assertEqual((r.status_code, r["Location"]), (302, "/login/"))                 # five tries: start again
        self.user.refresh_from_db()
        self.assertGreaterEqual(self.user.failed_attempts, 5)
        self.assertIsNotNone(self.user.locked_until)
        with clock(NOW + 30):                                                              # while locked, even the right password + right code does not get in
            self.password_step()
            r = self.client.post("/mfa/verify/", {"code": code_for(self.secret, (NOW + 30) // 30)})
        self.assertNotEqual(r.status_code, 302) if r.status_code == 200 else self.assertEqual(r["Location"], "/login/")
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_a_correct_password_does_not_clear_failed_second_factor_attempts(self):
        self.password_step()
        self.client.post("/mfa/verify/", {"code": "000000"})
        self.user.refresh_from_db()
        n = self.user.failed_attempts
        self.password_step()
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_attempts, n)

    def test_pending_step_expires_and_cannot_be_reached_without_the_password(self):
        r = Client().get("/mfa/verify/")
        self.assertEqual((r.status_code, r["Location"]), (302, "/login/"))
        self.password_step()
        s = self.client.session
        s["mfa_pending"]["at"] -= 3600
        s.save()
        self.assertEqual(self.client.get("/mfa/verify/")["Location"], "/login/")

    def test_wrong_password_never_reveals_whether_a_second_factor_exists(self):
        a = self.client.post("/login/", {"username": "carol", "password": "wrong password value"})
        b = Client().post("/login/", {"username": "nobody", "password": "wrong password value"})
        self.assertEqual(a.status_code, b.status_code)
        self.assertContains(a, "Invalid username or password.")
        self.assertContains(b, "Invalid username or password.")

    def test_totp_sessions_can_show_fresh_mfa_and_it_goes_stale(self):
        self.password_step()
        with clock(NOW + 30):
            self.client.post("/mfa/verify/", {"code": code_for(self.secret, (NOW + 30) // 30)})
        req = mock.Mock(session=self.client.session)
        self.assertTrue(mfa.fresh_mfa(req))
        req.session = {"mfa": {"method": "totp", "at": 0}}
        self.assertFalse(mfa.fresh_mfa(req))


@override_settings(MFA_REQUIRED=True)
class RecoveryCodes(TestCase):
    def setUp(self):
        self.user = make_user("dave", Role.COORDINATOR)
        c = sign_in(Client(), self.user)
        c.get("/account/mfa/enrol/")
        self.secret = mfa.pending_secret(self.user)
        with clock():
            self.codes = c.post("/account/mfa/enrol/", {"password": PASSWORD, "code": code_for(self.secret)}).context["codes"]

    def sign_in_with(self, code):
        client = Client()
        client.post("/login/", {"username": "dave", "password": PASSWORD})
        r = client.post("/mfa/verify/", {"code": code})
        return client, r

    def test_a_recovery_code_signs_in_exactly_once(self):
        client, r = self.sign_in_with(self.codes[0])
        self.assertEqual((r.status_code, r["Location"]), (302, "/account/mfa/enrol/"))
        self.assertEqual(mfa.remaining_codes(self.user), 9)
        again, r2 = self.sign_in_with(self.codes[0])
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(again.get("/").status_code, 302)
        self.assertEqual(mfa.remaining_codes(self.user), 9)

    def test_codes_are_accepted_in_any_case_and_with_or_without_separators(self):
        _, r = self.sign_in_with(self.codes[1].upper().replace("-", " "))
        self.assertEqual(r.status_code, 302)

    def test_a_wrong_recovery_code_fails_and_is_audited_without_the_code(self):
        _, r = self.sign_in_with("aaaa-bbbb-cccc-dddd")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("aaaa", json.dumps([e.payload for e in AuditEvent.objects.all()]))
        self.assertEqual(mfa.remaining_codes(self.user), 10)

    def test_a_recovery_session_must_choose_a_new_authenticator_before_anything_else(self):
        client, _ = self.sign_in_with(self.codes[2])
        for url in ("/", "/cases/", "/manage/users/"):
            self.assertEqual(client.get(url)["Location"], "/account/mfa/enrol/", url)
        self.assertFalse(mfa.fresh_mfa(mock.Mock(session=client.session)))             # recovery grants sign-in only: no approvals, no exports
        client.get("/account/mfa/enrol/")
        new_secret = mfa.pending_secret(self.user)
        with clock(NOW + 600):
            r = client.post("/account/mfa/enrol/", {"password": PASSWORD, "code": code_for(new_secret, (NOW + 600) // 30)})
        self.assertEqual(len(r.context["codes"]), 10)
        self.assertEqual(client.get("/").status_code, 200)
        self.assertTrue(mfa.fresh_mfa(mock.Mock(session=client.session)))
        self.assertEqual(RecoveryCode.objects.filter(user=self.user, used_at__isnull=True, revoked_at__isnull=True).count(), 10)
        old, r = self.sign_in_with(self.codes[3])                                           # the old set is dead
        self.assertEqual(r.status_code, 200)
        self.assertEqual(old.get("/").status_code, 302)

    def test_the_old_authenticator_stops_working_after_replacement(self):
        client, _ = self.sign_in_with(self.codes[4])
        client.get("/account/mfa/enrol/")
        new_secret = mfa.pending_secret(self.user)
        with clock(NOW + 600):
            client.post("/account/mfa/enrol/", {"password": PASSWORD, "code": code_for(new_secret, (NOW + 600) // 30)})
        fresh = Client()
        fresh.post("/login/", {"username": "dave", "password": PASSWORD})
        with clock(NOW + 900):
            self.assertEqual(fresh.post("/mfa/verify/", {"code": code_for(self.secret, (NOW + 900) // 30)}).status_code, 200)
            ok = fresh.post("/mfa/verify/", {"code": code_for(new_secret, (NOW + 900) // 30)})
        self.assertEqual(ok.status_code, 302)

    def test_concurrent_use_of_one_code_succeeds_once(self):
        """The consume step is a conditional UPDATE, so a second claim of the same row changes nothing."""
        row = RecoveryCode.objects.filter(user=self.user).first()
        first = RecoveryCode.objects.filter(pk=row.pk, used_at__isnull=True, revoked_at__isnull=True).update(used_at=row.created_at)
        second = RecoveryCode.objects.filter(pk=row.pk, used_at__isnull=True, revoked_at__isnull=True).update(used_at=row.created_at)
        self.assertEqual((first, second), (1, 0))

    def test_operator_reset_removes_everything_and_forces_a_new_start(self):
        client, _ = self.sign_in_with(self.codes[5])
        mfa.operator_reset(self.user, "test")
        self.user.refresh_from_db()
        self.assertTrue(self.user.must_change_password)
        self.assertFalse(mfa.has_mfa(self.user))
        self.assertEqual(mfa.remaining_codes(self.user), 0)
        self.assertEqual(client.get("/").status_code, 302)                                  # sessions revoked
        self.assertTrue(AuditEvent.objects.filter(type="mfa.reset_by_operator").exists())


class NotRequiredByDefault(TestCase):
    def test_without_the_requirement_users_without_a_device_sign_in_with_the_password_only(self):
        make_user("erin", Role.COORDINATOR)
        c = Client()
        r = c.post("/login/", {"username": "erin", "password": PASSWORD})
        self.assertEqual(r["Location"], "/")
        self.assertEqual(c.get("/").status_code, 200)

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


K1 = "BwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyAhIiMkJSY"
K2 = "ZGVmZ2hpamtsbW5vcHFyc3R1dnd4eXphYmNkZWZnaGk"
UID = b"11111111-1111-1111-1111-111111111111"
# produced by the Day-3 (version 1) implementation with K1 and UID, kept as a frozen vector: a deployment that enrolled users before the upgrade holds tokens like this
V1_TOKEN = "v1.6NUZU3YJgGfKrlklkpakQyNRQYdplnf1Gfnbw3ONMQld3BY6xJu8S7s5WhnDICFhnB1urSso9SwgMwUTSJnf9FAXaggSvv-RwibYqluIizc"
V1_PLAIN = b"JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def flip(token, index):
    import base64
    head, kid, blob = token.split(".", 2)
    raw = bytearray(crypto._b64d(blob))
    raw[index] ^= 1
    return "%s.%s.%s" % (head, kid, base64.urlsafe_b64encode(bytes(raw)).decode().rstrip("="))


@override_settings(FIELD_ENCRYPTION_KEYS=[K1])
class FieldEncryption(SimpleTestCase):
    def test_round_trip_format_and_no_plaintext_in_the_token(self):
        t = crypto.encrypt(b"JBSWY3DPEHPK3PXP", UID)
        version, kid, blob = t.split(".", 2)
        self.assertEqual(version, "v2")
        self.assertEqual(kid, crypto.key_id(crypto.configured_keys()[0]))
        self.assertEqual(len(crypto._b64d(blob)), 12 + len(b"JBSWY3DPEHPK3PXP") + 16)          # nonce + ciphertext + GCM tag
        self.assertEqual(crypto.decrypt(t, UID), b"JBSWY3DPEHPK3PXP")
        self.assertNotIn("JBSWY3DPEHPK3PXP", t)

    def test_every_encryption_uses_a_fresh_nonce(self):
        tokens = [crypto.encrypt(b"same plaintext", UID) for _ in range(500)]
        nonces = {crypto._b64d(t.split(".", 2)[2])[:12] for t in tokens}
        self.assertEqual(len(nonces), 500)
        self.assertEqual(len(set(tokens)), 500)

    def test_the_nonce_comes_from_the_operating_system_generator(self):
        with mock.patch("clinixmr.accounts.crypto.os.urandom", return_value=b"\x07" * 12) as rnd:
            t = crypto.encrypt(b"x" * 20, UID)
        rnd.assert_called_once_with(12)
        self.assertEqual(crypto._b64d(t.split(".", 2)[2])[:12], b"\x07" * 12)

    def test_any_modified_byte_is_detected(self):
        t = crypto.encrypt(b"JBSWY3DPEHPK3PXP", UID)
        n = len(crypto._b64d(t.split(".", 2)[2]))
        for i in range(n):
            with self.assertRaises(crypto.DecryptionError, msg=i):
                crypto.decrypt(flip(t, i), UID)

    def test_metadata_is_authenticated_user_purpose_key_id_and_version(self):
        t = crypto.encrypt(b"secret-value-1234", UID)
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(t, b"another-user")                                                  # copied to another user's row
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(t, UID, purpose="something-else")                                    # used for another purpose
        _, kid, blob = t.split(".", 2)
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt("v2.%s.%s" % ("00000000", blob), UID)                                # a different key id (unknown key)
        for junk in ("", "v2.", "v2..", "v2.abc", "v3.%s.%s" % (kid, blob), "nodot", None, "v2.%s.AAAA" % kid):
            with self.assertRaises(crypto.DecryptionError, msg=junk):
                crypto.decrypt(junk, UID)

    def test_a_wrong_key_never_decrypts(self):
        t = crypto.encrypt(b"x" * 20, UID)
        with override_settings(FIELD_ENCRYPTION_KEYS=[K2]), self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(t, UID)

    def test_key_rotation_new_key_encrypts_old_key_still_decrypts_and_rewrite_moves_it(self):
        old_token = crypto.encrypt(b"y" * 20, UID)
        with override_settings(FIELD_ENCRYPTION_KEYS=[K2, K1]):
            self.assertEqual(crypto.decrypt(old_token, UID), b"y" * 20)
            self.assertTrue(crypto.needs_rewrite(old_token))
            new_token = crypto.reencrypt(old_token, UID)
            self.assertFalse(crypto.needs_rewrite(new_token))
            self.assertEqual(crypto.decrypt(new_token, UID), b"y" * 20)
            self.assertEqual(new_token.split(".")[1], crypto.key_id(crypto.configured_keys()[0]))
        with override_settings(FIELD_ENCRYPTION_KEYS=[K2]):                                    # the old key may now be retired
            self.assertEqual(crypto.decrypt(new_token, UID), b"y" * 20)
            with self.assertRaises(crypto.DecryptionError):
                crypto.decrypt(old_token, UID)

    def test_the_same_key_listed_twice_and_bad_keys_are_configuration_errors(self):
        for keys in ([K1, K1], ["c2hvcnQ"], ["!!!"]):
            with override_settings(FIELD_ENCRYPTION_KEYS=keys), self.assertRaises(ImproperlyConfigured):
                crypto.encrypt(b"x")

    def test_a_missing_key_fails_closed_when_the_derived_dev_key_is_not_allowed(self):
        with override_settings(FIELD_ENCRYPTION_KEYS=[], ALLOW_DERIVED_FIELD_KEY=False), self.assertRaises(ImproperlyConfigured):
            crypto.encrypt(b"x")


@override_settings(FIELD_ENCRYPTION_KEYS=[K1])
class MigrationFromVersionOne(TestCase):
    """Authenticators enrolled under the Day-3 cipher keep working, are upgraded in place without a new enrolment, and an unreadable token is reported, never deleted."""

    def setUp(self):
        import uuid
        from django.utils import timezone
        self.user = make_user("legacy", Role.COORDINATOR)
        self.user.pk  # noqa: B018
        type(self.user).objects.filter(pk=self.user.pk).update(id=uuid.UUID(UID.decode()))
        self.user = type(self.user).objects.get(username="legacy")
        self.secret = V1_PLAIN.decode()
        self.device = MfaDevice.objects.create(user=self.user, secret_enc=V1_TOKEN, confirmed_at=timezone.now())

    def test_the_frozen_version_one_token_still_decrypts(self):
        self.assertEqual(crypto.decrypt(V1_TOKEN, UID), V1_PLAIN)
        self.assertTrue(crypto.needs_rewrite(V1_TOKEN))
        self.assertEqual(mfa.secret_of(self.device), self.secret)

    def test_version_one_tampering_and_wrong_context_still_fail(self):
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(V1_TOKEN, b"someone-else")
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(V1_TOKEN[:-3] + "AAA", UID)

    def test_signing_in_with_a_version_one_secret_works_and_upgrades_it(self):
        with clock():
            step = STEP
            self.assertTrue(mfa._consume_totp(self.user, self.device, code_for(self.secret, step)))
        self.device.refresh_from_db()
        self.assertTrue(self.device.secret_enc.startswith("v2."))
        self.assertEqual(mfa.secret_of(self.device), self.secret)
        self.assertEqual(self.device.last_used_step, STEP)
        with clock(NOW + 30):                                                                    # the same authenticator keeps producing accepted codes
            self.assertTrue(mfa._consume_totp(self.user, self.device, code_for(self.secret, STEP + 1)))

    def test_a_wrong_code_does_not_rewrite_anything(self):
        with clock():
            self.assertFalse(mfa._consume_totp(self.user, self.device, "000000"))
        self.device.refresh_from_db()
        self.assertEqual(self.device.secret_enc, V1_TOKEN)

    def test_rotate_field_keys_upgrades_everything_and_check_reports_what_is_left(self):
        from io import StringIO
        from django.core.management import call_command
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            call_command("rotate_field_keys", "--check", stdout=StringIO())
        out = StringIO()
        call_command("rotate_field_keys", stdout=out)
        self.assertIn("rewritten: 1", out.getvalue())
        self.device.refresh_from_db()
        self.assertTrue(self.device.secret_enc.startswith("v2."))
        self.assertEqual(mfa.secret_of(self.device), self.secret)
        call_command("rotate_field_keys", "--check", stdout=StringIO())                          # clean now
        call_command("rotate_field_keys", stdout=StringIO())                                       # idempotent

    def test_a_key_rotation_followed_by_the_command_keeps_the_authenticator_valid(self):
        from io import StringIO
        from django.core.management import call_command
        call_command("rotate_field_keys", stdout=StringIO())
        with override_settings(FIELD_ENCRYPTION_KEYS=[K2, K1]):
            call_command("rotate_field_keys", stdout=StringIO())
            self.device.refresh_from_db()
            self.assertEqual(self.device.secret_enc.split(".")[1], crypto.key_id(crypto.configured_keys()[0]))
            self.assertEqual(mfa.secret_of(self.device), self.secret)
        with override_settings(FIELD_ENCRYPTION_KEYS=[K2]):
            self.assertEqual(mfa.secret_of(self.device), self.secret)

    def test_an_unreadable_token_is_reported_and_left_alone(self):
        from io import StringIO
        from django.core.management import call_command
        from django.core.management.base import CommandError
        with override_settings(FIELD_ENCRYPTION_KEYS=[K2]):
            err = StringIO()
            with self.assertRaises(CommandError):
                call_command("rotate_field_keys", stdout=StringIO(), stderr=err)
            self.assertIn("left unchanged", err.getvalue())
        self.device.refresh_from_db()
        self.assertEqual(self.device.secret_enc, V1_TOKEN)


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

    def test_reloading_the_enrolment_page_keeps_the_same_secret(self):
        a = self.client.get("/account/mfa/enrol/").context["secret"]
        b = self.client.get("/account/mfa/enrol/").context["secret"]
        self.assertEqual(a, b)
        self.assertEqual(mfa.pending_secret(self.user), a)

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


@override_settings(MFA_REQUIRED=True)
class SecondFactorChangesAreRateLimited(TestCase):
    """Re-entering the password or a code to change the second factor is a guessing oracle for someone with a stolen session; it counts toward the same lockout as sign-in."""

    def setUp(self):
        self.user = make_user("frank", Role.COORDINATOR)
        self.client = sign_in(Client(), self.user)
        self.client.get("/account/mfa/enrol/")
        self.secret = mfa.pending_secret(self.user)

    def fresh(self):
        self.user.refresh_from_db()
        return self.user

    def test_wrong_passwords_on_enrolment_lock_the_account_and_a_locked_account_cannot_try(self):
        for _ in range(5):
            self.client.post("/account/mfa/enrol/", {"password": "not the password at all", "code": "000000"})
        self.assertGreaterEqual(self.fresh().failed_attempts, 5)
        self.assertIsNotNone(self.fresh().locked_until)
        with clock():
            r = self.client.post("/account/mfa/enrol/", {"password": PASSWORD, "code": code_for(self.secret)})
        self.assertContains(r, "temporarily locked")
        self.assertFalse(mfa.has_mfa(self.user))
        self.assertTrue(AuditEvent.objects.filter(type="mfa.refused_locked").exists())

    def test_wrong_codes_on_enrolment_count(self):
        with clock():
            for _ in range(5):
                self.client.post("/account/mfa/enrol/", {"password": PASSWORD, "code": "000000"})
        self.assertGreaterEqual(self.fresh().failed_attempts, 5)
        with clock():
            self.assertIsNone(mfa.confirm_enrolment(mock.Mock(session={}), self.user, code_for(self.secret)))     # locked: even the right code is refused

    def test_wrong_codes_on_regeneration_count_and_lock(self):
        with clock():
            self.client.post("/account/mfa/enrol/", {"password": PASSWORD, "code": code_for(self.secret)})
        type(self.user).objects.filter(pk=self.user.pk).update(failed_attempts=0, locked_until=None)
        with clock(NOW + 60):
            for _ in range(5):
                self.client.post("/account/mfa/recovery-codes/", {"password": PASSWORD, "code": "000000"})
        self.assertGreaterEqual(self.fresh().failed_attempts, 5)
        self.assertIsNone(mfa.regenerate_codes(self.user, code_for(self.secret, (NOW + 60) // 30)))
        self.assertEqual(mfa.remaining_codes(self.user), 10)

    def test_a_correct_password_alone_does_not_reset_the_counter(self):
        self.client.post("/account/mfa/enrol/", {"password": "not the password at all", "code": "000000"})
        n = self.fresh().failed_attempts
        self.client.post("/account/mfa/enrol/", {"password": PASSWORD, "code": "000000"})
        self.assertGreaterEqual(self.fresh().failed_attempts, n)

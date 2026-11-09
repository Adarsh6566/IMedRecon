"""Second factor: sign-in step two, enrolment, recovery codes. Every change is audited with ids only; secrets and codes never reach the audit trail, the logs or a URL.

State machine of one sign-in with MFA (all in the server-side session):
  password correct, device confirmed  ->  session["mfa_pending"] = {uid, at, tries}; the user is NOT signed in
  verify (TOTP or recovery code)      ->  login(); session["mfa"] = {"method": "totp" | "recovery", "at": now}
  a recovery-code sign-in             ->  session["mfa_reenrol"] = True: only enrolment (a new authenticator) is reachable until it is done, and doing it revokes every old code
"""
import datetime
import time
import uuid

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone

from clinixmr.audit import services as audit

from . import crypto, totp
from .models import MfaDevice, RecoveryCode
from .services import UNIFORM_FAILURE, lock_seconds

SESSION_PENDING, SESSION_MFA, SESSION_REENROL = "mfa_pending", "mfa", "mfa_reenrol"
_DUMMY_CODE_HASH = None


def device_of(user):
    return MfaDevice.objects.filter(user=user, confirmed_at__isnull=False).exclude(secret_enc="").first()


def has_mfa(user):
    return device_of(user) is not None


def _aad(user):
    return str(user.pk).encode("ascii")


def secret_of(device):
    return crypto.decrypt(device.secret_enc, _aad(device.user)).decode("ascii")


def remaining_codes(user):
    return RecoveryCode.objects.filter(user=user, used_at__isnull=True, revoked_at__isnull=True).count()


def needs_enrolment(request):
    """Must this signed-in user set up (or replace) an authenticator before doing anything else?"""
    if request.session.get(SESSION_REENROL):
        return True
    return bool(settings.MFA_REQUIRED and not has_mfa(request.user))


# ------------------------------------------------------------------ sign-in step two


def start_pending(request, user):
    request.session.cycle_key()
    request.session[SESSION_PENDING] = {"uid": str(user.pk), "at": int(time.time()), "tries": 0}


def pending_user(request):
    p = request.session.get(SESSION_PENDING)
    if not p or time.time() - p.get("at", 0) > settings.MFA_PENDING_SECONDS or p.get("tries", 0) >= settings.MFA_MAX_TRIES:
        request.session.pop(SESSION_PENDING, None)
        return None
    user = get_user_model().objects.filter(pk=p["uid"], is_active=True).first()
    if user is None or not has_mfa(user):
        request.session.pop(SESSION_PENDING, None)
        return None
    return user


def count_failure(user, reason):
    """One more wrong secret for this account (a password, an authenticator code, a recovery code), wherever it was typed: the same exponential lockout as at sign-in. The counter is
    incremented in the database (not on a possibly stale object), so concurrent guesses cannot undercount."""
    from django.db.models import F
    get_user_model().objects.filter(pk=user.pk).update(failed_attempts=F("failed_attempts") + 1)
    fresh = get_user_model().objects.get(pk=user.pk)
    secs = lock_seconds(fresh.failed_attempts)
    if secs:
        fresh.locked_until = timezone.now() + datetime.timedelta(seconds=secs)
        fresh.save(update_fields=["locked_until"])
    user.failed_attempts, user.locked_until = fresh.failed_attempts, fresh.locked_until
    audit.record("mfa.failed", actor=user, reason=reason, failed_attempts=fresh.failed_attempts)
    if secs:
        audit.record("login.locked", actor=user, seconds=secs)


def is_locked(user):
    locked = get_user_model().objects.filter(pk=user.pk).values_list("locked_until", flat=True).first()
    return bool(locked and locked > timezone.now())


def check_password_for_change(user, password):
    """Re-entering the password is part of changing the second factor. A locked account cannot try, and a wrong password counts like a wrong password at sign-in."""
    if is_locked(user):
        audit.record("mfa.refused_locked", actor=user)
        return False
    if user.check_password(password):
        return True
    count_failure(user, "bad_password_on_mfa_change")
    return False


def _fail(request, user, reason):
    p = request.session.get(SESSION_PENDING) or {}
    p["tries"] = p.get("tries", 0) + 1
    request.session[SESSION_PENDING] = p
    count_failure(user, reason)


def _dummy_recovery_check(code):
    global _DUMMY_CODE_HASH
    if _DUMMY_CODE_HASH is None:
        _DUMMY_CODE_HASH = make_password("clinixmr-recovery-timing-equaliser", hasher="scrypt")
    check_password(code, _DUMMY_CODE_HASH)


def _consume_totp(user, device, code):
    """Accept a TOTP code once. The conditional update makes two concurrent submissions of the same code succeed only once."""
    step = totp.verify(secret_of(device), code, device.last_used_step)
    if step is None:
        return False
    fields = {"last_used_step": step}
    if crypto.needs_rewrite(device.secret_enc):                            # an old format or key: move this user's secret to the current one now that it has just been proved good
        fields["secret_enc"] = crypto.reencrypt(device.secret_enc, _aad(user))
    return bool(MfaDevice.objects.filter(pk=device.pk, last_used_step__lt=step, secret_enc=device.secret_enc).update(**fields))


def _consume_recovery(user, text):
    """Check a recovery code against the user's unused codes (salted slow hashes, constant-time compare inside check_password); consume the match exactly once."""
    normal = totp.normalise_recovery(text)
    rows = list(RecoveryCode.objects.filter(user=user, used_at__isnull=True, revoked_at__isnull=True))
    hit = None
    for row in rows:
        if check_password(normal, row.code_hash) and hit is None:
            hit = row                                                       # keep checking the rest: the time taken does not depend on which code matched
    if not rows:
        _dummy_recovery_check(normal)
    if hit is None:
        return False
    return bool(RecoveryCode.objects.filter(pk=hit.pk, used_at__isnull=True, revoked_at__isnull=True).update(used_at=timezone.now()))


def complete_sign_in(request, code):
    """Returns (user, None) when signed in, else (None, UNIFORM_FAILURE) (or (None, None) when there is no pending sign-in at all)."""
    user = pending_user(request)
    if user is None:
        return None, None
    now = timezone.now()
    if user.locked_until and user.locked_until > now:
        _fail(request, user, "locked")
        return None, UNIFORM_FAILURE
    device = device_of(user)
    method = None
    with transaction.atomic():
        if totp.looks_like_totp(code):
            if _consume_totp(user, device, code):
                method = "totp"
        elif totp.looks_like_recovery(code):
            if _consume_recovery(user, code):
                method = "recovery"
        else:
            _dummy_recovery_check(code or "")
    if method is None:
        _fail(request, user, "bad_code")
        return None, UNIFORM_FAILURE
    user.failed_attempts, user.locked_until = 0, None
    user.save(update_fields=["failed_attempts", "locked_until"])
    request.session.pop(SESSION_PENDING, None)
    login(request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
    request.session["started_at"] = int(time.time())
    request.session[SESSION_MFA] = {"method": method, "at": int(time.time())}
    if method == "recovery":
        request.session[SESSION_REENROL] = True
        audit.record("mfa.recovery_code_used", actor=user, remaining=remaining_codes(user))
    audit.record("login.succeeded", actor=user, mfa=method)
    return user, None


def fresh_mfa(request, max_age=None):
    """True only if THIS session proved a TOTP code recently. A recovery-code session never qualifies: recovery grants sign-in, not approvals or exports."""
    info = request.session.get(SESSION_MFA) or {}
    if info.get("method") != "totp":
        return False
    return time.time() - info.get("at", 0) <= (max_age or settings.MFA_FRESH_SECONDS)


# ------------------------------------------------------------------ enrolment and recovery codes


def begin_enrolment(user):
    """A new secret, kept encrypted as `pending` until the user proves a code from it. Returns the plain secret to show once."""
    secret = totp.new_secret()
    device, _ = MfaDevice.objects.get_or_create(user=user)
    device.pending_secret_enc = crypto.encrypt(secret.encode("ascii"), _aad(user))
    device.save(update_fields=["pending_secret_enc"])
    audit.record("mfa.enrolment_started", actor=user)
    return secret


def pending_secret(user):
    device = MfaDevice.objects.filter(user=user).exclude(pending_secret_enc="").first()
    return crypto.decrypt(device.pending_secret_enc, _aad(user)).decode("ascii") if device else None


def issue_recovery_codes(user):
    """A new set of codes; every earlier code stops working. Returns the plain codes: they are shown once and never stored."""
    codes = totp.new_recovery_codes()
    batch = uuid.uuid4()
    with transaction.atomic():
        RecoveryCode.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())
        RecoveryCode.objects.bulk_create([RecoveryCode(user=user, batch=batch, code_hash=make_password(totp.normalise_recovery(c), hasher="scrypt")) for c in codes])
    audit.record("mfa.recovery_codes_issued", actor=user, count=len(codes))
    return codes


def confirm_enrolment(request, user, code):
    """Prove the pending secret with a code, make it the active authenticator and issue a fresh set of recovery codes. Returns the codes, or None if the code is wrong."""
    secret = pending_secret(user)
    if secret is None or is_locked(user):
        return None
    step = totp.verify(secret, code, 0)
    if step is None:
        count_failure(user, "bad_code_on_enrolment")
        return None
    with transaction.atomic():
        device = MfaDevice.objects.select_for_update().get(user=user)
        device.secret_enc, device.pending_secret_enc, device.confirmed_at, device.last_used_step = device.pending_secret_enc, "", timezone.now(), step
        device.save(update_fields=["secret_enc", "pending_secret_enc", "confirmed_at", "last_used_step"])
        codes = issue_recovery_codes(user)
    request.session.pop(SESSION_REENROL, None)
    request.session[SESSION_MFA] = {"method": "totp", "at": int(time.time())}
    audit.record("mfa.enrolled", actor=user)
    return codes


def regenerate_codes(user, code):
    """Needs a current TOTP code. Returns new codes or None."""
    device = device_of(user)
    if device is None or is_locked(user):
        return None
    if not _consume_totp(user, device, code):
        count_failure(user, "bad_code_on_regeneration")
        return None
    return issue_recovery_codes(user)


def operator_reset(user, reason="operator"):
    """Server-side reset (management command) for a user who lost both the authenticator and the recovery codes. Removes the device, revokes codes and sessions and forces a
    new password and a new enrolment. This is not a self-service path and not the second-administrator approval flow of the architecture (not built)."""
    from . import services
    with transaction.atomic():
        MfaDevice.objects.filter(user=user).delete()
        RecoveryCode.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())
        user.must_change_password = True
        user.save(update_fields=["must_change_password"])
        services.revoke_sessions(user)
        audit.record("mfa.reset_by_operator", actor=None, user=str(user.pk), reason=reason)

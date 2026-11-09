"""Sign-in with lockout and uniform failure, session revocation, user administration. Views stay thin; every state change is audited with ids only."""
import datetime

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.sessions.models import Session
from django.utils import timezone

from clinixmr.audit import services as audit

from .models import Role

UNIFORM_FAILURE = "Invalid username or password."
MFA_NEEDED = "mfa_needed"            # the password was right and a second step follows: not a failure, not yet a sign-in
_DUMMY_HASH = None


def _dummy_check(password):
    """Spend the same time on an unknown username as on a real one."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = make_password("clinixmr-timing-equaliser")
    check_password(password, _DUMMY_HASH)


def lock_seconds(failed_attempts: int) -> int:
    over = failed_attempts - settings.LOCKOUT_THRESHOLD
    if over < 0:
        return 0
    return min(settings.LOCKOUT_BASE_SECONDS * (2 ** over), settings.LOCKOUT_MAX_SECONDS)


def sign_in(request, username, password):
    """Returns (user, None) on success or (None, UNIFORM_FAILURE). Unknown user, wrong password, inactive and locked accounts are indistinguishable to the caller."""
    User = get_user_model()
    name = (username or "").strip().lower()
    user = User.objects.filter(username=name).first()
    now = timezone.now()
    if user is None:
        _dummy_check(password or "")
        audit.record("login.failed", reason="unknown_user")
        return None, UNIFORM_FAILURE
    if user.locked_until and user.locked_until > now:
        _dummy_check(password or "")
        audit.record("login.failed", actor=user, reason="locked")
        return None, UNIFORM_FAILURE
    ok = authenticate(request, username=name, password=password)
    if ok is None:
        user.failed_attempts += 1
        secs = lock_seconds(user.failed_attempts)
        user.locked_until = now + datetime.timedelta(seconds=secs) if secs else None
        user.save(update_fields=["failed_attempts", "locked_until"])
        audit.record("login.failed", actor=user, reason="bad_credentials" if user.is_active else "inactive", failed_attempts=user.failed_attempts)
        if secs:
            audit.record("login.locked", actor=user, seconds=secs)
        return None, UNIFORM_FAILURE
    from . import mfa
    if mfa.has_mfa(ok):                                           # the failure counter is NOT reset by a correct password alone: the second factor decides
        mfa.start_pending(request, ok)
        audit.record("login.password_accepted", actor=ok, mfa_pending=True)
        return None, MFA_NEEDED
    user.failed_attempts, user.locked_until = 0, None
    user.save(update_fields=["failed_attempts", "locked_until"])
    login(request, ok)                                            # rotates the session key
    request.session["started_at"] = int(now.timestamp())          # absolute lifetime anchor
    audit.record("login.succeeded", actor=ok)
    return ok, None


def revoke_sessions(user, keep_key=None):
    """Delete every database session that belongs to the user (after a role change, deactivation or password reset)."""
    n = 0
    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if keep_key and s.session_key == keep_key:
            continue
        if s.get_decoded().get("_auth_user_id") == str(user.pk):
            s.delete()
            n += 1
    return n


class AdminRuleError(ValueError):
    pass


def create_user(actor, username, password, role, display_name, can_approve=False):
    User = get_user_model()
    user = User.objects.create_user(username, password, role=role, display_name=display_name, can_approve=bool(can_approve and role == Role.REVIEWER), must_change_password=True)
    audit.record("user.created", actor=actor, user=str(user.pk), role=user.role)
    return user


def change_role(actor, user, role, can_approve=False):
    if user.pk == actor.pk:
        raise AdminRuleError("you cannot change your own role")
    if user.role == Role.ADMIN and role != Role.ADMIN and not get_user_model().objects.filter(role=Role.ADMIN, is_active=True).exclude(pk=user.pk).exists():
        raise AdminRuleError("at least one active administrator must remain")
    old = user.role
    user.role, user.can_approve = role, bool(can_approve and role == Role.REVIEWER)
    user.save(update_fields=["role", "can_approve"])
    revoke_sessions(user)
    audit.record("user.role_changed", actor=actor, user=str(user.pk), old=old, new=role)


def set_active(actor, user, active):
    if user.pk == actor.pk and not active:
        raise AdminRuleError("you cannot deactivate yourself")
    if not active and user.role == Role.ADMIN and not get_user_model().objects.filter(role=Role.ADMIN, is_active=True).exclude(pk=user.pk).exists():
        raise AdminRuleError("at least one active administrator must remain")
    user.is_active = active
    user.save(update_fields=["is_active"])
    if not active:
        revoke_sessions(user)
    audit.record("user.activated" if active else "user.deactivated", actor=actor, user=str(user.pk))


def change_own_password(request, user, new_password):
    user.set_password(new_password)
    user.must_change_password = False
    user.save(update_fields=["password", "must_change_password"])
    revoke_sessions(user, keep_key=request.session.session_key)
    audit.record("password.changed", actor=user)

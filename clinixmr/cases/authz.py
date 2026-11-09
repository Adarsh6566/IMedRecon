"""The single chokepoint for permissions: `cases.authz` decides, nothing else does (architecture F.2, F.3).

Case data is reached only through `get_authorized_case()` / the `@case_view` decorator. A user who is not a member of a case gets 404, identical to a case that does not exist, so the
existence of a case is not revealed; a member whose role does not allow the action gets 403. Both are audited. Route enumeration (tests) fails the build for any URL that takes a case id
without going through this module.
"""
import functools
import uuid

from django.core.exceptions import PermissionDenied
from django.http import Http404

from clinixmr.accounts.models import Role
from clinixmr.audit import services as audit

from .models import Case

# what a member of a case may do, by the user's global role (architecture F.2). Actions beyond "view" and "edit" are reserved for later milestones.
ROLE_ACTIONS = {
    Role.ADMIN: frozenset({"view"}),                       # only after an explicit grant
    Role.COORDINATOR: frozenset({"view", "edit", "upload", "process", "download_original", "export", "view_activity"}),
    Role.REVIEWER: frozenset({"view", "download_original", "decide", "view_activity"}),
    Role.AUDITOR: frozenset({"view", "audit_read"}),
    Role.VIEWER: frozenset({"view"}),
}
GLOBAL_ACTIONS = {"create_case": {Role.COORDINATOR}, "manage_users": {Role.ADMIN}, "manage_access": {Role.ADMIN}}


def can_globally(user, action) -> bool:
    return bool(user and user.is_authenticated and user.is_active and user.role in GLOBAL_ACTIONS.get(action, ()))


def require_global(user, action):
    if not can_globally(user, action):
        audit.record("access.denied", actor=user if getattr(user, "is_authenticated", False) else None, action=action, scope="global")
        raise PermissionDenied


def allowed_actions(user, case) -> frozenset:
    if user is None or not user.is_authenticated or not user.is_active:
        return frozenset()
    if not Case.objects.for_user(user).filter(pk=case.pk).exists():
        return frozenset()
    actions = set(ROLE_ACTIONS.get(user.role, ()))
    if user.role == Role.REVIEWER and user.can_approve:
        actions.add("approve")
    return frozenset(actions)


def authorize(user, case, action):
    if action not in allowed_actions(user, case):
        audit.record("access.denied", actor=user if getattr(user, "is_authenticated", False) else None, case=case, action=action)
        raise PermissionDenied


def get_authorized_case(user, case_id, action) -> Case:
    """Membership first (404 if absent, indistinguishable from a missing case), then the role's right to the action (403)."""
    try:
        cid = case_id if isinstance(case_id, uuid.UUID) else uuid.UUID(str(case_id))
    except ValueError:
        raise Http404
    case = Case.objects.for_user(user).filter(pk=cid).first()
    if case is None:
        audit.record("access.denied", actor=user if getattr(user, "is_authenticated", False) else None, case=cid, action=action, reason="not_member_or_missing")
        raise Http404
    authorize(user, case, action)
    return case


def case_view(action):
    """Decorator for views that take `case_id`: authorises, then calls view(request, case=<Case>, ...). Marks the view so route enumeration can verify the chokepoint is used."""
    def deco(view):
        @functools.wraps(view)
        def wrapper(request, case_id, *args, **kwargs):
            case = get_authorized_case(request.user, case_id, action)
            return view(request, case, *args, **kwargs)
        wrapper.authorized_action = action
        return wrapper
    return deco


def admin_case_view(view):
    """For the access-management screens: the administrator manages membership of a case WITHOUT being a member (and so without any access to its data)."""
    @functools.wraps(view)
    def wrapper(request, case_id, *args, **kwargs):
        require_global(request.user, "manage_access")
        try:
            case = Case.objects.get(pk=uuid.UUID(str(case_id)))
        except (Case.DoesNotExist, ValueError):
            raise Http404
        return view(request, case, *args, **kwargs)
    wrapper.authorized_action = "manage_access"
    return wrapper

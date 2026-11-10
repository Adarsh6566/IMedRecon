from django.conf import settings
from django.contrib.auth import get_user_model, logout, update_session_auth_hash
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from clinixmr.audit import services as audit
from clinixmr.cases.authz import require_global
from clinixmr.web.middleware import allow_during_mfa_enrolment, allow_during_password_change, public

from . import services
from . import mfa, totp
from .forms import EnrolForm, LoginForm, MfaCodeForm, PasswordChangeForm, RegenerateForm, RoleForm, UserCreateForm


@public
@sensitive_post_parameters("password")
@require_http_methods(["GET", "POST"])
def login_view(request):
    form = LoginForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        user, error = services.sign_in(request, form.cleaned_data["username"], form.cleaned_data["password"])
        if error == services.MFA_NEEDED:
            request.session["mfa_next"] = request.POST.get("next") or request.GET.get("next") or ""
            return redirect(reverse("accounts:mfa_verify"))
        if user is not None:
            nxt = request.POST.get("next") or request.GET.get("next") or ""
            if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()) or not nxt.startswith("/") or nxt.startswith("//"):
                nxt = "/"
            return redirect(reverse("accounts:password") if user.must_change_password else nxt)
    elif request.method == "POST":
        error = services.UNIFORM_FAILURE
    return render(request, "web/login.html", {"form": form, "error": error, "next": request.GET.get("next", "")}, status=200)


def _safe_next(request, nxt):
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()) or not nxt.startswith("/") or nxt.startswith("//"):
        return "/"
    return nxt


@public
@sensitive_post_parameters("code")
@require_http_methods(["GET", "POST"])
def mfa_verify_view(request):
    if mfa.pending_user(request) is None:
        return redirect(reverse("accounts:login"))
    form = MfaCodeForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        user, error = mfa.complete_sign_in(request, form.cleaned_data["code"])
        if user is not None:
            nxt = _safe_next(request, request.session.pop("mfa_next", ""))
            if request.session.get(mfa.SESSION_REENROL):
                return redirect(reverse("accounts:mfa_enrol"))
            return redirect(reverse("accounts:password") if user.must_change_password else nxt)
        if mfa.pending_user(request) is None:                       # too many tries or expired: start again from the password
            return redirect(reverse("accounts:login"))
    elif request.method == "POST":
        error = services.UNIFORM_FAILURE
    return render(request, "web/mfa_verify.html", {"form": form, "error": error})


@allow_during_password_change
@require_POST
def logout_view(request):
    audit.record("logout", actor=request.user)
    logout(request)
    return redirect("accounts:login")


@allow_during_password_change
@require_http_methods(["GET", "POST"])
def password_view(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        services.change_own_password(request, request.user, form.cleaned_data["new_password1"])
        update_session_auth_hash(request, request.user)
        return redirect("web:dashboard")
    return render(request, "web/account/password.html", {"form": form, "forced": request.user.must_change_password})


@allow_during_password_change
@allow_during_mfa_enrolment
def mfa_home(request):
    return render(request, "web/account/mfa.html", {"enrolled": mfa.has_mfa(request.user), "remaining": mfa.remaining_codes(request.user), "required": settings.MFA_REQUIRED,
                                                   "reenrol": bool(request.session.get(mfa.SESSION_REENROL))})


def _password_ok(request, form):
    """Re-entering the password is part of changing the second factor; wrong guesses count toward the account lockout (accounts.mfa.check_password_for_change)."""
    if mfa.check_password_for_change(request.user, form.cleaned_data["password"]):
        return True
    form.add_error("password", "That password is not correct, or the account is temporarily locked.")
    return False


@allow_during_password_change
@allow_during_mfa_enrolment
@sensitive_post_parameters("password", "code")
@require_http_methods(["GET", "POST"])
def mfa_enrol(request):
    form = EnrolForm(request.POST or None)
    if request.method == "POST" and form.is_valid() and _password_ok(request, form):
        codes = mfa.confirm_enrolment(request, request.user, form.cleaned_data["code"])
        if codes is not None:
            return render(request, "web/account/mfa_codes.html", {"codes": codes, "first": True})
        form.add_error("code", "That code did not match. Check the time on your device and try the next code.")
    secret = mfa.pending_secret(request.user) or mfa.begin_enrolment(request.user)          # reloading the page must not change the key the user is typing into an app
    return render(request, "web/account/mfa_enrol.html", {"form": form, "secret": secret, "uri": totp.provisioning_uri(secret, request.user.username),
                                                         "replacing": mfa.has_mfa(request.user)})


@sensitive_post_parameters("password", "code")
@require_http_methods(["GET", "POST"])
def mfa_regenerate(request):
    form = RegenerateForm(request.POST or None)
    if request.method == "POST" and form.is_valid() and _password_ok(request, form):
        codes = mfa.regenerate_codes(request.user, form.cleaned_data["code"])
        if codes is not None:
            return render(request, "web/account/mfa_codes.html", {"codes": codes, "first": False})
        form.add_error("code", "That code did not match.")
    return render(request, "web/account/mfa_regenerate.html", {"form": form, "remaining": mfa.remaining_codes(request.user)})


def user_list(request):
    require_global(request.user, "manage_users")
    return render(request, "web/manage/users.html", {"users": get_user_model().objects.order_by("username")})


@require_http_methods(["GET", "POST"])
def user_create(request):
    require_global(request.user, "manage_users")
    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        services.create_user(request.user, d["username"], d["password"], d["role"], d["display_name"], d["can_approve"])
        return redirect("accounts:users")
    return render(request, "web/manage/user_form.html", {"form": form})


@require_http_methods(["GET", "POST"])
def user_edit(request, user_id):
    require_global(request.user, "manage_users")
    user = get_object_or_404(get_user_model(), pk=user_id)
    form = RoleForm(request.POST or None, initial={"role": user.role, "can_approve": user.can_approve})
    error = None
    if request.method == "POST" and form.is_valid():
        try:
            services.change_role(request.user, user, form.cleaned_data["role"], form.cleaned_data["can_approve"])
            return redirect("accounts:users")
        except services.AdminRuleError as exc:
            error = str(exc)
    return render(request, "web/manage/user_edit.html", {"form": form, "target": user, "error": error})


@require_POST
def user_active(request, user_id):
    require_global(request.user, "manage_users")
    user = get_object_or_404(get_user_model(), pk=user_id)
    try:
        services.set_active(request.user, user, request.POST.get("active") == "1")
    except services.AdminRuleError:
        pass
    return redirect("accounts:users")

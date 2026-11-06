from django.contrib.auth import get_user_model, logout, update_session_auth_hash
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from clinixmr.audit import services as audit
from clinixmr.cases.authz import require_global
from clinixmr.web.middleware import allow_during_password_change, public

from . import services
from .forms import LoginForm, PasswordChangeForm, RoleForm, UserCreateForm


@public
@require_http_methods(["GET", "POST"])
def login_view(request):
    form = LoginForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        user, error = services.sign_in(request, form.cleaned_data["username"], form.cleaned_data["password"])
        if user is not None:
            nxt = request.POST.get("next") or request.GET.get("next") or ""
            if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()) or not nxt.startswith("/") or nxt.startswith("//"):
                nxt = "/"
            return redirect(reverse("accounts:password") if user.must_change_password else nxt)
    elif request.method == "POST":
        error = services.UNIFORM_FAILURE
    return render(request, "web/login.html", {"form": form, "error": error, "next": request.GET.get("next", "")}, status=200)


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

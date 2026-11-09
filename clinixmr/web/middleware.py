"""Private by default, session lifetime, security headers."""
import re
import time

from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.http import urlencode


def public(view):
    """Explicitly mark a view as reachable without signing in. Everything else requires a session (PrivateByDefaultMiddleware)."""
    view.is_public = True
    return view


def allow_during_mfa_enrolment(view):
    """Views reachable while the user still has to set up (or replace) the authenticator."""
    view.allow_during_mfa_enrolment = True
    return view


def allow_during_password_change(view):
    """Views a user with `must_change_password` may still use (the change form, sign-out)."""
    view.allow_during_password_change = True
    return view


class SessionLifetimeMiddleware:
    """Absolute session lifetime (the idle timeout is the sliding SESSION_COOKIE_AGE)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            started = request.session.get("started_at")
            if started is None or time.time() - started > settings.SESSION_ABSOLUTE_SECONDS:
                logout(request)
        return self.get_response(request)


class PrivateByDefaultMiddleware:
    """Anonymous requests to anything not marked @public are redirected to sign-in; users who must change their password are sent to that form first."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if getattr(view_func, "is_public", False):
            return None
        if not request.user.is_authenticated:
            return HttpResponseRedirect("%s?%s" % (settings.LOGIN_URL, urlencode({"next": request.get_full_path()})))
        if request.user.must_change_password and not getattr(view_func, "allow_during_password_change", False):
            return HttpResponseRedirect(reverse("accounts:password"))
        if not getattr(view_func, "allow_during_mfa_enrolment", False) and not getattr(view_func, "allow_during_password_change", False):
            from clinixmr.accounts import mfa
            if mfa.needs_enrolment(request):                               # mandatory second factor not set up yet, or a recovery-code sign-in that must choose a new authenticator
                return HttpResponseRedirect(reverse("accounts:mfa_enrol"))
        return None


class SecurityHeadersMiddleware:
    """CSP without unsafe-inline, permissions policy, and no caching of signed-in pages."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Content-Security-Policy", settings.CONTENT_SECURITY_POLICY)
        response.setdefault("Permissions-Policy", settings.PERMISSIONS_POLICY)
        response.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if not request.path.startswith(settings.STATIC_URL):
            response["Cache-Control"] = "no-store"
            response["Pragma"] = "no-cache"
        return response


UPLOAD_PATH = re.compile(r"^/cases/[0-9a-f-]{36}/documents/upload/$")


class RequestSizeLimitMiddleware:
    """Refuse oversized request bodies BEFORE they are parsed (the CSRF check would otherwise parse a multipart body into temporary files first). Only the upload route may carry a
    large body, and it must declare a length. Per-file limits by type are enforced again while the file is streamed (documents.validation)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in ("POST", "PUT", "PATCH"):
            raw = request.META.get("CONTENT_LENGTH", "")
            try:
                length = int(raw) if raw != "" else None
            except ValueError:
                return HttpResponse("Bad request.", status=400, content_type="text/plain")
            if UPLOAD_PATH.match(request.path):
                if length is None:
                    return HttpResponse("A content length is required.", status=411, content_type="text/plain")
                limit = settings.MAX_UPLOAD_REQUEST_BYTES
            else:
                limit = settings.MAX_FORM_REQUEST_BYTES
            if length is not None and length > limit:
                return HttpResponse("The request is too large.", status=413, content_type="text/plain")
        return self.get_response(request)

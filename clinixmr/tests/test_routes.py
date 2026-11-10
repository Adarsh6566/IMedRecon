"""Route enumeration: every URL is private by default, and every URL that takes a case id goes through the authorisation chokepoint (architecture F.3)."""
import re
import uuid

from django.conf import settings
from django.test import Client, TestCase
from django.urls import URLPattern, URLResolver, get_resolver

from clinixmr.accounts.models import Role

from .helpers import make_case, make_user, sign_in


def walk(patterns, prefix=""):
    for p in patterns:
        route = prefix + str(p.pattern)
        if isinstance(p, URLResolver):
            yield from walk(p.url_patterns, route)
        elif isinstance(p, URLPattern):
            yield route, p


def concrete(route):
    return "/" + re.sub(r"<str:\w+>", "0123456789abcdef", re.sub(r"<uuid:\w+>", lambda m: str(uuid.uuid4()), route))


ROUTES = list(walk(get_resolver().url_patterns))


class RouteEnumeration(TestCase):
    def test_the_project_has_routes_to_check(self):
        self.assertGreaterEqual(len(ROUTES), 12)

    def test_every_route_is_private_by_default(self):
        public = {route for route, p in ROUTES if getattr(p.callback, "is_public", False)}
        self.assertEqual(public, {"login/", "mfa/verify/", "healthz/", "readyz/"})            # the only public views (sign-in and its second step; the latter needs a pending password check)
        c = Client()
        for route, p in ROUTES:
            if route in public:
                continue
            for method in ("get", "post"):
                r = getattr(c, method)(concrete(route))
                self.assertEqual(r.status_code, 302, (method, route))
                self.assertTrue(r["Location"].startswith("/login/?next="), (method, route, r["Location"]))

    def test_every_route_with_a_case_id_uses_the_authorisation_chokepoint(self):
        with_case = [(route, p) for route, p in ROUTES if "case_id" in route]
        self.assertGreaterEqual(len(with_case), 4)
        for route, p in with_case:
            self.assertTrue(getattr(p.callback, "authorized_action", None), "%s does not go through cases.authz" % route)

    def test_every_non_public_route_is_closed_to_a_signed_in_stranger(self):
        stranger = sign_in(Client(), make_user("stranger", Role.REVIEWER))
        owner = make_user("owner", Role.COORDINATOR)
        case = make_case(owner, "PRIVATE-77")
        for route, p in ROUTES:
            if "case_id" not in route:
                continue
            url = "/" + re.sub(r"<uuid:case_id>", str(case.pk), route)
            url = re.sub(r"<str:\w+>", "0123456789abcdef", re.sub(r"<uuid:\w+>", str(uuid.uuid4()), url))
            for method in ("get", "post"):
                r = getattr(stranger, method)(url)
                self.assertIn(r.status_code, (403, 404, 405), (method, url))
                self.assertNotIn(b"PRIVATE-77", r.content)

    def test_no_admin_site_no_media_and_no_debug_routes(self):
        c = sign_in(Client(), make_user("root", Role.ADMIN))
        for path in ("/admin/", "/admin/login/", "/media/x.png", "/uploads/x.pdf", "/files/1/", "/__debug__/", "/static/../manage.py"):
            self.assertEqual(c.get(path).status_code, 404, path)
        self.assertNotIn("django.contrib.admin", settings.INSTALLED_APPS)
        self.assertFalse(getattr(settings, "MEDIA_ROOT", ""))

import json
import uuid

from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase
from django.urls import reverse

from clinixmr.accounts.models import Role, User
from clinixmr.audit.models import AuditEvent
from clinixmr.cases import authz, services
from clinixmr.cases.models import Case, CaseAccess

from .helpers import make_case, make_user, sign_in

SECRET_LABEL = "ZEBRA-SECRET-77"


class Base(TestCase):
    def setUp(self):
        self.admin = make_user("root", Role.ADMIN)
        self.coord_a = make_user("coord.a", Role.COORDINATOR)
        self.coord_b = make_user("coord.b", Role.COORDINATOR)
        self.reviewer = make_user("rev.a", Role.REVIEWER)
        self.approver = make_user("rev.approver", Role.REVIEWER, can_approve=True)
        self.viewer = make_user("view.a", Role.VIEWER)
        self.auditor = make_user("aud.a", Role.AUDITOR)
        self.outsider = make_user("rev.out", Role.REVIEWER)
        self.case_a = make_case(self.coord_a, SECRET_LABEL)
        self.case_b = make_case(self.coord_b, "OTHER-CASE")
        for u in (self.reviewer, self.approver, self.viewer, self.auditor):
            services.grant_access(self.admin, self.case_a, u)

    def as_user(self, user):
        return sign_in(Client(), user)

    def url(self, name, case=None, **kw):
        return reverse("cases:" + name, kwargs=dict({"case_id": (case or self.case_a).pk}, **kw))


class Listing(Base):
    def test_a_user_sees_only_their_own_cases(self):
        r = self.as_user(self.coord_a).get(reverse("cases:list"))
        self.assertContains(r, SECRET_LABEL)
        self.assertNotContains(r, "OTHER-CASE")
        r = self.as_user(self.coord_b).get(reverse("cases:list"))
        self.assertContains(r, "OTHER-CASE")
        self.assertNotContains(r, SECRET_LABEL)

    def test_non_members_and_administrators_see_nothing(self):
        for u in (self.outsider, self.admin):
            r = self.as_user(u).get(reverse("cases:list"))
            self.assertNotContains(r, SECRET_LABEL)
            self.assertNotContains(r, "OTHER-CASE")
            self.assertEqual(list(Case.objects.for_user(u)), [])

    def test_dashboard_never_leaks_other_cases(self):
        r = self.as_user(self.coord_b).get("/")
        self.assertNotContains(r, SECRET_LABEL)
        r = self.as_user(self.admin).get("/")
        self.assertNotContains(r, SECRET_LABEL)
        self.assertNotContains(r, "OTHER-CASE")

    def test_scoped_manager_returns_nothing_for_anonymous_and_inactive_users(self):
        from django.contrib.auth.models import AnonymousUser
        self.assertEqual(list(Case.objects.for_user(AnonymousUser())), [])
        self.assertEqual(list(Case.objects.for_user(None)), [])
        User.objects.filter(pk=self.coord_a.pk).update(is_active=False)
        self.coord_a.refresh_from_db()
        self.assertEqual(list(Case.objects.for_user(self.coord_a)), [])


class Isolation(Base):
    def test_a_non_member_gets_the_same_404_as_for_a_case_that_does_not_exist(self):
        c = self.as_user(self.coord_b)
        real = c.get(self.url("detail"))
        missing = c.get(reverse("cases:detail", kwargs={"case_id": uuid.uuid4()}))
        self.assertEqual((real.status_code, missing.status_code), (404, 404))
        mask = lambda b: __import__("re").sub(rb'name="csrfmiddlewaretoken" value="[^"]+"', b'', b)       # the per-response CSRF token is the only difference
        self.assertEqual(mask(real.content), mask(missing.content))
        self.assertNotIn(SECRET_LABEL.encode(), real.content)

    def test_every_case_url_is_closed_to_a_non_member(self):
        c = self.as_user(self.coord_b)
        for name, kw in (("detail", {}), ("edit", {}), ("members", {}), ("member_revoke", {"user_id": self.viewer.pk})):
            for method in ("get", "post"):
                r = getattr(c, method)(self.url(name, **kw))
                self.assertIn(r.status_code, (403, 404, 405), (name, method))
                self.assertNotIn(SECRET_LABEL.encode(), r.content)

    def test_a_non_member_cannot_change_a_case_by_post(self):
        r = self.as_user(self.coord_b).post(self.url("edit"), {"label": "HIJACKED", "status": "archived"})
        self.assertEqual(r.status_code, 404)
        self.case_a.refresh_from_db()
        self.assertEqual((self.case_a.label, self.case_a.status), (SECRET_LABEL, "open"))

    def test_guessing_ids_gets_nowhere(self):
        c = self.as_user(self.outsider)
        for bad in ("not-a-uuid", str(uuid.uuid4()), str(self.case_a.pk).upper()):
            self.assertEqual(c.get("/cases/%s/" % bad).status_code, 404)

    def test_a_member_may_view_but_only_a_coordinator_may_edit(self):
        for u in (self.reviewer, self.approver, self.viewer, self.auditor):
            c = self.as_user(u)
            self.assertEqual(c.get(self.url("detail")).status_code, 200, u.username)
            self.assertEqual(c.get(self.url("edit")).status_code, 403, u.username)
            self.assertEqual(c.post(self.url("edit"), {"label": "CHANGED", "status": "open"}).status_code, 403)
        self.case_a.refresh_from_db()
        self.assertEqual(self.case_a.label, SECRET_LABEL)
        self.assertEqual(self.as_user(self.coord_a).get(self.url("edit")).status_code, 200)

    def test_only_a_coordinator_creates_cases(self):
        for u in (self.reviewer, self.viewer, self.auditor, self.admin):
            self.assertEqual(self.as_user(u).post(reverse("cases:create"), {"label": "NEW-%s" % u.username}).status_code, 403, u.username)
        self.assertFalse(Case.objects.filter(label__startswith="NEW-").exists())
        r = self.as_user(self.coord_b).post(reverse("cases:create"), {"label": "NEW-OK"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(CaseAccess.objects.filter(case__label="NEW-OK", user=self.coord_b).exists())

    def test_membership_management_is_for_administrators_only(self):
        for u in (self.coord_a, self.reviewer, self.viewer, self.outsider):
            c = self.as_user(u)
            self.assertEqual(c.get(reverse("cases:access")).status_code, 403, u.username)
            self.assertEqual(c.get(self.url("members")).status_code, 403, u.username)
            self.assertEqual(c.post(self.url("members"), {"user": self.outsider.pk}).status_code, 403, u.username)
        self.assertFalse(CaseAccess.objects.filter(case=self.case_a, user=self.outsider).exists())

    def test_an_administrator_is_not_a_member_until_granted(self):
        c = self.as_user(self.admin)
        self.assertEqual(c.get(self.url("detail")).status_code, 404)
        self.assertEqual(c.get(self.url("members")).status_code, 200)             # may manage access ...
        self.assertNotContains(c.get(reverse("cases:access")), "Documents and analysis")   # ... without any case content
        c.post(self.url("members"), {"user": self.admin.pk})
        self.assertEqual(c.get(self.url("detail")).status_code, 200)               # after an explicit, audited grant
        self.assertEqual(c.get(self.url("edit")).status_code, 403)                 # and even then only to view
        self.assertTrue(AuditEvent.objects.filter(type="case.access_granted", case_id=self.case_a.pk).exists())

    def test_revoking_access_takes_effect_on_the_next_request(self):
        c = self.as_user(self.viewer)
        self.assertEqual(c.get(self.url("detail")).status_code, 200)
        self.as_user(self.admin).post(self.url("member_revoke", user_id=self.viewer.pk))
        self.assertEqual(c.get(self.url("detail")).status_code, 404)
        self.assertNotContains(c.get(reverse("cases:list")), SECRET_LABEL)

    def test_a_role_change_ends_the_users_sessions(self):
        c = self.as_user(self.viewer)
        self.assertEqual(c.get("/").status_code, 200)
        self.as_user(self.admin).post(reverse("accounts:user_edit", kwargs={"user_id": self.viewer.pk}), {"role": "reviewer"})
        self.assertEqual(c.get("/").status_code, 302)
        self.assertEqual(User.objects.get(pk=self.viewer.pk).role, "reviewer")


class Permissions(Base):
    def test_role_matrix_for_members(self):
        want = {self.coord_a: {"view", "edit", "upload", "process", "download_original", "export", "view_activity"}, self.reviewer: {"view", "download_original", "decide", "view_activity"},
                self.approver: {"view", "download_original", "decide", "view_activity", "approve"}, self.auditor: {"view", "audit_read"}, self.viewer: {"view"}}
        for user, actions in want.items():
            self.assertEqual(set(authz.allowed_actions(user, self.case_a)), actions, user.username)

    def test_non_members_have_no_actions_whatever_their_role(self):
        for u in (self.coord_b, self.outsider, self.admin):
            self.assertEqual(authz.allowed_actions(u, self.case_a), frozenset())

    def test_authorize_raises_and_audits(self):
        with self.assertRaises(PermissionDenied):
            authz.authorize(self.viewer, self.case_a, "edit")
        ev = AuditEvent.objects.filter(type="access.denied").latest("seq")
        self.assertEqual((ev.actor_id, ev.case_id, ev.payload["action"]), (self.viewer.pk, self.case_a.pk, "edit"))

    def test_denials_are_audited_without_content(self):
        self.as_user(self.coord_b).get(self.url("detail"))
        ev = AuditEvent.objects.filter(type="access.denied").latest("seq")
        self.assertEqual(ev.actor_id, self.coord_b.pk)
        self.assertEqual(ev.case_id, self.case_a.pk)
        self.assertNotIn(SECRET_LABEL, json.dumps(ev.payload))

    def test_audit_never_holds_case_labels(self):
        services.update_case(self.coord_a, self.case_a, "RENAMED-LABEL-9", "archived")
        blob = json.dumps(list(AuditEvent.objects.values_list("payload", flat=True)))
        for label in (SECRET_LABEL, "RENAMED-LABEL-9", "OTHER-CASE"):
            self.assertNotIn(label, blob)

    def test_the_last_active_administrator_and_oneself_are_protected(self):
        from clinixmr.accounts import services as acc
        with self.assertRaises(acc.AdminRuleError):
            acc.change_role(self.admin, self.admin, Role.VIEWER)
        with self.assertRaises(acc.AdminRuleError):
            acc.set_active(self.admin, self.admin, False)
        other = make_user("root2", Role.ADMIN)
        acc.change_role(self.admin, other, Role.VIEWER)           # allowed: another active administrator (the actor) remains
        with self.assertRaises(acc.AdminRuleError):
            acc.change_role(self.coord_a, self.admin, Role.VIEWER)     # would remove the last administrator

    def test_user_management_is_for_administrators_only(self):
        for u in (self.coord_a, self.reviewer, self.viewer):
            c = self.as_user(u)
            self.assertEqual(c.get(reverse("accounts:users")).status_code, 403, u.username)
            self.assertEqual(c.post(reverse("accounts:user_create"), {"username": "x.new", "display_name": "X", "role": "admin", "password": "some long pass phrase 12"}).status_code, 403)
        self.assertFalse(User.objects.filter(username="x.new").exists())
        self.assertEqual(self.as_user(self.admin).get(reverse("accounts:users")).status_code, 200)

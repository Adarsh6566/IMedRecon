"""The Day 2 interface: the dashboard shows what needs attention, every case page carries the same navigation (and only the tabs the role may open), the findings list can be
filtered by review state without changing the counts, and nothing relies on inline styles (the CSP forbids them). Synthetic data only."""
import re

from django.test import override_settings
from django.urls import reverse

from .test_review import ReviewBase


class Shown(ReviewBase):
    """A finding that is listed by default (not a routine omission) and rests on documents only."""

    def setUp(self):
        super().setUp()
        from clinixmr.processing import review
        from clinixmr.processing.models import Finding
        self.shown = next(f for f in Finding.objects.filter(run=self.run_, routine=False).order_by("group", "title") if not review.is_asr_derived(f.payload))


class Dashboard(Shown):
    def test_the_dashboard_counts_what_waits_for_review_and_names_the_next_step(self):
        page = self.client_coord.get(reverse("web:dashboard")).content.decode()
        self.assertIn("Findings waiting for review", page)
        self.assertIn(self.case.label, page)
        self.assertIn("waiting for a reviewer", page)
        self.assertIn("experimental speech recognition", page)

    def test_a_decision_lowers_the_count(self):
        self.decide(self.shown, action="confirm")
        from clinixmr.web.summary import case_summary
        before = case_summary(self.case)
        self.assertEqual(before["reviewed"], 1)
        self.assertEqual(before["to_review"] + before["reviewed"], before["findings"])

    def test_an_administrator_still_sees_no_case_content(self):
        from django.test import Client
        from .helpers import sign_in
        page = sign_in(Client(), self.admin).get(reverse("web:dashboard")).content.decode()
        self.assertNotIn(self.case.label, page)


class CaseNavigation(ReviewBase):
    PAGES = ("cases:detail", "documents:list", "processing:status", "processing:findings", "cases:activity")

    def test_every_case_page_has_the_breadcrumb_and_tabs_with_the_current_one_marked(self):
        for name in self.PAGES:
            r = self.client_coord.get(reverse(name, kwargs={"case_id": self.case.pk}))
            self.assertEqual(r.status_code, 200, name)
            page = r.content.decode()
            self.assertIn('aria-label="Case sections"', page, name)
            self.assertEqual(page.count('aria-current="page"'), 1, name)

    def test_a_finding_page_marks_findings_as_current(self):
        page = self.client_rev.get(self.url(self.plain)).content.decode()
        self.assertRegex(page, r'processing/findings/?"[^>]*aria-current="page"|aria-current="page">Findings|href="[^"]*findings[^"]*" aria-current="page"')

    def test_the_activity_tab_is_offered_only_to_roles_that_may_open_it(self):
        from django.test import Client
        from .helpers import sign_in
        self.assertIn(">Activity</a>", self.client_rev.get(reverse("cases:detail", kwargs={"case_id": self.case.pk})).content.decode())
        for u in (self.viewer,) if hasattr(self, "viewer") else ():
            page = sign_in(Client(), u).get(reverse("cases:detail", kwargs={"case_id": self.case.pk})).content.decode()
            self.assertNotIn(">Activity</a>", page)


class FindingFilter(Shown):
    def listing(self, query=""):
        return self.client_rev.get(reverse("processing:findings", kwargs={"case_id": self.case.pk}) + query).content.decode()

    def test_the_filter_splits_open_from_reviewed_and_leaves_the_queue_count_alone(self):
        self.decide(self.shown, action="confirm")
        everything, open_, done = self.listing(), self.listing("?review=open"), self.listing("?review=reviewed")
        self.assertIn(self.shown.title, everything)
        self.assertNotIn(self.shown.title, open_)
        self.assertIn(self.shown.title, done)
        q = lambda p: re.search(r"Review queue: <strong>(\d+)</strong>", p).group(1)       # noqa: E731
        self.assertEqual(q(everything), q(open_))
        self.assertEqual(q(everything), q(done))

    def test_an_unknown_filter_value_is_ignored(self):
        self.assertEqual(self.listing("?review=nonsense").count("<tr"), self.listing().count("<tr"))


class UploadPageTellsTheTruthAboutAudio(ReviewBase):
    def page(self):
        return self.client_coord.get(reverse("documents:list", kwargs={"case_id": self.case.pk})).content.decode()

    @override_settings(ASR_MODE="off")
    def test_with_speech_off_the_page_says_audio_is_not_read(self):
        self.assertIn("Audio is not read in this deployment", self.page())

    @override_settings(ASR_MODE="experimental")
    def test_with_speech_on_the_page_says_it_is_experimental(self):
        self.assertIn("experimental speech recognition", self.page())
        self.assertNotIn("Audio is not read", self.page())


class NoInlineStyles(ReviewBase):
    def test_no_page_uses_a_style_attribute_or_inline_style_element(self):
        for name in CaseNavigation.PAGES + ("web:dashboard",):
            kw = {} if name == "web:dashboard" else {"case_id": self.case.pk}
            page = self.client_coord.get(reverse(name, kwargs=kw)).content.decode()
            self.assertNotRegex(page, r"<[^>]+\sstyle=", name)
            self.assertNotIn("<style", page, name)

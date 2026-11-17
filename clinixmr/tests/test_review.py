"""Human review of findings and the case activity history: who may decide, what a decision must contain, that nothing decides on its own, that decisions are append-only and bound to the
machine answer they were made against, and that speech-derived findings stay visibly experimental and need an explicit acknowledgement to confirm. Synthetic data only."""
import io
import wave

from django.db import IntegrityError, connection, transaction
from django.db.utils import DatabaseError
from django.test import Client
from django.urls import reverse

from clinixmr.audit import services as audit
from clinixmr.audit.models import AuditEvent
from clinixmr.clinical.testing import sha_of
from clinixmr.processing import review
from clinixmr.processing.models import AnalysisRun, Finding, ImmutableError, ReviewDecision

from .helpers import make_user, sign_in
from .test_processing import Base, engines_for_fixtures, fixture


def wav(frames):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(bytes(2 * frames))
    return buf.getvalue()


DICT1 = [("Start tablet metformin 500 milligram twice a day after food for thirty days. Start amlodipine 5 milligram once daily.", 0.9)]
DICT2 = [("Increase metformin to one thousand milligram twice a day. Stop amlodipine. Continue omeprazole twenty milligram once daily.", 0.9)]


class ReviewBase(Base):
    """A case with two prescriptions and two dictations, analysed once: it has findings that rest on documents only and findings that rest on speech."""

    def setUp(self):
        super().setUp()
        a1, a2 = wav(800), wav(1600)
        self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        self.upload("say1.wav", a1, "E1", "2025-01-06")
        self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        self.upload("say2.wav", a2, "E2", "2025-04-07")
        self.work(engines_for_fixtures(dictations={sha_of(a1): DICT1, sha_of(a2): DICT2}))
        self.run_ = AnalysisRun.objects.get()
        self.client_rev = sign_in(Client(), self.reviewer)
        every = list(Finding.objects.filter(run=self.run_).order_by("group", "title"))
        speech = [f for f in every if review.is_asr_derived(f.payload)]
        plain = [f for f in every if not review.is_asr_derived(f.payload) and not review.status_sensitive(f.payload, f.kind)]
        # the findings this case is built to have: a status change that rests on speech ("Stop amlodipine"), a strength change that rests on speech and a document-only finding
        self.speech_status = next(f for f in speech if f.kind == "status_transition")
        self.speech = next(f for f in speech if f.kind == "value_change")
        self.plain = plain[0]
        self.plain_status = next(f for f in every if not review.is_asr_derived(f.payload) and f.kind == "insufficient_evidence")
        assert self.speech_status.payload.get("field") == "status"

    def url(self, finding, name="finding"):
        return reverse("processing:%s" % name, kwargs={"case_id": self.case.pk, "key": finding.key})

    def decide(self, finding, client=None, **post):
        return (client or self.client_rev).post(self.url(finding, "decide"), post)


class WhoMayDecide(ReviewBase):
    def test_a_reviewer_can_confirm_and_the_machine_result_is_untouched(self):
        before = (self.plain.payload, self.plain.fingerprint, Finding.objects.filter(run=self.run_).count())
        r = self.decide(self.plain, action="confirm")
        self.assertEqual(r.status_code, 302, r.content[:300])
        d = ReviewDecision.objects.get()
        self.assertEqual((d.case_id, d.run_id, d.finding_key, d.fingerprint, d.action, d.decided_by_id), (self.case.pk, self.run_.pk, self.plain.key, self.plain.fingerprint, "confirm", self.reviewer.pk))
        self.assertFalse(d.asr_derived)
        self.plain.refresh_from_db()
        self.assertEqual((self.plain.payload, self.plain.fingerprint, Finding.objects.filter(run=self.run_).count()), before)

    def test_other_roles_cannot_decide_and_non_members_cannot_see_the_finding(self):
        for user in (self.coord, self.viewer, self.auditor):
            r = self.decide(self.plain, client=sign_in(Client(), user), action="confirm")
            self.assertEqual(r.status_code, 403, user.username)
        outsider = sign_in(Client(), self.other)
        self.assertEqual(self.decide(self.plain, client=outsider, action="confirm").status_code, 404)
        self.assertEqual(Client().post(self.url(self.plain, "decide"), {"action": "confirm"}).status_code, 302)       # anonymous: sent to sign in
        self.assertEqual(ReviewDecision.objects.count(), 0)
        self.assertTrue(AuditEvent.objects.filter(type="access.denied", payload__action="decide").exists())

    def test_the_decision_form_is_only_offered_to_reviewers(self):
        self.assertContains(self.client_rev.get(self.url(self.plain)), "Record decision")
        for user in (self.coord, self.viewer, self.auditor):
            page = sign_in(Client(), user).get(self.url(self.plain))
            self.assertNotContains(page, "Record decision", msg_prefix=user.username)
            self.assertContains(page, "can read this finding but not decide it")

    def test_a_finding_of_an_older_run_or_another_key_cannot_be_decided(self):
        self.assertEqual(self.client_rev.post(reverse("processing:decide", kwargs={"case_id": self.case.pk, "key": "0" * 16}), {"action": "confirm"}).status_code, 404)
        self.assertEqual(self.client_rev.post(reverse("processing:decide", kwargs={"case_id": self.case.pk, "key": "a\x00b"}), {"action": "confirm"}).status_code, 404)
        self.assertEqual(ReviewDecision.objects.count(), 0)

    def test_no_get_request_decides_anything(self):
        self.assertEqual(self.client_rev.get(self.url(self.plain, "decide")).status_code, 405)


class WhatADecisionMustContain(ReviewBase):
    def refused(self, finding=None, **post):
        before = ReviewDecision.objects.count()
        r = self.decide(finding or self.plain, **post)
        self.assertEqual(r.status_code, 400, r.content[:200])
        self.assertEqual(ReviewDecision.objects.count(), before)
        return r.content.decode()

    def test_a_rejection_and_a_correction_need_a_reason(self):
        self.assertIn("rejection needs a reason", self.refused(action="reject", note="short"))
        self.assertIn("correction needs the corrected value", self.refused(action="correct", note="a sufficient reason"))
        self.assertIn("correction needs a reason", self.refused(action="correct", corrected_value="500mg", note="x"))

    def test_confirm_takes_no_value_and_unknown_actions_are_refused(self):
        self.assertIn("Confirm does not take a value", self.refused(action="confirm", corrected_value="500mg"))
        self.assertIn("must be one of", self.refused(action="approve"))
        self.assertIn("must be one of", self.refused())

    def test_too_long_input_is_refused(self):
        self.assertIn("too long", self.refused(action="reject", note="x" * 2001))
        self.assertIn("too long", self.refused(action="correct", corrected_value="v" * 301, note="a sufficient reason"))

    def test_a_status_correction_must_use_a_status_word(self):
        status = self.plain_status
        self.assertIn("status correction must be one of", self.refused(status, action="correct", corrected_value="maybe stopped", note="a sufficient reason"))
        self.assertIn("status correction must be one of", self.refused(self.speech_status, action="correct", corrected_value="750mg", note="a sufficient reason"))
        self.assertEqual(self.decide(status, action="correct", corrected_value="Stopped", note="the original page says stop").status_code, 302)
        self.assertEqual(ReviewDecision.objects.get().corrected_value, "Stopped")

    def test_a_valid_correction_and_rejection_are_stored_with_their_reasons(self):
        self.assertEqual(self.decide(self.plain, action="reject", note="the strength is not on the prescription").status_code, 302)
        self.assertEqual(self.decide(self.plain, action="correct", corrected_value="750mg", note="checked against the original page").status_code, 302)
        newest, older = review.history(self.case, self.plain.key)
        self.assertEqual((newest.action, newest.corrected_value, older.action), ("correct", "750mg", "reject"))
        self.assertEqual(newest.previous_id, older.pk)                                     # a changed mind follows the earlier decision; nothing is overwritten
        self.assertEqual(ReviewDecision.objects.count(), 2)

    def test_the_database_refuses_rows_that_break_the_rules_even_without_the_service(self):
        base = dict(case=self.case, run=self.run_, finding_key=self.plain.key, fingerprint=self.plain.fingerprint, machine_summary="x", decided_by=self.reviewer)
        for bad in (dict(action="correct", corrected_value="", note="a sufficient reason"), dict(action="reject", note="short"), dict(action="confirm", corrected_value="500mg"),
                    dict(action="approve"), dict(action="confirm", asr_derived=True, asr_acknowledged=False)):
            with self.assertRaises(IntegrityError, msg=str(bad)), transaction.atomic():
                ReviewDecision.objects.create(**dict(base, **bad))


class SpeechDerivedFindings(ReviewBase):
    def test_a_speech_finding_cannot_be_confirmed_without_the_acknowledgement(self):
        self.assertTrue(review.is_asr_derived(self.speech.payload))
        r = self.decide(self.speech, action="confirm")
        self.assertEqual(r.status_code, 400)
        self.assertIn("rests on speech recognition", r.content.decode())
        self.assertEqual(ReviewDecision.objects.count(), 0)

    def test_the_acknowledgement_is_stored_with_the_decision_and_audited(self):
        self.assertEqual(self.decide(self.speech, action="confirm", asr_checked="on").status_code, 302)
        d = ReviewDecision.objects.get()
        self.assertTrue(d.asr_derived and d.asr_acknowledged)
        ev = AuditEvent.objects.filter(type="review.decided").get()
        self.assertEqual((ev.payload["asr_derived"], ev.payload["asr_acknowledged"], ev.payload["action"], ev.payload["finding"]), (True, True, "confirm", self.speech.key))

    def test_a_reviewers_own_correction_or_rejection_does_not_need_the_acknowledgement(self):
        self.assertEqual(self.decide(self.speech, action="reject", note="the audio does not say that").status_code, 302)
        d = ReviewDecision.objects.get()
        self.assertEqual((d.asr_derived, d.asr_acknowledged), (True, False))

    def test_a_status_change_that_rests_on_speech_is_never_presented_as_definitive(self):
        f = self.speech_status
        self.assertEqual((f.kind, f.group), ("status_transition", "temporal_changes"))      # "Stop amlodipine" in the later dictation produced a machine status change
        page = self.client_rev.get(self.url(f)).content.decode()
        for needle in ("Speech recognition (experimental)", "this finding concerns a medication status", "do not treat the status shown, or its absence, as definitive", "not reviewed", "stop heard as"):
            self.assertIn(needle.lower(), page.lower(), needle)
        self.assertEqual(self.decide(f, action="confirm").status_code, 400)                  # confirming it needs the acknowledgement
        self.assertEqual(ReviewDecision.objects.count(), 0)
        self.assertEqual(self.decide(f, action="confirm", asr_checked="on").status_code, 302)
        self.assertTrue(ReviewDecision.objects.get().asr_acknowledged)

    def test_the_experimental_notice_and_the_status_limitation_are_always_shown(self):
        page = self.client_rev.get(self.url(self.speech)).content.decode()
        for needle in ("Speech recognition (experimental)", "stop heard as", "validated on synthetic audio only", "speech recognition, experimental", "listen to the audio", "I have listened to the audio"):
            self.assertIn(needle.lower(), page.lower(), needle)
        quiet = self.client_rev.get(self.url(self.plain)).content.decode()
        self.assertNotIn("Speech recognition (experimental)", quiet)
        self.assertNotIn("I have listened to the audio", quiet)

    def test_every_reader_of_the_case_sees_the_notice_not_only_reviewers(self):
        for user in (self.coord, self.viewer, self.auditor):
            page = sign_in(Client(), user).get(self.url(self.speech))
            self.assertContains(page, "Speech recognition (experimental)", msg_prefix=user.username)

    def test_the_findings_list_marks_speech_findings_and_counts_the_queue(self):
        page = self.client_rev.get(reverse("processing:findings", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("speech recognition, experimental: needs human review", page)
        self.assertIn("Review queue:", page)
        self.assertIn("rest on experimental speech recognition", page.replace("rests", "rest"))
        self.assertIn("not reviewed", page)

    def test_nothing_in_the_analysis_confirms_or_changes_a_status_by_itself(self):
        self.assertEqual(ReviewDecision.objects.count(), 0)                                # the full upload -> read -> analyse workflow created no decision at all
        statuses = [f for f in Finding.objects.filter(run=self.run_) if review.is_asr_derived(f.payload) and review.status_sensitive(f.payload, f.kind)]
        for f in statuses:
            page = self.client_rev.get(self.url(f)).content.decode()
            self.assertIn("not reviewed", page)
            self.assertIn("do not treat the status shown", page.lower())


class BoundToTheMachineAnswer(ReviewBase):
    def test_a_changed_machine_answer_supersedes_the_decision_but_keeps_it_visible(self):
        self.assertEqual(self.decide(self.plain, action="confirm").status_code, 302)
        run2 = AnalysisRun.objects.create(case=self.case, number=2, inputs_hash="f" * 64, pipeline=self.run_.pipeline, snapshot=self.run_.snapshot, finding_count=1)
        changed = Finding.objects.create(run=run2, case=self.case, key=self.plain.key, fingerprint="sha256:" + "1" * 64, group=self.plain.group, kind=self.plain.kind, title=self.plain.title,
                                         payload=dict(self.plain.payload, fingerprint="sha256:" + "1" * 64))
        st = review.states_for(self.case, [changed])[changed.key]
        self.assertEqual(st["state"], "superseded")
        page = self.client_rev.get(self.url(changed)).content.decode()
        self.assertIn("superseded", page)
        self.assertIn("machine answer changed since", page)
        self.assertEqual(len(review.history(self.case, changed.key)), 1)                    # the old decision stays in the history
        self.assertEqual(self.decide(changed, action="confirm").status_code, 302)           # and the reviewer can decide the new answer
        self.assertEqual(review.states_for(self.case, [changed])[changed.key]["state"], "confirmed")

    def test_decisions_belong_to_their_case_and_cannot_cross_cases(self):
        self.decide(self.plain, action="confirm")
        other_case_decisions = ReviewDecision.objects.filter(case=self.case_b)
        self.assertEqual(other_case_decisions.count(), 0)
        run_b = AnalysisRun.objects.create(case=self.case_b, number=1, inputs_hash="e" * 64, pipeline={}, snapshot={}, finding_count=0)
        with self.assertRaises(DatabaseError), transaction.atomic():                       # a decision names a run of its own case only (database trigger)
            ReviewDecision.objects.create(case=self.case, run=run_b, finding_key="k", fingerprint="f", action="confirm", machine_summary="x", decided_by=self.reviewer)


class AppendOnly(ReviewBase):
    def test_a_decision_cannot_be_edited_or_deleted_by_the_application(self):
        self.decide(self.plain, action="confirm")
        d = ReviewDecision.objects.get()
        d.note = "changed"
        with self.assertRaises(ImmutableError):
            d.save()
        with self.assertRaises(ImmutableError):
            d.delete()
        with self.assertRaises(ImmutableError):
            ReviewDecision.objects.filter(pk=d.pk).update(action="reject")
        with self.assertRaises(ImmutableError):
            ReviewDecision.objects.filter(pk=d.pk).delete()

    def test_the_database_refuses_raw_updates_and_deletes(self):
        self.decide(self.plain, action="confirm")
        for sql in ("UPDATE processing_reviewdecision SET note = 'x'", "DELETE FROM processing_reviewdecision"):
            with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
                cur.execute(sql)
        self.assertEqual(ReviewDecision.objects.count(), 1)

    def test_the_audit_event_carries_identifiers_only(self):
        self.decide(self.plain, action="reject", note="a private free-text reason that must not reach the audit trail")
        ev = AuditEvent.objects.filter(type="review.decided").get()
        self.assertEqual(ev.actor_id, self.reviewer.pk)
        self.assertEqual(ev.case_id, self.case.pk)
        blob = str(ev.payload)
        self.assertNotIn("private free-text", blob)
        self.assertEqual(set(ev.payload) & audit.FORBIDDEN_PAYLOAD_KEYS, set())
        self.assertTrue(audit.verify_chain())


class ActivityHistory(ReviewBase):
    def url_activity(self, case=None):
        return reverse("cases:activity", kwargs={"case_id": (case or self.case).pk})

    def test_reviewers_and_coordinators_see_the_history_and_others_do_not(self):
        self.decide(self.plain, action="confirm")
        for user in (self.reviewer, self.coord):
            r = sign_in(Client(), user).get(self.url_activity())
            self.assertEqual(r.status_code, 200, user.username)
        for user in (self.viewer, self.auditor):
            self.assertEqual(sign_in(Client(), user).get(self.url_activity()).status_code, 403, user.username)
        self.assertEqual(sign_in(Client(), self.other).get(self.url_activity()).status_code, 404)
        self.assertEqual(Client().get(self.url_activity()).status_code, 302)

    def test_the_history_shows_who_did_what_without_content(self):
        self.decide(self.plain, action="reject", note="a private free-text reason that must not appear")
        page = self.client_rev.get(self.url_activity()).content.decode()
        for needle in ("Reviewer decision recorded", "File uploaded", "File read", "Analysis run created", self.reviewer.display_name, self.coord.display_name):
            self.assertIn(needle, page, needle)
        for secret in ("rx1.png", "say1.wav", "a private free-text reason", "metformin"):
            self.assertNotIn(secret, page, secret)

    def test_the_history_is_limited_to_this_case(self):
        page = self.client_rev.get(self.url_activity()).content.decode()
        self.assertNotIn("PROC-OTHER", page)
        self.assertEqual(AuditEvent.objects.filter(case_id=self.case_b.pk, type="review.decided").count(), 0)

    def test_the_case_page_links_to_the_history_only_when_allowed(self):
        detail = reverse("cases:detail", kwargs={"case_id": self.case.pk})
        self.assertContains(self.client_rev.get(detail), "Activity history")
        self.assertNotContains(sign_in(Client(), self.viewer).get(detail), "Activity history")

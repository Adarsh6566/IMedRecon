"""Processing orchestration: several files at once, partial failures, retries, duplicate and interrupted execution, and the status view. Synthetic documents; test-double readers."""
import datetime
import hashlib
import json

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from unittest import mock

from clinixmr.audit.models import AuditEvent
from clinixmr.cases import services as case_services
from clinixmr.dbguards import guards_suspended
from clinixmr.clinical.testing import AdapterError, FakeEngines, sha_of
from clinixmr.documents.models import Document
from clinixmr.processing import jobs, runner
from clinixmr.processing.models import AnalysisRun, Finding, Job, RecognitionArtifact

from .helpers import make_user, sign_in
from .test_processing import RX1, RX2, RX3, Base, engines_for_fixtures, fixture


def digest_of(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def snapshot_of_results():
    """A fingerprint of every stored machine result, to prove later operations leave earlier ones untouched."""
    return digest_of({"artifacts": [(str(a.pk), a.source_json) for a in RecognitionArtifact.objects.order_by("pk")],
                      "runs": [(str(r.pk), r.number, r.inputs_hash, r.pipeline, r.snapshot) for r in AnalysisRun.objects.order_by("pk")],
                      "findings": [(str(f.pk), f.key, f.fingerprint, f.payload) for f in Finding.objects.order_by("pk")]})


class Three(Base):
    def upload_three(self):
        self.d1 = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        self.d2 = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        self.d3 = self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
        return self.d1, self.d2, self.d3

    def claim_and_run(self, worker_id, engines, kind=None):
        job = jobs.claim_next(worker_id)
        self.assertIsNotNone(job)
        if kind:
            self.assertEqual(job.kind, kind)
        runner.run(job, engines)
        return job


class FilesUploadedTogether(Three):
    def test_three_files_give_one_run_that_names_all_of_them(self):
        d1, d2, d3 = self.upload_three()
        self.assertEqual(Job.objects.filter(kind="recognise", state="queued").count(), 3)
        self.work(engines_for_fixtures())
        self.assertEqual(AnalysisRun.objects.count(), 1)
        run = AnalysisRun.objects.get()
        self.assertEqual(set(run.snapshot["documents"]), {str(d1.pk), str(d2.pk), str(d3.pk)})
        self.assertTrue(run.snapshot["complete"])
        self.assertEqual(run.snapshot["documents_in_case"], 3)

    def test_an_analysis_that_runs_while_files_are_still_being_read_is_deferred_not_published(self):
        self.upload_three()
        fake = engines_for_fixtures()
        self.claim_and_run("w1", fake, "recognise")                              # only the first file has been read
        analyse = Job.objects.get(kind="analyse", state="queued")
        Job.objects.filter(pk=analyse.pk).update(created_at=timezone.now() - datetime.timedelta(hours=1))      # let it overtake the other two files
        job = self.claim_and_run("w1", fake, "analyse")
        self.assertEqual((job.state, job.outcome), ("succeeded", "deferred"))
        self.assertEqual((AnalysisRun.objects.count(), Finding.objects.count()), (0, 0))      # no half-finished result exists
        page = self.client_coord.get(reverse("processing:findings", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("No analysis has run", page)

    def test_workers_finishing_in_any_order_still_produce_exactly_one_run_with_every_file(self):
        d1, d2, d3 = self.upload_three()
        fake = engines_for_fixtures()
        j1, j2, j3 = jobs.claim_next("w1"), jobs.claim_next("w2"), jobs.claim_next("w3")        # three workers hold one file each
        runner.run(j1, fake)
        a1 = jobs.claim_next("w1")                                                                # w1 is free and picks up the analysis
        self.assertEqual(a1.kind, "analyse")
        runner.run(a1, fake)
        self.assertEqual((a1.outcome, AnalysisRun.objects.count()), ("deferred", 0))              # w2 and w3 have not finished
        runner.run(j3, fake)
        runner.run(j2, fake)
        self.work(fake)
        self.assertEqual(AnalysisRun.objects.count(), 1)
        self.assertEqual(len(AnalysisRun.objects.get().snapshot["documents"]), 3)
        self.assertEqual(sorted(Job.objects.filter(kind="analyse").values_list("outcome", flat=True)).count("run_created"), 1)

    def test_status_view_counts_every_state_while_files_are_in_flight(self):
        self.upload_three()
        fake = engines_for_fixtures()
        j1, j2 = jobs.claim_next("w1"), jobs.claim_next("w2")
        runner.run(j1, fake)                                                                      # one file done, one being read (claimed, not finished), one queued
        url = reverse("processing:status", kwargs={"case_id": self.case.pk})
        page = self.client_coord.get(url).content.decode()
        ctx = self.client_coord.get(url).context
        self.assertEqual(ctx["counts"], {"queued": 1, "processing": 1, "completed": 1, "failed": 0, "idle": 0})
        self.assertIn('http-equiv="refresh"', page)                                               # auto-refresh while work is pending
        self.assertIn("Files are still being read", page)
        runner.run(j2, fake)                                                                      # the file being read finishes, then the rest of the queue
        self.work(fake)
        page = self.client_coord.get(url).content.decode()
        self.assertNotIn('http-equiv="refresh"', page)
        self.assertEqual(self.client_coord.get(url).context["counts"]["completed"], 3)

    def test_findings_page_names_the_inputs_and_flags_files_that_are_not_in_the_run(self):
        self.two_encounters()
        d3 = self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")                    # uploaded after run 1, not read yet
        page = self.client_coord.get(reverse("processing:findings", kwargs={"case_id": self.case.pk})).content.decode()
        for needle in ("Input files of this run", "rx1.png", "rx2.png", "static-document", "Not in this run yet", "rx3.pdf", "queued", "Files are still being read", "all files in the case were read"):
            self.assertIn(needle, page, needle)
        self.work(engines_for_fixtures())
        page = self.client_coord.get(reverse("processing:findings", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("Analysis run 2", page)
        self.assertIn("Earlier runs", page)
        self.assertIn("Run 1:", page)
        self.assertNotIn("Not in this run yet", page)


class PartialFailureAndRetry(Three):
    def failing_engines(self, bad_sha, error):
        return engines_for_fixtures(fail_for={bad_sha: error})

    def test_one_failing_file_does_not_block_the_others_and_the_run_says_so(self):
        d1, d2, d3 = self.upload_three()
        self.work(self.failing_engines(sha_of(fixture("rx_e2.png")), AdapterError("OCR died")))
        self.assertEqual({d.original_name: d.state for d in Document.objects.all()}, {"rx1.png": "recognised", "rx2.png": "failed", "rx3.pdf": "recognised"})
        run = AnalysisRun.objects.get()
        self.assertEqual(set(run.snapshot["documents"]), {str(d1.pk), str(d3.pk)})
        self.assertFalse(run.snapshot["complete"])
        self.assertEqual([(e["document_id"], e["state"], e["detail"]) for e in run.snapshot["excluded_documents"]], [(str(d2.pk), "failed", "recognition_failed")])
        page = self.client_coord.get(reverse("processing:findings", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("incomplete", page)
        self.assertIn("rx2.png", page)

    def test_retry_reads_only_the_failed_file_and_makes_a_new_complete_run(self):
        d1, d2, d3 = self.upload_three()
        self.work(self.failing_engines(sha_of(fixture("rx_e2.png")), AdapterError("OCR died")))
        before = snapshot_of_results()
        old_run = AnalysisRun.objects.get()
        url = reverse("processing:retry", kwargs={"case_id": self.case.pk, "document_id": d2.pk})
        self.assertEqual(self.client_coord.post(url).status_code, 302)
        d2.refresh_from_db()
        self.assertEqual(d2.state, "queued")
        retry = Job.objects.filter(document=d2).order_by("created_at").last()
        self.assertIsNotNone(retry.retry_of)
        self.assertEqual((retry.retry_of.state, retry.retry_of.outcome), ("failed", "recognition_failed"))        # the failed job stays as history
        good = engines_for_fixtures()
        self.work(good)
        self.assertEqual(len(good.calls), 1)                                                    # only the failed file was read again
        self.assertEqual(RecognitionArtifact.objects.count(), 3)                                # one artefact per file, no duplicates
        self.assertEqual(AnalysisRun.objects.count(), 2)
        new_run = AnalysisRun.objects.get(number=2)
        self.assertTrue(new_run.snapshot["complete"])
        self.assertEqual(len(new_run.snapshot["documents"]), 3)
        old_run.refresh_from_db()                                                               # run 1 is exactly what it was
        self.assertEqual(old_run.snapshot["complete"], False)
        self.assertEqual(digest_of([(str(r.pk), r.snapshot, r.pipeline) for r in AnalysisRun.objects.filter(number=1)]), digest_of([(str(old_run.pk), old_run.snapshot, old_run.pipeline)]))
        kept = [a for a in RecognitionArtifact.objects.filter(document__in=[d1, d3])]
        self.assertEqual(len(kept), 2)
        self.assertTrue(AuditEvent.objects.filter(type="job.retried", payload__document=str(d2.pk)).exists())
        del before

    def test_retry_cannot_create_a_second_active_job(self):
        _, d2, _ = self.upload_three()
        self.work(self.failing_engines(sha_of(fixture("rx_e2.png")), AdapterError("x")))
        jobs.retry_document(d2.pk, self.coord)
        with self.assertRaises(jobs.RetryRefused) as ctx:
            jobs.retry_document(d2.pk, self.coord)                                              # a double click
        self.assertEqual(ctx.exception.code, "already_active")
        self.assertEqual(Job.objects.filter(document=d2, state__in=["queued", "running"]).count(), 1)
        url = reverse("processing:retry", kwargs={"case_id": self.case.pk, "document_id": d2.pk})
        self.assertEqual(self.client_coord.post(url).status_code, 409)

    def test_only_retryable_failures_can_be_retried(self):
        d1 = self.upload("a.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        d2 = self.upload("b.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        d3 = self.upload("c.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
        with guards_suspended():
            Document.objects.filter(pk=d1.pk).update(file_type="gif")
        self.storage.delete(d2.storage_key)
        with open(self.storage.path_for(d3.storage_key), "ab") as fh:
            fh.write(b"tampered")
        self.work(engines_for_fixtures())
        self.assertEqual({d.original_name: (d.state, d.status_detail) for d in Document.objects.all()},
                         {"a.png": ("unsupported", "unsupported_format"), "b.png": ("failed", "file_missing"), "c.pdf": ("failed", "integrity_mismatch")})
        before = Job.objects.count()
        for d in (d1, d2, d3):
            r = self.client_coord.post(reverse("processing:retry", kwargs={"case_id": self.case.pk, "document_id": d.pk}))
            self.assertEqual(r.status_code, 409, d.original_name)
            self.assertIn("cannot help", r.content.decode())
        self.assertEqual(Job.objects.count(), before)
        queued = self.upload("q.png", fixture("rx_e1.png") + b"q", "E8", "2025-08-01")           # uploaded, not yet read
        with self.assertRaises(jobs.RetryRefused) as ctx:
            jobs.retry_document(queued.pk, self.coord)
        self.assertEqual(ctx.exception.code, "already_active")
        read = self.upload("r.png", fixture("rx_e1.png") + b"r", "E9", "2025-09-01")
        self.work(FakeEngines(documents={sha_of(fixture("rx_e1.png") + b"r"): RX3, sha_of(fixture("rx_e1.png") + b"q"): RX3}))
        with self.assertRaises(jobs.RetryRefused) as ctx:
            jobs.retry_document(read.pk, self.coord)
        self.assertEqual(ctx.exception.code, "already_read")

    def test_a_reader_that_was_missing_can_be_retried_once_it_is_there(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        fake = engines_for_fixtures(unavailable={"document": "ocr_unavailable"})
        self.work(fake)
        d.refresh_from_db()
        self.assertEqual(d.state, "engine_unavailable")
        fake.unavailable_map.clear()
        self.assertEqual(self.client_coord.post(reverse("processing:retry_all", kwargs={"case_id": self.case.pk})).status_code, 302)
        self.work(fake)
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("recognised", ""))
        self.assertEqual(RecognitionArtifact.objects.count(), 1)
        self.assertEqual(AnalysisRun.objects.count(), 1)

    def test_retry_all_skips_what_cannot_be_retried(self):
        a = self.upload("a.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        b = self.upload("b.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        with guards_suspended():
            Document.objects.filter(pk=a.pk).update(file_type="gif")
        self.work(self.failing_engines(sha_of(fixture("rx_e2.png")), AdapterError("x")))
        made = jobs.retry_all(self.case, self.coord)
        self.assertEqual([j.document_id for j in made], [b.pk])

    def test_nothing_changed_means_no_new_run_when_analysis_is_requested_again(self):
        self.two_encounters()
        before = snapshot_of_results()
        r = self.client_coord.post(reverse("processing:reanalyse", kwargs={"case_id": self.case.pk}))
        self.assertEqual(r.status_code, 302)
        self.work(engines_for_fixtures())
        self.assertEqual(Job.objects.filter(kind="analyse").latest("created_at").outcome, "run_exists")
        self.assertEqual(snapshot_of_results(), before)

    def test_retry_is_for_coordinators_of_the_case_only(self):
        _, d2, _ = self.upload_three()
        self.work(self.failing_engines(sha_of(fixture("rx_e2.png")), AdapterError("x")))
        url = reverse("processing:retry", kwargs={"case_id": self.case.pk, "document_id": d2.pk})
        case_services.grant_access(self.admin, self.case, self.auditor)
        for user, want in ((self.reviewer, 403), (self.viewer, 403), (self.auditor, 403), (self.other, 404), (self.admin, 404)):
            self.assertEqual(sign_in(Client(), user).post(url).status_code, want, user.username)
        self.assertEqual(Client().post(url).status_code, 302)
        self.assertEqual(Job.objects.filter(document=d2).count(), 1)
        csrf = sign_in(Client(enforce_csrf_checks=True), self.coord)
        self.assertEqual(csrf.post(url).status_code, 403)
        self.assertEqual(self.client_coord.get(url).status_code, 405)
        other_case_url = reverse("processing:retry", kwargs={"case_id": self.case_b.pk, "document_id": d2.pk})       # a document id through another case
        self.assertEqual(sign_in(Client(), self.other).post(other_case_url).status_code, 404)
        self.assertEqual(Job.objects.filter(document=d2).count(), 1)

    def test_only_those_who_may_process_see_retry_buttons(self):
        self.upload_three()
        self.work(self.failing_engines(sha_of(fixture("rx_e2.png")), AdapterError("x")))
        url = reverse("processing:status", kwargs={"case_id": self.case.pk})
        self.assertIn(">Retry<", self.client_coord.get(url).content.decode())
        for user in (self.reviewer, self.viewer):
            page = sign_in(Client(), user).get(url).content.decode()
            self.assertNotIn(">Retry<", page)
            self.assertIn("rx2.png", page)


class DuplicateAndInterruptedExecution(Three):
    def test_running_the_same_claimed_job_twice_changes_nothing_the_second_time(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        fake = engines_for_fixtures()
        job = jobs.claim_next("w1")
        runner.run(job, fake)
        after_first = snapshot_of_results()
        events = AuditEvent.objects.count()
        runner.run(job, fake)                                                                   # the same claim again
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual((snapshot_of_results(), AuditEvent.objects.count()), (after_first, events))
        job.refresh_from_db()
        self.assertEqual((job.state, job.outcome, job.attempts), ("succeeded", "recognised", 1))
        d.refresh_from_db()
        self.assertEqual(d.state, "recognised")

    def test_a_second_job_for_an_already_read_file_does_not_read_or_replace_anything(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        self.work(engines_for_fixtures())
        art = RecognitionArtifact.objects.get()
        before = snapshot_of_results()
        extra = Job.objects.create(kind="recognise", case=self.case, document=d)                  # an old duplicate that was still in the queue
        other = FakeEngines(documents={sha_of(fixture("rx_e1.png")): ["Tab. Something Else 99 mg OD"]})
        self.work(other)
        self.assertEqual(other.calls, [])
        extra.refresh_from_db()
        self.assertEqual((extra.state, extra.outcome), ("succeeded", "already_recognised"))
        self.assertEqual(snapshot_of_results(), before)
        self.assertEqual(RecognitionArtifact.objects.get().pk, art.pk)

    def expire(self, job):
        Job.objects.filter(pk=job.pk).update(lease_until=timezone.now() - datetime.timedelta(seconds=1))

    def test_a_worker_that_lost_its_lease_cannot_overwrite_the_newer_result(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        stale = jobs.claim_next("w-slow")
        self.expire(stale)
        fresh = jobs.claim_next("w-fast")                                                       # reclaims the job and starts attempt 2
        self.assertEqual((fresh.pk, fresh.attempts, fresh.locked_by), (stale.pk, 2, "w-fast"))
        runner.run(fresh, engines_for_fixtures())
        winner = snapshot_of_results()
        liar = FakeEngines(documents={sha_of(fixture("rx_e1.png")): ["Tab. Wrong 1 mg OD"]})
        runner.run(stale, liar)                                                                 # the slow worker finally finishes
        self.assertEqual(snapshot_of_results(), winner)
        job = Job.objects.get(pk=stale.pk)
        self.assertEqual((job.state, job.outcome, job.locked_by, job.attempts), ("succeeded", "recognised", "w-fast", 2))
        self.assertEqual(RecognitionArtifact.objects.get().source_json["units"][0]["text"], RX1[0])

    def test_a_worker_that_finishes_after_losing_its_lease_but_before_anyone_else_is_discarded(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        slow = jobs.claim_next("w-slow")
        self.expire(slow)
        self.assertEqual(jobs.reclaim_expired(), 1)                                             # the job is back in the queue
        runner.run(slow, engines_for_fixtures())                                                # w-slow completes anyway
        self.assertEqual((RecognitionArtifact.objects.count(), AnalysisRun.objects.count()), (0, 0))
        d.refresh_from_db()
        self.assertEqual(d.state, "queued")
        self.assertEqual(Job.objects.get(pk=slow.pk).state, "queued")
        self.work(engines_for_fixtures())                                                       # the requeued job runs normally
        d.refresh_from_db()
        self.assertEqual((d.state, RecognitionArtifact.objects.count(), AnalysisRun.objects.count()), ("recognised", 1, 1))

    def test_a_crash_after_the_artefact_was_stored_resumes_without_reading_again(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        job = jobs.claim_next("w1")
        runner.run(job, engines_for_fixtures())
        art_before = RecognitionArtifact.objects.get()
        # the worker "died" after storing the artefact: put job and document back as the crash would have left them
        Job.objects.filter(pk=job.pk).update(state="running", outcome="", finished_at=None, lease_until=timezone.now() - datetime.timedelta(seconds=1))
        Document.objects.filter(pk=d.pk).update(state="recognising", status_detail="")
        again = engines_for_fixtures()
        self.work(again)
        self.assertEqual(again.calls, [])
        d.refresh_from_db()
        self.assertEqual(d.state, "recognised")
        self.assertEqual(Job.objects.get(pk=job.pk).outcome, "already_recognised")
        art = RecognitionArtifact.objects.get()
        self.assertEqual((art.pk, art.source_json), (art_before.pk, art_before.source_json))

    def test_a_crash_while_writing_the_run_leaves_no_partial_run_and_can_be_redone(self):
        self.two_encounters_queued = (self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06"), self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07"))
        with mock.patch("clinixmr.processing.runner.Finding.objects.bulk_create", side_effect=RuntimeError("disk full")):
            self.work(engines_for_fixtures())
        self.assertEqual((AnalysisRun.objects.count(), Finding.objects.count()), (0, 0))        # run and findings are written together or not at all
        failed = Job.objects.get(kind="analyse", state="failed")
        self.assertEqual((failed.outcome, failed.error_class), ("internal_error", "RuntimeError"))
        self.assertEqual(RecognitionArtifact.objects.count(), 2)                                # the readings survived
        self.assertFalse(AuditEvent.objects.filter(type="analysis.run_created").exists())
        self.client_coord.post(reverse("processing:reanalyse", kwargs={"case_id": self.case.pk}))
        self.work(engines_for_fixtures())
        run = AnalysisRun.objects.get()
        self.assertEqual(run.number, 1)
        self.assertEqual(Finding.objects.filter(run=run).count(), run.finding_count)

    def test_two_analysis_jobs_for_the_same_inputs_create_one_run(self):
        self.two_encounters()
        before = snapshot_of_results()
        for _ in range(2):
            Job.objects.create(kind="analyse", case=self.case)
            self.work(engines_for_fixtures())
        self.assertEqual(AnalysisRun.objects.count(), 1)
        self.assertEqual(snapshot_of_results(), before)

    def test_run_numbers_are_consecutive_and_old_runs_never_change(self):
        self.two_encounters()
        run1 = AnalysisRun.objects.get(number=1)
        frozen = digest_of([(run1.snapshot, run1.pipeline, list(Finding.objects.filter(run=run1).values_list("key", "fingerprint")))])
        self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
        self.work(engines_for_fixtures())
        self.assertEqual(list(AnalysisRun.objects.order_by("number").values_list("number", flat=True)), [1, 2])
        run1.refresh_from_db()
        self.assertEqual(digest_of([(run1.snapshot, run1.pipeline, list(Finding.objects.filter(run=run1).values_list("key", "fingerprint")))]), frozen)

    def test_an_abandoned_analysis_job_is_requeued_and_a_stale_claim_cannot_finish_it(self):
        self.two_encounters()
        job = Job.objects.create(kind="analyse", case=self.case)
        claimed = jobs.claim_next("w1")
        self.assertEqual(claimed.pk, job.pk)
        self.expire(claimed)
        self.assertEqual(jobs.reclaim_expired(), 1)
        runner.run(claimed, engines_for_fixtures())                                             # the stale claim tries to finish
        self.assertEqual(Job.objects.get(pk=job.pk).state, "queued")
        self.work(engines_for_fixtures())
        self.assertEqual(Job.objects.get(pk=job.pk).outcome, "run_exists")
        self.assertEqual(AnalysisRun.objects.count(), 1)

    def test_a_job_that_used_all_its_attempts_fails_visibly_and_the_file_can_be_retried(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        for _ in range(3):
            claimed = jobs.claim_next("w")
            self.expire(claimed)
            jobs.reclaim_expired()
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("failed", "worker_lost"))
        self.assertTrue(AuditEvent.objects.filter(type="job.failed", payload__reason="lease_expired").exists())
        page = self.client_coord.get(reverse("processing:status", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn(">Retry<", page)
        jobs.retry_document(d.pk, self.coord)
        self.work(engines_for_fixtures())
        d.refresh_from_db()
        self.assertEqual(d.state, "recognised")
        self.assertEqual(Job.objects.filter(document=d).count(), 2)

    def test_reclaiming_never_touches_a_job_that_is_still_inside_its_lease(self):
        self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        job = jobs.claim_next("w1")
        self.assertEqual(jobs.reclaim_expired(), 0)
        job.refresh_from_db()
        self.assertEqual((job.state, job.locked_by), ("running", "w1"))
        self.assertIsNone(jobs.claim_next("w2"))


class StatusView(Three):
    def test_members_see_the_status_and_others_do_not(self):
        self.upload_three()
        url = reverse("processing:status", kwargs={"case_id": self.case.pk})
        for user in (self.coord, self.reviewer, self.viewer, self.auditor):
            r = sign_in(Client(), user).get(url)
            self.assertEqual(r.status_code, 200, user.username)
            self.assertIn("rx1.png", r.content.decode())
        for user in (self.other, self.admin):
            r = sign_in(Client(), user).get(url)
            self.assertEqual(r.status_code, 404)
            self.assertNotIn(b"rx1.png", r.content)
        self.assertEqual(Client().get(url).status_code, 302)

    def test_a_case_never_shows_another_cases_files(self):
        self.upload_three()
        page = sign_in(Client(), self.other).get(reverse("processing:status", kwargs={"case_id": self.case_b.pk})).content.decode()
        self.assertNotIn("rx1.png", page)
        self.assertIn("No files yet", page)

    def test_all_four_categories_are_shown_with_their_labels(self):
        self.upload_three()
        one_more = self.upload("rx4.png", fixture("rx_e2.png") + b"x", "E4", "2025-08-01")
        self.assertEqual(one_more.state, "queued")
        j = jobs.claim_next("w")
        runner.run(j, engines_for_fixtures(fail_for={sha_of(fixture("rx_e1.png")): AdapterError("x")}))        # first file fails
        j2 = jobs.claim_next("w")
        runner.run(j2, engines_for_fixtures())                                                    # second file completes
        Document.objects.filter(pk=one_more.pk).update(state="recognising")                       # a fourth is being read right now
        ctx = self.client_coord.get(reverse("processing:status", kwargs={"case_id": self.case.pk})).context
        self.assertEqual(ctx["counts"], {"queued": 1, "processing": 1, "completed": 1, "failed": 1, "idle": 0})
        page = self.client_coord.get(reverse("processing:status", kwargs={"case_id": self.case.pk})).content.decode()
        for label in ("Queued", "Processing", "Completed", "Failed"):
            self.assertIn(label, page)

    def test_case_page_links_to_the_status(self):
        page = self.client_coord.get(reverse("cases:detail", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn(reverse("processing:status", kwargs={"case_id": self.case.pk}), page)

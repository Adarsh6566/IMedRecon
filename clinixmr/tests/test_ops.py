"""Operational features: health endpoints, structured logging and request ids, queue visibility, worker heartbeat, integrity verification, scratch directory."""
import datetime
import io
import json
import logging
import os
import tempfile
import time
from unittest import mock

from django.core.management import call_command
from django.db import connection
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from clinixmr.audit import services as audit
from clinixmr.dbguards import guards_suspended
from clinixmr.processing.models import Job
from clinixmr.web import logs

from .test_orchestration import Three
from .test_processing import engines_for_fixtures


class Health(TestCase):
    def test_liveness_and_readiness_are_public_json_without_detail(self):
        c = Client()
        for url in ("/healthz/", "/readyz/"):
            r = c.get(url)
            self.assertEqual((r.status_code, r["Content-Type"]), (200, "application/json"), url)
            self.assertEqual(json.loads(r.content), {"status": "ok"})
            self.assertEqual(c.post(url).status_code, 405)

    def test_readiness_fails_without_a_database_and_says_nothing_about_why(self):
        with mock.patch("clinixmr.web.health.connection.cursor", side_effect=RuntimeError("password=hunter2 host=db.internal")):
            r = Client().get("/readyz/")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(json.loads(r.content), {"status": "unavailable"})
        self.assertNotIn(b"hunter2", r.content)

    def test_readiness_fails_while_a_migration_is_pending(self):
        with mock.patch("clinixmr.web.health.MigrationExecutor") as ex:
            ex.return_value.migration_plan.return_value = [("app", "0099")]
            self.assertEqual(Client().get("/readyz/").status_code, 503)

    def test_liveness_does_not_need_the_database(self):
        with mock.patch("clinixmr.web.health.connection.cursor", side_effect=RuntimeError):
            self.assertEqual(Client().get("/healthz/").status_code, 200)


class StructuredLogging(TestCase):
    def record(self, msg, exc=None, **extra):
        rec = logging.LogRecord("clinixmr.test", logging.WARNING, __file__, 1, msg, (), exc, None)
        for k, v in extra.items():
            setattr(rec, k, v)
        return json.loads(logs.JsonFormatter().format(rec))

    def test_one_json_object_with_the_expected_fields(self):
        out = self.record("job finished", job="j1", kind="recognise", ms=12)
        self.assertEqual((out["level"], out["logger"], out["msg"], out["job"], out["ms"]), ("WARNING", "clinixmr.test", "job finished", "j1", 12))
        self.assertRegex(out["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")

    def test_exceptions_log_the_class_and_frames_never_the_message(self):
        try:
            raise ValueError("patient Jane Doe metformin 500 mg")
        except ValueError:
            import sys
            out = self.record("failed", exc=sys.exc_info())
        text = json.dumps(out)
        self.assertEqual(out["exc_type"], "ValueError")
        self.assertTrue(out["frames"])
        self.assertNotIn("Jane Doe", text)
        self.assertNotIn("metformin", text)

    def test_the_request_id_is_taken_from_a_well_formed_header_or_generated(self):
        c = Client()
        r = c.get("/healthz/", HTTP_X_REQUEST_ID="abc12345-good-id")
        self.assertEqual(r["X-Request-ID"], "abc12345-good-id")
        r = c.get("/healthz/", HTTP_X_REQUEST_ID="bad id with spaces & <script>")
        self.assertNotIn("script", r["X-Request-ID"])
        self.assertRegex(r["X-Request-ID"], r"^[0-9a-f]{32}$")

    def test_an_access_line_has_no_query_string_cookie_or_body(self):
        with self.assertLogs("clinixmr.access", level="INFO") as cm:
            Client().get("/healthz/?token=SECRET-TOKEN-VALUE", HTTP_COOKIE="sessionid=SECRET-COOKIE")
        line = logs.JsonFormatter().format(cm.records[-1])
        self.assertNotIn("SECRET", line)
        data = json.loads(line)
        self.assertEqual((data["method"], data["path"], data["status"]), ("GET", "/healthz/", 200))
        self.assertIn("request_id", data)


class QueueVisibility(Three):
    def run_cmd(self, *args):
        out = io.StringIO()
        try:
            call_command("queue_status", *args, stdout=out)
            code = 0
        except SystemExit as e:
            code = e.code
        return json.loads(out.getvalue()), code

    def test_counts_ages_and_a_nonzero_exit_when_the_queue_is_stuck(self):
        self.upload_three()
        report, code = self.run_cmd("--fail-on-stale")
        self.assertEqual((report["queued"], report["running"], report["problems"], code), (3, 0, [], 0))
        Job.objects.update(created_at=timezone.now() - datetime.timedelta(hours=1))
        report, code = self.run_cmd("--fail-on-stale", "--max-queued-age", "60")
        self.assertIn("queued_too_long", report["problems"])
        self.assertEqual(code, 1)
        self.assertGreaterEqual(report["oldest_queued_seconds"], 3500)

    def test_a_running_job_past_its_lease_and_a_recent_failure_are_reported(self):
        self.upload_three()
        from clinixmr.processing import jobs
        job = jobs.claim_next("w1")
        Job.objects.filter(pk=job.pk).update(lease_until=timezone.now() - datetime.timedelta(seconds=5))
        report, _ = self.run_cmd()
        self.assertEqual(report["running_past_lease"], 1)
        Job.objects.filter(pk=job.pk).update(state="failed", outcome="worker_lost", finished_at=timezone.now(), lease_until=None)
        report, code = self.run_cmd("--fail-on-stale")
        self.assertEqual(report["failed_in_window"], {"worker_lost": 1})
        self.assertIn("recent_failures", report["problems"])
        self.assertEqual(code, 1)

    def test_a_file_that_cannot_be_read_here_is_reported_separately_and_is_not_a_failure(self):
        self.upload_three()
        from clinixmr.processing import jobs
        job = jobs.claim_next("w1")
        Job.objects.filter(pk=job.pk).update(state="failed", outcome="ocr_unavailable", finished_at=timezone.now(), lease_until=None)
        report, code = self.run_cmd("--fail-on-stale")
        self.assertEqual(report["explicit_non_results_in_window"], {"ocr_unavailable": 1})
        self.assertEqual((report["failed_in_window"], "recent_failures" in report["problems"]), ({}, False))

    def test_the_report_carries_no_case_document_or_user_data(self):
        self.upload_three()
        report, _ = self.run_cmd()
        text = json.dumps(report)
        for name in ("rx1.png", "PROC-CASE", "coord"):
            self.assertNotIn(name, text)

    def test_job_outcomes_are_logged_with_ids_only(self):
        self.upload_three()
        with self.assertLogs("clinixmr.processing", level="INFO") as cm:
            self.work(engines_for_fixtures())
        lines = [logs.JsonFormatter().format(r) for r in cm.records if r.getMessage() == "job finished"]
        self.assertGreaterEqual(len(lines), 4)
        data = json.loads(lines[0])
        self.assertEqual(set(["job", "kind", "case", "state", "outcome", "attempts", "ms"]) - set(data), set())
        self.assertNotIn("rx1.png", "".join(lines))


class WorkerHeartbeat(SimpleTestCase):
    databases = {"default"}

    def check(self, path, max_age=45):
        env = {"CLINIXMR_HEARTBEAT_FILE": path} if path else {}
        with mock.patch.dict(os.environ, env, clear=False):
            if not path:
                os.environ.pop("CLINIXMR_HEARTBEAT_FILE", None)
            try:
                call_command("worker_health", "--max-age", str(max_age), stdout=io.StringIO())
                return 0
            except SystemExit as e:
                return e.code

    def test_fresh_stale_and_missing_heartbeats(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "beat")
        self.assertEqual(self.check(path), 1)                                            # no file yet
        with open(path, "w") as fh:
            fh.write("1")
        self.assertEqual(self.check(path), 0)
        old = time.time() - 600
        os.utime(path, (old, old))
        self.assertEqual(self.check(path), 1)                                            # the worker stopped beating
        self.assertEqual(self.check(None), 1)                                            # no heartbeat configured: not healthy

    def test_the_heartbeat_thread_writes_the_file(self):
        from clinixmr.processing.management.commands.process_jobs import start_heartbeat
        path = os.path.join(tempfile.mkdtemp(), "beat")
        start_heartbeat(path, interval=0.05)
        for _ in range(40):
            if os.path.exists(path):
                break
            time.sleep(0.05)
        self.assertTrue(os.path.exists(path))


class IntegrityReport(Three):
    def run_cmd(self, *args):
        out = io.StringIO()
        try:
            call_command("verify_integrity", *args, stdout=out)
            code = 0
        except SystemExit as e:
            code = e.code
        return json.loads(out.getvalue()), code

    def setUp(self):
        super().setUp()
        self.upload_three()
        self.work(engines_for_fixtures())

    def test_a_healthy_system_reports_counts_and_the_audit_head(self):
        report, code = self.run_cmd()
        self.assertEqual((code, report["ok"], report["problems"]), (0, True, []))
        self.assertEqual((report["documents"], report["files_checked"], report["runs"]), (3, 3, 1))
        self.assertGreater(report["findings"], 0)
        self.assertRegex(report["audit_head"], r"^[0-9a-f]{64}$")

    def test_an_altered_or_missing_file_is_found(self):
        from clinixmr.documents.models import Document
        doc = Document.objects.order_by("uploaded_at").first()
        path = self.storage.path_for(doc.storage_key)
        with open(path, "ab") as fh:
            fh.write(b"tamper")
        report, code = self.run_cmd()
        self.assertEqual(code, 1)
        self.assertIn("file_altered:%s" % doc.pk, report["problems"])
        os.remove(path)
        report, code = self.run_cmd()
        self.assertIn("file_missing:%s" % doc.pk, report["problems"])

    def test_a_broken_audit_chain_and_lost_results_are_found(self):
        with guards_suspended(), connection.cursor() as cur:
            cur.execute("UPDATE audit_auditevent SET type = 'forged' WHERE seq = (SELECT MIN(seq) FROM audit_auditevent)")
        report, code = self.run_cmd("--no-files")
        self.assertIn("audit_chain_broken", report["problems"])
        self.assertEqual(code, 1)

    def test_a_finding_count_that_does_not_match_the_run_is_found(self):
        with guards_suspended(), connection.cursor() as cur:
            cur.execute("DELETE FROM processing_finding WHERE id = (SELECT id FROM processing_finding LIMIT 1)")
        report, _ = self.run_cmd("--no-files")
        self.assertTrue(any(p.startswith("finding_count_mismatch") for p in report["problems"]))


class ScratchDirectory(TestCase):
    def test_staging_can_use_a_separate_scratch_root_so_the_storage_root_can_be_read_only(self):
        from clinixmr.documents.storage import PrivateStorage
        root, scratch = tempfile.mkdtemp(), tempfile.mkdtemp()
        with override_settings(WORK_ROOT=scratch):
            st = PrivateStorage(root)
        self.assertEqual(st.work, os.path.abspath(scratch))
        self.assertFalse(os.path.exists(os.path.join(root, "work")))

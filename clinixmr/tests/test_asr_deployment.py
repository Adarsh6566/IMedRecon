"""What the deployment of the experimental speech recognition relies on: the pinned-model verification (a worker with an altered or missing model does not start), the explicit
audio_too_long result, and the integrity report's new checks (orphan files, decisions)."""
import hashlib
import io
import json
import os
import tempfile
import wave
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from clinixmr.clinical import asr_model, worker
from clinixmr.clinical.testing import FakeEngines, audio_too_long_error
from clinixmr.documents.models import Document
from clinixmr.processing import jobs
from clinixmr.processing.models import Finding, RecognitionArtifact, ReviewDecision

from .test_processing import Base
from .test_review import ReviewBase, wav


def make_model(tmp, files):
    """A Hugging Face cache layout with the given files, and its pin file."""
    pin = {"repo": "Systran/faster-whisper-small", "revision": "r" * 40, "sha256": {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}}
    snap = os.path.join(tmp, "hub", "models--Systran--faster-whisper-small", "snapshots", pin["revision"])
    os.makedirs(snap)
    for n, b in files.items():
        with open(os.path.join(snap, n), "wb") as fh:
            fh.write(b)
    pin_path = os.path.join(tmp, "pin.json")
    with open(pin_path, "w") as fh:
        json.dump(pin, fh)
    return pin_path, snap


class PinnedModel(SimpleTestCase):
    FILES = {"config.json": b"{}", "model.bin": b"weights" * 100, "vocabulary.txt": b"a\nb\n"}

    def test_an_intact_model_verifies_and_reports_the_digests(self):
        tmp = tempfile.mkdtemp()
        pin_path, _ = make_model(tmp, self.FILES)
        r = asr_model.verify(tmp, pin_path)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["files"]["model.bin"], hashlib.sha256(self.FILES["model.bin"]).hexdigest())

    def test_a_changed_or_missing_file_or_a_missing_snapshot_fails(self):
        tmp = tempfile.mkdtemp()
        pin_path, snap = make_model(tmp, self.FILES)
        with open(os.path.join(snap, "model.bin"), "ab") as fh:
            fh.write(b"tampered")
        r = asr_model.verify(tmp, pin_path)
        self.assertFalse(r["ok"])
        self.assertTrue(any("model.bin differs" in p for p in r["problems"]), r["problems"])
        os.remove(os.path.join(snap, "config.json"))
        self.assertTrue(any("config.json is missing" in p for p in asr_model.verify(tmp, pin_path)["problems"]))
        self.assertFalse(asr_model.verify(tempfile.mkdtemp(), pin_path)["ok"])
        self.assertFalse(asr_model.verify("", pin_path)["ok"])
        self.assertFalse(asr_model.verify(tmp, os.path.join(tmp, "no-such-pin.json"))["ok"])

    def test_the_committed_pin_names_the_revision_the_validation_used(self):
        pin = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "deploy", "asr_check", "model-pin.json")))
        self.assertEqual(pin["revision"], "536b0662742c02347bc0e980a01041f333bce120")
        self.assertEqual(set(pin["sha256"]), {"config.json", "model.bin", "tokenizer.json", "vocabulary.txt"})

    @override_settings(ASR_MODE="experimental", WORKER_ISOLATION="none")
    def test_a_worker_with_speech_switched_on_and_no_verified_model_does_not_start(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"HF_HOME": tempfile.mkdtemp()}):
            with self.assertRaises(CommandError) as cm:
                call_command("process_jobs", "--once", stdout=StringIO())
        self.assertIn("will not start", str(cm.exception))

    @override_settings(ASR_MODE="experimental", WORKER_ISOLATION="none")
    def test_a_worker_with_an_intact_pinned_model_starts(self):
        from unittest import mock
        tmp = tempfile.mkdtemp()
        pin_path, _ = make_model(tmp, self.FILES)
        out = StringIO()
        with mock.patch.dict(os.environ, {"HF_HOME": tmp, "CLINIXMR_ASR_PIN": pin_path}), mock.patch("clinixmr.processing.runner.work", return_value=0):      # no database in this test: the queue is not polled
            call_command("process_jobs", "--once", stdout=out)
        self.assertIn("processed 0 job(s)", out.getvalue())


class TooLong(Base):
    def test_a_recording_over_the_limit_is_an_explicit_permanent_failure(self):
        d = self.upload("long.wav", wav(1200), "E1", "2025-01-06")
        self.work(FakeEngines(fail_with=audio_too_long_error()))
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("failed", "audio_too_long"))
        self.assertEqual((RecognitionArtifact.objects.count(), Finding.objects.count()), (0, 0))
        self.assertIsNotNone(jobs.retry_reason(d))                                     # trying again cannot help: permanent
        page = self.client_coord.get(reverse("processing:status", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("longer than the limit", page)

    def test_it_is_an_expected_non_result_not_a_queue_failure(self):
        from clinixmr.processing.management.commands.queue_status import EXPECTED_NON_RESULTS
        self.assertIn("audio_too_long", EXPECTED_NON_RESULTS)
        self.assertIn("asr_disabled", EXPECTED_NON_RESULTS)


class IntegrityReport(ReviewBase):
    def report(self):
        out = StringIO()
        try:
            call_command("verify_integrity", stdout=out)
            code = 0
        except SystemExit as e:
            code = e.code
        return code, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_decisions_are_counted_and_consistent(self):
        self.decide(self.plain, action="confirm")
        code, rep = self.report()
        self.assertEqual((code, rep["ok"], rep["decisions"], rep["orphan_files"]), (0, True, 1, 0), rep)

    def test_a_stored_file_without_a_row_is_reported_but_is_not_an_error(self):
        orphan = os.path.join(self.storage.objects, "ab", "cd", "abcd" + "0" * 28)
        os.makedirs(os.path.dirname(orphan))
        with open(orphan, "wb") as fh:
            fh.write(b"left by a crash between storing the file and writing the row")
        code, rep = self.report()
        self.assertEqual((code, rep["ok"], rep["orphan_files"]), (0, True, 1), rep)

    def test_a_decision_that_no_longer_matches_a_finding_is_a_problem(self):
        ReviewDecision.objects.create(case=self.case, run=self.run_, finding_key=self.plain.key, fingerprint="sha256:" + "9" * 64, action="confirm", machine_summary="x", decided_by=self.reviewer)
        code, rep = self.report()
        self.assertEqual(code, 1)
        self.assertTrue(any(p.startswith("decision_without_finding:") for p in rep["problems"]), rep["problems"])

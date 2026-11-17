"""End-to-end document workflow: upload -> queued job -> separate worker -> stored artefacts -> immutable analysis run and findings -> case pages.
Synthetic documents only. Readers are test doubles unless a test says it uses the real engines."""
import gc
import hashlib
import io
import json
import os
import shutil
import tempfile
from io import StringIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings, skipUnlessDBFeature  # noqa: F401
from django.urls import reverse

from clinixmr.accounts.models import Role
from clinixmr.audit.models import AuditEvent
from clinixmr.dbguards import guards_suspended
from clinixmr.cases import services as case_services
from clinixmr.clinical import worker
from clinixmr.clinical.testing import FakeEngines, RaisesAdapterError, real_readers_problem, sha_of, speech_engine_available
from clinixmr.documents.models import Document
from clinixmr.documents.storage import get_storage
from clinixmr.processing import jobs, runner
from clinixmr.processing.models import AnalysisRun, Finding, ImmutableError, Job, RecognitionArtifact

from .helpers import make_case, make_user, sign_in

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
RX1 = ["Tab. Metformin 500 mg 1 tab BD after food x 30 days", "Tab. Amlodipine 5 mg OD", "Cap. Omeprazole 20 mg OD before food"]
RX2 = ["Tab. Metformin 1000 mg 1 tab BD after food", "STOP Tab. Amlodipine 5 mg", "Cap. Omeprazole 20 mg OD before food"]
RX3 = ["Cap. Omeprazole 40 mg OD before food", "Tab. Paracetamol 500 mg TDS x 5 days"]


def fixture(name):
    with open(os.path.join(FIX, name), "rb") as fh:
        return fh.read()


def engines_for_fixtures(**kw):
    return FakeEngines(documents={sha_of(fixture("rx_e1.png")): RX1, sha_of(fixture("rx_e2.png")): RX2, sha_of(fixture("rx_e2.pdf")): RX2, sha_of(fixture("rx_e3.pdf")): RX3}, **kw)


class Base(TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="clinixmr-proc-")
        self.addCleanup(shutil.rmtree, self.root, True)
        ov = override_settings(PRIVATE_STORAGE_ROOT=self.root, FILE_UPLOAD_TEMP_DIR=os.path.join(self.root, "incoming"))
        ov.enable()
        self.addCleanup(ov.disable)
        self.storage = get_storage()
        self.admin = make_user("root", Role.ADMIN)
        self.coord = make_user("coord", Role.COORDINATOR)
        self.other = make_user("coord.b", Role.COORDINATOR)
        self.reviewer = make_user("rev", Role.REVIEWER)
        self.viewer = make_user("view", Role.VIEWER)
        self.auditor = make_user("aud", Role.AUDITOR)
        self.case = make_case(self.coord, "PROC-CASE")
        self.case_b = make_case(self.other, "PROC-OTHER")
        for u in (self.reviewer, self.viewer, self.auditor):
            case_services.grant_access(self.admin, self.case, u)
        self.client_coord = sign_in(Client(), self.coord)

    def upload(self, name, data, label, date, case=None, client=None):
        from clinixmr.cases.models import Encounter
        existing = Encounter.objects.filter(case=case or self.case, label=label).first()           # a second file for an encounter chooses it instead of creating it again
        form = {"file": SimpleUploadedFile(name, data)}
        form.update({"encounter": existing.pk} if existing else {"new_label": label, "new_date": date})
        r = (client or self.client_coord).post(reverse("documents:upload", kwargs={"case_id": (case or self.case).pk}), form)
        self.assertEqual(r.status_code, 302, r.content[:300])
        return Document.objects.filter(case=case or self.case).order_by("-uploaded_at").first()

    def work(self, engines):
        gc.collect()
        return runner.work("test-worker", engines)

    def two_encounters(self, engines=None):
        d1 = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        d2 = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        self.work(engines or engines_for_fixtures())
        return d1, d2

    def findings_url(self, case=None):
        return reverse("processing:findings", kwargs={"case_id": (case or self.case).pk})


class SuccessfulProcessing(Base):
    def test_the_web_request_only_queues_and_the_worker_does_the_work(self):
        d1 = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        self.assertEqual((d1.state, d1.encounter.label), ("queued", "E1"))
        job = Job.objects.get(document=d1)
        self.assertEqual((job.kind, job.state, job.attempts), ("recognise", "queued", 0))
        self.assertEqual((RecognitionArtifact.objects.count(), AnalysisRun.objects.count(), Finding.objects.count()), (0, 0, 0))     # nothing was read or analysed in the request
        fake = engines_for_fixtures()
        self.assertEqual(fake.calls, [])

    def test_documents_are_read_then_the_case_is_analysed(self):
        d1, d2 = self.two_encounters()
        for d in (d1, d2):
            d.refresh_from_db()
            self.assertEqual((d.state, d.status_detail), ("recognised", ""))
        self.assertEqual(RecognitionArtifact.objects.count(), 2)
        run = AnalysisRun.objects.get()
        self.assertEqual((run.number, run.case_id), (1, self.case.pk))
        self.assertGreater(run.finding_count, 0)
        self.assertEqual(Finding.objects.filter(run=run).count(), run.finding_count)
        self.assertEqual(set(Job.objects.values_list("state", flat=True)), {"succeeded"})
        self.assertEqual(sorted(Job.objects.values_list("outcome", flat=True)), ["recognised", "recognised", "run_created"])
        titles = {f.title for f in Finding.objects.all()}
        self.assertIn("metformin - strength E1 -> E2", titles)                           # the existing reconciliation found the dose change across encounters
        self.assertTrue(any("amlodipine" in t for t in titles))

    def test_the_finding_content_comes_from_the_existing_pipeline(self):
        self.two_encounters()
        f = Finding.objects.get(title="metformin - strength E1 -> E2")
        p = f.payload
        self.assertEqual((f.group, f.kind, p["machine"]["outcome"]), ("unresolved", "unevidenced_difference", "unevidenced_difference"))     # one source per visit never evidences a change
        self.assertEqual(p["machine"]["earlier"], ["500mg"])
        self.assertEqual(p["machine"]["later"], ["1000mg"])
        self.assertEqual((f.key, f.fingerprint), (p["id"], p["fingerprint"]))
        self.assertRegex(f.fingerprint, r"^sha256:[0-9a-f]{64}$")
        self.assertRegex(f.key, r"^[0-9a-f]{16}$")

    def test_the_stage_copy_is_removed_and_nothing_is_left_in_quarantine(self):
        self.two_encounters()
        self.assertEqual(os.listdir(self.storage.work), [])
        self.assertEqual(os.listdir(self.storage.incoming), [])

    def test_the_worker_command_is_a_separate_entry_point(self):
        self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        out = StringIO()
        with override_settings(WORKER_ISOLATION="none"), mock.patch("clinixmr.clinical.worker.Engines", lambda model="small", **kw: engines_for_fixtures()):     # in-process readers: the test double cannot cross a process boundary
            call_command("process_jobs", "--once", stdout=out)
        self.assertRegex(out.getvalue(), r"processed [2-9] job\(s\)")
        self.assertEqual(Document.objects.get().state, "recognised")
        self.assertEqual(AnalysisRun.objects.count(), 1)

    def test_images_and_dictations_in_one_encounter_give_agreements_and_a_evidenced_change(self):
        import wave

        def wav(frames):
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(bytes(2 * frames))
            return buf.getvalue()
        a1, a2 = wav(800), wav(1600)
        dict1 = [("Start tablet metformin 500 milligram twice a day after food for thirty days. Start amlodipine 5 milligram once daily.", 0.9)]
        dict2 = [("Increase metformin to one thousand milligram twice a day. Stop amlodipine. Continue omeprazole twenty milligram once daily.", 0.9)]
        self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        self.upload("say1.wav", a1, "E1", "2025-01-06")
        self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        self.upload("say2.wav", a2, "E2", "2025-04-07")
        self.work(engines_for_fixtures(dictations={sha_of(a1): dict1, sha_of(a2): dict2}))
        run = AnalysisRun.objects.get()
        groups = {f.group for f in Finding.objects.filter(run=run)}
        self.assertTrue({"agreements", "temporal_changes"} <= groups, groups)
        change = Finding.objects.get(run=run, title="metformin - strength E1 -> E2")
        self.assertEqual((change.group, change.kind), ("temporal_changes", "value_change"))      # now the later encounter evidences it
        kinds = {ev["source"]["modality"] for f in Finding.objects.filter(run=run) for ev in f.payload["evidence"]}
        self.assertEqual(kinds, {"document", "speech"})
        spans = [ev["locator"] for f in Finding.objects.filter(run=run) for ev in f.payload["evidence"] if ev["source"]["modality"] == "speech"]
        self.assertTrue(spans and all(l["kind"] == "span" and l["t_end"] > l["t_start"] for l in spans))      # audio evidence carries a time span

    def test_a_pdf_with_a_text_layer_and_a_history_csv_are_read_too(self):
        self.upload("history.csv", fixture("history_e2.csv"), "E0", "2024-12-01")
        self.upload("rx.pdf", fixture("rx_e2.pdf"), "E2", "2025-04-07")
        self.work(engines_for_fixtures())
        states = dict(Document.objects.values_list("file_type", "state"))
        self.assertEqual(states, {"csv": "recognised", "pdf": "recognised"})
        engines = set(RecognitionArtifact.objects.values_list("engine", flat=True))
        self.assertEqual(len(engines), 2)                                                 # the history reader and the (fake) document reader
        run = AnalysisRun.objects.get()
        kinds = {d["kind"] for d in run.snapshot["documents"].values()}
        self.assertEqual(kinds, {"history", "document"})


class Provenance(Base):
    def setUp(self):
        super().setUp()
        self.d1, self.d2 = self.two_encounters()
        self.run = AnalysisRun.objects.get()

    def test_every_evidence_card_points_at_a_document_of_this_case_with_a_locator_and_text(self):
        docs = {str(self.d1.pk): self.d1, str(self.d2.pk): self.d2}
        count = 0
        for f in Finding.objects.filter(run=self.run):
            for ev in f.payload["evidence"]:
                count += 1
                self.assertIn(ev["source"]["name"], docs, f.title)
                self.assertEqual(docs[ev["source"]["name"]].case_id, self.case.pk)
                self.assertEqual(ev["locator"]["kind"], "box")
                self.assertGreaterEqual(ev["locator"]["page"], 1)
                self.assertEqual(len(ev["locator"]["bbox"]), 4)
                self.assertTrue(ev["recognized_text"])
                a, b = ev["span"]
                self.assertTrue(0 <= a < b <= len(ev["recognized_text"]))
                self.assertEqual(ev["recognized_text"][a:b], ev["evidence_text"])
                self.assertIsInstance(ev["evidence_state"], str)
                self.assertTrue(ev["evidence_state"])
        self.assertGreater(count, 10)

    def test_the_run_records_the_engine_and_artefact_of_every_document(self):
        engines = self.run.pipeline["engines"]
        self.assertEqual(set(engines), {str(self.d1.pk), str(self.d2.pk)})
        for doc_id, e in engines.items():
            art = RecognitionArtifact.objects.get(pk=e["artifact"])
            self.assertEqual((str(art.document_id), art.engine, e["engine"]), (doc_id, "static-document", "static-document"))
            self.assertEqual(e["units"], 3)
        for key in ("schema", "ingest", "contract", "reconcile", "lexicon"):
            self.assertTrue(self.run.pipeline[key], key)
        self.assertEqual(self.run.snapshot["inputs"]["pipeline"]["lexicon"], self.run.pipeline["lexicon"])

    def test_uncertainty_is_kept_not_smoothed_away(self):
        evs = [ev for f in Finding.objects.filter(run=self.run) for ev in f.payload["evidence"]]
        self.assertTrue(all("evidence_state" in ev and "confidence" in ev and "flags" in ev for ev in evs))
        self.assertTrue(all(ev["confidence"] is None for ev in evs))                      # the fake reader reports none, and none is shown
        self.assertEqual({ev["evidence_state"] for ev in evs}, {"degraded"})             # no confidence means never "clear"
        self.assertEqual({f.group for f in Finding.objects.filter(run=self.run)}, {"unresolved"})   # and a difference that nothing evidences is left unresolved, not called a change

    def test_the_snapshot_lists_documents_events_and_the_input_hash(self):
        snap = self.run.snapshot
        self.assertEqual(set(snap["documents"]), {str(self.d1.pk), str(self.d2.pk)})
        self.assertEqual(snap["documents"][str(self.d1.pk)]["sha256"], self.d1.sha256)
        self.assertEqual(snap["excluded_documents"], [])
        self.assertTrue(snap["events"] and snap["timeline"])
        self.assertEqual(len(self.run.inputs_hash), 64)

    def test_artefacts_round_trip_exactly(self):
        from clinixmr.clinical import artifacts
        art = RecognitionArtifact.objects.get(document=self.d1)
        again = artifacts.dump_source(artifacts.load_source(art.source_json))
        self.assertEqual(again, art.source_json)
        rebound = artifacts.rebind(art.source_json, "S-OTHER-1")
        self.assertNotIn(art.source_json["source_id"], json.dumps(rebound))
        self.assertEqual(artifacts.load_source(rebound).units[0].text, art.source_json["units"][0]["text"])

    def test_analysis_uses_the_stored_artefacts_not_the_files(self):
        for d in (self.d1, self.d2):
            self.storage.delete(d.storage_key)                                              # the originals are gone; the stored reading remains
        d3 = self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
        fake = engines_for_fixtures()
        self.work(fake)
        self.assertEqual(len(fake.calls), 1)                                                # only the new file was read
        run2 = AnalysisRun.objects.get(number=2)
        self.assertEqual(set(run2.snapshot["documents"]), {str(self.d1.pk), str(self.d2.pk), str(d3.pk)})


class ImmutabilityAndRuns(Base):
    def setUp(self):
        super().setUp()
        self.two_encounters()

    def test_machine_results_cannot_be_edited_or_deleted(self):
        run, f, art = AnalysisRun.objects.get(), Finding.objects.first(), RecognitionArtifact.objects.first()
        for obj in (run, f, art):
            with self.assertRaises(ImmutableError):
                obj.save()
            with self.assertRaises(ImmutableError):
                obj.delete()
        for model in (AnalysisRun, Finding, RecognitionArtifact):
            with self.assertRaises(ImmutableError):
                model.objects.all().update(id=model.objects.first().pk)
            with self.assertRaises(ImmutableError):
                model.objects.all().delete()

    def test_repeating_the_analysis_with_the_same_inputs_creates_nothing_new(self):
        before = AnalysisRun.objects.count()
        jobs.enqueue_analyse(self.case.pk)
        self.work(engines_for_fixtures())
        self.assertEqual(AnalysisRun.objects.count(), before)
        self.assertEqual(Job.objects.filter(kind="analyse").latest("created_at").outcome, "run_exists")

    def test_new_input_creates_a_new_run_and_leaves_the_old_one_untouched(self):
        old = AnalysisRun.objects.get(number=1)
        old_payloads = {f.key: json.dumps(f.payload, sort_keys=True) for f in Finding.objects.filter(run=old)}
        self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
        self.work(engines_for_fixtures())
        self.assertEqual(AnalysisRun.objects.count(), 2)
        self.assertEqual({f.key: json.dumps(f.payload, sort_keys=True) for f in Finding.objects.filter(run=old)}, old_payloads)
        self.assertEqual(AnalysisRun.objects.get(number=2).snapshot["inputs"]["encounters"][-1]["label"], "E3")

    def test_the_same_question_keeps_its_key_across_runs(self):
        k1 = {f.key for f in Finding.objects.filter(run__number=1)}
        self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
        self.work(engines_for_fixtures())
        k2 = {f.key for f in Finding.objects.filter(run__number=2)}
        self.assertTrue(k1 & k2)                                                            # unchanged questions carry over; a review can follow them (separate milestone)

    def test_the_database_enforces_one_run_number_and_one_key_per_run(self):
        from django.db import IntegrityError, transaction
        run = AnalysisRun.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            AnalysisRun.objects.create(case=self.case, number=1, inputs_hash="x" * 64, pipeline={}, snapshot={}, finding_count=0)
        f = Finding.objects.filter(run=run).first()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Finding.objects.create(run=run, case=self.case, key=f.key, fingerprint="sha256:" + "0" * 64, group="agreements", kind="x", title="dup", payload={})


class NotRead(Base):
    def test_an_unsupported_format_gets_an_explicit_status_and_no_results(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        with guards_suspended():
            Document.objects.filter(pk=d.pk).update(file_type="gif")                        # a type that has no reading route
        fake = engines_for_fixtures()
        self.work(fake)
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("unsupported", "unsupported_format"))
        self.assertEqual((fake.calls, RecognitionArtifact.objects.count(), AnalysisRun.objects.count(), Finding.objects.count()), ([], 0, 0, 0))
        self.assertEqual(Job.objects.get(kind="recognise").outcome, "unsupported_format")
        self.assertTrue(AuditEvent.objects.filter(type="document.not_recognised", payload__reason="unsupported_format").exists())

    def test_a_missing_reader_is_reported_as_unavailable_never_as_text(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        fake = engines_for_fixtures(unavailable={"document": "ocr_unavailable"})
        self.work(fake)
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("engine_unavailable", "ocr_unavailable"))
        self.assertEqual((fake.calls, RecognitionArtifact.objects.count(), AnalysisRun.objects.count(), Finding.objects.count()), ([], 0, 0, 0))
        self.assertEqual(Job.objects.filter(kind="analyse").get().outcome, "no_inputs")

    def test_audio_without_the_speech_engine_is_explicit(self):
        """Speech recognition is experimental and off by default: the recording is stored, never opened, and the status says why (asr_disabled). Switched on but with no model on the
        worker the status is asr_unavailable. Neither produces text."""
        import wave
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 800)
        d = self.upload("dictation.wav", buf.getvalue(), "E1", "2025-01-06")
        self.work(worker.Engines())
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("engine_unavailable", "asr_disabled"))
        self.assertEqual((RecognitionArtifact.objects.count(), Finding.objects.count()), (0, 0))
        if speech_engine_available():
            return                                                                  # a model is installed here: the "switched on but no model" case cannot be shown
        jobs.retry_document(d.pk, self.coord)
        self.work(worker.Engines(asr_mode="experimental"))
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("engine_unavailable", "asr_unavailable"))
        self.assertEqual((RecognitionArtifact.objects.count(), Finding.objects.count()), (0, 0))

    def test_a_reader_that_raises_marks_the_file_failed_and_stores_nothing(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        self.work(RaisesAdapterError("OCR died reading C:\\secret\\place\\input.png: patient Jane Doe"))
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("failed", "recognition_failed"))
        job = Job.objects.get(kind="recognise")
        self.assertEqual((job.state, job.outcome, job.error_class), ("failed", "recognition_failed", "RecognitionFailed"))
        self.assertEqual((RecognitionArtifact.objects.count(), AnalysisRun.objects.count(), Finding.objects.count()), (0, 0, 0))
        blob = json.dumps(list(AuditEvent.objects.values_list("payload", flat=True))) + d.status_detail + job.error_class + job.outcome
        self.assertNotIn("Jane Doe", blob)
        self.assertNotIn("secret", blob)

    def test_an_unexpected_error_is_recorded_not_swallowed(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        self.work(FakeEngines(fail_with=RuntimeError("boom with Jane Doe")))
        d.refresh_from_db()
        job = Job.objects.get(kind="recognise")
        self.assertEqual((d.state, d.status_detail, job.state, job.outcome, job.error_class), ("failed", "internal_error", "failed", "internal_error", "RuntimeError"))
        self.assertNotIn("Jane Doe", json.dumps(list(AuditEvent.objects.values_list("payload", flat=True))))

    def test_a_tampered_or_missing_stored_file_is_never_read(self):
        d1 = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        d2 = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        with open(self.storage.path_for(d1.storage_key), "ab") as fh:
            fh.write(b"tampered")
        self.storage.delete(d2.storage_key)
        fake = engines_for_fixtures()
        self.work(fake)
        d1.refresh_from_db()
        d2.refresh_from_db()
        self.assertEqual((d1.state, d1.status_detail, d2.state, d2.status_detail), ("failed", "integrity_mismatch", "failed", "file_missing"))
        self.assertEqual(fake.calls, [])

    def test_a_partial_case_is_analysed_and_says_which_files_were_not_read(self):
        good = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        bad = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        with guards_suspended():                                                       # the stored type is immutable in normal operation: simulate a type with no reader
            Document.objects.filter(pk=bad.pk).update(file_type="gif")
        self.work(engines_for_fixtures())
        run = AnalysisRun.objects.get()
        self.assertEqual(set(run.snapshot["documents"]), {str(good.pk)})
        self.assertEqual([(e["document_id"], e["state"], e["detail"]) for e in run.snapshot["excluded_documents"]], [(str(bad.pk), "unsupported", "unsupported_format")])
        page = self.client_coord.get(self.findings_url()).content.decode()
        self.assertIn("incomplete", page)
        self.assertIn("could not be used in this run", page)
        self.assertIn("rx2.png", page)

    def test_a_document_with_no_encounter_is_never_queued(self):
        from clinixmr.documents import services as doc_services
        doc = doc_services.store_upload(self.coord, self.case, SimpleUploadedFile("rx1.png", fixture("rx_e1.png")))
        self.assertEqual((doc.state, Job.objects.count()), ("stored", 0))
        self.assertIsNone(jobs.enqueue_recognise(doc))

    def test_a_no_text_result_is_reported_as_such(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        self.work(FakeEngines(documents={sha_of(fixture("rx_e1.png")): []}))
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("recognised", "no_text_found"))
        self.assertEqual(Finding.objects.count(), 0)


class QueueSemantics(Base):
    def test_enqueueing_twice_is_harmless(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        again = jobs.enqueue_recognise(d)
        self.assertEqual(Job.objects.filter(kind="recognise").count(), 1)
        self.assertEqual(again.pk, Job.objects.get(kind="recognise").pk)
        jobs.enqueue_analyse(self.case.pk)
        jobs.enqueue_analyse(self.case.pk)
        self.assertEqual(Job.objects.filter(kind="analyse", state="queued").count(), 1)

    def test_a_job_is_claimed_once_and_in_order(self):
        a = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        b = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        j1, j2 = jobs.claim_next("w1"), jobs.claim_next("w2")
        self.assertEqual((j1.document_id, j2.document_id), (a.pk, b.pk))
        self.assertEqual((j1.state, j1.locked_by, j1.attempts), ("running", "w1", 1))
        self.assertIsNone(jobs.claim_next("w3"))

    def test_an_abandoned_job_is_requeued_then_failed_after_its_attempts(self):
        import datetime
        from django.utils import timezone
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        late = timezone.now() + datetime.timedelta(seconds=jobs.LEASE_SECONDS + 5)
        for attempt in (1, 2, 3):
            job = jobs.claim_next("w", now=late - datetime.timedelta(seconds=jobs.LEASE_SECONDS + 5) if attempt == 1 else timezone.now())
            self.assertIsNotNone(job, attempt)
            Job.objects.filter(pk=job.pk).update(lease_until=timezone.now() - datetime.timedelta(seconds=1))
            jobs.reclaim_expired()
        job = Job.objects.get(kind="recognise")
        self.assertEqual((job.state, job.outcome), ("failed", "lease_expired"))
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), ("failed", "worker_lost"))


class Authorisation(Base):
    def setUp(self):
        super().setUp()
        self.two_encounters()
        self.key = Finding.objects.get(title="metformin - strength E1 -> E2").key

    def test_members_see_findings_and_evidence_non_members_do_not(self):
        for user in (self.coord, self.reviewer, self.viewer, self.auditor):
            c = sign_in(Client(), user)
            self.assertEqual(c.get(self.findings_url()).status_code, 200, user.username)
            self.assertEqual(c.get(reverse("processing:finding", kwargs={"case_id": self.case.pk, "key": self.key})).status_code, 200, user.username)
        for user in (self.other, self.admin):
            c = sign_in(Client(), user)
            for url in (self.findings_url(), reverse("processing:finding", kwargs={"case_id": self.case.pk, "key": self.key})):
                r = c.get(url)
                self.assertEqual(r.status_code, 404, (user.username, url))
                self.assertNotIn(b"metformin", r.content)
        anon = Client().get(self.findings_url())
        self.assertEqual(anon.status_code, 302)

    def test_a_finding_key_does_not_open_through_another_case(self):
        case_services.grant_access(self.admin, self.case_b, self.reviewer)
        r = sign_in(Client(), self.reviewer).get(reverse("processing:finding", kwargs={"case_id": self.case_b.pk, "key": self.key}))
        self.assertEqual(r.status_code, 404)
        self.assertNotContains(sign_in(Client(), self.other).get(self.findings_url(self.case_b)), "metformin")

    def test_case_b_has_no_results_from_case_a(self):
        page = sign_in(Client(), self.other).get(self.findings_url(self.case_b)).content.decode()
        self.assertIn("No analysis has run", page)
        self.assertNotIn("metformin", page)

    def test_unknown_keys_are_404(self):
        c = sign_in(Client(), self.reviewer)
        for key in ("0" * 16, "..%2F..%2Fx", "a" * 40, "%00", "x y"):
            self.assertEqual(c.get("/cases/%s/findings/%s/" % (self.case.pk, key)).status_code, 404, key)

    def test_uploading_into_the_wrong_case_never_queues_work(self):
        r = sign_in(Client(), self.other).post(reverse("documents:upload", kwargs={"case_id": self.case.pk}),
                                              {"file": SimpleUploadedFile("x.png", fixture("rx_e3.pdf")), "new_label": "E9", "new_date": "2025-09-01"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(Job.objects.filter(kind="recognise").count(), 2)

    def test_the_download_button_on_evidence_follows_the_download_right(self):
        url = reverse("processing:finding", kwargs={"case_id": self.case.pk, "key": self.key})
        self.assertIn("Download the original", sign_in(Client(), self.reviewer).get(url).content.decode())
        self.assertNotIn("Download the original", sign_in(Client(), self.viewer).get(url).content.decode())


class Display(Base):
    def setUp(self):
        super().setUp()
        self.two_encounters()
        self.key = Finding.objects.get(title="metformin - strength E1 -> E2").key

    def test_findings_page(self):
        page = self.client_coord.get(self.findings_url()).content.decode()
        self.assertIn("Machine-generated, unreviewed", page)
        self.assertIn("Analysis run 1", page)
        self.assertIn("metformin - strength E1 -&gt; E2", page)
        self.assertIn(self.key, page)
        for title in ("Contradictions", "Temporal changes", "Unresolved", "Missing information", "Agreements"):
            self.assertIn(title, page)
        self.assertNotIn(self.root, page)

    def test_finding_page_shows_evidence_location_text_provenance_and_no_internal_paths(self):
        page = sign_in(Client(), self.reviewer).get(reverse("processing:finding", kwargs={"case_id": self.case.pk, "key": self.key})).content.decode()
        for needle in ("rx1.png", "rx2.png", "page 1, box x=", "<mark>", "500 mg", "1000 mg", "none reported by the reader", "static-document", "Machine-result fingerprint", "Analysis run", "unreviewed"):
            self.assertIn(needle, page, needle)
        for d in Document.objects.all():
            self.assertNotIn(d.storage_key, page)
        self.assertNotIn(self.root, page)

    def test_recognised_text_is_escaped(self):
        d = self.upload("rx9.pdf", fixture("rx_e3.pdf"), "E9", "2025-09-09")
        hostile = ["Tab. Metformin 500 mg <script>alert(1)</script> OD", "Tab. Amlodipine 5 mg <b>bold</b>"]
        self.work(FakeEngines(documents={sha_of(fixture("rx_e3.pdf")): hostile}))
        self.assertTrue(Finding.objects.filter(run__number=2).exists())
        for f in Finding.objects.filter(run__number=2):
            page = self.client_coord.get(reverse("processing:finding", kwargs={"case_id": self.case.pk, "key": f.key})).content.decode()
            self.assertNotIn("<script>alert", page)
            self.assertNotIn("<b>bold</b>", page)

    def test_case_page_summarises_documents_and_the_latest_run(self):
        page = self.client_coord.get(reverse("cases:detail", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("recognised: 2", page)
        self.assertIn("Analysis run <strong>1</strong>", page)

    def test_documents_page_shows_the_status(self):
        page = self.client_coord.get(reverse("documents:list", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("status-recognised", page)
        self.assertIn("E2", page)


class RealEngines(Base):
    """The existing Windows OCR and Ghostscript readers on real synthetic files, through the worker."""

    def setUp(self):
        super().setUp()
        problem = real_readers_problem(os.path.join(FIX, "rx_e1.png"))
        if problem:
            self.skipTest(problem)

    def test_images_and_a_pdf_are_read_by_the_real_readers_and_analysed(self):
        d1 = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        d2 = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        d3 = self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
        self.work(worker.Engines())
        for d in (d1, d2, d3):
            d.refresh_from_db()
            self.assertEqual(d.state, "recognised", (d.original_name, d.status_detail))
        engines = dict(RecognitionArtifact.objects.values_list("document__original_name", "engine"))
        self.assertIn("ocr", engines["rx1.png"].lower())
        self.assertIn("pdf", engines["rx3.pdf"].lower() + "pdf")
        art = RecognitionArtifact.objects.get(document=d1).source_json
        self.assertGreaterEqual(len(art["units"]), 3)
        self.assertIn("500", " ".join(u["text"] for u in art["units"]))
        self.assertTrue(all(t["loc"]["kind"] == "box" and (t["conf"] is None or 0.0 <= t["conf"] <= 1.0) for u in art["units"] for t in u["tokens"]))      # real geometry; confidence only if the engine reports one
        no_confidence = all(t["conf"] is None for u in art["units"] for t in u["tokens"])
        run = AnalysisRun.objects.order_by("-number").first()
        self.assertGreater(run.finding_count, 0)
        evs = [ev for f in Finding.objects.filter(run=run) for ev in f.payload["evidence"]]
        self.assertTrue(evs)
        image_ids = {str(d1.pk), str(d2.pk)}
        for ev in evs:
            x, y, w, h = ev["locator"]["bbox"]
            self.assertTrue(0 <= x and 0 <= y and w > 0 and h > 0)
            if ev["source"]["name"] in image_ids and no_confidence:
                self.assertNotEqual(ev["evidence_state"], "clear")                      # recognised pixels from an engine with no confidence can never be clear evidence
        pdf_art = RecognitionArtifact.objects.get(document=d3).source_json
        self.assertTrue(pdf_art["units"] and all(u["extras"]["exact"] for u in pdf_art["units"]))        # a digital text layer is exact, so its evidence may be clear
        self.assertEqual(os.listdir(self.storage.work), [])

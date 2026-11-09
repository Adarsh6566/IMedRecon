"""The settled-check race and its relatives, made deterministic: a file finishing while an analysis is being computed or committed, deferral, crashes between a result and the analysis
that must follow it, a lost worker, two analyses at once, and a seeded simulation of several workers. SQLite runs these as ordered steps on one connection (interleavings at job and
transaction granularity); the statement-level interleavings and the row locks themselves are what the PostgreSQL job exists to exercise (test_postgres.py)."""
import datetime
import random
from unittest import mock

from django.utils import timezone

from clinixmr.clinical import worker as clinical_worker
from clinixmr.clinical.testing import FakeEngines, sha_of
from clinixmr.documents.models import Document
from clinixmr.processing import jobs, runner
from clinixmr.processing.models import AnalysisRun, Job, RecognitionArtifact

from .test_orchestration import Three, engines_for_fixtures, fixture
from .test_processing import RX1, RX2, RX3

ACTIVE = ("queued", "running")


def stranded(case):
    """Recognised files that are in no run although nothing is queued or running that could put them in one. Must always be empty."""
    run = AnalysisRun.objects.filter(case=case).order_by("-number").first()
    in_run = set(run.snapshot["documents"]) if run else set()
    missing = [d for d in Document.objects.filter(case=case, state="recognised", encounter__isnull=False) if str(d.pk) not in in_run]
    if missing and not Job.objects.filter(case=case, state__in=ACTIVE).exists():
        return [d.original_name for d in missing]
    return []


class Crash(BaseException):
    """Stands for the process dying: not an Exception, so nothing in the runner can catch it."""


class SettledCheckRace(Three):
    def run_analysis_with_event(self, during, engines=None):
        """Claim the case's analysis job, and run `during()` after its inputs are gathered and before it writes (the window in which the race lives)."""
        real = clinical_worker.analyse

        fired = []

        def spy(*args, **kw):
            if not fired:                                                              # only the first analysis is observed; a nested one runs normally
                fired.append(1)
                during()
            return real(*args, **kw)
        job = jobs.claim_next("w-analyse")
        self.assertEqual(job.kind, "analyse")
        with mock.patch.object(clinical_worker, "analyse", side_effect=spy):
            runner.run(job, engines or engines_for_fixtures())
        return Job.objects.get(pk=job.pk)

    def read_first_two(self):
        d1 = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        d2 = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        fake = engines_for_fixtures()
        for w in ("w1", "w2"):
            runner.run(jobs.claim_next(w), fake)
        return d1, d2, fake

    def test_a_file_that_finishes_while_an_analysis_is_computing_is_in_the_run_that_follows(self):
        d1, d2, fake = self.read_first_two()
        late = {}

        def new_file_arrives_and_is_read():
            late["doc"] = self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
            runner.run(jobs.claim_next("w3"), fake)

        analysis = self.run_analysis_with_event(new_file_arrives_and_is_read, fake)
        self.assertEqual(analysis.outcome, "inputs_changed")                         # the out-of-date result was not written
        self.assertEqual(AnalysisRun.objects.count(), 0)
        self.assertTrue(Job.objects.filter(kind="analyse", state="queued").exists())  # and the analysis that includes the new file is already waiting
        self.assertEqual(stranded(self.case), [])
        self.work(fake)
        run = AnalysisRun.objects.get()
        self.assertEqual(run.number, 1)
        self.assertEqual(set(run.snapshot["documents"]), {str(d1.pk), str(d2.pk), str(late["doc"].pk)})
        self.assertEqual(stranded(self.case), [])

    def test_a_file_that_is_only_queued_during_the_computation_gets_the_next_run(self):
        d1, d2, fake = self.read_first_two()
        late = {}
        analysis = self.run_analysis_with_event(lambda: late.setdefault("doc", self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")), fake)
        self.assertEqual(analysis.outcome, "run_created")                             # its inputs did not change: two files were read, the third is only queued
        run1 = AnalysisRun.objects.get()
        self.assertEqual(set(run1.snapshot["documents"]), {str(d1.pk), str(d2.pk)})
        self.assertEqual(stranded(self.case), [])                                     # the queued file's own job is the pending opportunity
        self.work(fake)
        self.assertEqual(AnalysisRun.objects.count(), 2)
        self.assertEqual(set(AnalysisRun.objects.get(number=2).snapshot["documents"]), {str(d1.pk), str(d2.pk), str(late["doc"].pk)})
        self.assertEqual(stranded(self.case), [])

    def test_an_older_analysis_can_never_become_the_latest_run(self):
        d1, d2, fake = self.read_first_two()
        outcomes = {}

        def newer_analysis_finishes_first():
            doc = self.upload("rx3.pdf", fixture("rx_e3.pdf"), "E3", "2025-07-14")
            runner.run(jobs.claim_next("w3"), fake)                                   # the new file is read ...
            newer = jobs.claim_next("w4")                                             # ... and a second worker analyses it before the first analysis has written anything
            self.assertEqual(newer.kind, "analyse")
            runner.run(newer, fake)
            outcomes["newer"] = Job.objects.get(pk=newer.pk).outcome
            outcomes["doc"] = doc

        older = self.run_analysis_with_event(newer_analysis_finishes_first, fake)
        self.assertEqual((outcomes["newer"], older.outcome), ("run_created", "inputs_changed"))
        self.assertEqual(AnalysisRun.objects.count(), 1)
        self.assertIn(str(outcomes["doc"].pk), AnalysisRun.objects.get().snapshot["documents"])        # the run that exists has every file
        self.work(fake)
        self.assertEqual(AnalysisRun.objects.count(), 1)
        self.assertEqual(Job.objects.filter(kind="analyse").exclude(pk=older.pk).latest("created_at").outcome, "run_exists")

    def test_two_analyses_of_the_same_inputs_at_once_make_one_run(self):
        self.read_first_two()
        fake = engines_for_fixtures()
        seen = {}

        def second_worker_does_the_same_job():
            j = Job.objects.create(kind="analyse", case=self.case)                     # a second analysis job (the first is running, so this is allowed)
            claimed = jobs.claim_next("w-other")
            self.assertEqual(claimed.pk, j.pk)
            runner.run(claimed, fake)
            seen["second"] = Job.objects.get(pk=j.pk).outcome

        first = self.run_analysis_with_event(second_worker_does_the_same_job, fake)
        self.assertEqual((seen["second"], first.outcome), ("run_created", "run_exists"))
        self.assertEqual(AnalysisRun.objects.count(), 1)

    def test_an_analysis_that_deferred_is_not_the_last_word(self):
        d1 = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        d2 = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        fake = engines_for_fixtures()
        r1, r2 = jobs.claim_next("w1"), jobs.claim_next("w2")
        runner.run(r1, fake)
        analyse = jobs.claim_next("w1")
        runner.run(analyse, fake)
        self.assertEqual(analyse.outcome, "deferred")                                  # the second file is still being read
        self.assertFalse(Job.objects.filter(kind="analyse", state__in=ACTIVE).exists())
        self.assertEqual(stranded(self.case), [])                                      # (nothing is stranded: a file is still being read)
        runner.run(r2, fake)                                                            # the second file finishes after the deferral
        self.assertTrue(Job.objects.filter(kind="analyse", state="queued").exists())    # and it queued a new analysis, although one existed before
        self.work(fake)
        self.assertEqual(set(AnalysisRun.objects.get().snapshot["documents"]), {str(d1.pk), str(d2.pk)})

    def test_a_crash_while_a_result_is_being_settled_leaves_neither_a_half_result_nor_a_missing_analysis(self):
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        fake = engines_for_fixtures()
        job = jobs.claim_next("w1")
        with mock.patch.object(runner.jobs, "enqueue_analyse", side_effect=Crash()):
            with self.assertRaises(Crash):
                runner.run(job, fake)                                                   # the process "dies" at the last step of settling
        d.refresh_from_db()
        self.assertEqual((d.state, RecognitionArtifact.objects.count()), ("recognising", 0))     # the whole settle rolled back: not "recognised without an analysis"
        self.assertEqual(Job.objects.get(pk=job.pk).state, "running")
        Job.objects.filter(pk=job.pk).update(lease_until=timezone.now() - datetime.timedelta(seconds=1))
        self.assertEqual(jobs.reclaim_expired(), 1)
        self.work(fake)
        d.refresh_from_db()
        self.assertEqual((d.state, AnalysisRun.objects.count()), ("recognised", 1))
        self.assertEqual(stranded(self.case), [])

    def test_a_file_whose_worker_is_lost_after_a_deferral_still_leads_to_an_analysis(self):
        d1 = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        d2 = self.upload("rx2.png", fixture("rx_e2.png"), "E2", "2025-04-07")
        fake = engines_for_fixtures()
        r1, r2 = jobs.claim_next("w1"), jobs.claim_next("w2")
        runner.run(r1, fake)
        deferred = jobs.claim_next("w1")
        runner.run(deferred, fake)
        self.assertEqual(deferred.outcome, "deferred")
        for _ in range(3):                                                              # the second worker never comes back
            Job.objects.filter(pk=r2.pk).update(lease_until=timezone.now() - datetime.timedelta(seconds=1))
            jobs.reclaim_expired()
            if Job.objects.get(pk=r2.pk).state == "queued":
                jobs.claim_next("w2")
        d2.refresh_from_db()
        self.assertEqual((d2.state, d2.status_detail), ("failed", "worker_lost"))
        self.assertTrue(Job.objects.filter(kind="analyse", state="queued").exists())    # the failure queued the analysis that had been deferred
        self.work(fake)
        run = AnalysisRun.objects.get()
        self.assertEqual(set(run.snapshot["documents"]), {str(d1.pk)})
        self.assertEqual([e["document_id"] for e in run.snapshot["excluded_documents"]], [str(d2.pk)])


class SeededWorkerSimulation(Three):
    """Several workers claim, finish, crash and get reclaimed in a random but reproducible order while files keep arriving. After every step nothing may be stranded; at the end every
    read file is in the latest run, no two runs share their inputs, run numbers are consecutive and each file has exactly one artefact."""

    LABELS = {"E1": "2025-01-06", "E2": "2025-04-07", "E3": "2025-07-14"}

    def simulate(self, seed):
        rng = random.Random(seed)
        docs_text = {}
        engines = FakeEngines()
        engines.documents = docs_text                                                   # shared, so files uploaded later can be added
        uploaded, held, crashes = 0, {}, {}

        def upload():
            nonlocal uploaded
            data = fixture("rx_e1.png") + bytes([uploaded + 1]) * (uploaded + 1)
            docs_text[sha_of(data)] = [RX1, RX2, RX3][uploaded % 3]
            label = rng.choice(sorted(self.LABELS))
            self.upload("f%d.png" % uploaded, data, label, self.LABELS[label])
            uploaded += 1

        def finish_all():
            for w in list(held):
                runner.run(held.pop(w), engines)

        for step in range(70):
            action = rng.choice(["upload", "claim", "claim", "run", "run", "crash", "reclaim"])
            w = rng.choice(["w1", "w2", "w3"])
            if action == "upload" and uploaded < 6:
                upload()
            elif action == "claim" and w not in held:
                job = jobs.claim_next(w)
                if job is not None:
                    held[w] = job
            elif action == "run" and w in held:
                runner.run(held.pop(w), engines)
            elif action == "crash" and w in held:
                job = held[w]
                if job.kind == "recognise" or crashes.get(job.pk, 0) < 1:           # an analysis that kept dying would fail visibly after three attempts; keep this run on the happy path
                    crashes[job.pk] = crashes.get(job.pk, 0) + 1
                    del held[w]
                    Job.objects.filter(pk=job.pk).update(lease_until=timezone.now() - datetime.timedelta(seconds=1))
            elif action == "reclaim":
                jobs.reclaim_expired()
            self.assertEqual(stranded(self.case), [], (seed, step, action))
        while uploaded < 3:
            upload()
        for _ in range(8):                                                              # drain: finish what is held, reclaim what died, run what is queued
            finish_all()
            for j in Job.objects.filter(state="running"):
                Job.objects.filter(pk=j.pk).update(lease_until=timezone.now() - datetime.timedelta(seconds=1))
            jobs.reclaim_expired()
            runner.work("drain", engines)
            if not Job.objects.filter(state__in=ACTIVE).exists():
                break
        self.check_final(seed)

    def check_final(self, seed):
        self.assertFalse(Job.objects.filter(state__in=ACTIVE).exists(), seed)
        docs = list(Document.objects.filter(case=self.case))
        self.assertTrue(docs)
        recognised = {str(d.pk) for d in docs if d.state == "recognised"}
        failed = [d for d in docs if d.state != "recognised"]
        self.assertTrue(all(d.status_detail == "worker_lost" for d in failed), (seed, [(d.state, d.status_detail) for d in failed]))
        runs = list(AnalysisRun.objects.filter(case=self.case).order_by("number"))
        self.assertEqual([r.number for r in runs], list(range(1, len(runs) + 1)), seed)
        self.assertEqual(len({r.inputs_hash for r in runs}), len(runs), seed)           # no duplicate runs
        if recognised:
            self.assertEqual(set(runs[-1].snapshot["documents"]), recognised, seed)      # the latest run has exactly the files that were read
        self.assertEqual(RecognitionArtifact.objects.filter(document__case=self.case).count(), len(recognised), seed)    # one artefact per read file, none doubled, none lost
        self.assertEqual(stranded(self.case), [], seed)

    def test_many_interleavings_of_three_workers(self):
        for seed in range(14):
            with self.subTest(seed=seed):
                self.simulate(seed)
                self.reset_case()

    def reset_case(self):
        """A fresh case for the next seed (machine results are write-once, so use a new case rather than deleting)."""
        from .helpers import make_case
        self.case = make_case(self.coord, "SIM-%d" % (AnalysisRun.objects.count() + Document.objects.count() + 1000 + id(object()) % 100000))

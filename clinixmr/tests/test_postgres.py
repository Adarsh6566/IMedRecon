"""PostgreSQL integration tests. They SKIP on any other database. They have not been executed yet: no PostgreSQL server is available on the development machine,
so their first run is the `postgres` job in .github/workflows/ci.yml. Until that job has run, none of this is verified."""
import os
import threading
import unittest

from django.db import connection, connections
from django.test import TestCase, TransactionTestCase

from clinixmr.accounts.models import Role
from clinixmr.audit import services as audit
from clinixmr.audit.models import AuditEvent
from clinixmr.dbguards import guards_suspended

from .helpers import make_case, make_user

class PurgeableTransactionTestCase(TransactionTestCase):
    """A TransactionTestCase empties every table between tests with TRUNCATE, which the write-once guards refuse by design. The guards are suspended for that clean-up only."""

    def _fixture_teardown(self):
        with guards_suspended():
            super()._fixture_teardown()


ON_POSTGRES = connection.vendor == "postgresql"
needs_pg = unittest.skipUnless(ON_POSTGRES, "PostgreSQL only")


def one(sql, params=()):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


class PostgresIsActuallyInUse(TestCase):
    """Guard against a silent skip. The CI job sets CLINIXMR_REQUIRE_POSTGRES=1; then this test FAILS (it does not skip) unless the run is really on a PostgreSQL server."""

    def test_when_required_the_database_is_postgresql(self):
        if os.environ.get("CLINIXMR_REQUIRE_POSTGRES") != "1":
            self.skipTest("PostgreSQL not required for this run")
        self.assertEqual(connection.vendor, "postgresql", "CLINIXMR_REQUIRE_POSTGRES=1 but the tests ran on %s" % connection.vendor)
        self.assertTrue(one("SHOW server_version")[0])
        self.assertEqual(one("SELECT current_database()")[0].startswith("test_"), True)           # Django's own test database, not the real one


@needs_pg
class SchemaOnPostgres(TestCase):
    def test_column_types(self):
        want = {("accounts_user", "id"): "uuid", ("cases_case", "id"): "uuid", ("cases_case", "created_at"): "timestamp with time zone",
                ("audit_auditevent", "payload"): "jsonb", ("audit_auditevent", "case_id"): "uuid", ("audit_auditevent", "seq"): "bigint"}
        for (table, column), kind in want.items():
            self.assertEqual(one("SELECT data_type FROM information_schema.columns WHERE table_name = %s AND column_name = %s", [table, column])[0], kind, (table, column))

    def test_the_case_insensitive_unique_index_exists(self):
        row = one("SELECT indexdef FROM pg_indexes WHERE indexname = 'case_label_unique_ci'")
        self.assertIsNotNone(row)
        self.assertIn("lower(", row[0].lower())
        self.assertIn("unique", row[0].lower())

    def test_check_constraints_exist_in_the_database(self):
        with connection.cursor() as cur:
            cur.execute("SELECT conname FROM pg_constraint WHERE contype = 'c'")
            names = {r[0] for r in cur.fetchall()}
        self.assertTrue({"user_role_valid", "user_can_approve_only_reviewer", "case_status_valid"} <= names, names)

    def test_membership_unique_constraint_and_foreign_keys(self):
        with connection.cursor() as cur:
            cur.execute("SELECT conname FROM pg_constraint WHERE conrelid = 'cases_caseaccess'::regclass AND contype IN ('u', 'f')")
            names = [r[0] for r in cur.fetchall()]
        self.assertTrue(any(n == "case_access_unique" for n in names), names)
        self.assertGreaterEqual(sum(1 for n in names if "fk" in n), 3)

    def test_the_audit_table_has_no_foreign_keys(self):
        with connection.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_constraint WHERE conrelid = 'audit_auditevent'::regclass AND contype = 'f'")
            self.assertEqual(cur.fetchone()[0], 0)

    def test_case_persistence_round_trip(self):
        coord = make_user("pgcoord", Role.COORDINATOR)
        case = make_case(coord, "PG-ROUND-TRIP")
        self.assertEqual(one("SELECT label, status FROM cases_case WHERE id = %s", [case.pk]), ("PG-ROUND-TRIP", "open"))


@needs_pg
class AuditWritersOnPostgres(PurgeableTransactionTestCase):
    """Concurrent writers must produce one unbroken chain: no fork, no duplicate prev_hash, no gap."""

    def test_the_advisory_lock_is_taken_inside_the_writing_transaction(self):
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as ctx:
            audit.record("lock.probe")
        sql = [q["sql"] for q in ctx.captured_queries]
        lock = next(i for i, q in enumerate(sql) if "pg_advisory_xact_lock" in q)
        insert = next(i for i, q in enumerate(sql) if q.startswith('INSERT INTO "audit_auditevent"'))
        self.assertLess(lock, insert)

    def test_concurrent_writers_do_not_fork_the_chain(self):
        audit.record("seed")
        errors = []

        def work(n):
            try:
                for i in range(6):
                    audit.record("concurrent", worker=n, i=i)
            except Exception as exc:                       # noqa: BLE001
                errors.append(repr(exc))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(120)
        self.assertEqual(errors, [])
        self.assertEqual(AuditEvent.objects.count(), 1 + 8 * 6)
        self.assertTrue(audit.verify_chain())
        prevs = list(AuditEvent.objects.values_list("prev_hash", flat=True))
        self.assertEqual(len(prevs), len(set(prevs)), "two events share a predecessor: the chain forked")

    def test_the_first_writers_on_an_empty_table_do_not_fork_either(self):
        self.assertEqual(AuditEvent.objects.count(), 0)
        errors = []

        def work(n):
            try:
                audit.record("first", worker=n)
            except Exception as exc:                       # noqa: BLE001
                errors.append(repr(exc))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        self.assertEqual(AuditEvent.objects.filter(prev_hash=audit.GENESIS).count(), 1)
        self.assertTrue(audit.verify_chain())

    def test_a_rolled_back_writer_leaves_no_gap_and_releases_the_lock(self):
        from django.db import transaction
        audit.record("before")
        try:
            with transaction.atomic():
                audit.record("rolled.back")
                raise RuntimeError("abort")
        except RuntimeError:
            pass
        audit.record("after")                              # would block forever if the advisory lock were still held
        self.assertEqual(list(AuditEvent.objects.order_by("seq").values_list("type", flat=True)), ["before", "after"])
        self.assertTrue(audit.verify_chain())


@needs_pg
class QueueClaimsOnPostgres(PurgeableTransactionTestCase):
    """Concurrent workers must never hold the same job. Not run yet: first execution is the CI postgres job."""

    def test_concurrent_claims_are_disjoint_and_complete(self):
        from clinixmr.cases import services as case_services
        from clinixmr.documents.models import Document
        from clinixmr.processing import jobs
        from clinixmr.processing.models import Job
        coord = make_user("pgq", Role.COORDINATOR)
        case = make_case(coord, "PG-QUEUE")
        enc = case_services.create_encounter(coord, case, "E1", __import__("datetime").date(2025, 1, 1))
        for i in range(12):
            d = Document.objects.create(case=case, encounter=enc, kind="document", file_type="png", media_type="image/png", original_name="f%d.png" % i, size=1, sha256="%064x" % i,
                                        storage_key="%032x" % i, uploaded_by=coord)
            jobs.enqueue_recognise(d, coord)
        got, errors = [], []

        def work(n):
            try:
                while True:
                    j = jobs.claim_next("w%d" % n)
                    if j is None:
                        return
                    got.append(j.pk)
            except Exception as exc:                       # noqa: BLE001
                errors.append(repr(exc))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(120)
        self.assertEqual(errors, [])
        self.assertEqual(len(got), 12)
        self.assertEqual(len(set(got)), 12, "a job was claimed by two workers")
        self.assertEqual(Job.objects.filter(state="running").count(), 12)


@needs_pg
class QueueSchemaOnPostgres(TestCase):
    def test_partial_unique_indexes_exist_with_their_predicates(self):
        for name, needle in (("job_one_active_recognise_per_document", "queued"), ("job_one_queued_analyse_per_case", "analyse")):
            row = one("SELECT indexdef FROM pg_indexes WHERE indexname = %s", [name])
            self.assertIsNotNone(row, name)
            self.assertIn("unique", row[0].lower())
            self.assertIn("where", row[0].lower())
            self.assertIn(needle, row[0].lower())

    def test_write_once_tables_and_run_uniques_exist(self):
        for name in ("run_number_unique_per_case", "run_inputs_unique_per_case", "finding_key_unique_per_run", "artifact_unique_per_document_engine_config"):
            self.assertIsNotNone(one("SELECT 1 FROM pg_indexes WHERE indexname = %s", [name]), name)


@needs_pg
class ConcurrentWorkersOnPostgres(PurgeableTransactionTestCase):
    """Real parallel workers on real row locks. Not run yet: first execution is the CI postgres job."""

    def setUp(self):
        import shutil
        import tempfile
        from django.test import override_settings
        self.root = tempfile.mkdtemp(prefix="clinixmr-pg-")
        self.addCleanup(shutil.rmtree, self.root, True)
        ov = override_settings(PRIVATE_STORAGE_ROOT=self.root, FILE_UPLOAD_TEMP_DIR=self.root + "/incoming")
        ov.enable()
        self.addCleanup(ov.disable)
        from clinixmr.documents.storage import get_storage
        get_storage()

    def make_documents(self, n):
        import datetime
        from django.core.files.uploadedfile import SimpleUploadedFile
        from clinixmr.cases import services as case_services
        from clinixmr.clinical.testing import FakeEngines, sha_of
        from clinixmr.documents import services as doc_services
        coord = make_user("pgw", Role.COORDINATOR)
        case = make_case(coord, "PG-WORKERS")
        lines = [["Tab. Metformin 500 mg BD", "Tab. Amlodipine 5 mg OD"], ["Tab. Metformin 1000 mg BD", "STOP Tab. Amlodipine 5 mg"], ["Cap. Omeprazole 20 mg OD"]]
        texts, encounters = {}, [case_services.create_encounter(coord, case, "E%d" % k, datetime.date(2025, 1 + k, 1)) for k in range(1, 4)]
        base = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
        for i in range(n):
            data = base + bytes([i + 1]) * (i + 1)
            texts[sha_of(data)] = lines[i % 3]
            doc_services.store_upload(coord, case, SimpleUploadedFile("f%d.png" % i, data), encounter=encounters[i % 3])
        return case, FakeEngines(documents=texts)

    def run_workers(self, engines, n_workers):
        from clinixmr.processing import runner
        errors = []

        def work(k):
            try:
                runner.work("pg-w%d" % k, engines)
            except Exception as exc:                       # noqa: BLE001
                errors.append(repr(exc))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=work, args=(k,)) for k in range(n_workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(300)
        return errors

    def test_parallel_workers_make_one_complete_run_per_distinct_input_set_and_strand_nothing(self):
        from clinixmr.documents.models import Document
        from clinixmr.processing import runner
        from clinixmr.processing.models import AnalysisRun, Job, RecognitionArtifact
        case, engines = self.make_documents(9)
        errors = self.run_workers(engines, 4)
        runner.work("pg-final", engines)                       # anything a worker left behind when the queue looked empty
        self.assertEqual(errors, [])
        self.assertFalse(Job.objects.filter(state__in=["queued", "running"]).exists())
        self.assertEqual(Document.objects.filter(case=case, state="recognised").count(), 9)
        self.assertEqual(RecognitionArtifact.objects.count(), 9)                                   # one artefact per file
        runs = list(AnalysisRun.objects.filter(case=case).order_by("number"))
        self.assertEqual([r.number for r in runs], list(range(1, len(runs) + 1)))
        self.assertEqual(len({r.inputs_hash for r in runs}), len(runs), "two runs were made from the same inputs")
        self.assertEqual(len(runs[-1].snapshot["documents"]), 9, "the latest run does not include every file")
        for earlier in runs[:-1]:
            self.assertTrue(set(earlier.snapshot["documents"]) < set(runs[-1].snapshot["documents"]))   # earlier runs are older, smaller input sets, never a rival "latest"

    def test_a_reclaim_waits_for_a_settling_worker_and_then_changes_nothing(self):
        import datetime
        from django.db import transaction
        from django.utils import timezone
        from clinixmr.processing import jobs
        from clinixmr.processing.models import Job
        case, engines = self.make_documents(1)
        job = jobs.claim_next("slow")
        Job.objects.filter(pk=job.pk).update(lease_until=timezone.now() - datetime.timedelta(seconds=1))      # its lease is over, but it is about to settle
        holding, release, result = threading.Event(), threading.Event(), {}

        def settle():
            try:
                with transaction.atomic():
                    jobs.lock_case(case.pk)
                    assert jobs.owns(job)
                    holding.set()
                    release.wait(30)
                    jobs.finish(job, ok=True, outcome="recognised")
            finally:
                connections.close_all()

        def reclaim():
            try:
                holding.wait(30)
                result["n"] = jobs.reclaim_expired()
            finally:
                connections.close_all()

        t1, t2 = threading.Thread(target=settle), threading.Thread(target=reclaim)
        t1.start()
        t2.start()
        holding.wait(30)
        t2.join(1.5)
        self.assertTrue(t2.is_alive(), "the reclaim did not wait for the worker that was settling")      # blocked on the case row lock
        release.set()
        t1.join(30)
        t2.join(30)
        self.assertEqual(result["n"], 0)                                                              # it found nothing left to reclaim
        self.assertEqual(Job.objects.get(pk=job.pk).outcome, "recognised")


@needs_pg
class LeastPrivilegeRoles(TestCase):
    """The grants of clinixmr.dbroles, applied to throw-away roles inside the test transaction and then checked with the database's own privilege functions and by really trying."""

    def setUp(self):
        from clinixmr import dbroles
        self.dbroles = dbroles
        with connection.cursor() as cur:
            for role in ("cmx_test_web", "cmx_test_worker"):
                cur.execute("CREATE ROLE %s NOLOGIN" % role)
            for sql in dbroles.grant_statements("cmx_test_web", "cmx_test_worker"):
                cur.execute(sql)

    def can(self, role, table, privilege):
        return one("SELECT has_table_privilege(%s, %s, %s)", [role, table, privilege])[0]

    def test_the_web_role_cannot_write_machine_results_or_history(self):
        for t in self.dbroles.WRITE_ONCE_RESULTS:
            for p in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                self.assertFalse(self.can("cmx_test_web", t, p), (t, p))
            self.assertTrue(self.can("cmx_test_web", t, "SELECT"), t)
        self.assertTrue(self.can("cmx_test_web", "audit_auditevent", "INSERT"))
        for p in ("UPDATE", "DELETE", "TRUNCATE"):
            self.assertFalse(self.can("cmx_test_web", "audit_auditevent", p), p)
        self.assertTrue(self.can("cmx_test_web", self.dbroles.REVIEW, "INSERT"))               # a reviewer decides through the web role: insert only, like the audit trail
        for p in ("UPDATE", "DELETE", "TRUNCATE"):
            self.assertFalse(self.can("cmx_test_web", self.dbroles.REVIEW, p), p)
        for p in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            self.assertFalse(self.can("cmx_test_worker", self.dbroles.REVIEW, p), p)            # the worker never writes a human decision
        self.assertTrue(self.can("cmx_test_worker", self.dbroles.REVIEW, "SELECT"))

    def test_the_web_role_deletes_only_sessions_and_access_grants_and_never_documents(self):
        for t in self.dbroles.all_tables():
            allowed = t in self.dbroles.WEB_DELETE
            self.assertEqual(self.can("cmx_test_web", t, "DELETE"), allowed, t)
            self.assertFalse(self.can("cmx_test_web", t, "TRUNCATE"), t)
            self.assertFalse(self.can("cmx_test_web", t, "TRIGGER"), t)
        for t in ("documents_document", "processing_job", "accounts_user", "accounts_mfadevice", "cases_case", "django_session"):
            self.assertTrue(self.can("cmx_test_web", t, "INSERT") and self.can("cmx_test_web", t, "UPDATE"), t)

    def test_the_worker_role_writes_results_and_job_state_but_not_accounts(self):
        for t in self.dbroles.WRITE_ONCE_RESULTS + ("audit_auditevent",):
            self.assertTrue(self.can("cmx_test_worker", t, "INSERT"), t)
            self.assertFalse(self.can("cmx_test_worker", t, "UPDATE") or self.can("cmx_test_worker", t, "DELETE"), t)
        for t in ("processing_job", "documents_document", "cases_case"):
            self.assertTrue(self.can("cmx_test_worker", t, "UPDATE"), t)
        for t in ("accounts_user", "accounts_mfadevice", "accounts_recoverycode", "django_session", "cases_caseaccess"):
            self.assertFalse(self.can("cmx_test_worker", t, "INSERT") or self.can("cmx_test_worker", t, "UPDATE") or self.can("cmx_test_worker", t, "DELETE"), t)
        for t in self.dbroles.all_tables():
            self.assertFalse(self.can("cmx_test_worker", t, "DELETE"), t)
            self.assertFalse(self.can("cmx_test_worker", t, "TRIGGER"), t)

    def test_a_non_owner_role_really_cannot_drop_a_guard_or_rewrite_history(self):
        from django.db import ProgrammingError
        from django.db.utils import InternalError
        user_pk = make_user("rolecheck", Role.ADMIN).pk
        audit.record("role.test", detail="x")
        with connection.cursor() as cur:
            cur.execute("SET LOCAL ROLE cmx_test_web")
            try:
                for sql in ("DROP TRIGGER cmx_audit_auditevent_rows ON audit_auditevent", "UPDATE audit_auditevent SET type = 'x'", "DELETE FROM audit_auditevent",
                            "INSERT INTO processing_finding (id) VALUES (gen_random_uuid())", "ALTER TABLE documents_document DISABLE TRIGGER USER", "TRUNCATE processing_analysisrun"):
                    with self.subTest(sql), self.assertRaises((ProgrammingError, InternalError)), transaction_atomic():
                        cur.execute(sql)
            finally:
                cur.execute("RESET ROLE")
        self.assertTrue(AuditEvent.objects.filter(type="role.test").exists())
        self.assertTrue(user_pk)


def transaction_atomic():
    from django.db import transaction
    return transaction.atomic()


def _three_base():
    from .test_orchestration import Three
    return Three


@needs_pg
class ApplicationRunsUnderLeastPrivilege(_three_base()):
    """The grants of clinixmr.dbroles are only worth something if the application still works with exactly them. The web actions run as the web role and the worker as the worker role
    (SET LOCAL ROLE on the test connection); a missing privilege fails the test, an excess one is caught by LeastPrivilegeRoles."""

    def setUp(self):
        super().setUp()
        from clinixmr import dbroles
        with connection.cursor() as cur:
            for role in ("cmx_run_web", "cmx_run_worker"):
                cur.execute("CREATE ROLE %s NOLOGIN" % role)
            for sql in dbroles.grant_statements("cmx_run_web", "cmx_run_worker"):
                cur.execute(sql)
        self.addCleanup(self.reset_role)

    def as_role(self, role):
        with connection.cursor() as cur:
            cur.execute("RESET ROLE")
            cur.execute("SET LOCAL ROLE %s" % role)

    def reset_role(self):
        with connection.cursor() as cur:
            cur.execute("RESET ROLE")

    def test_upload_process_review_retry_and_reanalyse_with_only_the_granted_privileges(self):
        from django.urls import reverse
        from clinixmr.documents.models import Document
        from clinixmr.processing.models import AnalysisRun
        from .test_processing import engines_for_fixtures
        self.as_role("cmx_run_web")
        self.upload_three()                                                          # sign-in session, upload, job queueing, audit: all as the web role
        self.as_role("cmx_run_worker")
        self.work(engines_for_fixtures())                                            # claim, read, store artefacts, write the run and findings, lease handling: as the worker role
        self.as_role("cmx_run_web")
        self.assertEqual(AnalysisRun.objects.count(), 1)
        page = self.client_coord.get(reverse("processing:findings", kwargs={"case_id": self.case.pk}))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self.client_coord.get(reverse("processing:status", kwargs={"case_id": self.case.pk})).status_code, 200)
        r = self.client_coord.post(reverse("processing:reanalyse", kwargs={"case_id": self.case.pk}))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Document.objects.filter(state="recognised").count(), 3)
        self.assertTrue(audit.verify_chain())

    def test_the_web_role_cannot_forge_a_result_even_through_the_orm(self):
        from django.db import ProgrammingError, transaction
        from clinixmr.processing.models import AnalysisRun
        self.as_role("cmx_run_web")
        with self.assertRaises(ProgrammingError), transaction.atomic():
            AnalysisRun.objects.create(case=self.case, number=1, inputs_hash="0" * 64, pipeline={}, snapshot={}, finding_count=0)

    def test_the_worker_role_cannot_touch_accounts_or_the_audit_history(self):
        from django.db import ProgrammingError, transaction
        self.as_role("cmx_run_worker")
        for sql in ("UPDATE accounts_user SET role = 'admin'", "DELETE FROM django_session", "UPDATE audit_auditevent SET type = 'x'", "INSERT INTO accounts_mfadevice (user_id) VALUES (gen_random_uuid())"):
            with self.subTest(sql), self.assertRaises(ProgrammingError), transaction.atomic(), connection.cursor() as cur:
                cur.execute(sql)


@needs_pg
class LockOrderOnPostgres(PurgeableTransactionTestCase):
    """The deployed stack returned HTTP 500 for an upload while the worker was busy: the web transaction held the audit advisory lock and then needed FOR KEY SHARE on the case row at COMMIT,
    the worker held the case row FOR UPDATE and then wanted the advisory lock, and PostgreSQL broke the cycle by failing the web transaction. Foreign keys are now checked before the
    advisory lock is taken, so both writers take the case row first and the advisory lock second. This test builds exactly that interleaving."""

    def test_a_web_writer_and_a_worker_that_holds_the_case_row_do_not_deadlock(self):
        import datetime
        from django.db import transaction

        from clinixmr.cases.models import Case, Encounter
        user = make_user("coord.lock", Role.COORDINATOR)
        case = make_case(user, "LOCK-ORDER")
        worker_has_case_row, web_has_advisory = threading.Event(), threading.Event()
        errors = []

        def worker():                                                       # recognise/analyse settle: case row FOR UPDATE, then an audit event
            try:
                with transaction.atomic():
                    Case.objects.select_for_update().get(pk=case.pk)
                    worker_has_case_row.set()
                    web_has_advisory.wait(3)                                  # in the old order the web writer holds the advisory lock by now
                    audit.record("worker.event", case=case)
            except Exception as exc:                                          # noqa: BLE001
                errors.append("worker: " + repr(exc))
            finally:
                connections.close_all()

        def web():                                                          # upload: rows with foreign keys to the case, an audit event, then COMMIT
            try:
                worker_has_case_row.wait(10)
                with transaction.atomic():
                    Encounter.objects.create(case=case, label="E1", date=datetime.date(2025, 1, 6), created_by=user)
                    audit.record("web.event", case=case)
                    web_has_advisory.set()
            except Exception as exc:                                          # noqa: BLE001
                errors.append("web: " + repr(exc))
            finally:
                web_has_advisory.set()
                connections.close_all()

        threads = [threading.Thread(target=worker), threading.Thread(target=web)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(sorted(AuditEvent.objects.filter(case_id=case.pk).values_list("type", flat=True)), ["case.created", "web.event", "worker.event"])      # case.created: from creating the case
        self.assertTrue(audit.verify_chain())


@needs_pg
class UploadStressOnPostgres(PurgeableTransactionTestCase):
    """The upload-500 regression as a stress test. Uploads arrive from several connections at once while a worker thread claims, reads and analyses the same case, for several rounds. Any
    OperationalError at COMMIT (a deadlock the database resolved by failing one writer, the earlier HTTP 500) is an error here. Passing once is NOT proof (the original failure was
    intermittent); the interleaving that caused it is pinned deterministically by LockOrderOnPostgres, and this test gives the stack-level coverage over many random interleavings."""

    ROUNDS, THREADS, PER_THREAD = 3, 5, 4

    def png(self, n):
        import struct
        import zlib
        width, height = 40 + n, 30 + (n % 7)
        raw = b"".join(b"\x00" + b"\xff\xff\xff" * width for _ in range(height))

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

    def test_parallel_uploads_while_a_worker_processes_never_fail_at_commit(self):
        import shutil
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings

        from clinixmr.cases import services as case_services
        from clinixmr.clinical.testing import FakeEngines, sha_of
        from clinixmr.documents import services as doc_services
        from clinixmr.documents.models import Document
        from clinixmr.processing import runner
        from clinixmr.processing.models import AnalysisRun, Job

        root = tempfile.mkdtemp(prefix="clinixmr-stress-")
        self.addCleanup(shutil.rmtree, root, True)
        with override_settings(PRIVATE_STORAGE_ROOT=root, FILE_UPLOAD_TEMP_DIR=os.path.join(root, "incoming")):
            user = make_user("coord.stress", Role.COORDINATOR)
            errors, lock = [], threading.Lock()
            total = 0
            for rnd in range(self.ROUNDS):
                case = make_case(user, "STRESS-%d" % rnd)
                blobs = {n: self.png(rnd * 1000 + n) for n in range(self.THREADS * self.PER_THREAD + 1)}
                engines = FakeEngines(documents={sha_of(b): ["Tab. Metformin 500 mg BD after food"] for b in blobs.values()})
                first = doc_services.store_upload(user, case, SimpleUploadedFile("first.png", blobs[0]), new_encounter=("E1", datetime_date(2025, 1, 6)))
                enc = first.encounter
                uploads_done = threading.Event()

                def uploader(t):
                    try:
                        for i in range(self.PER_THREAD):
                            n = 1 + t * self.PER_THREAD + i
                            doc_services.store_upload(user, case, SimpleUploadedFile("u%d.png" % n, blobs[n]), encounter=enc)
                    except Exception as exc:                                   # noqa: BLE001
                        with lock:
                            errors.append("upload: " + repr(exc))
                    finally:
                        connections.close_all()

                def worker():
                    try:
                        idle_since = None
                        while True:
                            if runner.work("stress-worker", engines, max_jobs=1) == 0:
                                if uploads_done.is_set():
                                    pending = Job.objects.filter(case=case, state__in=["queued", "running"]).count()
                                    if pending == 0:
                                        break
                                import time
                                time.sleep(0.02)
                    except Exception as exc:                                   # noqa: BLE001
                        with lock:
                            errors.append("worker: " + repr(exc))
                    finally:
                        connections.close_all()

                wt = threading.Thread(target=worker)
                ts = [threading.Thread(target=uploader, args=(t,)) for t in range(self.THREADS)]
                wt.start()
                for t in ts:
                    t.start()
                for t in ts:
                    t.join(180)
                uploads_done.set()
                wt.join(180)
                self.assertFalse(wt.is_alive() or any(t.is_alive() for t in ts), "a thread did not finish: a lock wait that never ended")
                total += len(blobs)
                self.assertEqual(Document.objects.filter(case=case, state="recognised").count(), len(blobs), "round %d: every upload must be read exactly once" % rnd)
                self.assertGreaterEqual(AnalysisRun.objects.filter(case=case).count(), 1)
            self.assertEqual(errors, [])
            self.assertTrue(audit.verify_chain())
            self.assertEqual(Document.objects.count(), total)


def datetime_date(y, m, d):
    import datetime
    return datetime.date(y, m, d)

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

from .helpers import make_case, make_user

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
class AuditWritersOnPostgres(TransactionTestCase):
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
class QueueClaimsOnPostgres(TransactionTestCase):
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

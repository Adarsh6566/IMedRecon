"""The database itself refuses to change what must not change. Every test here goes AROUND the application's Python guards (raw SQL, plain querysets), which is exactly what the
triggers are for. On SQLite (local) and PostgreSQL (CI) the same rules are installed by the same migration."""
import datetime
import uuid

from django.db import IntegrityError, connection, models, transaction
from django.test import TestCase

from clinixmr import dbguards
from clinixmr.audit.models import AuditEvent
from clinixmr.cases.models import Case, Encounter
from clinixmr.documents.models import Document
from clinixmr.processing.models import AnalysisRun, Finding, Job, RecognitionArtifact

from .test_orchestration import Three
from .test_processing import engines_for_fixtures
from .test_postgres import ON_POSTGRES, needs_pg


def refused(test, sql, params=()):
    """Run raw SQL that must be refused by the database, inside a savepoint so the surrounding test transaction survives."""
    with test.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute(sql, params)


def plain(model):
    """A queryset that is NOT the model's protective one: whatever SQL the ORM produces goes to the database."""
    return models.QuerySet(model)


class Guarded(Three):
    def setUp(self):
        super().setUp()
        self.upload_three()
        self.work(engines_for_fixtures())
        self.run_row = AnalysisRun.objects.get()
        self.finding = Finding.objects.first()
        self.artifact = RecognitionArtifact.objects.first()
        self.doc = Document.objects.first()


class WriteOnceRows(Guarded):
    def test_the_guards_exist_after_all_migrations(self):
        with connection.cursor() as cur:
            if connection.vendor == "sqlite":
                cur.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            else:
                cur.execute("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
            have = {r[0] for r in cur.fetchall()}
        for table in dbguards.WRITE_ONCE:
            if connection.vendor == "sqlite":
                self.assertIn("cmx_%s_no_update" % table, have)
                self.assertIn("cmx_%s_no_delete" % table, have)
            else:
                self.assertIn("cmx_%s_rows" % table, have)
                self.assertIn("cmx_%s_truncate" % table, have)
        self.assertGreaterEqual(len(have), 10)
        review = dbguards.REVIEW_TABLE                                      # review decisions are append-only and belong to their run's case (installed by processing migration 0004)
        if connection.vendor == "sqlite":
            self.assertTrue({"cmx_%s_no_update" % review, "cmx_%s_no_delete" % review, "cmx_review_same_case"} <= have)
        else:
            self.assertTrue({"cmx_%s_rows" % review, "cmx_%s_truncate" % review, "cmx_review_guard_rows"} <= have)

    def test_audit_events_cannot_be_updated_or_deleted_by_sql(self):
        seq = AuditEvent.objects.first().seq
        refused(self, "UPDATE audit_auditevent SET payload = '{}' WHERE seq = %s", [seq])
        refused(self, "UPDATE audit_auditevent SET hash = 'f' WHERE seq = %s", [seq])
        refused(self, "DELETE FROM audit_auditevent WHERE seq = %s", [seq])
        refused(self, "DELETE FROM audit_auditevent")
        self.assertTrue(AuditEvent.objects.filter(seq=seq).exists())

    def test_audit_events_can_still_be_appended(self):
        from clinixmr.audit import services as audit
        before = AuditEvent.objects.count()
        audit.record("security.test", detail="x")
        self.assertEqual(AuditEvent.objects.count(), before + 1)
        self.assertTrue(audit.verify_chain())

    def test_machine_results_cannot_be_changed_around_the_python_guard(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            plain(AnalysisRun).filter(pk=self.run_row.pk).update(inputs_hash="0" * 64)
        with self.assertRaises(IntegrityError), transaction.atomic():
            plain(Finding).filter(pk=self.finding.pk).update(title="forged")
        with self.assertRaises(IntegrityError), transaction.atomic():
            plain(RecognitionArtifact).filter(pk=self.artifact.pk).update(source_json={"forged": True})
        refused(self, "UPDATE processing_analysisrun SET snapshot = '{}'")
        refused(self, "UPDATE processing_finding SET payload = '{}'")
        refused(self, "UPDATE processing_recognitionartifact SET unit_count = 0")

    def test_machine_results_cannot_be_deleted(self):
        refused(self, "DELETE FROM processing_finding")
        refused(self, "DELETE FROM processing_analysisrun")
        refused(self, "DELETE FROM processing_recognitionartifact")
        with self.assertRaises(IntegrityError), transaction.atomic():
            plain(Finding).filter(pk=self.finding.pk)._raw_delete(connection.alias)
        self.assertEqual((AnalysisRun.objects.count(), Finding.objects.exists(), RecognitionArtifact.objects.exists()), (1, True, True))

    def test_results_are_still_written_normally(self):
        self.assertGreater(Finding.objects.count(), 0)         # the whole pipeline ran through the triggers in setUp

    def test_suspending_the_guards_is_scoped_and_they_come_back(self):
        with dbguards.guards_suspended():
            with connection.cursor() as cur:
                cur.execute("UPDATE processing_finding SET title = 'x' WHERE id = %s", [self.finding.pk.hex if connection.vendor == "sqlite" else str(self.finding.pk)])
        refused(self, "UPDATE processing_finding SET title = 'y'")

    @needs_pg
    def test_truncate_is_refused_on_postgresql(self):
        with connection.cursor() as cur:
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")            # TRUNCATE is refused for pending deferred-constraint events otherwise, which would hide the guard
        for table in dbguards.WRITE_ONCE:
            refused(self, "TRUNCATE %s CASCADE" % table)


class DocumentIdentity(Guarded):
    def test_what_identifies_the_uploaded_bytes_never_changes(self):
        for column, value in (("sha256", "0" * 64), ("storage_key", "k" * 32), ("size", 1), ("file_type", "gif"), ("kind", "history"), ("media_type", "x/y")):
            with self.subTest(column), self.assertRaises(IntegrityError), transaction.atomic():
                Document.objects.filter(pk=self.doc.pk).update(**{column: value})
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.filter(pk=self.doc.pk).update(case=self.case_b)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.filter(pk=self.doc.pk).update(uploaded_by=self.admin)

    def test_workflow_state_may_change(self):
        Document.objects.filter(pk=self.doc.pk).update(status_detail="note")
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.status_detail, "note")

    def test_a_document_row_cannot_be_deleted(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.filter(pk=self.doc.pk)._raw_delete(connection.alias)
        refused(self, "DELETE FROM documents_document")

    def test_an_encounter_once_set_cannot_be_swapped_but_can_be_set_when_empty(self):
        other_enc = Encounter.objects.create(case=self.case, label="E9", date=datetime.date(2025, 9, 1), created_by=self.coord)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.filter(pk=self.doc.pk).update(encounter=other_enc)
        loose = Document.objects.create(case=self.case, kind="document", file_type="png", media_type="image/png", original_name="x.png", size=5, sha256="a" * 64,
                                        storage_key="b" * 32, uploaded_by=self.coord)
        Document.objects.filter(pk=loose.pk).update(encounter=other_enc)
        loose.refresh_from_db()
        self.assertEqual(loose.encounter_id, other_enc.pk)

    def test_an_encounter_cannot_move_to_another_case(self):
        enc = Encounter.objects.filter(case=self.case).first()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Encounter.objects.filter(pk=enc.pk).update(case=self.case_b)


class SameCaseIntegrity(Guarded):
    def test_a_document_cannot_use_an_encounter_of_another_case(self):
        foreign = Encounter.objects.create(case=self.case_b, label="X1", date=datetime.date(2025, 1, 1), created_by=self.other)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.create(case=self.case, encounter=foreign, kind="document", file_type="png", media_type="image/png", original_name="x.png", size=5,
                                    sha256="c" * 64, storage_key="d" * 32, uploaded_by=self.coord)
        loose = Document.objects.create(case=self.case, kind="document", file_type="png", media_type="image/png", original_name="y.png", size=5, sha256="e" * 64,
                                        storage_key="f" * 32, uploaded_by=self.coord)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.filter(pk=loose.pk).update(encounter=foreign)

    def test_a_finding_must_carry_its_runs_case(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Finding.objects.create(run=self.run_row, case=self.case_b, key="K" * 8, fingerprint="f", group="g", kind="k", title="t", payload={})
        Finding.objects.create(run=self.run_row, case=self.case, key="K" * 8, fingerprint="f", group="g", kind="k", title="t", payload={})

    def test_a_job_must_carry_its_documents_case(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Job.objects.create(kind="recognise", case=self.case_b, document=self.doc)

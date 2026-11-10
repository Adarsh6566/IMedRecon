"""Integrity report for a deployment or a restored backup. Prints one JSON object and exits 1 when anything is wrong.

    python manage.py verify_integrity [--no-files]

Checks: the audit hash chain; every document's stored bytes exist and match the SHA-256 and size recorded at upload; every recognised document has its artefact; every analysis run
has the number of findings it recorded; run numbers are consecutive per case. It also reports counts and the audit head hash, which a restore drill compares with the source system.
Read-only: it changes nothing.
"""
import hashlib
import json

from django.core.management.base import BaseCommand
from django.db.models import Count

from clinixmr.audit import services as audit
from clinixmr.audit.models import AuditEvent
from clinixmr.documents.models import Document
from clinixmr.documents.storage import StorageError, get_storage
from clinixmr.processing.models import AnalysisRun, Finding, RecognitionArtifact


class Command(BaseCommand):
    help = "Verify audit chain, stored files and machine results; print a JSON report; exit 1 on any problem."

    def add_arguments(self, parser):
        parser.add_argument("--no-files", action="store_true", help="skip reading stored files (database checks only)")

    def handle(self, *args, no_files, **options):
        problems = []
        if not audit.verify_chain():
            problems.append("audit_chain_broken")
        files_checked = 0
        if not no_files:
            storage = get_storage()
            for doc in Document.objects.order_by("uploaded_at").iterator():
                try:
                    h, n = hashlib.sha256(), 0
                    with storage.open(doc.storage_key) as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            h.update(chunk)
                            n += len(chunk)
                except (StorageError, FileNotFoundError, OSError):
                    problems.append("file_missing:%s" % doc.pk)
                    continue
                files_checked += 1
                if h.hexdigest() != doc.sha256 or n != doc.size:
                    problems.append("file_altered:%s" % doc.pk)
        for doc in Document.objects.filter(state="recognised"):
            if not RecognitionArtifact.objects.filter(document=doc).exists():
                problems.append("recognised_without_artifact:%s" % doc.pk)
        per_run = {r["run_id"]: r["n"] for r in Finding.objects.values("run_id").annotate(n=Count("id"))}
        by_case = {}
        for run in AnalysisRun.objects.order_by("case_id", "number"):
            if per_run.get(run.pk, 0) != run.finding_count:
                problems.append("finding_count_mismatch:%s" % run.pk)
            by_case.setdefault(run.case_id, []).append(run.number)
        for case_id, numbers in by_case.items():
            if numbers != list(range(1, len(numbers) + 1)):
                problems.append("run_numbers_not_consecutive:%s" % case_id)
        head = AuditEvent.objects.order_by("-seq").values_list("hash", flat=True).first()
        report = {"ok": not problems, "problems": problems, "audit_events": AuditEvent.objects.count(), "audit_head": head, "documents": Document.objects.count(),
                  "files_checked": files_checked, "artifacts": RecognitionArtifact.objects.count(), "runs": AnalysisRun.objects.count(), "findings": Finding.objects.count()}
        self.stdout.write(json.dumps(report, sort_keys=True))
        if problems:
            raise SystemExit(1)

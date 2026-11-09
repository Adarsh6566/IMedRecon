"""Runs one claimed job. Worker process only: it imports the clinical worker adapter (and through it the intelligence package) and opens untrusted files.

recognise: verify the stored file against its recorded SHA-256, stage a scratch copy with a safe extension, read it with the matching existing reader, store the result as an
immutable RecognitionArtifact. Unsupported formats, missing engines and reader failures set an explicit document status and store nothing.
analyse: gather the case's artefacts, skip (and list) documents that were not read, run the existing ingestion -> timeline -> reconciliation pipeline on them and store an immutable
AnalysisRun with its findings. The same inputs always map to the same run (inputs hash), so repeating a job creates nothing new.
"""
import hashlib
import json
import logging

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from clinixmr.audit import services as audit
from clinixmr.clinical import artifacts, worker
from clinixmr.documents.models import Document
from clinixmr.documents.storage import StorageError, get_storage

from . import jobs
from .models import AnalysisRun, Finding, Job, RecognitionArtifact

log = logging.getLogger("clinixmr.processing")


def run(job, engines):
    try:
        if job.kind == Job.Kind.RECOGNISE:
            return _recognise(job, engines)
        return _analyse(job)
    except Exception as exc:                       # noqa: BLE001  anything unexpected is recorded, never swallowed into a result
        log.error("job %s failed unexpectedly: %s", job.pk, type(exc).__name__)
        if job.document_id:
            jobs.set_document_state(job.document, Document.State.FAILED, "internal_error")
        jobs.finish(job, ok=False, outcome="internal_error", error_class=type(exc).__name__)
        audit.record("job.failed", case=job.case_id, job=str(job.pk), kind=job.kind, reason="internal_error", error=type(exc).__name__)
        return job


def _sha256(handle):
    h = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1 << 20), b""):
        h.update(chunk)
    return h.hexdigest()


def _not_read(job, doc, state, code, error_class=""):
    jobs.set_document_state(doc, state, code)
    jobs.finish(job, ok=False, outcome=code, error_class=error_class)
    audit.record("document.not_recognised", case=job.case_id, document=str(doc.pk), reason=code, state=state)
    jobs.enqueue_analyse(job.case_id)             # the case still needs an analysis that lists this file as not read
    return job


def _recognise(job, engines):
    doc = Document.objects.select_related("encounter").get(pk=job.document_id)
    jobs.set_document_state(doc, Document.State.RECOGNISING)
    route = worker.ROUTES.get(doc.file_type)
    if route is None:
        return _not_read(job, doc, Document.State.UNSUPPORTED, "unsupported_format")
    storage = get_storage()
    try:
        with storage.open(doc.storage_key) as fh:
            if _sha256(fh) != doc.sha256:
                return _not_read(job, doc, Document.State.FAILED, "integrity_mismatch")
    except (StorageError, FileNotFoundError):
        return _not_read(job, doc, Document.State.FAILED, "file_missing")
    try:
        with storage.stage(doc.storage_key, route[1]) as staged:
            source = worker.recognise(engines, staged, doc.file_type, worker.provisional_source_id(doc.pk))
    except worker.Unsupported:
        return _not_read(job, doc, Document.State.UNSUPPORTED, "unsupported_format")
    except worker.EngineUnavailable as exc:
        return _not_read(job, doc, Document.State.ENGINE_UNAVAILABLE, exc.code)
    except worker.RecognitionFailed as exc:
        log.info("recognition failed document=%s code=%s", doc.pk, exc.code)
        return _not_read(job, doc, Document.State.FAILED, exc.code, "RecognitionFailed")
    dump = artifacts.dump_source(source)
    with transaction.atomic():
        RecognitionArtifact.objects.get_or_create(document=doc, engine=dump["engine"], config_hash=artifacts.config_hash(dump),
                                                  defaults={"engine_version": dump["engine_version"] or "", "source_json": dump, "unit_count": len(dump["units"])})
    jobs.set_document_state(doc, Document.State.RECOGNISED, "" if dump["units"] else "no_text_found")
    jobs.finish(job, ok=True, outcome="recognised")
    audit.record("document.recognised", case=job.case_id, document=str(doc.pk), engine=dump["engine"], units=len(dump["units"]))
    jobs.enqueue_analyse(job.case_id)
    return job


def _patient_id(case_id):
    return "C" + str(case_id).replace("-", "")[:8].upper()


def _analyse(job):
    case_id = job.case_id
    docs = list(Document.objects.filter(case_id=case_id).select_related("encounter").order_by("uploaded_at", "id"))
    usable, excluded = [], []
    for d in docs:
        if d.state == Document.State.RECOGNISED and d.encounter_id:
            art = RecognitionArtifact.objects.filter(document=d).order_by("created_at").first()
            if art is not None:
                usable.append((d, art))
                continue
        excluded.append({"document_id": str(d.pk), "name": d.original_name, "state": d.state if d.encounter_id else "no_encounter", "detail": d.status_detail})
    if not usable:
        jobs.finish(job, ok=True, outcome="no_inputs")
        return job
    by_enc = {}
    for d, art in usable:
        by_enc.setdefault(d.encounter, []).append((d, art))
    ordered = sorted(by_enc, key=lambda e: (e.date, e.label))
    versions = worker.pipeline_versions()
    inputs = {"pipeline": versions, "encounters": [{"label": e.label, "date": e.date.isoformat(), "documents": [{"id": str(d.pk), "sha256": d.sha256, "artifact": str(a.pk), "kind": d.kind}
                                                                                                           for d, a in by_enc[e]]} for e in ordered]}
    inputs_hash = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode("utf-8")).hexdigest()
    existing = AnalysisRun.objects.filter(case_id=case_id, inputs_hash=inputs_hash).first()
    if existing is not None:
        jobs.finish(job, ok=True, outcome="run_exists")
        return job
    encounters = [{"label": e.label, "date": e.date.isoformat(), "sources": [{"document_id": d.pk, "kind": d.kind, "artifact": a.source_json} for d, a in by_enc[e]]} for e in ordered]
    result, versions = worker.analyse(_patient_id(case_id), encounters)
    engines_used = {str(d.pk): {"engine": a.engine, "engine_version": a.engine_version, "artifact": str(a.pk), "units": a.unit_count} for d, a in usable}
    documents = {str(d.pk): {"name": d.original_name, "file_type": d.file_type, "kind": d.kind, "sha256": d.sha256, "encounter": d.encounter.label, "encounter_date": d.encounter.date.isoformat()}
                 for d, _ in usable}
    snapshot = {"documents": documents, "excluded_documents": excluded, "events": result["events"], "timeline": result["timeline"], "ingest_problems": result["ingest_problems"],
                "source_map": result["source_map"], "inputs": inputs}
    with transaction.atomic():
        number = (AnalysisRun.objects.filter(case_id=case_id).aggregate(m=Max("number"))["m"] or 0) + 1
        run_row = AnalysisRun.objects.create(case_id=case_id, number=number, inputs_hash=inputs_hash, pipeline=dict(versions, engines=engines_used), snapshot=snapshot,
                                             finding_count=len(result["findings"]))
        Finding.objects.bulk_create([Finding(run=run_row, case_id=case_id, key=f["id"], fingerprint=f["fingerprint"], group=f["group"], kind=f["kind"], routine=bool(f["routine"]),
                                             title=f["title"][:200], payload=f) for f in result["findings"]])
        audit.record("analysis.run_created", case=case_id, run=number, findings=len(result["findings"]))
    jobs.finish(job, ok=True, outcome="run_created")
    return job


def work(worker_id, engines, max_jobs=None, once=False):
    """Process queued jobs. Returns the number of jobs run. `once` stops when the queue is empty."""
    done = 0
    while max_jobs is None or done < max_jobs:
        job = jobs.claim_next(worker_id)
        if job is None:
            break
        run(job, engines)
        done += 1
    return done

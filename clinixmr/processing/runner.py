"""Runs one claimed job. Worker process only: it imports the clinical worker adapter (and through it the intelligence package) and opens untrusted files.

recognise: verify the stored file against its recorded SHA-256, stage a scratch copy with a safe extension, read it with the matching existing reader, store the result as an
immutable RecognitionArtifact. Unsupported formats, missing engines and reader failures set an explicit document status and store nothing.
analyse: only when no file of the case is still queued or being read (otherwise the job ends as `deferred`; the last file to finish queues the analysis that runs). It gathers the
case's artefacts, lists documents that were not read, runs the existing ingestion -> timeline -> reconciliation pipeline on the rest and stores an immutable AnalysisRun with its
findings, all in one transaction. The same inputs always map to the same run (inputs hash), so repeating a job creates nothing.

Safety under crashes and repeats: results are written in one transaction together with a check that this worker still holds the claim (`jobs.owns`), a document only moves out of the
state the job expects, artefacts are unique per (document, engine, config) and a second reading never replaces the first, and run numbering is serialised per case. A job that is run
twice, or by a worker whose lease was reclaimed, therefore changes nothing the second time.
"""
import hashlib
import json
import logging
import time

from django.db import IntegrityError, transaction
from django.db.models import Max

from clinixmr.audit import services as audit
from clinixmr.clinical import artifacts, worker
from clinixmr.documents.models import Document
from clinixmr.documents.storage import StorageError, get_storage

from . import jobs
from .models import AnalysisRun, Finding, Job, RecognitionArtifact

log = logging.getLogger("clinixmr.processing")
WAITING = [Document.State.QUEUED, Document.State.RECOGNISING]


def run(job, engines):
    started = time.monotonic()
    result = _run(job, engines)
    final = Job.objects.filter(pk=job.pk).values("state", "outcome", "attempts").first() or {}
    level = logging.WARNING if final.get("state") == "failed" else logging.INFO
    log.log(level, "job finished", extra={"job": str(job.pk), "kind": job.kind, "case": str(job.case_id), "state": final.get("state"), "outcome": final.get("outcome"),
                                          "attempts": final.get("attempts"), "ms": int((time.monotonic() - started) * 1000)})
    return result


def _run(job, engines):
    try:
        if job.kind == Job.Kind.RECOGNISE:
            return _recognise(job, engines)
        return _analyse(job)
    except Exception as exc:                       # noqa: BLE001  anything unexpected is recorded, never swallowed into a result
        log.error("job %s failed unexpectedly: %s", job.pk, type(exc).__name__)
        with transaction.atomic():
            jobs.lock_case(job.case_id)
            if not jobs.owns(job):
                return job
            if job.document_id:
                jobs.set_document_state_if(job.document_id, WAITING, Document.State.FAILED, "internal_error")
            jobs.finish(job, ok=False, outcome="internal_error", error_class=type(exc).__name__)
            audit.record("job.failed", case=job.case_id, job=str(job.pk), kind=job.kind, reason="internal_error", error=type(exc).__name__)
        return job


def _sha256(handle):
    h = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1 << 20), b""):
        h.update(chunk)
    return h.hexdigest()


def _settle(job, doc, state, detail, outcome, ok, error_class="", dump=None, sandbox=""):
    """Record the end of a recognise job: artefact (if any), document state and job outcome, atomically, and only if this worker still holds the claim."""
    with transaction.atomic():
        jobs.lock_case(job.case_id)
        if not jobs.owns(job):
            log.info("job %s: claim lost, result discarded", job.pk)
            return job
        if dump is not None:
            RecognitionArtifact.objects.get_or_create(document=doc, engine=dump["engine"], config_hash=artifacts.config_hash(dump),
                                                      defaults={"engine_version": dump["engine_version"] or "", "source_json": dump, "unit_count": len(dump["units"])})
        jobs.set_document_state_if(doc.pk, WAITING, state, detail)
        jobs.finish(job, ok=ok, outcome=outcome, error_class=error_class)
        if state == Document.State.RECOGNISED:
            audit.record("document.recognised", case=job.case_id, document=str(doc.pk), engine=(dump or {}).get("engine", "stored"), units=len((dump or {}).get("units", [])), isolation=sandbox or "none")
        else:
            audit.record("document.not_recognised", case=job.case_id, document=str(doc.pk), reason=outcome, state=state, isolation=sandbox or "none")
        jobs.enqueue_analyse(job.case_id)         # in the same transaction as the result: a file is never read without an analysis being queued, whatever happens next
    return job


def _speech_vocabulary(doc):
    """The medication names a speech prompt may use: names the parser finds in the artefacts of this case's NON-dictation documents that have ALREADY been recognised when this job runs (never
    documents that arrive later, never another case, never this recording's own output). Empty when there is none: then no prompt is given."""
    dumps = [a.source_json for a in RecognitionArtifact.objects.filter(document__case_id=doc.case_id, document__state=Document.State.RECOGNISED).exclude(document__kind=Document.Kind.DICTATION)
             .exclude(document_id=doc.pk).order_by("created_at")]
    return tuple(worker.case_vocabulary(dumps))


def _recognise(job, engines):
    doc = Document.objects.select_related("encounter").get(pk=job.document_id)
    stored = RecognitionArtifact.objects.filter(document=doc).order_by("created_at").first()
    if stored is not None:                         # repeated execution, or a crash after the artefact was stored: do not read again, do not replace
        return _settle(job, doc, Document.State.RECOGNISED, "" if stored.unit_count else "no_text_found", "already_recognised", True)
    with transaction.atomic():                     # a worker that lost its claim stops here, before it reads anything or touches the document
        jobs.lock_case(job.case_id)
        if not jobs.owns(job):
            log.info("job %s: claim lost before reading, nothing done", job.pk)
            return job
        moved = jobs.set_document_state_if(doc.pk, WAITING, Document.State.RECOGNISING)
        if not moved:                              # the document is no longer waiting (read, failed or superseded by another job): this job has nothing to do
            jobs.finish(job, ok=True, outcome="stale_job")
            return job
    route = worker.ROUTES.get(doc.file_type)
    if route is None:
        return _settle(job, doc, Document.State.UNSUPPORTED, "unsupported_format", "unsupported_format", False)
    vocabulary = _speech_vocabulary(doc) if route[0] == "dictation" else ()
    storage = get_storage()
    try:
        with storage.open(doc.storage_key) as fh:
            if _sha256(fh) != doc.sha256:
                return _settle(job, doc, Document.State.FAILED, "integrity_mismatch", "integrity_mismatch", False)
    except (StorageError, FileNotFoundError):
        return _settle(job, doc, Document.State.FAILED, "file_missing", "file_missing", False)
    label = engines.audit_label if hasattr(engines, "audit_label") else (lambda: getattr(engines, "mode", "none"))
    try:
        with storage.stage(doc.storage_key, route[1]) as staged:
            sid = worker.provisional_source_id(doc.pk)
            if hasattr(engines, "isolated_read"):      # the reader runs in a restricted child process; this process only receives its JSON answer
                dump = engines.isolated_read(staged, doc.file_type, sid, vocabulary=vocabulary) if route[0] == "dictation" else engines.isolated_read(staged, doc.file_type, sid)
            else:
                dump = artifacts.dump_source(worker.recognise(engines, staged, doc.file_type, sid, vocabulary=vocabulary))
    except worker.Unsupported:
        return _settle(job, doc, Document.State.UNSUPPORTED, "unsupported_format", "unsupported_format", False, sandbox=label())
    except worker.EngineUnavailable as exc:
        return _settle(job, doc, Document.State.ENGINE_UNAVAILABLE, exc.code, exc.code, False, sandbox=label())
    except worker.RecognitionFailed as exc:
        log.info("recognition failed document=%s code=%s %s", doc.pk, exc.code, exc.detail if exc.detail.startswith("sandbox_") else "")
        return _settle(job, doc, Document.State.FAILED, exc.code, exc.code, False, "RecognitionFailed", sandbox=label() + (":" + exc.detail if exc.detail.startswith("sandbox_") else ""))
    unread = sum(1 for n in dump.get("notes", []) if "could not be read" in n)
    detail = ("partly_read: %d page%s not read" % (unread, "" if unread == 1 else "s")) if unread else ("" if dump["units"] else "no_text_found")
    return _settle(job, doc, Document.State.RECOGNISED, detail, "recognised", True, dump=dump, sandbox=label())


def _patient_id(case_id):
    return "C" + str(case_id).replace("-", "")[:8].upper()


def _finish_if_owner(job, outcome):
    with transaction.atomic():
        jobs.lock_case(job.case_id)
        if jobs.owns(job):
            jobs.finish(job, ok=True, outcome=outcome)
    return job


def _gather(case_id):
    """The inputs of an analysis as of now: usable (document, artefact) pairs, the documents left out, and the hash that names exactly these inputs."""
    docs = list(Document.objects.filter(case_id=case_id).select_related("encounter").order_by("uploaded_at", "id"))
    usable, excluded = [], []
    for d in docs:
        if d.state == Document.State.RECOGNISED and d.encounter_id:
            art = RecognitionArtifact.objects.filter(document=d).order_by("created_at").first()
            if art is not None:
                usable.append((d, art))
                continue
        excluded.append({"document_id": str(d.pk), "name": d.original_name, "state": d.state if d.encounter_id else "no_encounter", "detail": d.status_detail})
    by_enc = {}
    for d, art in usable:
        by_enc.setdefault(d.encounter, []).append((d, art))
    ordered = sorted(by_enc, key=lambda e: (e.date, e.label))
    inputs = {"pipeline": worker.pipeline_versions(), "encounters": [{"label": e.label, "date": e.date.isoformat(), "documents": [{"id": str(d.pk), "sha256": d.sha256, "artifact": str(a.pk), "kind": d.kind}
                                                                                                                         for d, a in by_enc[e]]} for e in ordered]}
    return {"docs": docs, "usable": usable, "excluded": excluded, "by_enc": by_enc, "ordered": ordered, "inputs": inputs,
            "hash": hashlib.sha256(json.dumps(inputs, sort_keys=True).encode("utf-8")).hexdigest()}


def _analyse(job):
    case_id = job.case_id
    with transaction.atomic():
        jobs.lock_case(case_id)                                         # decide "settled?" and, if not, end this job, while no file can finish in between
        if not jobs.owns(job):
            return job
        if jobs.case_unsettled(case_id):                                # files are still being read: a partial result would look final. Each of them queues a new analysis
            jobs.finish(job, ok=True, outcome="deferred")               # when it finishes, and that insert is serialised after this decision, so none is lost.
            return job
    g = _gather(case_id)
    if not g["usable"]:
        return _finish_if_owner(job, "no_inputs")
    if AnalysisRun.objects.filter(case_id=case_id, inputs_hash=g["hash"]).exists():
        return _finish_if_owner(job, "run_exists")
    encounters = [{"label": e.label, "date": e.date.isoformat(), "sources": [{"document_id": d.pk, "kind": d.kind, "artifact": a.source_json} for d, a in g["by_enc"][e]]} for e in g["ordered"]]
    result, versions = worker.analyse(_patient_id(case_id), encounters)
    engines_used = {str(d.pk): {"engine": a.engine, "engine_version": a.engine_version, "artifact": str(a.pk), "units": a.unit_count} for d, a in g["usable"]}
    try:
        with transaction.atomic():
            jobs.lock_case(case_id)                                           # one run is numbered and written at a time per case (case row first, then the job row)
            if not jobs.owns(job):
                return job
            now = _gather(case_id)                                            # the inputs as they are at the moment of writing, under the lock
            if now["hash"] != g["hash"]:                                      # a file finished while this analysis was computing: this result is already out of date and must not
                jobs.finish(job, ok=True, outcome="inputs_changed")           # become the latest run. The file queued its own analysis; make sure one is waiting.
                jobs.enqueue_analyse(case_id)
                return job
            if AnalysisRun.objects.filter(case_id=case_id, inputs_hash=g["hash"]).exists():
                jobs.finish(job, ok=True, outcome="run_exists")
                return job
            documents = {str(d.pk): {"name": d.original_name, "file_type": d.file_type, "kind": d.kind, "sha256": d.sha256, "encounter": d.encounter.label,
                                     "encounter_date": d.encounter.date.isoformat()} for d, _ in now["usable"]}
            snapshot = {"documents": documents, "excluded_documents": now["excluded"], "complete": not now["excluded"], "documents_in_case": len(now["docs"]), "events": result["events"],
                        "timeline": result["timeline"], "ingest_problems": result["ingest_problems"], "source_map": result["source_map"], "inputs": g["inputs"]}
            number = (AnalysisRun.objects.filter(case_id=case_id).aggregate(m=Max("number"))["m"] or 0) + 1
            run_row = AnalysisRun.objects.create(case_id=case_id, number=number, inputs_hash=g["hash"], pipeline=dict(versions, engines=engines_used), snapshot=snapshot,
                                                 finding_count=len(result["findings"]))
            Finding.objects.bulk_create([Finding(run=run_row, case_id=case_id, key=f["id"], fingerprint=f["fingerprint"], group=f["group"], kind=f["kind"], routine=bool(f["routine"]),
                                                 title=f["title"][:200], payload=f) for f in result["findings"]])
            audit.record("analysis.run_created", case=case_id, run=number, findings=len(result["findings"]), documents=len(now["usable"]), complete=not now["excluded"])
            jobs.finish(job, ok=True, outcome="run_created")
    except IntegrityError:                                                      # another worker wrote the same inputs first: theirs stands, nothing is overwritten
        return _finish_if_owner(job, "run_exists")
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

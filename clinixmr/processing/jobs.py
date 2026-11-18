"""Queue operations. No intelligence import here: the web process uses `enqueue_*` and `retry_*`, the worker uses `claim_next`, `owns`, `finish` and the document transitions.

Ownership (fencing). A job is claimed by one worker for one attempt; `locked_by` + `attempts` identify that claim. Every write that records a result goes through `owns(job)` inside
the same transaction as the write, and `finish` only succeeds for the current claim. A worker that lost its lease (it was slow, or presumed dead and the job was requeued) therefore
cannot change a document, store an artefact or overwrite the outcome that the newer claim recorded.
"""
import datetime
import logging
import os

from django.db import IntegrityError, transaction
from django.utils import timezone

from clinixmr.audit import services as audit
from clinixmr.cases.models import Case
from clinixmr.documents.models import Document

from .models import Job

log = logging.getLogger("clinixmr.queue")
# How long a claimed job may run before another worker may take it back. The default is the production value; the deployed-stack kill test shortens it (compose passes the variable through)
# so that a worker that was really killed is recovered within seconds. Never below 10 s: a lease shorter than a normal read would hand a running job to a second worker.
LEASE_SECONDS = max(10, int(os.environ.get("CLINIXMR_JOB_LEASE_SECONDS", "600")))
ACTIVE = ("queued", "running")
# documents in these states can be tried again; everything else is permanent (an unsupported type, an altered or missing file) or already fine
RETRYABLE_FAILURES = {"recognition_failed", "unreadable_input", "internal_error", "worker_lost"}


class RetryRefused(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


# ------------------------------------------------------------------ document state


def set_document_state(document, state, detail=""):
    """Unconditional (web request or recovery code only; a worker uses the conditional form)."""
    Document.objects.filter(pk=document.pk).update(state=state, status_detail=detail, status_changed_at=timezone.now())
    document.state, document.status_detail = state, detail


def set_document_state_if(document_id, expected, state, detail=""):
    """Move a document to `state` only if it is currently in one of the `expected` states. Returns True if it moved."""
    return bool(Document.objects.filter(pk=document_id, state__in=list(expected)).update(state=state, status_detail=detail, status_changed_at=timezone.now()))


# ------------------------------------------------------------------ enqueue


def enqueue_recognise(document, requested_by=None, retry_of=None):
    """Queue reading of a document. The web request calls this and returns; nothing is decoded in the request. A document without an encounter is not queued (the timeline needs one)."""
    if document.encounter_id is None:
        return None
    try:
        with transaction.atomic():
            job = Job.objects.create(kind=Job.Kind.RECOGNISE, case_id=document.case_id, document=document, requested_by=requested_by, retry_of=retry_of)
    except IntegrityError:                         # already queued or running: enqueueing twice is harmless
        return Job.objects.filter(kind=Job.Kind.RECOGNISE, document=document, state__in=ACTIVE).first()
    set_document_state(document, Document.State.QUEUED)
    audit.record("job.queued", actor=requested_by, case=document.case_id, job=str(job.pk), kind="recognise", document=str(document.pk))
    return job


def enqueue_analyse(case_id, requested_by=None):
    try:
        with transaction.atomic():
            return Job.objects.create(kind=Job.Kind.ANALYSE, case_id=case_id, requested_by=requested_by)
    except IntegrityError:                         # an analysis is already waiting for this case and will see everything recognised by the time it runs
        return Job.objects.filter(kind=Job.Kind.ANALYSE, case_id=case_id, state="queued").first()


def lock_case(case_id):
    """Serialise the decisions that must not interleave for one case: a file finishing (and queueing the analysis), and an analysis deciding whether the case is settled or committing a
    run. A row lock on the case on PostgreSQL (a no-op on SQLite, which serialises writers anyway). Call inside a transaction."""
    Case.objects.select_for_update().get(pk=case_id)


def case_unsettled(case_id):
    """True while any file of the case is queued for reading or being read. An analysis does not run then: the last file to finish queues the one that does."""
    return Job.objects.filter(case_id=case_id, kind=Job.Kind.RECOGNISE, state__in=ACTIVE).exists()


# ------------------------------------------------------------------ retry


def retry_reason(document):
    """None if the document can be tried again, else (code, message) saying why not."""
    if document.encounter_id is None:
        return ("no_encounter", "This file has no encounter, so it was never queued.")
    if document.state == Document.State.ENGINE_UNAVAILABLE:
        return None
    if document.state == Document.State.FAILED and document.status_detail in RETRYABLE_FAILURES:
        return None
    if document.state in (Document.State.QUEUED, Document.State.RECOGNISING):
        return ("already_active", "This file is already queued or being read.")
    if document.state == Document.State.RECOGNISED:
        return ("already_read", "This file has already been read.")
    if document.state == Document.State.UNSUPPORTED:
        return ("permanent", "There is no reader for this file type; trying again cannot help.")
    return ("permanent", "The stored file is altered or missing; trying again cannot help. Upload it again.")


def retry_document(document_id, requested_by):
    """Queue a fresh reading job for a failed document. Creates one new job (the old one stays as history); a document that is queued, running or read is refused, so retrying
    cannot create duplicate jobs, artefacts or runs."""
    with transaction.atomic():
        doc = Document.objects.select_for_update().get(pk=document_id)
        why = retry_reason(doc)
        if why:
            raise RetryRefused(*why)
        previous = Job.objects.filter(kind=Job.Kind.RECOGNISE, document=doc).order_by("-created_at").first()
        try:
            with transaction.atomic():
                job = Job.objects.create(kind=Job.Kind.RECOGNISE, case_id=doc.case_id, document=doc, requested_by=requested_by, retry_of=previous)
        except IntegrityError:
            raise RetryRefused("already_active", "This file is already queued or being read.")
        set_document_state(doc, Document.State.QUEUED)
        audit.record("job.retried", actor=requested_by, case=doc.case_id, job=str(job.pk), document=str(doc.pk), previous=str(previous.pk) if previous else "")
    return job


def retry_all(case, requested_by):
    """Retry every retryable document of the case. Returns the jobs created."""
    made = []
    for doc in Document.objects.filter(case=case, state__in=[Document.State.FAILED, Document.State.ENGINE_UNAVAILABLE]):
        try:
            made.append(retry_document(doc.pk, requested_by))
        except RetryRefused:
            continue
    return made


# ------------------------------------------------------------------ worker side


def reclaim_expired(now=None):
    """Jobs whose worker vanished (lease over) go back to the queue, or fail once they have used their attempts. Fenced on the claim they were found under."""
    now = now or timezone.now()
    n = 0
    for job in Job.objects.filter(state="running", lease_until__lt=now):
        with transaction.atomic():
            lock_case(job.case_id)                      # lock order everywhere: the case row first, then job rows (no deadlock between a reclaim and a settling worker)
            if job.attempts >= job.max_attempts:
                moved = Job.objects.filter(pk=job.pk, state="running", locked_by=job.locked_by, attempts=job.attempts).update(
                    state="failed", outcome="lease_expired", error_class="LeaseExpired", finished_at=now, lease_until=None)
                if moved and job.document_id:
                    set_document_state_if(job.document_id, [Document.State.RECOGNISING, Document.State.QUEUED], Document.State.FAILED, "worker_lost")
                if moved:
                    audit.record("job.failed", case=job.case_id, job=str(job.pk), kind=job.kind, reason="lease_expired")
                    log.error("job abandoned by its worker and out of attempts", extra={"job": str(job.pk), "kind": job.kind, "worker": job.locked_by, "attempts": job.attempts})
                    if job.kind == Job.Kind.RECOGNISE:
                        enqueue_analyse(job.case_id)               # an analysis that deferred because of this file must not be the last word
            elif job.kind == Job.Kind.ANALYSE and Job.objects.filter(kind=Job.Kind.ANALYSE, case_id=job.case_id, state="queued").exists():
                # another analysis is already waiting for this case (only one may be queued): this abandoned one is redundant, and requeueing it would break that rule
                moved = Job.objects.filter(pk=job.pk, state="running", locked_by=job.locked_by, attempts=job.attempts).update(
                    state="succeeded", outcome="superseded", finished_at=now, lease_until=None)
                if moved:
                    audit.record("job.superseded", case=job.case_id, job=str(job.pk), kind=job.kind, reason="lease_expired")
            else:
                moved = Job.objects.filter(pk=job.pk, state="running", locked_by=job.locked_by, attempts=job.attempts).update(state="queued", locked_by="", lease_until=None)
                if moved and job.document_id:
                    set_document_state_if(job.document_id, [Document.State.RECOGNISING], Document.State.QUEUED)
                if moved:
                    audit.record("job.requeued", case=job.case_id, job=str(job.pk), kind=job.kind, reason="lease_expired")
                    log.warning("job abandoned by its worker, requeued", extra={"job": str(job.pk), "kind": job.kind, "worker": job.locked_by, "attempts": job.attempts})
        n += bool(moved)
    return n


def claim_next(worker_id, now=None):
    """Atomically take the oldest runnable job. Several workers can run at once: on PostgreSQL rows are claimed with SKIP LOCKED."""
    now = now or timezone.now()
    reclaim_expired(now)
    with transaction.atomic():
        job = Job.objects.select_for_update(skip_locked=True).filter(state="queued", run_after__lte=now).order_by("created_at", "id").first()
        if job is None:
            return None
        claimed = Job.objects.filter(pk=job.pk, state="queued").update(state="running", locked_by=worker_id, lease_until=now + datetime.timedelta(seconds=LEASE_SECONDS),
                                                                     attempts=job.attempts + 1, started_at=now)
        if not claimed:
            return None
        if job.document_id:                        # claimed means being read: the status view and the document agree from this moment
            set_document_state_if(job.document_id, [Document.State.QUEUED], Document.State.RECOGNISING)
    return Job.objects.get(pk=job.pk)


def owns(job):
    """Does this worker still hold this claim? Call inside the transaction that writes the result: on PostgreSQL the row lock keeps a lease reclaim from interleaving."""
    return Job.objects.select_for_update().filter(pk=job.pk, state="running", locked_by=job.locked_by, attempts=job.attempts).exists()


def finish(job, ok, outcome, error_class=""):
    """Record the outcome of THIS claim. Returns False (and changes nothing) if the claim is no longer this worker's."""
    n = Job.objects.filter(pk=job.pk, state="running", locked_by=job.locked_by, attempts=job.attempts).update(
        state="succeeded" if ok else "failed", outcome=outcome, error_class=error_class[:64], finished_at=timezone.now(), lease_until=None)
    if n:
        job.state, job.outcome = ("succeeded" if ok else "failed"), outcome
    return bool(n)

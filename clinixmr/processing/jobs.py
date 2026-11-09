"""Queue operations. No intelligence import here: the web process uses `enqueue_*`, the worker uses `claim_next` and the `finish_*` functions."""
import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from clinixmr.audit import services as audit
from clinixmr.documents.models import Document

from .models import Job

LEASE_SECONDS = 600


def set_document_state(document, state, detail=""):
    Document.objects.filter(pk=document.pk).update(state=state, status_detail=detail, status_changed_at=timezone.now())
    document.state, document.status_detail = state, detail


def enqueue_recognise(document, requested_by=None):
    """Queue reading of a document. The web request calls this and returns; nothing is decoded in the request. A document without an encounter is not queued (the timeline needs one)."""
    if document.encounter_id is None:
        return None
    try:
        with transaction.atomic():
            job = Job.objects.create(kind=Job.Kind.RECOGNISE, case_id=document.case_id, document=document, requested_by=requested_by)
    except IntegrityError:                         # already queued or running: enqueueing twice is harmless
        return Job.objects.filter(kind=Job.Kind.RECOGNISE, document=document, state__in=["queued", "running"]).first()
    set_document_state(document, Document.State.QUEUED)
    audit.record("job.queued", actor=requested_by, case=document.case_id, job=str(job.pk), kind="recognise", document=str(document.pk))
    return job


def enqueue_analyse(case_id, requested_by=None):
    try:
        with transaction.atomic():
            return Job.objects.create(kind=Job.Kind.ANALYSE, case_id=case_id, requested_by=requested_by)
    except IntegrityError:                         # an analysis is already waiting for this case and will see everything recognised so far
        return Job.objects.filter(kind=Job.Kind.ANALYSE, case_id=case_id, state="queued").first()


def reclaim_expired(now=None):
    """Jobs whose worker vanished (lease over) go back to the queue, or fail once they have used their attempts."""
    now = now or timezone.now()
    n = 0
    for job in Job.objects.filter(state="running", lease_until__lt=now):
        if job.attempts >= job.max_attempts:
            finish(job, ok=False, outcome="lease_expired", error_class="LeaseExpired")
            if job.document_id:
                set_document_state(job.document, Document.State.FAILED, "worker_lost")
        else:
            Job.objects.filter(pk=job.pk, state="running").update(state="queued", locked_by="", lease_until=None)
            if job.document_id:
                set_document_state(job.document, Document.State.QUEUED)
        n += 1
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
    return Job.objects.get(pk=job.pk)


def finish(job, ok, outcome, error_class=""):
    Job.objects.filter(pk=job.pk).update(state="succeeded" if ok else "failed", outcome=outcome, error_class=error_class[:64], finished_at=timezone.now(), lease_until=None)
    job.state = "succeeded" if ok else "failed"
    job.outcome = outcome

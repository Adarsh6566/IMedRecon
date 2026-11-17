"""Processing records: the job queue, and the immutable machine results (recognition artefacts, analysis runs, findings).

Machine results are write-once. `save()` on an existing row, `delete()` and queryset `update` / `delete` raise `ImmutableError`; a re-analysis creates a NEW run with new findings and
never edits an old one. Human review is a separate record (a later milestone) that refers to a finding by (semantic key, fingerprint). The guarantee here is enforced in Python; database
triggers (architecture D.2) are not in place yet.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models.functions import Length
from django.utils import timezone


class ImmutableError(Exception):
    pass


class WriteOnceQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ImmutableError("machine results are write-once")

    def delete(self):
        raise ImmutableError("machine results are write-once")

    def bulk_update(self, *args, **kwargs):
        raise ImmutableError("machine results are write-once")


class WriteOnce(models.Model):
    objects = WriteOnceQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableError("machine results are write-once")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableError("machine results are write-once")


class Job(models.Model):
    """Database-backed queue. The web process only inserts rows; the worker (`manage.py process_jobs`) claims and runs them."""

    class Kind(models.TextChoices):
        RECOGNISE = "recognise", "Read a document"
        ANALYSE = "analyse", "Analyse a case"

    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT, related_name="jobs")
    document = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="jobs", null=True, blank=True)
    state = models.CharField(max_length=16, choices=State.choices, default=State.QUEUED)
    attempts = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveIntegerField(default=3)
    run_after = models.DateTimeField(default=timezone.now)
    locked_by = models.CharField(max_length=64, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=64, blank=True)            # short machine-readable result code, for example recognised, unsupported_format, engine_unavailable, run_created
    error_class = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    retry_of = models.ForeignKey("self", on_delete=models.PROTECT, related_name="retries", null=True, blank=True)     # the failed job this one tries again; history is never deleted

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(kind__in=["recognise", "analyse"]), name="job_kind_valid"),
            models.CheckConstraint(condition=models.Q(state__in=["queued", "running", "succeeded", "failed"]), name="job_state_valid"),
            models.CheckConstraint(condition=models.Q(kind="analyse") | models.Q(document__isnull=False), name="job_recognise_has_document"),
            # one active recognition job per document, one waiting analysis job per case: enqueueing twice is harmless
            models.UniqueConstraint(fields=["document"], condition=models.Q(kind="recognise", state__in=["queued", "running"]), name="job_one_active_recognise_per_document"),
            models.UniqueConstraint(fields=["case"], condition=models.Q(kind="analyse", state="queued"), name="job_one_queued_analyse_per_case"),
        ]
        indexes = [models.Index(fields=["state", "run_after", "kind"]), models.Index(fields=["case", "kind", "state"])]


class RecognitionArtifact(WriteOnce):
    """What a reader produced for one document, exactly as the pipeline consumes it (text units with token locators and confidence). Re-analysis reads this, not the file."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="artifacts")
    engine = models.CharField(max_length=64)
    engine_version = models.CharField(max_length=64, blank=True)
    config_hash = models.CharField(max_length=64)
    source_json = models.JSONField()
    unit_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "engine", "config_hash"], name="artifact_unique_per_document_engine_config")]
        indexes = [models.Index(fields=["document"])]


class AnalysisRun(WriteOnce):
    """One analysis of a case from a fixed set of artefacts. The snapshot holds everything the case pages show, so a run can be displayed without re-running anything."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT, related_name="runs")
    number = models.PositiveIntegerField()
    inputs_hash = models.CharField(max_length=64)
    pipeline = models.JSONField()                    # schema / ingest / contract / reconcile versions, lexicon, engines used per document
    snapshot = models.JSONField()                    # documents, excluded documents, events view, timeline view, ingest report problems
    finding_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["case", "number"], name="run_number_unique_per_case"),
            models.UniqueConstraint(fields=["case", "inputs_hash"], name="run_inputs_unique_per_case"),
        ]


class Finding(WriteOnce):
    """One medication finding of a run, materialised for querying. `key` is the semantic key (which question), `fingerprint` the machine claim it states."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(AnalysisRun, on_delete=models.PROTECT, related_name="findings")
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT, related_name="findings")
    key = models.CharField(max_length=32)
    fingerprint = models.CharField(max_length=80)
    group = models.CharField(max_length=24)
    kind = models.CharField(max_length=40)
    routine = models.BooleanField(default=False)
    title = models.CharField(max_length=200)
    payload = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "key"], name="finding_key_unique_per_run")]
        indexes = [models.Index(fields=["run", "group"]), models.Index(fields=["case", "key"])]


class ReviewDecision(WriteOnce):
    """A human reviewer's decision about one finding: append-only. It is bound to the finding by (key, fingerprint) and to the run in which the reviewer saw it; a changed mind is a new row
    that follows the earlier one. Nothing in the machine results is ever edited by a decision (the Finding rows stay as the machine wrote them). See `processing.review`."""

    class Action(models.TextChoices):
        CONFIRM = "confirm", "Confirm"
        CORRECT = "correct", "Correct"
        REJECT = "reject", "Reject"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT, related_name="decisions")
    run = models.ForeignKey(AnalysisRun, on_delete=models.PROTECT, related_name="decisions")
    finding_key = models.CharField(max_length=32)
    fingerprint = models.CharField(max_length=80)
    action = models.CharField(max_length=8, choices=Action.choices)
    corrected_value = models.CharField(max_length=300, blank=True)
    note = models.CharField(max_length=2000, blank=True)
    machine_summary = models.CharField(max_length=300)               # what the machine said when the reviewer decided
    previous = models.ForeignKey("self", on_delete=models.PROTECT, related_name="followed_by", null=True, blank=True)
    asr_derived = models.BooleanField(default=False)                 # the finding rested on machine speech recognition
    asr_acknowledged = models.BooleanField(default=False)            # the reviewer stated that the audio and transcript were checked
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-decided_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(action__in=["confirm", "correct", "reject"]), name="review_action_valid"),
            models.CheckConstraint(condition=~models.Q(action="correct") | ~models.Q(corrected_value=""), name="review_correct_has_value"),
            models.CheckConstraint(condition=models.Q(action="correct") | models.Q(corrected_value=""), name="review_only_correct_has_value"),
            models.CheckConstraint(condition=models.Q(action="confirm") | models.Q(models.lookups.GreaterThanOrEqual(Length("note"), 10)), name="review_reason_required"),
            models.CheckConstraint(condition=~models.Q(action="confirm", asr_derived=True) | models.Q(asr_acknowledged=True), name="review_asr_confirm_acknowledged"),
        ]
        indexes = [models.Index(fields=["case", "finding_key", "decided_at"])]

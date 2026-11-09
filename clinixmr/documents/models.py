import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Document(models.Model):
    """Metadata of one stored upload. The bytes live in private storage under `storage_key`, an opaque random key that is never shown to users and never part of a URL.
    `original_name` is the sanitised display name only; it is never used to build a path.

    `state` is the processing status of the file (workflow, not a machine result): stored (kept, not queued: legacy or no encounter), queued, recognising, recognised, or one of the
    explicit non-results unsupported / engine_unavailable / failed, with a short machine-readable `status_detail`. Nothing is ever recognised or invented for those."""

    class Kind(models.TextChoices):
        DOCUMENT = "document", "Document (image or PDF)"
        DICTATION = "dictation", "Dictation (audio)"
        HISTORY = "history", "History record (CSV or JSON)"

    class State(models.TextChoices):
        STORED = "stored", "Stored, not processed"
        QUEUED = "queued", "Queued"
        RECOGNISING = "recognising", "Being read"
        RECOGNISED = "recognised", "Read"
        UNSUPPORTED = "unsupported", "Unsupported format"
        ENGINE_UNAVAILABLE = "engine_unavailable", "Reader not available"
        FAILED = "failed", "Could not be read"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT, related_name="documents")
    encounter = models.ForeignKey("cases.Encounter", on_delete=models.PROTECT, related_name="documents", null=True, blank=True)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    file_type = models.CharField(max_length=8)                        # detected from the content: png, jpeg, pdf, wav, mp3, m4a, flac, ogg, csv, json
    media_type = models.CharField(max_length=64)                      # derived from file_type, never taken from the client
    declared_media_type = models.CharField(max_length=100, blank=True)  # what the client claimed; advisory, kept for diagnostics only
    original_name = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    storage_key = models.CharField(max_length=32, unique=True)
    state = models.CharField(max_length=24, choices=State.choices, default=State.STORED)
    status_detail = models.CharField(max_length=64, blank=True)
    status_changed_at = models.DateTimeField(default=timezone.now)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-uploaded_at"]
        constraints = [
            models.UniqueConstraint(fields=["case", "sha256"], name="document_unique_content_per_case"),
            models.CheckConstraint(condition=models.Q(kind__in=["document", "dictation", "history"]), name="document_kind_valid"),
            models.CheckConstraint(condition=models.Q(state__in=["stored", "queued", "recognising", "recognised", "unsupported", "engine_unavailable", "failed"]), name="document_state_valid"),
            models.CheckConstraint(condition=models.Q(size__gt=0), name="document_size_positive"),
        ]
        indexes = [models.Index(fields=["case", "state"])]

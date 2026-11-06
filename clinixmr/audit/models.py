"""Append-only, hash-chained audit trail.

The application interface is `clinixmr.audit.services.record()` and `verify_chain()`. Rows are written once: `save()` on an existing row, `delete()`, and queryset
`update` / `delete` raise. This is enforced in Python only; database-level INSERT-only privileges and triggers (architecture F.7) are an open P-1 item, as is the per-case chain
and the HMAC checkpoints. Payloads carry ids and non-content facts only; never case labels, file names, file contents or clinical values.
"""
import uuid

from django.db import models


class AuditError(Exception):
    pass


class AuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AuditError("audit events are append-only")

    def delete(self):
        raise AuditError("audit events are append-only")

    def bulk_update(self, *args, **kwargs):
        raise AuditError("audit events are append-only")


class AuditEvent(models.Model):
    seq = models.BigAutoField(primary_key=True)
    created_at = models.DateTimeField()
    type = models.CharField(max_length=64, db_index=True)
    actor_id = models.UUIDField(null=True, blank=True, db_index=True)       # plain ids, not foreign keys: the trail must outlive and never block changes to users and cases
    case_id = models.UUIDField(null=True, blank=True, db_index=True)
    payload = models.JSONField(default=dict)
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)
    objects = AuditQuerySet.as_manager()

    class Meta:
        ordering = ["seq"]
        indexes = [models.Index(fields=["case_id", "seq"]), models.Index(fields=["actor_id", "created_at"])]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AuditError("audit events are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AuditError("audit events are append-only")

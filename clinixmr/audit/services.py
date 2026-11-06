"""The only way to write to the audit trail."""
import hashlib
import json
import logging

from django.db import transaction
from django.utils import timezone

from .models import AuditEvent

log = logging.getLogger("clinixmr.audit")
GENESIS = "0" * 64
FORBIDDEN_PAYLOAD_KEYS = frozenset({"label", "name", "filename", "original_name", "content", "text", "value", "password", "token", "note"})


def _digest(prev_hash, created_at, type_, actor_id, case_id, payload):
    body = {"prev": prev_hash, "at": created_at.isoformat(), "type": type_, "actor": str(actor_id) if actor_id else None, "case": str(case_id) if case_id else None, "payload": payload}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def record(type_, actor=None, case=None, **payload):
    """Append one event. `actor` and `case` may be objects or ids. Payload keys that could carry content or secrets are refused."""
    bad = FORBIDDEN_PAYLOAD_KEYS & set(payload)
    if bad:
        raise ValueError("audit payload must not carry %s" % sorted(bad))
    actor_id = getattr(actor, "pk", actor)
    case_id = getattr(case, "pk", case)
    with transaction.atomic():
        last = AuditEvent.objects.select_for_update().order_by("-seq").first()
        prev = last.hash if last else GENESIS
        now = timezone.now().replace(microsecond=0)
        ev = AuditEvent(created_at=now, type=type_, actor_id=actor_id, case_id=case_id, payload=payload, prev_hash=prev, hash=_digest(prev, now, type_, actor_id, case_id, payload))
        ev.save()
    log.info("audit %s seq=%s", type_, ev.seq)           # type and sequence only
    return ev


def verify_chain() -> bool:
    prev = GENESIS
    for ev in AuditEvent.objects.order_by("seq").iterator():
        if ev.prev_hash != prev or ev.hash != _digest(prev, ev.created_at, ev.type, ev.actor_id, ev.case_id, ev.payload):
            return False
        prev = ev.hash
    return True

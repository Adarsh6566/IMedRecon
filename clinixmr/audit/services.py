"""The only way to write to the audit trail."""
import hashlib
import json
import logging

from django.db import connection, transaction
from django.utils import timezone

from .models import AuditEvent

log = logging.getLogger("clinixmr.audit")
GENESIS = "0" * 64
AUDIT_LOCK_KEY = 0x636C696E69784D52         # arbitrary constant: "clinixMR"; the PostgreSQL advisory lock that serialises audit writers
FORBIDDEN_PAYLOAD_KEYS = frozenset({"label", "name", "filename", "original_name", "content", "text", "value", "password", "token", "note", "secret", "code", "otp", "recovery_code", "key"})


def _digest(prev_hash, created_at, type_, actor_id, case_id, payload):
    body = {"prev": prev_hash, "at": created_at.isoformat(), "type": type_, "actor": str(actor_id) if actor_id else None, "case": str(case_id) if case_id else None, "payload": payload}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def _serialise_writers():
    """One writer at a time reads the chain head and appends. On PostgreSQL a transaction-level advisory lock does it: `SELECT ... ORDER BY seq DESC LIMIT 1 FOR UPDATE` is not enough
    (under READ COMMITTED a waiting writer can be handed the old head after the new row commits, which forks the chain; it also cannot lock an empty table). The lock is released at commit or
    rollback. SQLite serialises writers itself. NOT YET RUN against PostgreSQL: see clinixmr/tests/test_postgres.py and the CI job.
    """
    if connection.vendor == "postgresql":
        with connection.cursor() as cur:
            # Lock ORDER. Django's foreign keys are checked at COMMIT, which takes FOR KEY SHARE on the referenced rows (the case) AFTER this advisory lock was taken; the worker takes the case
            # row FOR UPDATE and then wants this advisory lock. Two transactions can therefore wait for each other (a deadlock the database resolves by failing one: an upload returned HTTP 500
            # at COMMIT while the worker was busy). Running every pending foreign-key check NOW takes the row locks first and the advisory lock second, the worker's order, in every writer.
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [AUDIT_LOCK_KEY])


def record(type_, actor=None, case=None, **payload):
    """Append one event. `actor` and `case` may be objects or ids. Payload keys that could carry content or secrets are refused."""
    bad = FORBIDDEN_PAYLOAD_KEYS & set(payload)
    if bad:
        raise ValueError("audit payload must not carry %s" % sorted(bad))
    actor_id = getattr(actor, "pk", actor)
    case_id = getattr(case, "pk", case)
    with transaction.atomic():
        _serialise_writers()
        last = AuditEvent.objects.order_by("-seq").first()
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

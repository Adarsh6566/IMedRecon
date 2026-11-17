"""Human review of machine findings. The web process only: no intelligence import, nothing here changes a machine result.

A decision is bound to a finding by (semantic key, fingerprint): the key says which question, the fingerprint says what the machine answered. Decisions are append-only rows (a changed mind is
a new decision that follows the earlier one); the effective state of a finding is its newest decision, and it is only EFFECTIVE while the finding's current fingerprint equals the one the
reviewer saw. A later analysis that changes the machine answer therefore puts the finding back in the queue (state "superseded", the old decision stays visible).

Semantics are those of the research application (imedrecon.app.service: ACTIONS confirm / correct / reject, a correction needs a value and a reason, a rejection needs a reason, status
corrections use the schema's status words); a root test keeps the constants equal. The additions here concern speech:

  * a finding that rests on machine speech recognition (any evidence item from a `speech` source) can only be CONFIRMED after the reviewer states that the audio at the shown time span and
    the transcript were checked; the statement is stored with the decision;
  * nothing creates a decision except a reviewer's explicit request. No analysis, upload or retry confirms, rejects or corrects anything, and no speech-derived status is ever final.
"""
from django.db import transaction

from clinixmr.audit import services as audit

from .models import ReviewDecision

ACTIONS = ("confirm", "correct", "reject")
STATUS_VALUES = ("started", "active", "changed", "stopped", "held", "historical", "unknown")       # imedrecon.schema.Status; equality is tested in tests/test_review_contract.py
MIN_REASON, MAX_NOTE, MAX_VALUE = 10, 2000, 300
STATE_OF = {"confirm": "confirmed", "correct": "corrected", "reject": "rejected"}
ASR_NOTICE = ("This finding rests on machine speech recognition (experimental, validated on synthetic audio only). Status words can be misheard in noise (stop heard as 'stock', hold as "
              "'whole', start as 'stark') and drug names can be garbled, so a missing or wrong status here may be a missed or changed instruction. Listen to the audio at the time shown "
              "and check the transcript before you rely on it.")


class ReviewError(ValueError):
    pass


def speech_evidence(payload: dict) -> list:
    """The evidence items of a finding whose source is a speech recording."""
    return [ev for ev in (payload.get("evidence") or []) if ((ev.get("source") or {}).get("modality") == "speech")]


def is_asr_derived(payload: dict) -> bool:
    return bool(speech_evidence(payload))


def status_sensitive(payload: dict, kind: str = "") -> bool:
    kind = kind or payload.get("kind", "")
    return payload.get("field") == "status" or kind.startswith("transition_") or kind in ("silent_encounter", "no_current_evidence")


def machine_summary(finding) -> str:
    return (finding.payload.get("summary") or finding.title)[:300]


def history(case, key):
    """Every decision about this finding key, newest first (all runs, all fingerprints)."""
    return list(ReviewDecision.objects.filter(case=case, finding_key=key).select_related("decided_by", "run").order_by("-decided_at", "-id"))


def state_of(decisions: list, fingerprint: str) -> dict:
    """{'state': 'machine' | 'confirmed' | 'corrected' | 'rejected' | 'superseded', 'decision': newest decision or None}."""
    if not decisions:
        return {"state": "machine", "decision": None}
    d = decisions[0]
    if d.fingerprint != fingerprint:
        return {"state": "superseded", "decision": d}
    return {"state": STATE_OF[d.action], "decision": d}


def states_for(case, findings) -> dict:
    """key -> state dict for many findings of the latest run, with one query."""
    keys = [f.key for f in findings]
    newest = {}
    for d in ReviewDecision.objects.filter(case=case, finding_key__in=keys).select_related("decided_by").order_by("finding_key", "-decided_at", "-id"):
        newest.setdefault(d.finding_key, d)
    return {f.key: state_of([newest[f.key]] if f.key in newest else [], f.fingerprint) for f in findings}


def validate(finding, action, corrected_value, note, asr_acknowledged):
    note, corrected = (note or "").strip(), (corrected_value or "").strip()
    if action not in ACTIONS:
        raise ReviewError("The action must be one of: %s." % ", ".join(ACTIONS))
    if len(note) > MAX_NOTE or len(corrected) > MAX_VALUE:
        raise ReviewError("The note or the corrected value is too long.")
    if action == "correct":
        if not corrected:
            raise ReviewError("A correction needs the corrected value.")
        if len(note) < MIN_REASON:
            raise ReviewError("A correction needs a reason of at least %d characters." % MIN_REASON)
        if status_sensitive(finding.payload, finding.kind) and corrected.lower() not in STATUS_VALUES:
            raise ReviewError("A status correction must be one of: %s." % ", ".join(STATUS_VALUES))
    if action == "reject" and len(note) < MIN_REASON:
        raise ReviewError("A rejection needs a reason of at least %d characters." % MIN_REASON)
    if action == "confirm":
        if corrected:
            raise ReviewError("Confirm does not take a value; use correct.")
        if is_asr_derived(finding.payload) and not asr_acknowledged:
            raise ReviewError("This finding rests on speech recognition. Confirm it only after you have listened to the audio at the time shown and checked the transcript, and tick the box that says so.")
    return corrected, note


def record(user, case, run, finding, action, corrected_value="", note="", asr_acknowledged=False) -> ReviewDecision:
    """Validate and append one decision, and audit it (identifiers and non-content facts only: never the note or the corrected value)."""
    corrected, note = validate(finding, action, corrected_value, note, asr_acknowledged)
    asr = is_asr_derived(finding.payload)
    with transaction.atomic():
        previous = ReviewDecision.objects.filter(case=case, finding_key=finding.key).order_by("-decided_at", "-id").first()
        decision = ReviewDecision.objects.create(case=case, run=run, finding_key=finding.key, fingerprint=finding.fingerprint, action=action, corrected_value=corrected if action == "correct" else "",
                                                 note=note, machine_summary=machine_summary(finding), previous=previous, asr_derived=asr, asr_acknowledged=bool(asr and asr_acknowledged),
                                                 decided_by=user)
        audit.record("review.decided", actor=user, case=case, finding=finding.key, action=action, run=run.number, fingerprint=finding.fingerprint[:16], asr_derived=asr,
                     asr_acknowledged=decision.asr_acknowledged, decision=str(decision.pk), follows=str(previous.pk) if previous else None)
    return decision

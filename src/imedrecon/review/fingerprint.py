"""Machine-result fingerprint and the rule that binds a human review decision to it.

A finding is the machine's claim (outcome, values with sources and locators, evidence states, flags, warnings, candidates). Its fingerprint is
`sha256:` + SHA-256 of the canonical JSON of that claim. A review decision stores the fingerprint it was made against. A decision is *current* only while the finding still has that
fingerprint; if the machine result changes (new source, new engine, parser change) the old decision is *superseded*: it stays visible in the history but is not the effective review.

Excluded from the fingerprint on purpose: presentation (title, summary), the finding id (that is the semantic key, a different thing), and `has_file` / `location` (derived from the stored
locator and from whether the original upload is still on disk, not from the machine result).
"""
from __future__ import annotations

import hashlib
import json

FINGERPRINT_VERSION = "1"
CLAIM_KEYS = ("kind", "group", "subject", "field", "encounter", "machine", "evidence", "warnings", "candidates")
NOT_PART_OF_THE_CLAIM = frozenset({"has_file", "location"})


def _strip(obj):
    if isinstance(obj, dict):
        return {k: _strip(v) for k, v in obj.items() if k not in NOT_PART_OF_THE_CLAIM}
    if isinstance(obj, (list, tuple)):
        return [_strip(v) for v in obj]
    return obj


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def machine_claim(finding: dict) -> dict:
    """The part of a finding that is the machine's claim."""
    return {"v": FINGERPRINT_VERSION, **{k: _strip(finding.get(k)) for k in CLAIM_KEYS}}


def fingerprint(finding: dict) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(machine_claim(finding)).encode("utf-8")).hexdigest()


def is_current(decision_fingerprint: str | None, finding: dict) -> bool:
    """A decision with no fingerprint (made before binding existed) is never current."""
    return bool(decision_fingerprint) and decision_fingerprint == fingerprint(finding)

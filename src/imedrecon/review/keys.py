"""Stable semantic finding key: WHICH question a finding answers, never what the machine answered.

A finding answers one question about one medication in one place: "what do the sources say about <field> of <medication> at <encounter>" (family `field`), "did <field> change from encounter A to
encounter B" (family `step`), "which source does not state <field>" (family `missing`), or one of the case types (identity unresolved, silent encounter ...).
The key is a hash of exactly those structural parts. It contains no value, outcome, evidence, confidence, source file name or machine-generated id, so it survives a change of the machine
result. The machine result itself is captured separately by the fingerprint (`fingerprint.py`).

Matching is exact on the key. There is no similarity matching: a finding whose structural parts differ (another medication name, another encounter, another field) is a different
finding and never inherits a review. Two findings of one analysis that share all structural parts are ambiguous; they are told apart by the event they concern (and, failing that,
by kind) and marked `key_ambiguous`.
"""
from __future__ import annotations

import hashlib

from .fingerprint import canonical_json

KEY_VERSION = "1"
KEY_PARTS = ("patient", "family", "identity", "encounter", "field", "scope")


def normalise(value) -> str:
    return " ".join(str(value if value is not None else "").lower().split())


def semantic_key(parts: dict, disambiguator: tuple = ()) -> str:
    body = [KEY_VERSION] + [normalise(parts.get(k)) for k in KEY_PARTS] + [normalise(x) for x in disambiguator]
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()[:16]


def assign_keys(findings: list) -> list:
    """Set `id` (the semantic key) and `key_ambiguous` on every finding dict that carries `key_parts`, `subject` and `kind`. Never merges or drops findings."""
    for f in findings:
        f["id"], f["key_ambiguous"] = semantic_key(f["key_parts"]), False
    for depth in (1, 2):
        groups = {}
        for f in findings:
            groups.setdefault(f["id"], []).append(f)
        clashes = [g for g in groups.values() if len(g) > 1]
        if not clashes:
            break
        for g in clashes:
            for f in g:
                extra = (f["subject"],) if depth == 1 else (f["subject"], f["kind"])
                f["id"], f["key_ambiguous"] = semantic_key(f["key_parts"], extra), True
    groups = {}
    for f in findings:
        groups.setdefault(f["id"], []).append(f)
    for g in groups.values():                          # still identical in every structural part and event: order of arrival is all that is left, so the key is marked ambiguous
        for i, f in enumerate(g[1:], 1):
            f["id"], f["key_ambiguous"] = semantic_key(f["key_parts"], (f["subject"], f["kind"], "#%d" % i)), True
    return findings

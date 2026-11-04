"""Symbolic corruption of one mention's text (specification 7.4, symbolic level). Text only: no OCR, ASR, image or audio.

The specification describes symbolic corruption as replacing a specific field's text "with a plausible error (dropped digit, decimal
shift, phonetic drug-name neighbour, look-alike brand)", applied "in the text before rendering, or in a stored reference stream
derived from the gold text through a fixed degradation model", never to a live system's output (E12). This module implements the
second form: the clean `rendered_text` is never modified; the result is a new `observed_text` plus one CorruptionRecord per field.

Operations, and the evidence state each one gives the corrupted field IN THAT MENTION (specification 4.1):
  drop_digit, decimal_shift, x10, lookalike_brand, phonetic_neighbour : substitution of a plausible wrong value -> DEGRADED
  char_noise                                                          : recoverable letter noise, same value   -> DEGRADED
  mask                                                                : the field's text is blanked           -> DESTROYED

AMBIGUITY A1 (reported, not resolved by the owner): section 4.1 defines `degraded` as "corrupted but recoverable (a human reader
would get it right)", yet a dropped digit is not recoverable from that mention alone. Section 5.2 requires `injected_corruption`
pairs to have gold label `recognition_error`, and section 5.4 gives that label only to `determinable` pairs, i.e. pairs whose needed
fields are not `destroyed`. Calling every substitution `destroyed` would make every injected_corruption pair undeterminable, so the
mapping above treats a substituted value as `degraded` (recoverable from the other source of the same event). This table is the
single place to change it.
"""
from __future__ import annotations

import re

from ..schema import CorruptionRecord, EvidenceState
from . import catalog as C

OP_EVIDENCE_STATE = {
    "drop_digit": EvidenceState.DEGRADED,
    "decimal_shift": EvidenceState.DEGRADED,
    "x10": EvidenceState.DEGRADED,
    "lookalike_brand": EvidenceState.DEGRADED,
    "phonetic_neighbour": EvidenceState.DEGRADED,
    "char_noise": EvidenceState.DEGRADED,
    "mask": EvidenceState.DESTROYED,
}
SUBSTITUTION_OPS = frozenset({"drop_digit", "decimal_shift", "x10", "lookalike_brand", "phonetic_neighbour"})  # change the value a reader sees
MASK_CHAR = "▒"
_NUM = re.compile(r"\d+(?:\.\d+)?")
_PHONETIC = (("ph", "f"), ("c", "k"), ("m", "n"), ("b", "d"), ("t", "d"), ("s", "z"), ("l", "r"), ("p", "b"), ("v", "w"))


def _first_number(token):
    m = _NUM.search(token)
    return m


def _drop_digit(token, ctx, rng):
    m = _first_number(token)
    if not m or "." in m.group() or len(m.group()) < 2:
        return None
    n = m.group()
    return token[:m.start()] + n[:-1] + token[m.end():]


def _decimal_shift(token, ctx, rng):
    m = _first_number(token)
    if not m:
        return None
    n = m.group()
    if "." in n:
        new = n.replace(".", "")  # 2.5 -> 25 ; 12.5 -> 125
    elif len(n) >= 2:
        new = n[:-1] + "." + n[-1]  # 500 -> 50.0
    else:
        return None
    return token[:m.start()] + new + token[m.end():]


def _x10(token, ctx, rng):
    m = _first_number(token)
    if not m or "." in m.group():
        return None
    return token[:m.end()] + "0" + token[m.end():]


def _lookalike_brand(token, ctx, rng):
    other = C.LOOKALIKE_BRANDS.get(ctx.get("brand") or "")
    if other is None or token.lower() != (ctx.get("brand") or "").lower():
        return None
    return other.upper() if token.isupper() else other


def _phonetic_neighbour(token, ctx, rng):
    low = token.lower()
    if low in C.NEIGHBOUR_GENERIC:
        out = C.NEIGHBOUR_GENERIC[low]
        return out.upper() if token.isupper() else (out.capitalize() if token[:1].isupper() else out)
    for a, b in _PHONETIC:  # first applicable letter-group substitution after the first character
        i = low.find(a, 1)
        if i != -1:
            out = token[:i] + (b.upper() if token[i].isupper() else b) + token[i + len(a):]
            if out != token:
                return out
    return None


def _char_noise(token, ctx, rng):
    letters = [i for i in range(1, len(token) - 2) if token[i].isalpha() and token[i + 1].isalpha() and token[i] != token[i + 1]]
    if len(token) < 5 or not letters:
        return None
    i = letters[rng.randint(0, len(letters) - 1)]
    return token[:i] + token[i + 1] + token[i] + token[i + 2:]


def _mask(token, ctx, rng):
    return MASK_CHAR * len(token)


OPS = {"drop_digit": _drop_digit, "decimal_shift": _decimal_shift, "x10": _x10, "lookalike_brand": _lookalike_brand,
       "phonetic_neighbour": _phonetic_neighbour, "char_noise": _char_noise, "mask": _mask}

# which operations may be drawn for which field when a SUBSTITUTION is wanted
FIELD_SUBSTITUTIONS = {"strength": ("drop_digit", "decimal_shift", "x10"), "identity": ("lookalike_brand", "phonetic_neighbour")}


def applicable(op, token, ctx, rng):
    """The replacement text if `op` can be applied to `token`, else None. Never returns the token itself."""
    out = OPS[op](token, ctx, rng.child("probe", op, token))
    return out if (out is not None and out != token) else None


def choose_substitution(field, token, ctx, rng):
    """Draw an applicable substitution operation for `field`; None if the token admits none."""
    ops = list(FIELD_SUBSTITUTIONS.get(field, ()))
    for op in rng.shuffled(ops):
        if applicable(op, token, ctx, rng) is not None:
            return op
    return None


def corrupt(rendered: str, spans: dict, plan: list, ctx: dict, rng):
    """Apply `plan` = [(field, operation), ...] to `rendered`.

    Returns (observed_text, [CorruptionRecord], {field: EvidenceState}). `rendered` is not changed. Spans of fields that are not in the
    plan are shifted into the observed text only through the records; callers keep the clean spans for ground-truth evidence.
    """
    plan = sorted(((f, op) for f, op in plan if f in spans), key=lambda x: spans[x[0]][0])
    out, cursor, records, states = [], 0, [], {}
    shift = 0
    for f, op in plan:
        a, b = spans[f]
        token = rendered[a:b]
        rep = applicable(op, token, ctx, rng.child("apply", f, op))
        if rep is None:
            raise ValueError("operation %s is not applicable to %r (field %s)" % (op, token, f))
        out.append(rendered[cursor:a])
        out.append(rep)
        oa = a + shift
        ob = oa + len(rep)
        shift += len(rep) - (b - a)
        cursor = b
        records.append(CorruptionRecord(field=f, operation=op, parameters={"original": token, "replacement": rep}, evidence_state=OP_EVIDENCE_STATE[op],
                                        rendered_span=(a, b), observed_span=(oa, ob), original=token, replacement=rep))
        states[f] = OP_EVIDENCE_STATE[op]
    out.append(rendered[cursor:])
    return "".join(out), records, states

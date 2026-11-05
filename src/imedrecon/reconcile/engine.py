"""Cross-modal medication reconciliation (first version): compares what independently extracted sources say about the same medication and reports agreement,
contradiction, missing information and change over time, with the source and locator of every compared value.

Input is only a system `PatientRecord` (from the ingestion layer, with IMR-DrugLex identities) and its E2 timeline; nothing from the gold side is read.
Rules:
  * medications are matched by the ingestion layer's event grouping: resolved generic ids, or the same normalised WRITTEN name when the identity is UNMAPPED.
    Unresolved identities are never matched to anything else; each is reported as a case;
  * fields are compared one by one (strength, dose, frequency, duration, formulation, route, food timing, status) with `compare.agree` (a coarser frequency agrees
    with a finer one);
  * two current sources of one encounter that state different values are a CONTRADICTION. Both values are kept and none is chosen;
  * a history row is an EARLIER time point. A difference to the current value is a TEMPORAL_CHANGE only when a prescription line or a `changed` cue of the current
    encounter states the new value (E2's `evidenced_change`); otherwise it is an UNEVIDENCED_DIFFERENCE and stays unresolved;
  * across encounters (E2 transitions) a value difference is a TEMPORAL_CHANGE only if the later event is `changed` and a prescription line / change cue states the
    new value; a difference under an `active` status is an UNEVIDENCED_DIFFERENCE; disputed or unstated values are `undetermined` / `not_comparable`.
"""
from __future__ import annotations

import collections
from itertools import combinations

from ..compare import agree, disagreements, intended, is_transition, is_unsupported_transition
from ..schema import HISTORY, UNMAPPED, EvidenceState, PatientRecord, SourceType, Status, fmt_strength, fmt_value, to_jsonable
from ..timeline import TransitionKind, build_timeline
from .model import POSSIBLE_RECOGNITION_ERROR, RECONCILE_VERSION, Case, FieldChange, FieldFinding, LineageStep, MedicationFinding, Outcome, PairFinding, Reconciliation, ValueRef

FIELDS = ("strength", "dose_quantity", "frequency", "duration", "formulation", "route", "food_timing", "status")
HISTORY_FIELDS = ("strength", "frequency", "duration")
VALUE_FIELDS = FIELDS[:-1]
UNUSABLE = (EvidenceState.DESTROYED, EvidenceState.ABSENT)
_RX = (SourceType.RX_PRINTED, SourceType.RX_HANDWRITTEN)


ROUTINE_MISSING = ("dose_quantity", "duration", "formulation", "route", "food_timing")     # a source omitting these is routine; strength, frequency and status are not


def _damerau(x: str, y: str) -> int:
    """Restricted Damerau-Levenshtein distance (insert, delete, substitute, swap two neighbours)."""
    d = [[0] * (len(y) + 1) for _ in range(len(x) + 1)]
    for i in range(len(x) + 1):
        d[i][0] = i
    for j in range(len(y) + 1):
        d[0][j] = j
    for i in range(1, len(x) + 1):
        for j in range(1, len(y) + 1):
            c = 0 if x[i - 1] == y[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + c)
            if i > 1 and j > 1 and x[i - 1] == y[j - 2] and x[i - 2] == y[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def _number_signal(x, y):
    if x == y:
        return None
    sx, sy = ("%g" % x).replace(".", ""), ("%g" % y).replace(".", "")
    if sx == sy:
        return "decimal_point_shift"
    return "single_character_difference" if _damerau(sx, sy) == 1 else None


def _numbers(f, m):
    v = intended(m, f)
    if f == "strength":
        return [(i, val, unit) for i, val, unit in v]
    if f == "dose_quantity":
        return [("q", v[0], v[1])]
    if f == "duration":
        return [("d", v[0], v[1])]
    return None


def _recognition_signals(f, a, b) -> list:
    """Why a disagreement between two values might be an OCR / ASR slip rather than a real difference: the numbers differ by one character or a decimal point, or the
    notations differ by one character, AND the evidence of at least one value is degraded (recognised, not exact). Advisory only: the disagreement itself is unchanged."""
    if f not in ("strength", "dose_quantity", "duration", "frequency") or f not in a.evidence or f not in b.evidence:
        return []
    if EvidenceState.DEGRADED not in (a.evidence[f].evidence_state, b.evidence[f].evidence_state):
        return []
    out = []
    if f == "frequency":
        x, y = intended(a, f).raw_notation, intended(b, f).raw_notation
        if x != y and len(x) == len(y) and any(ch in x for ch in "-") and _damerau(x, y) == 1:
            out.append("%s %s~%s single_character_difference" % (f, x, y))
        return out
    na, nb = _numbers(f, a), _numbers(f, b)
    if na is None or nb is None or len(na) != len(nb):
        return []
    for (ka, va, ua), (kb, vb, ub) in zip(na, nb):
        if ka != kb or ua != ub or va is None or vb is None:
            return []
        sig = _number_signal(va, vb)
        if sig:
            out.append("%s %s~%s %s" % (f, _text(f, a), _text(f, b), sig))
    return out


def _text(f, m):
    if f == "strength":
        return fmt_strength(m.ingredients)
    attr = {"formulation": m.formulation, "route": m.route, "dose_quantity": m.dose_quantity, "frequency": m.frequency, "food_timing": m.food_timing,
            "duration": m.duration, "status": m.status}[f]
    return fmt_value(f, attr)


def _ref(m, f, role="current") -> ValueRef:
    ev = m.evidence[f]
    a, b = ev.text_span
    return ValueRef(_text(f, m), m.mention_id, ev.source_id, ev.source_type.value, m.rendered_text[a:b], [a, b], to_jsonable(ev.locator), ev.evidence_state.value, role)


def _is_history(m) -> bool:
    return m.source_type == SourceType.HISTORY_RECORD


def _status_evidenced(own) -> bool:
    return any(m.source_type in _RX or m.status is not None for m in own)


def _change_evidenced(own, f) -> bool:
    return any(f in m.evidence and (m.source_type in _RX or m.status == Status.CHANGED) for m in own)


def _identity(ev, men):
    ids = sorted(i.generic_id for i in ev.ingredients)
    if ids == [UNMAPPED]:
        brand = ev.brand or next((men[i].brand for i in ev.mention_ids + ev.history_mention_ids if i in men and men[i].brand), "")
        return "UNMAPPED:%s" % (brand or ""), False
    return "+".join(ids), True


class _Ctx:
    def __init__(self, record, timeline):
        self.men = {m.mention_id: m for m in record.mentions}
        self.entry = {en.event_id: en for p in timeline.points for en in p.entries}
        self.cases: list = []

    def case(self, category, kind, subject, enc, detail, routine=False, warnings=None):
        self.cases.append(Case(category, kind, subject, enc, detail, routine, list(warnings or [])))


def _field(ctx, ev, enc, f, own, hist, entry) -> FieldFinding:
    stating = [m for m in own if f in m.evidence]
    usable = [m for m in stating if m.evidence[f].evidence_state not in UNUSABLE]
    values = [_ref(m, f) for m in stating]
    weak = False
    missing_from = []
    reason = None
    dis = []                          # disagreeing mention pairs, for the recognition-error warning
    if not stating:
        if f in ev.disputed_values:
            out, reason = Outcome.CONTRADICTION, "extraction found conflicting readings and stated none: " + " | ".join(ev.disputed_values[f])
        elif f in ev.unresolved_fields:
            out, reason = Outcome.INSUFFICIENT_EVIDENCE, "extraction left the field unresolved"
        else:
            out = Outcome.MISSING
    elif not usable:
        out, reason = Outcome.INSUFFICIENT_EVIDENCE, "the stating evidence is destroyed or absent"
    elif any(not agree(f, intended(a, f), intended(b, f)) for a, b in combinations(usable, 2)):
        out, reason = Outcome.CONTRADICTION, "current sources state different values; none is chosen"
        dis = [(a, b) for a, b in combinations(usable, 2) if not agree(f, intended(a, f), intended(b, f))]
    else:
        srcs = {m.evidence[f].source_id for m in usable}
        out = Outcome.AGREEMENT if len(srcs) >= 2 else Outcome.SINGLE_SOURCE
        weak = all(m.evidence[f].evidence_state == EvidenceState.DEGRADED for m in usable)
        if f != "status":
            missing_from = sorted({m.source_id for m in own} - {m.source_id for m in stating})
        if f in ev.disputed_values and len(usable) == len(stating):
            out, reason = Outcome.CONTRADICTION, "event marks the field disputed: " + " | ".join(ev.disputed_values[f])
    # ---- history rows: an earlier time point against the current consensus
    if f == "status" or f in HISTORY_FIELDS:
        rep = usable[0] if usable and out in (Outcome.AGREEMENT, Outcome.SINGLE_SOURCE) else None
        worst = None
        for h in [x for x in hist if f in x.evidence]:
            values.append(_ref(h, f, "history"))
            if rep is None:
                if out == Outcome.MISSING:
                    out = Outcome.SINGLE_SOURCE
                    reason = "stated only by a history record"
                    missing_from = sorted({m.source_id for m in own})
                continue
            if agree(f, intended(h, f), intended(rep, f), cross_time=True):
                if out == Outcome.SINGLE_SOURCE:
                    out = Outcome.AGREEMENT
                continue
            if f == "status":
                evidenced = h.status is not None and is_transition(h.status, ev.status) and _status_evidenced(own)
            else:
                evidenced = any(c.history_mention_id == h.mention_id and f in c.differing_fields and c.outcome == "evidenced_change"
                                for r in (entry.history_rows if entry else []) for c in r.comparisons)
            res = Outcome.TEMPORAL_CHANGE if evidenced else Outcome.UNEVIDENCED_DIFFERENCE
            if not evidenced:
                dis.append((h, rep))
            worst = Outcome.UNEVIDENCED_DIFFERENCE if Outcome.UNEVIDENCED_DIFFERENCE in (worst, res) else res
        if worst is not None:
            out = worst
            reason = ("earlier record differs and the current encounter evidences the change" if worst == Outcome.TEMPORAL_CHANGE
                      else "earlier record differs and nothing evidences a change")
    detail = [x for a, b in dis for x in _recognition_signals(f, a, b)] if out in (Outcome.CONTRADICTION, Outcome.UNEVIDENCED_DIFFERENCE) else []
    warns = [POSSIBLE_RECOGNITION_ERROR] if detail else []
    if out == Outcome.CONTRADICTION:
        ctx.case("contradiction", "field_contradiction", ev.event_id, enc, "%s: %s" % (f, reason), warnings=warns)
    elif out == Outcome.UNEVIDENCED_DIFFERENCE:
        ctx.case("unresolved", "unevidenced_difference", ev.event_id, enc, "%s: %s" % (f, reason), warnings=warns)
    elif out == Outcome.INSUFFICIENT_EVIDENCE:
        ctx.case("unresolved", "insufficient_evidence", ev.event_id, enc, "%s: %s" % (f, reason))
    elif out == Outcome.TEMPORAL_CHANGE:
        ctx.case("temporal_change", "history_change", ev.event_id, enc, f)
    if missing_from and out in (Outcome.AGREEMENT, Outcome.SINGLE_SOURCE):
        ctx.case("missing", "field_missing_in_source", ev.event_id, enc, "%s not stated by %s" % (f, ", ".join(missing_from)), routine=f in ROUTINE_MISSING)
    return FieldFinding(f, out, values, missing_from, weak, reason, warns, detail)


def _duplicate_reason(a, b):
    """Two lines of ONE source for the same medication that say the same thing: identical text, or adjacent lines where the shorter restates (at least strength and one
    more field) a subset of what the other states, with no field in disagreement. Identity is already shared (same event); history rows and different sources never qualify."""
    if a.source_id != b.source_id:
        return None
    if a.rendered_text == b.rendered_text:
        return "identical line in one source"
    if abs(a.meta.line_index - b.meta.line_index) != 1:
        return None
    fa = {f for f in FIELDS if f in a.evidence}
    fb = {f for f in FIELDS if f in b.evidence}
    small, big = (fa, fb) if len(fa) <= len(fb) else (fb, fa)
    if len(small) < 2 or "strength" not in small or not small <= big:
        return None
    return "adjacent line in one source restates a subset of the same values"


def _row_comparisons(entry, h, m):
    return [c for r in (entry.history_rows if entry else []) if r.mention_id == h.mention_id for c in r.comparisons if c.mention_id == m.mention_id]


def _pairs(ev, enc, own, hist, entry) -> list:
    out = []
    for a, b in combinations(own, 2):
        joint = [f for f in FIELDS if f in a.evidence and f in b.evidence]
        diffs = disagreements(a, b, joint)
        bad = [f for f in joint if a.evidence[f].evidence_state in UNUSABLE or b.evidence[f].evidence_state in UNUSABLE]
        sig = []
        if bad:
            rel, why = "unresolved", "evidence of %s is destroyed or absent" % ",".join(bad)
        elif diffs:
            rel, why = "contradiction", None
            sig = [x for f in diffs for x in _recognition_signals(f, a, b)]
        elif _duplicate_reason(a, b):
            rel, why = "duplicate", _duplicate_reason(a, b)
        else:
            rel, why = "consistent", None
        out.append(PairFinding(a.mention_id, b.mention_id, enc, "within", rel, diffs, why, [POSSIBLE_RECOGNITION_ERROR] if sig else [], sig))
    for h in hist:
        tr = h.status is not None and is_transition(h.status, ev.status)
        unsupported = h.status is not None and is_unsupported_transition(h.status, ev.status)
        for m in own:
            comps = _row_comparisons(entry, h, m)
            vals = [f for c in comps for f in c.differing_fields]
            evidenced = bool(comps) and all(c.outcome == "evidenced_change" for c in comps)
            status_diff = bool(disagreements(h, m, ("status",), cross_time=True))
            if unsupported or (status_diff and not tr):
                rel, why = "unresolved", "status differs without a listed transition"
            elif tr and not _status_evidenced(own):
                rel, why = "unresolved", "status transition without evidence of the later status"
            elif vals and not evidenced:
                rel, why = "unresolved", "value differs without evidence of change"
            elif tr or vals:
                rel, why = "temporal_change", None
            else:
                rel, why = "consistent", None
            sig = [x for f in vals for x in _recognition_signals(f, h, m)] if rel == "unresolved" and vals else []
            out.append(PairFinding(h.mention_id, m.mention_id, enc, "history", rel, vals + (["status"] if status_diff else []), why, [POSSIBLE_RECOGNITION_ERROR] if sig else [], sig))
    return out


def _steps(ctx, timeline, events) -> list:
    out = []
    for track in timeline.lineages:
        for enc_id in track.silent_encounters:
            ctx.case("unresolved", "silent_encounter", track.lineage_id, enc_id, "no evidence about a medication that was current or held")
        for t in track.transitions:
            e0, e1 = ctx.entry.get(t.earlier_event_id), ctx.entry.get(t.later_event_id)
            if e0 is None or e1 is None:
                continue
            later_ev = events[t.later_event_id]
            own = [ctx.men[i] for i in later_ev.mention_ids if i in ctx.men and not _is_history(ctx.men[i])]
            changes = []
            for f in VALUE_FIELDS:
                v0, v1 = e0.fields.get(f), e1.fields.get(f)
                if v0 is None and v1 is None:
                    continue

                def refs(v, f=f):
                    return [_ref(ctx.men[r.mention_id], f) for r in (v.evidence if v else []) if r.mention_id in ctx.men and f in ctx.men[r.mention_id].evidence]
                if v0 is None or v1 is None:
                    changes.append(FieldChange(f, "not_comparable", refs(v0), refs(v1), "not stated in the %s encounter" % ("earlier" if v0 is None else "later")))
                    continue
                if v0.resolution != "agreed" or v1.resolution != "agreed":
                    changes.append(FieldChange(f, "undetermined", refs(v0), refs(v1), "the value is disputed or withheld in one of the encounters"))
                    continue
                m0, m1 = ctx.men[v0.candidates[0].mention_ids[0]], ctx.men[v1.candidates[0].mention_ids[0]]
                if agree(f, intended(m0, f), intended(m1, f)):
                    changes.append(FieldChange(f, "unchanged", refs(v0), refs(v1)))
                    continue
                if later_ev.status == Status.CHANGED and _change_evidenced(own, f):
                    changes.append(FieldChange(f, "temporal_change", refs(v0), refs(v1), "later encounter is `changed` and states the new value"))
                    ctx.case("temporal_change", "value_change", t.later_event_id, e1.encounter_id, f)
                else:
                    sig = _recognition_signals(f, m0, m1)
                    changes.append(FieldChange(f, "unevidenced_difference", refs(v0), refs(v1), "value differs but the later encounter does not evidence a change",
                                               [POSSIBLE_RECOGNITION_ERROR] if sig else [], sig))
                    ctx.case("unresolved", "unevidenced_difference", t.later_event_id, e1.encounter_id, "%s differs across encounters without evidence of change" % f,
                             warnings=[POSSIBLE_RECOGNITION_ERROR] if sig else [])
            k = t.kind
            if k in (TransitionKind.STATUS_TRANSITION, TransitionKind.VALUE_CHANGE) and t.supported:
                so = "temporal_change"
                if k == TransitionKind.STATUS_TRANSITION:
                    ctx.case("temporal_change", "status_transition", t.later_event_id, e1.encounter_id, "%s -> %s" % (t.earlier_status.value, t.later_status.value))
            elif k in (TransitionKind.CONTINUATION, TransitionKind.HISTORY_RESTATEMENT):      # a stopped medication restated as historical is not a conflict
                so = "unchanged"
            else:
                so = "unresolved"
                ctx.case("unresolved", "transition_" + k.value, t.later_event_id, e1.encounter_id, "%s -> %s" % (t.earlier_status.value, t.later_status.value))
            out.append(LineageStep(track.lineage_id, t.earlier_event_id, t.later_event_id, e0.encounter_id, e1.encounter_id, k.value, t.supported, so, changes))
    return out


def _names(ev, men) -> set:
    out = {men[i].brand for i in ev.mention_ids + ev.history_mention_ids if i in men and men[i].brand}
    if not ev.unmapped:
        out |= {i.generic_id for i in ev.ingredients}
    return {n for n in out if n}


def _identity_links(ctx, record, meds, pairs) -> None:
    """An unresolved written name that is one character away (swap / substitution / insertion) from another name of the same encounter MAY be a misspelling of it.
    This is reported, as a case and as `unresolved` pairs, and never acted on: the two stay different medications. Two resolved events are never linked."""
    by_enc = {}
    for e in record.events:
        m = next((x for x in meds if x.event_id == e.event_id), None)
        if m is not None and m.encounter_id is not None:
            by_enc.setdefault(m.encounter_id, []).append(e)
    for enc, evs in by_enc.items():
        for u, v in combinations(evs, 2):
            if not (u.unmapped or v.unmapped) or u.lineage_id == v.lineage_id:
                continue
            link = next(((x, y) for x in sorted(_names(u, ctx.men)) for y in sorted(_names(v, ctx.men)) if x != y and min(len(x), len(y)) >= 5 and _damerau(x, y) == 1), None)
            if link is None:
                continue
            ctx.case("unresolved", "possible_identity_link", u.event_id, enc, "'%s' (unresolved) is one character from '%s' (%s); not merged" % (link[0], link[1], v.event_id),
                     warnings=["possible_identity_link"])
            for a in u.mention_ids + u.history_mention_ids:
                for b in v.mention_ids + v.history_mention_ids:
                    if a in ctx.men and b in ctx.men:
                        pairs.append(PairFinding(a, b, enc, "identity_link", "unresolved", [], "identity not established: near-identical written names '%s' / '%s'" % link,
                                                 ["possible_identity_link"], []))


def reconcile(record: PatientRecord, timeline=None) -> Reconciliation:
    """Reconcile one system record. `timeline` is built with E2 when not given. Deterministic; reads no gold data."""
    tl = timeline or build_timeline(record)
    ctx = _Ctx(record, tl)
    events = {e.event_id: e for e in record.events}
    meds, pairs = [], []
    for ev in record.events:
        allm = [ctx.men[i] for i in ev.mention_ids + ev.history_mention_ids if i in ctx.men]
        own = [m for m in allm if not _is_history(m)]
        hist = [m for m in allm if _is_history(m)]
        enc = ev.encounter_ref if ev.encounter_ref != HISTORY else (allm[0].encounter_id if allm else None)
        entry = ctx.entry.get(ev.event_id)
        ident, resolved = _identity(ev, ctx.men)
        flags = []
        if not resolved:
            flags.append("identity_unresolved")
            ctx.case("unresolved", "identity_unresolved", ev.event_id, enc, "%s is not matched to any other medication" % ident)
        origin = "history_only" if not own else "own_sources"
        if origin == "history_only":
            flags.append("history_only")
            ctx.case("unresolved", "no_current_evidence", ev.event_id, enc, "known only from a history record; status %s" % ev.status.value)
        fields = {f: _field(ctx, ev, enc, f, own, hist, entry) for f in FIELDS}
        if ev.status == Status.UNKNOWN:
            flags.append("status_unknown")
        meds.append(MedicationFinding(ev.event_id, enc, ev.lineage_id, origin, ident, resolved, ev.status.value, sorted({m.source_id for m in allm}), fields, flags))
        pairs += _pairs(ev, enc, own, hist, entry)
    # an undated history row that disagrees with the encounter's current values may concern the medication or an earlier episode: paired with the lineage, left unresolved
    for ev in record.events:
        if ev.encounter_ref != HISTORY or not ev.lineage_id.endswith("-X"):
            continue
        enc = next((ctx.men[i].encounter_id for i in ev.mention_ids if i in ctx.men), None)
        u = [ctx.men[i] for i in ev.mention_ids if i in ctx.men]
        targets = [t for t in record.events if t.lineage_id == ev.lineage_id[:-2] and t.encounter_ref == enc]
        for t in targets:
            for tid in t.mention_ids + t.history_mention_ids:
                for um in u:
                    pairs.append(PairFinding(um.mention_id, tid, enc, "history", "unresolved", [], "undated history row conflicts with the encounter's values"))
        ctx.case("unresolved", "undated_conflicting_row", ev.event_id, enc, "an undated history row disagrees; it is not attributed to any episode")
    _identity_links(ctx, record, meds, pairs)
    steps = _steps(ctx, tl, events)
    summ = {"fields": dict(collections.Counter(f.outcome.value for m in meds for f in m.fields.values() if f.outcome != Outcome.MISSING)),
            "pairs": dict(collections.Counter(p.relation for p in pairs)), "cases": dict(collections.Counter(c.category for c in ctx.cases)),
            "case_kinds": dict(collections.Counter(c.kind for c in ctx.cases)), "routine_cases": sum(1 for c in ctx.cases if c.routine),
            "notable_cases": dict(collections.Counter(c.category for c in ctx.cases if not c.routine)),
            "recognition_error_warnings": sum(1 for c in ctx.cases if POSSIBLE_RECOGNITION_ERROR in c.warnings)}
    return Reconciliation(RECONCILE_VERSION, record.patient_id, meds, steps, pairs, ctx.cases, summ)

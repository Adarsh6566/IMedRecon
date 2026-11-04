"""Ground-truth pair labels (specification 5.1 - 5.4) computed from the generated mentions and events.

Everything here is derived from INTENDED values (the fields of a Mention, never its observed text) and from the corruption mask, never from
any system. Pair set (a subset of the 5.1 population, documented in README):
  W  every two own mentions of one event                          (same run; consistent / duplicate / contradiction)
  H  every history row against every own mention of its event     (same run; consistent / temporal_change / unresolved)
  U  an undated conflicting history row against the mentions and dated rows of its lineage (same run; unresolved)
  T  for a `changed` event or an explicit status transition: a mention of the earlier event against one of the later event
     (different runs, so not an evaluation pair; temporal_change, or unresolved)
  S  a designed substitution (Event.substitution_of): the stopped event against the event that replaces it, in the same run (S0), the
     history rows of the stopped drug against the new drug's mentions in that run (S1) and in later runs (S2). temporal_change,
     substitution flag. The link is the explicit `substitution_of` written by the planner; no drug class is inferred here.

Policies (README interpretation table): A5 substitution, A6 status transitions (active->stopped, active->held, held->active; silent omission
is outside), A10 injected_corruption only for a corruption that touches identity or a field the pair jointly states and compares,
A7 cross-encounter value differences, A14 unsupported transitions.

Cross-encounter pairs (families H and T) get the first matching outcome of this list (specification 5.1, 6 rules 7 and 8):
  1. a status pair that matches no listed transition                      -> unresolved (A14)
  2. a listed transition without evidence of the later status            -> unresolved (D2)
  3. a differing value without evidence of change                        -> unresolved (A7)
  4. a listed transition, or a differing value with evidence of change   -> temporal_change
  5. otherwise                                                           -> consistent (injected_corruption if a relevant field is corrupted)
`contradiction` is only assigned within one encounter (family W). The cause of an `unresolved` pair built this way is `seeded_ambiguity`, the
only construction cause the specification maps to `unresolved`; for the first two rules that path is defensive (the generator never builds them).
"""
from __future__ import annotations

from itertools import combinations

from ..compare import agree, disagreements, intended, is_transition, is_unsupported_transition, joint_fields
from ..schema import (HISTORY, Cause, EvidenceState, Event, GoldLabel, Mention, PairLabel, Relation, SourceType, Status)

WITHIN_FIELDS = ("identity", "strength", "formulation", "route", "dose_quantity", "frequency", "food_timing", "duration", "status")
VALUE_FIELDS = WITHIN_FIELDS[:-1]
# a history row's status describes the earlier time point: it is compared as a phase (compare.agree, cross_time) and is the basis of a transition
HISTORY_VALUE_FIELDS = ("identity", "strength", "frequency", "duration")
HISTORY_FIELDS = HISTORY_VALUE_FIELDS + ("status",)

M = {  # specification 5.4 mapping from construction cause to gold scoring label (volunteer_deviation is not produced in E1)
    Cause.NONE: GoldLabel.NO_DISCREPANCY,
    Cause.INJECTED_CORRUPTION: GoldLabel.RECOGNITION_ERROR,
    Cause.SEEDED_CONTRADICTION: GoldLabel.CONTRADICTION,
    Cause.SEEDED_TEMPORAL_CHANGE: GoldLabel.TEMPORAL_CHANGE,
    Cause.SEEDED_DUPLICATE: GoldLabel.DUPLICATE,
    Cause.SEEDED_AMBIGUITY: GoldLabel.UNRESOLVED,
}


def is_determinable(a: Mention, b: Mention, needed) -> bool:
    for m in (a, b):
        for f in needed:
            ev = m.evidence.get(f)
            if ev is not None and ev.evidence_state in (EvidenceState.DESTROYED, EvidenceState.ABSENT):
                return False
    return True


def relevant_fields(a: Mention, b: Mention, fields) -> set:
    """Fields whose corruption can matter to the pair (A10): identity, plus every compared field that both mentions state."""
    return {"identity"} | set(joint_fields(a, b, fields))


def consistent_cause(a: Mention, b: Mention, fields) -> Cause:
    """`injected_corruption` only if a corruption record touches a relevant field of this pair; an unrelated record leaves the cause `none`."""
    rel = relevant_fields(a, b, fields)
    hit = any(c.field in rel for m in (a, b) for c in m.corruption_mask)
    return Cause.INJECTED_CORRUPTION if hit else Cause.NONE


def _is_prescription(m: Mention) -> bool:
    return m.source_type in (SourceType.RX_PRINTED, SourceType.RX_HANDWRITTEN)


def change_evidence(own: list, m: Mention, fields: list) -> bool:
    """A7: is a value difference carried by a later prescription line or an explicit change cue?
    True if some own mention of the later event is a prescription mention or states status `changed`, and states every differing field
    with a value that agrees with `m` (so a dictation that repeats a prescribed change is evidenced, one that contradicts the prescription is not)."""
    for n in own:
        if not (_is_prescription(n) or n.status == Status.CHANGED):
            continue
        if all(f in n.evidence and agree(f, intended(n, f), intended(m, f)) for f in fields):
            return True
    return False


def status_evidence(own: list) -> bool:
    """D2: the later status is evidenced by a status cue in a later mention or by the medication's presence on the encounter's own prescription."""
    return any(_is_prescription(n) or n.status is not None for n in own)


def label_patient(patient_id: str, events: list[Event], mentions: list[Mention]) -> list:
    men = {m.mention_id: m for m in mentions}
    order = {m.mention_id: i for i, m in enumerate(mentions)}
    ev = {e.event_id: e for e in events}
    pairs: list[PairLabel] = []
    seen = set()

    def add(x: Mention, y: Mention, relation, cause, fields, substitution=False, needed=None):
        a, b = (x, y) if order[x.mention_id] < order[y.mention_id] else (y, x)
        key = (a.mention_id, b.mention_id)
        if key in seen:
            return
        seen.add(key)
        need = ["identity"] + [f for f in (joint_fields(a, b, fields) if needed is None else needed) if f != "identity"]
        det = is_determinable(a, b, need)
        pairs.append(PairLabel(pair_id="PR-%s-%d" % (patient_id, len(pairs) + 1), patient_id=patient_id, mention_a=a.mention_id, mention_b=b.mention_id,
                               relation=relation, cause=cause, determinable=det, gold_label=M[cause] if det else GoldLabel.UNRESOLVED,
                               evaluation_pair=a.encounter_id == b.encounter_id, substitution=substitution))

    # --- W: within one event of one encounter
    for e in events:
        if e.encounter_ref == HISTORY:
            continue
        own = [men[i] for i in e.mention_ids]
        for a, b in combinations(own, 2):
            diffs = disagreements(a, b, WITHIN_FIELDS)
            if diffs:
                if not set(diffs) <= set(e.disputed_values):
                    raise ValueError("%s: undeclared disagreement %s between %s and %s" % (e.event_id, diffs, a.mention_id, b.mention_id))
                add(a, b, Relation.CONTRADICTION, Cause.SEEDED_CONTRADICTION, WITHIN_FIELDS)
            elif {a.meta.surface, b.meta.surface} == {"rx", "dup"}:
                add(a, b, Relation.DUPLICATE, Cause.SEEDED_DUPLICATE, WITHIN_FIELDS)
            else:
                add(a, b, Relation.CONSISTENT, consistent_cause(a, b, WITHIN_FIELDS), WITHIN_FIELDS)
    # --- H: history row against the own mentions of its event (an earlier time point against the run's own sources)
    for e in events:
        if e.encounter_ref == HISTORY:
            continue
        own = [men[i] for i in e.mention_ids]
        for hid in e.history_mention_ids:
            h = men[hid]
            rep = ev.get(h.history.represents_event_id) if h.history.represents_event_id else None
            transition = rep is not None and is_transition(rep.status, e.status)
            unsupported = rep is not None and is_unsupported_transition(rep.status, e.status)
            for m in own:
                vals = disagreements(h, m, HISTORY_VALUE_FIELDS, cross_time=True)
                status_diff = disagreements(h, m, ("status",), cross_time=True)
                if unsupported or (status_diff and not transition):
                    add(h, m, Relation.UNRESOLVED, Cause.SEEDED_AMBIGUITY, HISTORY_FIELDS, needed=["identity", "status"])
                elif transition and not status_evidence(own):
                    add(h, m, Relation.UNRESOLVED, Cause.SEEDED_AMBIGUITY, HISTORY_FIELDS, needed=["identity", "status"])
                elif vals and not change_evidence(own, m, vals):
                    add(h, m, Relation.UNRESOLVED, Cause.SEEDED_AMBIGUITY, HISTORY_FIELDS)
                elif transition:
                    add(h, m, Relation.TEMPORAL_CHANGE, Cause.SEEDED_TEMPORAL_CHANGE, HISTORY_FIELDS,
                        needed=["identity"] + joint_fields(h, m, HISTORY_VALUE_FIELDS) + ["status"])
                elif vals:
                    add(h, m, Relation.TEMPORAL_CHANGE, Cause.SEEDED_TEMPORAL_CHANGE, HISTORY_FIELDS)
                else:
                    add(h, m, Relation.CONSISTENT, consistent_cause(h, m, HISTORY_FIELDS), HISTORY_FIELDS)
    # --- U: undated conflicting history row (specification 6 rule 4)
    for e in events:
        if e.encounter_ref != HISTORY or not e.lineage_id.endswith("-X"):
            continue
        u = men[e.mention_ids[0]]
        base = e.lineage_id[:-2]
        target = next(t for t in events if t.lineage_id == base and t.encounter_ref == u.encounter_id)
        for mid in target.mention_ids + target.history_mention_ids:
            add(u, men[mid], Relation.UNRESOLVED, Cause.SEEDED_AMBIGUITY, HISTORY_VALUE_FIELDS)
    # --- T: treatment change or explicit status transition across encounters (not evaluation pairs)
    for e in events:
        if e.previous_event_id is None:
            continue
        prev = ev[e.previous_event_id]
        own = [men[i] for i in e.mention_ids]
        if is_unsupported_transition(prev.status, e.status):
            add(men[prev.mention_ids[0]], men[e.mention_ids[0]], Relation.UNRESOLVED, Cause.SEEDED_AMBIGUITY, (), needed=["identity", "status"])
        elif e.status == Status.CHANGED:
            done = False
            for pm in prev.mention_ids:
                for cm in e.mention_ids:
                    diffs = disagreements(men[pm], men[cm], VALUE_FIELDS)
                    if diffs and not done:
                        if change_evidence(own, men[cm], diffs):
                            add(men[pm], men[cm], Relation.TEMPORAL_CHANGE, Cause.SEEDED_TEMPORAL_CHANGE, VALUE_FIELDS, needed=["identity"] + diffs)
                        else:
                            add(men[pm], men[cm], Relation.UNRESOLVED, Cause.SEEDED_AMBIGUITY, VALUE_FIELDS, needed=["identity"] + diffs)
                        done = True
        elif is_transition(prev.status, e.status):
            relation, cause = ((Relation.TEMPORAL_CHANGE, Cause.SEEDED_TEMPORAL_CHANGE) if status_evidence(own)
                               else (Relation.UNRESOLVED, Cause.SEEDED_AMBIGUITY))
            add(men[prev.mention_ids[0]], men[e.mention_ids[0]], relation, cause, (), needed=["identity", "status"])
    # --- S: designed substitution (A5). Only the explicit link is used.
    for e in events:
        if e.substitution_of is None:
            continue
        old, new0 = ev[e.substitution_of], men[e.mention_ids[0]]

        def sub(x, y):
            add(x, y, Relation.TEMPORAL_CHANGE, Cause.SEEDED_TEMPORAL_CHANGE, (), substitution=True, needed=["identity"])
        sub(men[old.mention_ids[0]], new0)                           # S0: stop and start in one encounter
        for hid in old.history_mention_ids:                          # S1: the stopped drug's history row in the run of the switch
            sub(men[hid], new0)
        for h_ev in events:                                          # S2: later runs, where the stopped drug is a history-only event
            if h_ev.encounter_ref == HISTORY and h_ev.lineage_id == old.lineage_id:
                h = men[h_ev.mention_ids[0]]
                later = next((x for x in events if x.lineage_id == e.lineage_id and x.encounter_ref == h.encounter_id), None)
                if later is not None:
                    sub(h, men[later.mention_ids[0]])
    return pairs

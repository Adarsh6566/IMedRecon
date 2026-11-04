"""Ground-truth pair labels (specification 5.1 - 5.4) computed from the generated mentions and events.

Everything here is derived from INTENDED values (the fields of a Mention, never its observed text) and from the corruption mask, never from
any system. Pair set (a subset of the 5.1 population, documented in README):
  W  every two own mentions of one event                      (same run; consistent / duplicate / contradiction)
  H  every history row against every own mention of its event (same run; consistent / temporal_change / contradiction)
  U  an undated conflicting history row against the mentions and dated rows of its lineage (same run; unresolved)
  T  for a `changed` event: a mention of the earlier event against a mention of the changed one (different runs; temporal_change)
  S  a substitution: the stopped event against the event that replaces it (same run; temporal_change, substitution flag)
"""
from __future__ import annotations

from itertools import combinations

from ..schema import (HISTORY, UNMAPPED, Cause, EvidenceState, Event, GoldLabel, Mention, PairLabel, Relation, Status)

WITHIN_FIELDS = ("identity", "strength", "formulation", "route", "dose_quantity", "frequency", "food_timing", "duration", "status")
HISTORY_FIELDS = ("identity", "strength", "frequency", "duration")  # a history row's status describes the earlier time point, so it is not compared

M = {  # specification 5.4 mapping from construction cause to gold scoring label (volunteer_deviation is not produced in E1)
    Cause.NONE: GoldLabel.NO_DISCREPANCY,
    Cause.INJECTED_CORRUPTION: GoldLabel.RECOGNITION_ERROR,
    Cause.SEEDED_CONTRADICTION: GoldLabel.CONTRADICTION,
    Cause.SEEDED_TEMPORAL_CHANGE: GoldLabel.TEMPORAL_CHANGE,
    Cause.SEEDED_DUPLICATE: GoldLabel.DUPLICATE,
    Cause.SEEDED_AMBIGUITY: GoldLabel.UNRESOLVED,
}


def intended(m: Mention, f: str):
    """Comparable intended value of field `f` in mention `m`, or None if the mention does not state it."""
    if f not in m.evidence:
        return None
    if f == "identity":
        ids = sorted(i.generic_id for i in m.ingredients)
        return ("UNMAPPED", m.brand) if ids == [UNMAPPED] else tuple(ids)
    if f == "strength":
        return tuple(sorted((i.generic_id, i.strength_value, i.strength_unit) for i in m.ingredients))
    if f == "frequency":
        return m.frequency
    if f == "dose_quantity":
        return (m.dose_quantity.value, m.dose_quantity.unit)
    if f == "duration":
        return (m.duration.value, m.duration.unit, m.duration.ongoing)
    return {"formulation": m.formulation, "route": m.route, "food_timing": m.food_timing, "status": m.status}[f]


def agree(f: str, x, y) -> bool:
    if f == "frequency":  # a coarser notation is consistent with a finer one (protocol 4.8)
        if x.times_per_day != y.times_per_day:
            return False
        return not (x.slots and y.slots) or x.slots == y.slots
    return x == y


def joint_fields(a: Mention, b: Mention, fields) -> list[str]:
    return [f for f in fields if f in a.evidence and f in b.evidence]


def disagreements(a: Mention, b: Mention, fields) -> list[str]:
    return [f for f in joint_fields(a, b, fields) if not agree(f, intended(a, f), intended(b, f))]


def is_determinable(a: Mention, b: Mention, needed) -> bool:
    for m in (a, b):
        for f in needed:
            ev = m.evidence.get(f)
            if ev is not None and ev.evidence_state in (EvidenceState.DESTROYED, EvidenceState.ABSENT):
                return False
    return True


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

    def consistent_cause(a, b):
        return Cause.INJECTED_CORRUPTION if (a.corruption_mask or b.corruption_mask) else Cause.NONE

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
                add(a, b, Relation.CONSISTENT, consistent_cause(a, b), WITHIN_FIELDS)
    # --- H: history row against the own mentions of its event
    for e in events:
        if e.encounter_ref == HISTORY:
            continue
        for hid in e.history_mention_ids:
            h = men[hid]
            for mid in e.mention_ids:
                m = men[mid]
                diffs = disagreements(h, m, HISTORY_FIELDS)
                if not diffs:
                    add(h, m, Relation.CONSISTENT, consistent_cause(h, m), HISTORY_FIELDS)
                elif e.status == Status.CHANGED:
                    add(h, m, Relation.TEMPORAL_CHANGE, Cause.SEEDED_TEMPORAL_CHANGE, HISTORY_FIELDS)
                elif set(diffs) <= set(e.disputed_values):
                    add(h, m, Relation.CONTRADICTION, Cause.SEEDED_CONTRADICTION, HISTORY_FIELDS)
                else:
                    raise ValueError("%s: undeclared disagreement %s between %s and %s" % (e.event_id, diffs, h.mention_id, m.mention_id))
    # --- U: undated conflicting history row (specification 6 rule 4)
    for e in events:
        if e.encounter_ref != HISTORY or not e.lineage_id.endswith("-X"):
            continue
        u = men[e.mention_ids[0]]
        base = e.lineage_id[:-2]
        target = next(t for t in events if t.lineage_id == base and t.encounter_ref == u.encounter_id)
        for mid in target.mention_ids + target.history_mention_ids:
            add(u, men[mid], Relation.UNRESOLVED, Cause.SEEDED_AMBIGUITY, HISTORY_FIELDS)
    # --- T: treatment change across encounters
    for e in events:
        if e.status != Status.CHANGED or e.previous_event_id is None:
            continue
        prev = ev[e.previous_event_id]
        done = False
        for pm in prev.mention_ids:
            for cm in e.mention_ids:
                diffs = disagreements(men[pm], men[cm], WITHIN_FIELDS[:-1])
                if diffs and not done:
                    add(men[pm], men[cm], Relation.TEMPORAL_CHANGE, Cause.SEEDED_TEMPORAL_CHANGE, WITHIN_FIELDS[:-1], needed=["identity"] + diffs)
                    done = True
    # --- S: substitution within a class (specification 2 rule 5)
    for e in events:
        if e.substitution_of is None:
            continue
        old = ev[e.substitution_of]
        add(men[old.mention_ids[0]], men[e.mention_ids[0]], Relation.TEMPORAL_CHANGE, Cause.SEEDED_TEMPORAL_CHANGE, (), substitution=True, needed=["identity"])
    return pairs

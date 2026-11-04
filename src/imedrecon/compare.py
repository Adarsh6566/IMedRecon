"""Value and status comparison shared by the pair labeller (E1) and, later, any baseline that needs the same notion of "differing value".

The protocol (3.6) defines the rule baseline B2 by "differing value" without saying whether status counts. E1 resolves it for the gold labels
only: status is compared as a PHASE across time points (below), and exactly the same functions are exported here so that a B2 implementation
can use them and treat status consistently with the labels. No baseline is implemented in E1. Amending the wording of protocol 3.6 is an
owner decision that is still pending.
"""
from __future__ import annotations

from .schema import UNMAPPED, Mention, Status

# status phases (specification 2). started / active / changed are all "on the active list"; historical and unknown have no phase.
PHASE = {Status.STARTED: "active", Status.ACTIVE: "active", Status.CHANGED: "active", Status.STOPPED: "stopped", Status.HELD: "held"}
# explicit status transitions that are temporal changes (owner-approved clarification A6); held -> stopped is deliberately not listed
TRANSITIONS = frozenset({("active", "stopped"), ("active", "held"), ("held", "active")})


def phase(status):
    return PHASE.get(status)


def is_transition(earlier: Status, later: Status) -> bool:
    return (phase(earlier), phase(later)) in TRANSITIONS


def is_unsupported_transition(earlier: Status, later: Status) -> bool:
    """Two statuses with different phases that match no listed transition (for example held -> stopped, or any change after stopped).
    The generator never produces one (generate.check_status_transitions); the labeller marks such a pair `unresolved` (A14)."""
    pe, pl = phase(earlier), phase(later)
    return pe is not None and pl is not None and pe != pl and (pe, pl) not in TRANSITIONS


def stated(m: Mention) -> set:
    return {f for f, s in m.field_state.items() if s == "stated"}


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


def agree(f: str, x, y, cross_time: bool = False) -> bool:
    """Do two intended values agree? A coarser frequency agrees with a finer one (protocol 4.8). Across time points status agrees when the phases do."""
    if f == "frequency":
        if x.times_per_day != y.times_per_day:
            return False
        return not (x.slots and y.slots) or x.slots == y.slots
    if f == "status" and cross_time:
        return phase(x) == phase(y) and phase(x) is not None
    return x == y


def joint_fields(a: Mention, b: Mention, fields) -> list:
    return [f for f in fields if f in a.evidence and f in b.evidence]


def disagreements(a: Mention, b: Mention, fields, cross_time: bool = False) -> list:
    return [f for f in joint_fields(a, b, fields) if not agree(f, intended(a, f), intended(b, f), cross_time)]

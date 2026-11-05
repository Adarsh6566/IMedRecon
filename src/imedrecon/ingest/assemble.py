"""Assemble ingested mentions into E1 `Event`s (a system-side reconciliation; no gold event, lineage or pair is read or written).

Rules, all conservative (README "Ingestion"):
  * one event per (encounter, identity key); the key is the generic ids of a user lexicon entry, else `unmapped:<normalised written name>`. Mentions of other
    sources of the same encounter with the same key join the event; the same key in later encounters is the same lineage. No other linking is attempted.
  * a field on which the joined mentions disagree is not chosen: the event value is empty and `disputed_values` lists every candidate.
  * status: an explicit cue wins; conflicting cues, an unresolved cue or an unrecognised word leave the status `unknown` with `status` in `unresolved_fields`.
    With no cue, and only if the drug is on a prescription (not a dictation alone), the status is implied from the previous list (specification 2 rules 1-4): absent before -> started, present and equal -> active, present and a
    regimen field differs -> changed (previous values recorded), previously held -> active, previously stopped -> unknown (never guessed), and no earlier record at
    all -> unknown (a "new" medication cannot be claimed without a previous list).
  * history rows: a dated row joins the event of the same key in its encounter (`history_mention_ids`); an undated row that disagrees on strength or frequency, and a row
    with no event in its encounter, become history-only events (`HISTORY`): historical if the row is stopped or has a stop date before the encounter, otherwise unknown.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field

from ..compare import agree, intended, phase
from ..schema import HISTORY, SCORED_FIELDS, UNMAPPED, Event, EvidenceState, HistoryInfo, Ingredient, Source, SourceType, Status, best_state, fmt_strength, fmt_value
from .to_schema import MentionBundle


@dataclass
class EncounterBundle:
    encounter_id: str
    date: str | None
    index: int
    sources: list
    own: list
    history: list


@dataclass
class EventNote:
    event_id: str
    status_basis: str
    unresolved_fields: list
    flags: list = field(default_factory=list)


def _date(text):
    try:
        return datetime.date.fromisoformat(text) if text and len(text) == 10 else None
    except ValueError:
        return None


def _slug(key: str) -> str:
    return re.sub(r"[^A-Za-z0-9+_-]+", "_", key).strip("_") or "unnamed"


def _text(f, m):
    if f == "identity":
        return "+".join(sorted(i.generic_id for i in m.ingredients)) if m.ingredients[0].generic_id != UNMAPPED else "UNMAPPED:" + (m.brand or "")
    if f == "strength":
        return fmt_strength(m.ingredients)
    attr = {"formulation": m.formulation, "route": m.route, "dose_quantity": m.dose_quantity, "frequency": m.frequency, "food_timing": m.food_timing, "duration": m.duration,
            "status": m.status}[f]
    return fmt_value(f, attr)


def _regimen(ms: list) -> dict:
    """Comparable regimen values of mentions (strength, frequency, dose, formulation, route): only fields stated and not conflicting."""
    out = {}
    for f in ("strength", "frequency", "dose_quantity", "formulation", "route"):
        stating = [m for m in ms if f in m.evidence]
        if not stating:
            continue
        if any(not agree(f, intended(a, f), intended(b, f)) for i, a in enumerate(stating) for b in stating[i + 1:]):
            continue
        pick = sorted(stating, key=lambda m: 0 if (f == "frequency" and m.frequency and m.frequency.slots) else 1)[0]
        out[f] = (intended(pick, f), _text(f, pick))
    return out


def _unresolved_fields(bs: list) -> list:
    out = set()
    for b in bs:
        out |= {u.field for u in b.unresolved if u.field in SCORED_FIELDS}
    for f in SCORED_FIELDS:
        stating = [b for b in bs if f in b.mention.evidence]
        if stating and all(b.hedged or f in b.low_confidence_fields for b in stating):
            out.add(f)
    return out


def _make_event(event_id, patient_id, enc_id, lineage, bs: list, order: int, history_ref: bool = False) -> Event:
    ms = [b.mention for b in bs]
    stated = [f for f in SCORED_FIELDS if any(f in m.evidence for m in ms)]
    states = {f: best_state([m.evidence[f].evidence_state for m in ms if f in m.evidence]) for f in SCORED_FIELDS}
    disputed = {}
    for f in stated:
        stating = [m for m in ms if f in m.evidence]
        if any(not agree(f, intended(a, f), intended(b, f)) for i, a in enumerate(stating) for b in stating[i + 1:]):
            disputed[f] = sorted({_text(f, m) for m in stating})
    first = ms[0]
    ingredients = [Ingredient(i.generic_id, None if "strength" in disputed else i.strength_value, None if "strength" in disputed else i.strength_unit) for i in first.ingredients]

    def pick(f, attr):
        if f in disputed or f not in stated:
            return None
        stating = [m for m in ms if f in m.evidence]
        if f == "frequency":
            stating = sorted(stating, key=lambda m: 0 if (m.frequency and m.frequency.slots) else 1)
        return getattr(stating[0], attr)
    return Event(
        event_id=event_id, patient_id=patient_id, encounter_ref=HISTORY if history_ref else enc_id, lineage_id=lineage, ingredients=ingredients, brand=first.brand,
        formulation=pick("formulation", "formulation"), route=pick("route", "route"), dose_quantity=pick("dose_quantity", "dose_quantity"), frequency=pick("frequency", "frequency"),
        food_timing=pick("food_timing", "food_timing"), duration=pick("duration", "duration"), status=Status.UNKNOWN, mention_ids=[m.mention_id for m in ms], history_mention_ids=[],
        stated_fields=stated, evidence_state=states, disputed_values=disputed, unresolved_fields=sorted(_unresolved_fields(bs), key=SCORED_FIELDS.index),
        unmapped=any(i.generic_id == UNMAPPED for i in ingredients), unobservable=False, canonical_order=order)


def _row_status(b: MentionBundle, enc_date):
    if b.row_status is not None:
        return b.row_status
    stop = _date(b.stop_date)
    if stop and enc_date and stop < enc_date:
        return Status.STOPPED
    return None


def assemble(patient_id: str, encounters: list) -> tuple:
    """(events, notes). Mutates the mentions' `event_id` and the history rows' `HistoryInfo` links."""
    dates = [_date(e.date) for e in encounters]
    order = sorted(range(len(encounters)), key=(lambda i: (dates[i], encounters[i].index)) if all(dates) else (lambda i: encounters[i].index))
    events, notes = [], []
    by_key: dict = {}          # key -> [Event] of earlier encounters, chronological
    for pos, i in enumerate(order):
        enc = encounters[i]
        edate = dates[i]
        k = i + 1
        groups: dict = {}
        for b in enc.own:
            groups.setdefault(b.key, []).append(b)
        rows: dict = {}
        for b in enc.history:
            rows.setdefault(b.key, []).append(b)
        earlier_info = pos > 0 or bool(enc.history)
        own_events: dict = {}
        n = 0
        for key, bs in groups.items():
            n += 1
            ev = _make_event("EV-SYS-%s-%d-%d" % (patient_id, k, n), patient_id, enc.encounter_id, "L-SYS-" + _slug(key), bs, n - 1)
            for b in bs:
                b.mention.event_id = ev.event_id
            prior = by_key.get(key, [])
            prev = prior[-1] if prior else None
            ev.previous_event_id = prev.event_id if prev else None
            row_candidates = rows.get(key, [])
            row = None
            if row_candidates:
                row = sorted(row_candidates, key=lambda b: (b.start_date or "", ))[-1]
            _decide_status(ev, bs, prev, row, edate, earlier_info, notes)
            events.append(ev)
            own_events[key] = ev
        # ---- history rows
        h = 0
        for key, rs in rows.items():
            prior = by_key.get(key, [])
            rep = prior[-1] if prior else None
            own = own_events.get(key)
            for b in rs:
                hi: HistoryInfo = b.mention.history
                hi.represents_event_id = rep.event_id if rep else None
                hi.represents_encounter_id = rep.encounter_ref if rep else None
                conflict = own is not None and not hi.dated and _conflicts(b.mention, own)
                if own is not None and not conflict:
                    own.history_mention_ids.append(b.mention.mention_id)
                    b.mention.event_id = own.event_id
                    continue
                h += 1
                hev = _make_event("EV-SYS-%s-%d-H%d" % (patient_id, k, h), patient_id, enc.encounter_id, "L-SYS-" + _slug(key) + ("-X" if conflict else ""), [b], 1000 + h, True)
                st = _row_status(b, edate)
                hev.status = Status.HISTORICAL if st == Status.STOPPED else Status.UNKNOWN
                if conflict:
                    hev.status = Status.UNKNOWN
                b.mention.event_id = hev.event_id
                events.append(hev)
                notes.append(EventNote(hev.event_id, "history_row_only" if not conflict else "undated_conflicting_row", hev.unresolved_fields))
        for key, ev in own_events.items():
            by_key.setdefault(key, []).append(ev)
    return events, notes


def _conflicts(row_mention, ev: Event) -> bool:
    if "strength" in row_mention.evidence and "strength" not in ev.disputed_values and ev.ingredients and all(i.strength_value is not None for i in ev.ingredients):
        a = sorted((i.generic_id, i.strength_value, i.strength_unit) for i in row_mention.ingredients)
        b = sorted((i.generic_id, i.strength_value, i.strength_unit) for i in ev.ingredients)
        if a != b:
            return True
    if "frequency" in row_mention.evidence and ev.frequency is not None and not agree("frequency", row_mention.frequency, ev.frequency):
        return True
    return False


def _decide_status(ev: Event, bs: list, prev, row, edate, earlier_info: bool, notes: list):
    ms = [b.mention for b in bs]
    cues = {m.status for m in ms if m.status}
    residual = [f for b in bs for f in b.flags if f.startswith("unparsed_residual")]
    unresolved_status = any(u.field == "status" for b in bs for u in b.unresolved)
    flags = list(residual)
    basis = ""
    if len(cues) > 1:
        ev.status, basis = Status.UNKNOWN, "conflicting_cues"
        ev.disputed_values["status"] = sorted(c.value for c in cues)
    elif len(cues) == 1:
        ev.status, basis = next(iter(cues)), "explicit_cue"
    elif unresolved_status:
        ev.status, basis = Status.UNKNOWN, "status_unresolved"
    elif residual:
        ev.status, basis = Status.UNKNOWN, "unparsed_residual"
    elif not any(m.source_type in (SourceType.RX_PRINTED, SourceType.RX_HANDWRITTEN) for m in ms):
        # specification 2 rules 1-3 speak of "a drug on the current prescription": a dictation alone, without a cue, does not imply a status
        ev.status, basis = Status.UNKNOWN, "no_prescription_line"
    else:
        ps = None
        if prev is not None:
            ps = prev.status
        elif row is not None:
            ps = _row_status(row, edate)
        have_state = prev is not None or row is not None
        if phase(ps) == "active":
            ev.status, basis = Status.ACTIVE, "implied_active"
        elif phase(ps) == "held":
            ev.status, basis = Status.ACTIVE, "implied_resume_after_hold"
        elif phase(ps) == "stopped":
            ev.status, basis = Status.UNKNOWN, "reappears_after_stop"
        elif have_state:
            ev.status, basis = Status.UNKNOWN, "earlier_record_without_status"
        elif earlier_info:
            ev.status, basis = Status.STARTED, "not_on_earlier_list"
        else:
            ev.status, basis = Status.UNKNOWN, "no_earlier_record"
    # ---- regimen comparison against the previous list (only fields stated on both sides and not in conflict)
    cur = _regimen(ms)
    prev_vals = _event_regimen(prev) if prev is not None else (_regimen([row.mention]) if row is not None else {})
    differing = {f: prev_vals[f][1] for f, (obj, _t) in cur.items() if f in prev_vals and f not in ev.disputed_values and not agree(f, prev_vals[f][0], obj)}
    if basis == "explicit_cue" and ev.status == Status.ACTIVE and differing:
        # "continue" written next to a different regimen: both statements are kept, neither is chosen
        ev.status, basis = Status.UNKNOWN, "cue_conflicts_with_regimen"
        ev.disputed_values["status"] = ["active", "changed"]
        flags.append("continue_cue_with_changed_regimen:" + ",".join(sorted(differing)))
    elif basis == "implied_active" and differing:
        ev.status, basis = Status.CHANGED, "implied_changed"
        ev.previous_values = differing
    elif ev.status == Status.CHANGED:
        ev.previous_values = differing or {"regimen": "?"}
        if not differing:
            flags.append("changed_without_known_previous_values")
    if "status" in ev.disputed_values or ev.status == Status.UNKNOWN and basis in ("conflicting_cues", "status_unresolved", "unparsed_residual", "reappears_after_stop",
                                                                                   "earlier_record_without_status", "no_earlier_record", "cue_conflicts_with_regimen", "no_prescription_line"):
        if "status" not in ev.unresolved_fields:
            ev.unresolved_fields.append("status")
    notes.append(EventNote(ev.event_id, basis, list(ev.unresolved_fields), flags))


def _event_regimen(ev: Event) -> dict:
    out = {}
    if ev.ingredients and all(i.strength_value is not None for i in ev.ingredients) and "strength" in ev.stated_fields and "strength" not in ev.disputed_values:
        ings = sorted((i.generic_id, i.strength_value, i.strength_unit) for i in ev.ingredients)
        out["strength"] = (tuple(ings), fmt_strength(ev.ingredients))
    if ev.frequency is not None:
        out["frequency"] = (ev.frequency, fmt_value("frequency", ev.frequency))
    if ev.dose_quantity is not None:
        out["dose_quantity"] = ((ev.dose_quantity.value, ev.dose_quantity.unit), fmt_value("dose_quantity", ev.dose_quantity))
    if ev.formulation:
        out["formulation"] = (ev.formulation, ev.formulation)
    if ev.route:
        out["route"] = (ev.route, ev.route)
    return out

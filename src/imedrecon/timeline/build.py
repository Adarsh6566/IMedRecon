"""Deterministic longitudinal timeline builder (E2): one PatientRecord of E1 gold data in, one PatientTimeline out.

Principles (README "Timeline"):
  * only what the input states is placed on the timeline; statuses are never carried forward or inferred, a medication absent from an
    encounter's evidence stays absent there (it is listed under `silent_encounters`);
  * no value is chosen between conflicting mentions: a field the mentions disagree on, or whose evidence is destroyed, has `value = None`
    and keeps all candidates and all evidence references;
  * links come only from explicit E1 references (`previous_event_id`, `substitution_of`, `history.represents_event_id`, the lineage id); no
    name, ingredient or class based matching is done;
  * transitions use the approved set and the evidence rules of specification 6 rules 7 and 8, shared with the E1 labeller through
    `compare.py` and the two small predicates of `pilot.labels`; unsupported or unevidenced cases are preserved and flagged, never interpreted.
Only the standard library is used; the output depends on the input values alone.
"""
from __future__ import annotations

import copy
import datetime
import json

from ..compare import agree, disagreements, intended, is_transition, is_unsupported_transition, phase
from ..pilot.labels import HISTORY_VALUE_FIELDS, change_evidence, status_evidence
from ..schema import (HISTORY, SCORED_FIELDS, UNMAPPED, EvidenceState, Event, Mention, PatientRecord, PilotDataset, SourceType, Status, best_state, fmt_strength,
                      fmt_value, from_jsonable, sha256_text, to_jsonable)
from .model import (STANDING, TIMELINE_VERSION, Candidate, EvidenceRef, FieldView, HistoryComparison, HistoryRowView, LineageTrack, Origin, PatientTimeline,
                    Standing, SubstitutionLink, TimelineEntry, TimelineIssue, TimelinePoint, Transition, TransitionKind)

UNDATED_SUFFIX = "-X"  # E1 naming convention for the lineage of an undated, conflicting history row (see pilot/build.py); not derived from drug names


# ------------------------------------------------------------------ dates and ordering


def _parse_date(text):
    if not isinstance(text, str) or len(text) != 10:
        return None
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None


def _order_encounters(encounters, issues):
    """Chronological order by date (specification 6 rule 1). If any date is missing or invalid the order falls back to the declared index for
    every encounter: a date is never guessed and dated and undated encounters are never interleaved."""
    seen, unique = set(), []
    for e in encounters:
        if e.encounter_id in seen:
            issues.append(TimelineIssue("duplicate_encounter_id", e.encounter_id, "later duplicate ignored"))
            continue
        seen.add(e.encounter_id)
        unique.append(e)
    parsed = {e.encounter_id: _parse_date(e.date) for e in unique}
    bad = [e for e in unique if parsed[e.encounter_id] is None]
    for e in bad:
        issues.append(TimelineIssue("missing_date" if not e.date else "invalid_date", e.encounter_id, "date=%r" % (e.date,)))
    by_index = sorted(unique, key=lambda e: (e.index, e.encounter_id))
    if bad:
        return by_index, "index", parsed
    by_date = sorted(unique, key=lambda e: (parsed[e.encounter_id], e.index, e.encounter_id))
    if [e.encounter_id for e in by_date] != [e.encounter_id for e in by_index]:
        issues.append(TimelineIssue("date_index_disagree", unique[0].patient_id if unique else "", "ordered by date, declared indexes differ"))
    dates = {}
    for e in unique:
        dates.setdefault(parsed[e.encounter_id], []).append(e.encounter_id)
    for d, ids in sorted(dates.items()):
        if len(ids) > 1:
            issues.append(TimelineIssue("tied_dates", ",".join(sorted(ids)), "same date %s; ordered by declared index" % d.isoformat()))
    return by_date, "date", parsed


# ------------------------------------------------------------------ field views


def _identity_text(ingredients, brand):
    ids = sorted(i.generic_id for i in ingredients)
    return "UNMAPPED:%s" % (brand or "") if ids == [UNMAPPED] else "+".join(ids)


def _mention_text(f: str, m: Mention) -> str:
    if f == "identity":
        return _identity_text(m.ingredients, m.brand)
    if f == "strength":
        return fmt_strength(m.ingredients)
    attr = {"formulation": m.formulation, "route": m.route, "dose_quantity": m.dose_quantity, "frequency": m.frequency, "food_timing": m.food_timing,
            "duration": m.duration, "status": m.status}[f]
    return fmt_value(f, attr)


def _event_text(f: str, e: Event):
    if f == "identity":
        return _identity_text(e.ingredients, e.brand)
    if f == "strength":
        return None if any(i.strength_value is None for i in e.ingredients) else fmt_strength(e.ingredients)
    attr = {"formulation": e.formulation, "route": e.route, "dose_quantity": e.dose_quantity, "frequency": e.frequency, "food_timing": e.food_timing,
            "duration": e.duration, "status": e.status}[f]
    return None if attr is None else fmt_value(f, attr)


def _field_view(e: Event, f: str, ms: list) -> FieldView:
    stating = [m for m in ms if f in m.evidence]
    groups: dict = {}
    for m in stating:
        groups.setdefault(_mention_text(f, m), []).append(m.mention_id)
    candidates = [Candidate(value=v, mention_ids=ids) for v, ids in groups.items()]
    state = best_state([m.evidence[f].evidence_state for m in stating])
    evidence = [EvidenceRef(m.mention_id, copy.deepcopy(m.evidence[f])) for m in stating]
    conflict = any(not agree(f, intended(a, f), intended(b, f)) for i, a in enumerate(stating) for b in stating[i + 1:])
    if conflict or f in e.disputed_values:
        return FieldView(f, "disputed", None, candidates, state, evidence, "mentions disagree" if conflict else "event marks the field disputed")
    if not stating:
        return FieldView(f, "withheld", None, candidates, EvidenceState.ABSENT, evidence, "no mention states the field")
    if state == EvidenceState.DESTROYED:
        return FieldView(f, "withheld", None, candidates, state, evidence, "evidence destroyed")
    value = _event_text(f, e)
    return FieldView(f, "agreed", value if value is not None else candidates[0].value, candidates, state, evidence)


def _history_view(h: Mention, own: list) -> HistoryRowView:
    comparisons = []
    for m in own:
        diffs = disagreements(h, m, HISTORY_VALUE_FIELDS, cross_time=True)
        if diffs:
            comparisons.append(HistoryComparison(h.mention_id, m.mention_id, diffs, "evidenced_change" if change_evidence(own, m, diffs) else "unevidenced"))
    hi = h.history
    return HistoryRowView(h.mention_id, hi.record_id, h.source_id, hi.dated, hi.start_date, hi.stop_date, hi.represents_event_id, h.status, comparisons)


# ------------------------------------------------------------------ builder


def build_timeline(patient: PatientRecord) -> PatientTimeline:
    issues: list = []
    ordered, basis, _ = _order_encounters(patient.encounters, issues)
    enc_pos = {e.encounter_id: i for i, e in enumerate(ordered)}
    men: dict = {}
    for m in patient.mentions:
        if m.mention_id in men:
            issues.append(TimelineIssue("duplicate_mention_id", m.mention_id, "later duplicate ignored"))
        else:
            men[m.mention_id] = m
    events: dict = {}
    for e in patient.events:
        if e.event_id in events:
            issues.append(TimelineIssue("duplicate_event_id", e.event_id, "later duplicate ignored"))
        else:
            events[e.event_id] = e

    entries: dict = {}     # event_id -> TimelineEntry
    placed: dict = {}      # encounter_id -> [event]
    unplaced: list = []
    for e in events.values():
        own = []
        for mid in e.mention_ids:
            if mid in men:
                own.append(men[mid])
            else:
                issues.append(TimelineIssue("missing_mention", e.event_id, mid))
        history_only = e.encounter_ref == HISTORY
        run = (own[0].encounter_id if own else None) if history_only else e.encounter_ref
        views = {f: _field_view(e, f, own) for f in SCORED_FIELDS if f in e.stated_fields}
        if history_only:
            rows = [_history_view(m, []) for m in own if m.history is not None]
        else:
            rows = [_history_view(men[h], own) for h in e.history_mention_ids if h in men and men[h].history is not None]
            for h in e.history_mention_ids:
                if h not in men:
                    issues.append(TimelineIssue("missing_mention", e.event_id, h))
        notes = []
        undated = history_only and e.lineage_id.endswith(UNDATED_SUFFIX)
        if undated:
            notes.append("undated_history_row")
        elif history_only and e.status == Status.UNKNOWN:
            notes.append("silent_omission_unknown")
        entry = TimelineEntry(
            event_id=e.event_id, patient_id=e.patient_id, encounter_id=run or "", lineage_id=e.lineage_id,
            origin=Origin.HISTORY_ONLY if history_only else Origin.OWN_SOURCES, status=e.status, standing=STANDING[e.status], position=-1, fields=views,
            mention_ids=[m.mention_id for m in own], history_rows=rows, previous_event_id=e.previous_event_id,
            previous_values=dict(e.previous_values) if e.previous_values else None, substitution_of=e.substitution_of, unmapped=e.unmapped,
            unobservable=e.unobservable, underdetermined=undated or e.unobservable or any(v.resolution != "agreed" for v in views.values()), notes=notes)
        if run is None or run not in enc_pos:
            issues.append(TimelineIssue("unknown_encounter", e.event_id, "encounter %r" % (run,)))
            unplaced.append(entry)
            continue
        entries[e.event_id] = entry
        placed.setdefault(run, []).append(e)

    # ---- points: chronological, stable order inside an encounter (own sources first, then history-only, by E1 canonical order, then id)
    points = []
    for enc in ordered:
        evs = sorted(placed.get(enc.encounter_id, []), key=lambda x: (0 if x.encounter_ref != HISTORY else 1, x.canonical_order, x.event_id))
        pt = TimelinePoint(enc.encounter_id, enc.index, enc.date if _parse_date(enc.date) else None, enc_pos[enc.encounter_id], [])
        for rank, e in enumerate(evs):
            en = entries[e.event_id]
            en.position = rank
            pt.entries.append(en)
            getattr(pt, en.standing.value).append(en.event_id)
        points.append(pt)
    point_of = {en.event_id: pt for pt in points for en in pt.entries}

    # ---- explicit substitution links
    links = []
    for en in sorted(entries.values(), key=lambda x: (enc_pos[x.encounter_id], x.position)):
        if en.substitution_of is None:
            continue
        old = entries.get(en.substitution_of)
        if old is None:
            issues.append(TimelineIssue("unresolved_substitution_reference", en.event_id, "substitution_of %s is not on the timeline" % en.substitution_of))
            continue
        supported = (old.status == Status.STOPPED and en.status == Status.STARTED and old.encounter_id == en.encounter_id
                     and old.origin == Origin.OWN_SOURCES and en.origin == Origin.OWN_SOURCES)
        if not supported:
            issues.append(TimelineIssue("unsupported_substitution", en.event_id, "stopped+started in one encounter expected"))
        old.substituted_by.append(en.event_id)
        links.append(SubstitutionLink(old.event_id, en.event_id, old.lineage_id, en.lineage_id, en.encounter_id, supported))

    # ---- lineage tracks and transitions
    def chrono(en):
        return (enc_pos[en.encounter_id], 0 if en.origin == Origin.OWN_SOURCES else 1, en.position, en.event_id)

    by_lineage: dict = {}
    for en in entries.values():
        by_lineage.setdefault(en.lineage_id, []).append(en)
    tracks = {}
    for lid, ens in by_lineage.items():
        ens.sort(key=chrono)
        transitions = []
        n_own = 0
        for en in ens:
            own = [men[i] for i in en.mention_ids]
            if en.origin == Origin.OWN_SOURCES:
                n_own += 1
                if en.previous_event_id is None:
                    if n_own > 1:
                        issues.append(TimelineIssue("missing_previous_event", en.event_id, "lineage %s has an earlier own event" % lid))
                    continue
                prev = entries.get(en.previous_event_id)
                if (prev is None or prev.lineage_id != lid or prev.origin != Origin.OWN_SOURCES or enc_pos[prev.encounter_id] >= enc_pos[en.encounter_id]):
                    issues.append(TimelineIssue("broken_chain", en.event_id, "previous_event_id %s is not an earlier own event of the lineage" % en.previous_event_id))
                    continue
                transitions.append(_own_transition(prev, en, own, issues))
            elif not lid.endswith(UNDATED_SUFFIX):
                rep = next((r.represents_event_id for r in en.history_rows if r.represents_event_id), None)
                prev = entries.get(rep) if rep else None
                if prev is None:
                    issues.append(TimelineIssue("history_row_without_event", en.event_id, "represents_event_id %r is not on the timeline" % (rep,)))
                    continue
                transitions.append(_history_transition(prev, en, issues))
        tracks[lid] = LineageTrack(lid, [x.event_id for x in ens], transitions, [])

    # ---- undated, conflicting rows: attach to the lineage named by the E1 convention, else preserve as orphans
    for en in sorted(entries.values(), key=chrono):
        if en.lineage_id.endswith(UNDATED_SUFFIX):
            base = en.lineage_id[:-len(UNDATED_SUFFIX)]
            if base in tracks:
                en.undated_candidate_for = base
                tracks[base].unresolved_candidates.append(en.event_id)
            else:
                issues.append(TimelineIssue("orphan_undated_row", en.event_id, "no lineage %s" % base))
    for link in links:
        if link.started_lineage_id in tracks and link.stopped_lineage_id in tracks:
            tracks[link.started_lineage_id].substitution_from = link.stopped_lineage_id
            tracks[link.stopped_lineage_id].substitution_to.append(link.started_lineage_id)

    # ---- silence: later encounters with no evidence about a medication that is still current or held (never filled in)
    sources_with_history = {s.encounter_id for s in patient.sources if s.source_type == SourceType.HISTORY_RECORD}
    for lid, tr in tracks.items():
        if lid.endswith(UNDATED_SUFFIX):
            continue
        ens = {x: entries[x] for x in tr.event_ids}
        at_point = {}
        for x in ens.values():
            at_point.setdefault(enc_pos[x.encounter_id], []).append(x)
        last = None
        for pos, pt in enumerate(points):
            here = at_point.get(pos)
            if here:
                last = sorted(here, key=chrono)[-1].standing
            elif last in (Standing.CURRENT, Standing.HELD):
                tr.silent_encounters.append(pt.encounter_id)
    for pos, pt in enumerate(points):
        if pos == 0 or pt.encounter_id in sources_with_history:
            continue
        if any(t.silent_encounters.count(pt.encounter_id) for t in tracks.values()):
            issues.append(TimelineIssue("history_record_missing", pt.encounter_id, "no history record while earlier medications are current or held"))

    for tr in tracks.values():
        tr.unresolved_candidates.sort()
        tr.substitution_to.sort()
    for en in entries.values():
        en.substituted_by.sort()
    issues.sort(key=lambda i: (i.subject_id, i.code, i.detail))
    lineages = sorted(tracks.values(), key=lambda t: (enc_pos[entries[t.event_ids[0]].encounter_id], t.lineage_id))
    return PatientTimeline(timeline_version=TIMELINE_VERSION, patient_id=patient.patient_id, order_basis=basis, points=points, lineages=lineages,
                           substitutions=links, issues=issues, unplaced=sorted(unplaced, key=lambda x: x.event_id))


def _disputed(entry: TimelineEntry) -> set:
    return {f for f, v in entry.fields.items() if v.resolution == "disputed"}


def _own_transition(prev: TimelineEntry, later: TimelineEntry, own: list, issues: list) -> Transition:
    ps, ls = prev.status, later.status
    undetermined = sorted(_disputed(prev) | _disputed(later))
    kw = dict(earlier_event_id=prev.event_id, later_event_id=later.event_id, earlier_status=ps, later_status=ls, via="previous_event_id",
              undetermined_fields=undetermined)
    if is_unsupported_transition(ps, ls):
        issues.append(TimelineIssue("unsupported_transition", later.event_id, "%s -> %s" % (ps.value, ls.value)))
        return Transition(TransitionKind.UNSUPPORTED, False, **kw)
    if ls == Status.CHANGED and phase(ps) is not None:
        ok = bool(later.previous_values)
        if not ok:
            issues.append(TimelineIssue("changed_without_previous_values", later.event_id, ""))
        return Transition(TransitionKind.VALUE_CHANGE, ok, previous_values=dict(later.previous_values) if later.previous_values else None, **kw)
    if is_transition(ps, ls):
        if status_evidence(own):
            return Transition(TransitionKind.STATUS_TRANSITION, True, **kw)
        issues.append(TimelineIssue("unevidenced_transition", later.event_id, "%s -> %s" % (ps.value, ls.value)))
        return Transition(TransitionKind.UNEVIDENCED_TRANSITION, False, **kw)
    if phase(ps) is not None and phase(ps) == phase(ls):
        return Transition(TransitionKind.CONTINUATION, True, **kw)
    issues.append(TimelineIssue("undetermined_transition", later.event_id, "%s -> %s" % (ps.value, ls.value)))
    return Transition(TransitionKind.UNDETERMINED, False, **kw)


def _history_transition(prev: TimelineEntry, entry: TimelineEntry, issues: list) -> Transition:
    kw = dict(earlier_event_id=prev.event_id, later_event_id=entry.event_id, earlier_status=prev.status, later_status=entry.status, via="history_row")
    if phase(prev.status) == "stopped" and entry.status == Status.HISTORICAL:
        return Transition(TransitionKind.HISTORY_RESTATEMENT, True, **kw)
    if entry.status == Status.UNKNOWN and phase(prev.status) in ("active", "held"):
        return Transition(TransitionKind.OMISSION, False, **kw)     # not restated and never read as a stop
    issues.append(TimelineIssue("undetermined_transition", entry.event_id, "%s -> %s (history row)" % (prev.status.value, entry.status.value)))
    return Transition(TransitionKind.UNDETERMINED, False, **kw)


# ------------------------------------------------------------------ API helpers


def build_timelines(dataset: PilotDataset) -> list:
    return [build_timeline(p) for p in dataset.patients]


def timeline_to_json(tl: PatientTimeline) -> str:
    """Canonical JSON (sorted keys, fixed separators, trailing newline); hash it for reproducibility checks."""
    return json.dumps(to_jsonable(tl), sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"


def timeline_from_json(text: str) -> PatientTimeline:
    return from_jsonable(PatientTimeline, json.loads(text))


def timeline_hash(tl: PatientTimeline) -> str:
    return sha256_text(timeline_to_json(tl))


def standing_at(tl: PatientTimeline, lineage_id: str, encounter_id: str):
    """What the sources of `encounter_id` record about the lineage, or None if they record nothing: there is no carry-forward."""
    for pt in tl.points:
        if pt.encounter_id == encounter_id:
            found = [en.standing for en in pt.entries if en.lineage_id == lineage_id]
            return found[0] if found else None
    return None

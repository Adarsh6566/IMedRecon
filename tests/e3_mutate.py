"""Helpers that turn a reference timeline into a synthetic *system* timeline with a chosen defect (E3 tests). They act on copies of E2 timelines."""
import copy

from imedrecon.timeline.model import Origin, Transition, TransitionKind


def entries(tl):
    return [en for pt in tl.points for en in pt.entries]


def entry_of(tl, event_id):
    return next(en for en in entries(tl) if en.event_id == event_id)


def transitions(tl):
    return [t for tr in tl.lineages for t in tr.transitions]


def track_of(tl, lineage_id):
    return next(t for t in tl.lineages if t.lineage_id == lineage_id)


def chrono_entries(tl, lineage_id):
    order = {pt.encounter_id: pt.position for pt in tl.points}
    return sorted((en for en in entries(tl) if en.lineage_id == lineage_id),
                  key=lambda e: (order[e.encounter_id], 0 if e.origin == Origin.OWN_SOURCES else 1, e.position, e.event_id))


def rename_ids(tl, tag="~r"):
    """A bijective renaming of every event id and lineage id (mention ids, the shared key, are kept)."""
    tl = copy.deepcopy(tl)
    ev = lambda x: None if x is None else x + tag
    for pt in tl.points:
        for name in ("current", "held", "stopped", "historical", "unknown"):
            setattr(pt, name, [ev(x) for x in getattr(pt, name)])
    for en in entries(tl) + tl.unplaced:
        en.event_id, en.lineage_id = ev(en.event_id), ev(en.lineage_id)
        en.previous_event_id, en.substitution_of = ev(en.previous_event_id), ev(en.substitution_of)
        en.substituted_by = [ev(x) for x in en.substituted_by]
        en.undated_candidate_for = ev(en.undated_candidate_for)
    for tr in tl.lineages:
        tr.lineage_id, tr.event_ids = ev(tr.lineage_id), [ev(x) for x in tr.event_ids]
        tr.unresolved_candidates = [ev(x) for x in tr.unresolved_candidates]
        tr.substitution_from, tr.substitution_to = ev(tr.substitution_from), [ev(x) for x in tr.substitution_to]
        for t in tr.transitions:
            t.earlier_event_id, t.later_event_id = ev(t.earlier_event_id), ev(t.later_event_id)
    for s in tl.substitutions:
        s.stopped_event_id, s.started_event_id = ev(s.stopped_event_id), ev(s.started_event_id)
        s.stopped_lineage_id, s.started_lineage_id = ev(s.stopped_lineage_id), ev(s.started_lineage_id)
    return tl


def swap_lineage_ids(tl, a, b):
    """Exchange the ids of two lineages (the grouping is unchanged, only the labels move)."""
    tl = copy.deepcopy(tl)
    sw = {a: b, b: a}
    for en in entries(tl):
        en.lineage_id = sw.get(en.lineage_id, en.lineage_id)
    for tr in tl.lineages:
        tr.lineage_id = sw.get(tr.lineage_id, tr.lineage_id)
    return tl


def merge_lineages(tl, a, b):
    tl = copy.deepcopy(tl)
    ta, tb = track_of(tl, a), track_of(tl, b)
    for en in entries(tl):
        if en.lineage_id == b:
            en.lineage_id = a
    ta.event_ids += tb.event_ids
    ta.transitions += tb.transitions
    tl.lineages = [t for t in tl.lineages if t.lineage_id != b]
    return tl


def fragment_lineage(tl, lineage_id, keep=1):
    """Keep the first `keep` entries of the lineage, move the rest to a new lineage and drop the transitions that cross the cut."""
    tl = copy.deepcopy(tl)
    chron = [e.event_id for e in chrono_entries(tl, lineage_id)]
    later = set(chron[keep:])
    new_id = lineage_id + "~frag"
    for en in entries(tl):
        if en.event_id in later:
            en.lineage_id = new_id
    track = track_of(tl, lineage_id)
    track.transitions = [t for t in track.transitions if (t.earlier_event_id in later) == (t.later_event_id in later)]
    return tl


def merge_entries(tl, a, b):
    """Fold event b into event a (an incorrect merge of two events)."""
    tl = copy.deepcopy(tl)
    ea, eb = entry_of(tl, a), entry_of(tl, b)
    ea.mention_ids = ea.mention_ids + eb.mention_ids
    ea.history_rows = ea.history_rows + eb.history_rows
    for pt in tl.points:
        pt.entries = [e for e in pt.entries if e.event_id != b]
        for name in ("current", "held", "stopped", "historical", "unknown"):
            setattr(pt, name, [x for x in getattr(pt, name) if x != b])
    for tr in tl.lineages:
        tr.event_ids = [x for x in tr.event_ids if x != b]
        for t in tr.transitions:
            t.earlier_event_id = a if t.earlier_event_id == b else t.earlier_event_id
            t.later_event_id = a if t.later_event_id == b else t.later_event_id
        tr.transitions = [t for t in tr.transitions if t.earlier_event_id != t.later_event_id]
    return tl


def split_entry(tl, event_id):
    """Cut one event with at least two mentions into two events of the same lineage."""
    tl = copy.deepcopy(tl)
    en = entry_of(tl, event_id)
    half = len(en.mention_ids) // 2
    second = copy.deepcopy(en)
    second.event_id = event_id + "~s"
    second.mention_ids, en.mention_ids = en.mention_ids[half:], en.mention_ids[:half]
    second.history_rows, second.previous_event_id, second.substituted_by = [], None, []
    for e in (en, second):
        for f in list(e.fields):
            fv = e.fields[f]
            fv.evidence = [r for r in fv.evidence if r.mention_id in e.mention_ids]
            fv.candidates = [c for c in fv.candidates if any(m in e.mention_ids for m in c.mention_ids)]
            for c in fv.candidates:
                c.mention_ids = [m for m in c.mention_ids if m in e.mention_ids]
            if not fv.evidence:
                del e.fields[f]
    for pt in tl.points:
        if en in pt.entries:
            pt.entries.insert(pt.entries.index(en) + 1, second)
    return tl


def drop_transitions(tl, kind=None, only=None):
    tl = copy.deepcopy(tl)
    for tr in tl.lineages:
        tr.transitions = [t for t in tr.transitions if not ((kind is None or t.kind == kind) and (only is None or t in only))]
    return tl


def add_transition(tl, kind, earlier, later, supported=True):
    tl = copy.deepcopy(tl)
    e, l = entry_of(tl, earlier), entry_of(tl, later)
    tl.lineages[0].transitions.append(Transition(kind, supported, earlier, later, e.status, l.status, "previous_event_id"))
    return tl


def retarget_kind(tl, index, kind):
    tl = copy.deepcopy(tl)
    ts = transitions(tl)
    ts[index].kind = kind
    return tl


def duplicate_transition(tl, index):
    tl = copy.deepcopy(tl)
    t = transitions(tl)[index]
    next(tr for tr in tl.lineages if t in tr.transitions).transitions.append(copy.deepcopy(t))
    return tl

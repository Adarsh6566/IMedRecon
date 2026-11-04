"""E3: score a system-produced timeline against the E1 reference timeline (E2 `PatientTimeline` objects on both sides).

Independence from the gold links. The evaluator never builds or repairs a system timeline, and never compares gold and system ids. The two timelines
are related only through the *input mentions* both of them cite (`mention_id`), so a system may use any event or lineage ids it likes; renaming them
changes no score (tested). The only other facts used about the system side are its own entries, transitions and links. A `MentionRegistry`
(source, source type, stated fields with their evidence, status cue of each input mention; no event, lineage or pair) is the evidence ground truth for
provenance checks.

Correspondence of entries. A system entry corresponds to a reference entry if each is the other's strictly best match by shared mentions (ties: no
match) and their mention sets have Jaccard >= `min_jaccard` (default 0.5, a design decision, see README). Relationships, substitution links, field
views and standings are scored only between corresponding entries; a system relationship whose end points correspond to nothing is *unanchored*.
"""
from __future__ import annotations

import json
from collections import Counter
from itertools import combinations

from ..schema import PatientRecord, SourceType, Status, sha256_text, to_jsonable
from ..timeline.model import Origin, PatientTimeline, Standing, TimelineEntry, Transition, TransitionKind
from .model import (EVALUATION_VERSION, PRF, AggregatePRF, BCubed, ConfusionCell, DatasetEvaluation, MentionFacts, MentionRegistry, PatientEvaluation)

TK = TransitionKind
EVALUATED_KINDS = (TK.STATUS_TRANSITION, TK.VALUE_CHANGE, TK.CONTINUATION, TK.HISTORY_RESTATEMENT, TK.OMISSION)
UNSUPPORTED_KINDS = (TK.UNSUPPORTED, TK.UNEVIDENCED_TRANSITION, TK.UNDETERMINED)
RX_TYPES = (SourceType.RX_PRINTED.value, SourceType.RX_HANDWRITTEN.value)
DEFAULT_MIN_JACCARD = 0.5


# ------------------------------------------------------------------ small helpers


def prf(tp: int, fp: int, fn: int) -> PRF:
    return PRF(tp, fp, fn, tp / (tp + fp) if tp + fp else None, tp / (tp + fn) if tp + fn else None,
               2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None)


def _div(a, b):
    return a / b if b else None


def registry_from_patient(patient: PatientRecord) -> MentionRegistry:
    """The input mentions of a patient, stripped of everything that links them (no event, lineage, pair or history link)."""
    return MentionRegistry(patient.patient_id, {m.mention_id: MentionFacts(m.mention_id, m.source_id, m.source_type.value, m.status, dict(m.evidence))
                                                for m in patient.mentions})


def all_entries(tl: PatientTimeline) -> list:
    return [en for pt in tl.points for en in pt.entries] + list(tl.unplaced)


def _atoms(en: TimelineEntry) -> set:
    return set(en.mention_ids) | {r.mention_id for r in en.history_rows}


def _unique_entries(tl: PatientTimeline, issues: list, side: str) -> list:
    seen, out = set(), []
    for en in sorted(all_entries(tl), key=lambda e: e.event_id):
        if en.event_id in seen:
            issues.append("duplicate_%s_event_id:%s" % (side, en.event_id))
            continue
        seen.add(en.event_id)
        out.append(en)
    return out


def _assign(entries: list, key) -> tuple:
    """mention -> group id (first entry in event-id order if a mention is cited twice); number of multiply-assigned mentions."""
    of, multi = {}, set()
    for en in entries:
        for m in sorted(_atoms(en)):
            if m in of and of[m] != key(en):
                multi.add(m)
            of.setdefault(m, key(en))
    return of, len(multi)


def _invert(of: dict) -> dict:
    out: dict = {}
    for m, g in of.items():
        out.setdefault(g, set()).add(m)
    return out


# ------------------------------------------------------------------ grouping (linking) scores


def _grouping(ref_of: dict, sys_of: dict, prefix: str, counts: Counter) -> tuple:
    rg, sg = _invert(ref_of), _invert(sys_of)
    rp = {p for g in rg.values() for p in combinations(sorted(g), 2)}
    sp = {p for g in sg.values() for p in combinations(sorted(g), 2)}
    pairs = prf(len(rp & sp), len(sp - rp), len(rp - sp))
    rset, sset = {frozenset(g) for g in rg.values()}, {frozenset(g) for g in sg.values()}
    exact = prf(len(rset & sset), len(sset - rset), len(rset - sset))
    mentions = sorted(set(ref_of) | set(sys_of))
    if mentions:       # B-cubed over all mentions; an unassigned mention counts as a singleton group on that side
        p = r = 0.0
        for m in mentions:
            a = rg[ref_of[m]] if m in ref_of else {m}
            b = sg[sys_of[m]] if m in sys_of else {m}
            inter = len(a & b)
            p += inter / len(b)
            r += inter / len(a)
        P, R = p / len(mentions), r / len(mentions)
        bc = BCubed(P, R, 2 * P * R / (P + R) if P + R else 0.0)
    else:
        bc = BCubed(None, None, None)
    counts[prefix + "_ref_groups"] += len(rg)
    counts[prefix + "_sys_groups"] += len(sg)
    for g in rg.values():
        k = len({sys_of[m] for m in g if m in sys_of})
        if k > 1:
            counts[prefix + "_fragmented_ref"] += 1
            counts[prefix + "_fragment_excess"] += k - 1
    for g in sg.values():
        k = len({ref_of[m] for m in g if m in ref_of})
        if k > 1:
            counts[prefix + "_merged_sys"] += 1
            counts[prefix + "_merge_excess"] += k - 1
    return pairs, exact, bc


def _correspondence(ref_entries: list, sys_entries: list, min_jaccard: float) -> dict:
    """sys event id -> ref event id for mutually best, unambiguous matches with Jaccard >= min_jaccard."""
    ref_atoms = {e.event_id: _atoms(e) for e in ref_entries}
    sys_atoms = {e.event_id: _atoms(e) for e in sys_entries}
    by_mention: dict = {}
    for rid, a in ref_atoms.items():
        for m in a:
            by_mention.setdefault(m, []).append(rid)
    overlap: Counter = Counter()
    for sid, a in sys_atoms.items():
        for m in a:
            for rid in by_mention.get(m, ()):
                overlap[(sid, rid)] += 1

    def best(side):
        cand: dict = {}
        for (sid, rid), n in overlap.items():
            k, o = (sid, rid) if side == "s" else (rid, sid)
            cand.setdefault(k, []).append((n, o))
        out = {}
        for k, lst in cand.items():
            top = max(n for n, _ in lst)
            winners = [o for n, o in lst if n == top]
            if len(winners) == 1:
                out[k] = winners[0]
        return out

    best_s, best_r = best("s"), best("r")
    corr = {}
    for sid, rid in best_s.items():
        if best_r.get(rid) == sid:
            inter = overlap[(sid, rid)]
            union = len(sys_atoms[sid]) + len(ref_atoms[rid]) - inter
            if union and inter / union >= min_jaccard:
                corr[sid] = rid
    return corr


# ------------------------------------------------------------------ provenance


def _entry_problems(en: TimelineEntry, reg: MentionRegistry) -> tuple:
    """(reasons, n_evidence_refs, n_invalid_refs) for one entry, checked against the input mentions only."""
    reasons, n_refs, n_bad = [], 0, 0
    atoms = _atoms(en)
    if not atoms:
        reasons.append("no_mentions")
    if any(m not in reg.mentions for m in atoms):
        reasons.append("unknown_mention")
    identity_ok = False
    for f, fv in en.fields.items():
        for ref in fv.evidence:
            n_refs += 1
            facts = reg.mentions.get(ref.mention_id)
            if facts is None:
                reason = "unknown_mention"
            elif ref.mention_id not in en.mention_ids:
                reason = "evidence_mention_not_in_entry"
            elif f not in facts.evidence:
                reason = "field_not_stated"
            elif ref.evidence != facts.evidence[f]:
                reason = "evidence_mismatch"
            else:
                reason = None
                if f == "identity":
                    identity_ok = True
            if reason:
                n_bad += 1
                reasons.append(reason)
    if not identity_ok:
        reasons.append("no_identity_evidence")
    return sorted(set(reasons)), n_refs, n_bad


def _valid_field(en: TimelineEntry, f: str, reg: MentionRegistry) -> bool:
    fv = en.fields.get(f)
    if fv is None or not fv.evidence:
        return False
    for ref in fv.evidence:
        facts = reg.mentions.get(ref.mention_id)
        if facts is None or ref.mention_id not in en.mention_ids or f not in facts.evidence or ref.evidence != facts.evidence[f]:
            return False
    return True


def _transition_problems(t: Transition, ents: dict, reg: MentionRegistry, cache: dict) -> list:
    e, l = ents.get(t.earlier_event_id), ents.get(t.later_event_id)
    if e is None or l is None:
        return ["unknown_event"]
    reasons = []
    for en in (e, l):
        reasons += ["endpoint:" + r for r in cache[en.event_id][0]]
    if t.kind == TK.STATUS_TRANSITION:      # a status cue or an own prescription line in the later entry (specification 6 rule 7)
        facts = [reg.mentions[m] for m in l.mention_ids if m in reg.mentions]
        if not any(f.source_type in RX_TYPES or f.status is not None for f in facts):
            reasons.append("no_status_evidence")
    elif t.kind == TK.VALUE_CHANGE:     # previous values, a prescription line or `changed` cue (specification 6 rule 8), and evidence for every changed field the entry states
        if not t.previous_values:
            reasons.append("no_previous_values")
        else:
            facts = [reg.mentions[m] for m in l.mention_ids if m in reg.mentions]
            if not any(f.source_type in RX_TYPES or f.status == Status.CHANGED for f in facts):
                reasons.append("no_change_evidence")
            if not all(_valid_field(l, f, reg) for f in t.previous_values if f in l.fields):
                reasons.append("changed_field_without_evidence")
    elif t.kind in (TK.HISTORY_RESTATEMENT, TK.OMISSION):
        facts = [reg.mentions.get(m) for m in l.mention_ids]
        if not facts or any(f is None or f.source_type != SourceType.HISTORY_RECORD.value for f in facts):
            reasons.append("not_a_history_row")
    return sorted(set(reasons))


# ------------------------------------------------------------------ the evaluator


def _empty_timeline(patient_id: str) -> PatientTimeline:
    return PatientTimeline("", patient_id, "date", [], [], [], [])


def evaluate_patient(reference: PatientTimeline, system: PatientTimeline, registry: MentionRegistry, min_jaccard: float = DEFAULT_MIN_JACCARD) -> PatientEvaluation:
    issues: list = []
    c: Counter = Counter()
    ref_entries = _unique_entries(reference, issues, "reference")
    sys_entries = _unique_entries(system, issues, "system")
    ref_ents = {e.event_id: e for e in ref_entries}
    sys_ents = {e.event_id: e for e in sys_entries}

    # ---- linking: events (mentions -> entry) and lineages (mentions -> lineage)
    r_ev, _ = _assign(ref_entries, lambda e: e.event_id)
    s_ev, multi_ev = _assign(sys_entries, lambda e: e.event_id)
    r_ln, _ = _assign(ref_entries, lambda e: e.lineage_id)
    s_ln, multi_ln = _assign(sys_entries, lambda e: e.lineage_id)
    c["mentions_multi_assigned"] += max(multi_ev, multi_ln)
    c["mentions_unassigned"] += len(set(r_ev) - set(s_ev))
    c["mentions_spurious"] += len(set(s_ev) - set(r_ev))
    ev_pairs, ev_exact, ev_bc = _grouping(r_ev, s_ev, "event", c)
    ln_pairs, ln_exact, ln_bc = _grouping(r_ln, s_ln, "lineage", c)

    corr = _correspondence(ref_entries, sys_entries, min_jaccard)
    inv = {r: s for s, r in corr.items()}

    # ---- provenance of every system entry and relationship
    cache = {}
    for en in sys_entries:
        cache[en.event_id] = _entry_problems(en, registry)
        c["prov_refs"] += cache[en.event_id][1]
        c["prov_refs_invalid"] += cache[en.event_id][2]
    ref_trans = [t for tr in reference.lineages for t in tr.transitions]
    sys_trans = [t for tr in system.lineages for t in tr.transitions]
    sys_problems = [_transition_problems(t, sys_ents, registry, cache) for t in sys_trans]

    # ---- temporal relationships
    ref_idx: dict = {}
    for i, t in enumerate(ref_trans):
        ref_idx.setdefault((t.earlier_event_id, t.later_event_id), []).append(i)
    sys_by_pair: dict = {}
    for t in sys_trans:
        sys_by_pair.setdefault((t.earlier_event_id, t.later_event_id), []).append(t.kind)
    tp, fp, fn = Counter(), Counter(), Counter()
    conf: Counter = Counter()
    consumed, attempted = set(), set()
    for t, probs in zip(sys_trans, sys_problems):
        c["prov_relationships"] += 1
        c["prov_valid"] += not probs
        for r in probs:
            c["prov_invalid:" + r] += 1
        e, l = corr.get(t.earlier_event_id), corr.get(t.later_event_id)
        cands = ref_idx.get((e, l), []) if e and l else []
        if t.kind in UNSUPPORTED_KINDS:                       # the system defers: scored under conservatism only
            if any(ref_trans[i].kind in EVALUATED_KINDS for i in cands):
                c["over_deferral"] += 1
            elif any(ref_trans[i].kind in UNSUPPORTED_KINDS for i in cands):
                c["unsupported_agreed"] += 1
            else:
                c["unsupported_spurious"] += 1
            continue
        k = t.kind.value
        if e is None or l is None:
            fp[k] += 1
            c["rel_unanchored"] += 1
            conf[("none", k)] += 1
            continue
        free = [i for i in cands if i not in consumed]
        same = [i for i in free if ref_trans[i].kind == t.kind]
        if same:
            if not probs:
                consumed.add(same[0])
                tp[k] += 1
                conf[(k, k)] += 1
            else:
                attempted.add(same[0])
                fp[k] += 1
                c["rel_invalid_evidence"] += 1
                conf[("none", k)] += 1
        elif any(ref_trans[i].kind == t.kind for i in cands):
            fp[k] += 1
            c["rel_duplicate"] += 1
            conf[("none", k)] += 1
        elif free:
            rk = ref_trans[free[0]].kind
            attempted.add(free[0])
            fp[k] += 1
            c["rel_kind_confusion"] += 1
            conf[(rk.value, k)] += 1
        else:
            fp[k] += 1
            c["rel_false_transition"] += 1
            conf[("none", k)] += 1
    for i, t in enumerate(ref_trans):
        if t.kind in EVALUATED_KINDS:
            c["ref_relationships"] += 1
            if i not in consumed:
                fn[t.kind.value] += 1
                if i not in attempted:
                    c["rel_missing"] += 1
                    conf[(t.kind.value, "none")] += 1
    for t in ref_trans:       # reference relationships that are themselves unsupported / unresolved: does the system stay conservative?
        if t.kind in UNSUPPORTED_KINDS:
            c["unsupported_ref"] += 1
            se, sl = inv.get(t.earlier_event_id), inv.get(t.later_event_id)
            if se is None or sl is None:
                c["unsupported_unanchored"] += 1
            elif any(k in EVALUATED_KINDS for k in sys_by_pair.get((se, sl), [])):
                c["unsupported_overreach"] += 1
            else:
                c["unsupported_abstained"] += 1
    rel = {k.value: prf(tp[k.value], fp[k.value], fn[k.value]) for k in EVALUATED_KINDS}
    overall = prf(sum(tp.values()), sum(fp.values()), sum(fn.values()))

    # ---- explicit substitution links
    ref_links = {(s.stopped_event_id, s.started_event_id): s for s in reference.substitutions}
    l_tp = l_fp = 0
    used = set()
    for s in system.substitutions:
        probs = []
        a, b = sys_ents.get(s.stopped_event_id), sys_ents.get(s.started_event_id)
        if a is None or b is None:
            probs = ["unknown_event"]
        else:
            probs = sorted({"endpoint:" + r for en in (a, b) for r in cache[en.event_id][0]})
        c["prov_relationships"] += 1
        c["prov_valid"] += not probs
        for r in probs:
            c["prov_invalid:" + r] += 1
        e, l = corr.get(s.stopped_event_id), corr.get(s.started_event_id)
        if e is None or l is None:
            l_fp += 1
            c["link_unanchored"] += 1
        elif (e, l) not in ref_links:
            l_fp += 1
            c["link_false"] += 1
        elif (e, l) in used:
            l_fp += 1
            c["link_duplicate"] += 1
        elif probs:
            l_fp += 1
            c["link_invalid_evidence"] += 1
        else:
            used.add((e, l))
            l_tp += 1
            c["links_supported_agree"] += ref_links[(e, l)].supported == s.supported
    l_fn = len(ref_links) - l_tp
    c["links_ref"] += len(ref_links)

    # ---- conservative handling of ambiguous evidence
    def comparisons(entries):
        return {(cmp.history_mention_id, cmp.mention_id): cmp.outcome for en in entries for row in en.history_rows for cmp in row.comparisons}
    rc, sc = comparisons(ref_entries), comparisons(sys_entries)
    for key, out in rc.items():
        so = sc.get(key)
        if out == "unevidenced":
            c["comparisons_unevidenced_ref"] += 1
            c["comparisons_unevidenced_" + ("kept" if so == "unevidenced" else "overreach" if so == "evidenced_change" else "missing")] += 1
        else:
            c["comparisons_evidenced_ref"] += 1
            c["comparisons_evidenced_" + ("kept" if so == "evidenced_change" else "over_cautious" if so == "unevidenced" else "missing")] += 1
    c["comparisons_spurious"] += len(set(sc) - set(rc))

    conf_status: Counter = Counter()
    for sid, rid in sorted(corr.items()):
        r, s = ref_ents[rid], sys_ents[sid]
        c["standing_compared"] += 1
        c["standing_agree"] += r.standing == s.standing
        conf_status[(r.status.value, s.status.value)] += 1
        if r.standing == Standing.UNKNOWN:
            c["standing_ref_unknown"] += 1
            c["invented_status"] += s.standing != Standing.UNKNOWN
        for f, fv in r.fields.items():
            sv = s.fields.get(f)
            if fv.resolution != "agreed":
                c["fields_ambiguous_ref"] += 1
                c["fields_ambiguous_" + ("missing" if sv is None else "value_chosen" if sv.value is not None else "kept_none")] += 1
            else:
                c["fields_agreed_ref"] += 1
                c["fields_agreed_over_withheld"] += sv is not None and sv.resolution != "agreed"
    undated = {m for en in ref_entries if "undated_history_row" in en.notes for m in en.mention_ids}
    r_groups, s_groups = _invert(r_ln), _invert(s_ln)
    sys_entry_of = {m: en for en in sys_entries for m in en.mention_ids}
    for m in sorted(undated):
        c["undated_ref"] += 1
        en = sys_entry_of.get(m)
        if en is not None and en.underdetermined and s_ln.get(m) is not None and s_groups[s_ln[m]] <= r_groups[r_ln[m]]:
            c["undated_preserved"] += 1

    labels = sorted({k for k, _ in conf_status} )
    f1s = []
    for lab in labels:
        support = sum(n for (r, _), n in conf_status.items() if r == lab)
        if not support:
            continue
        t_ = conf_status[(lab, lab)]
        fp_ = sum(n for (r, s), n in conf_status.items() if s == lab and r != lab)
        fn_ = sum(n for (r, s), n in conf_status.items() if r == lab and s != lab)
        f1s.append(2 * t_ / (2 * t_ + fp_ + fn_))
    cells = lambda cnt: [ConfusionCell(a, b, n) for (a, b), n in sorted(cnt.items())]
    out_prf = {"event_pairs": ev_pairs, "event_exact": ev_exact, "lineage_pairs": ln_pairs, "lineage_exact": ln_exact, "relationships": overall,
               **{"relationship:" + k: v for k, v in rel.items()}, "substitution_links": prf(l_tp, l_fp, l_fn)}
    return PatientEvaluation(reference.patient_id or system.patient_id, out_prf, {"event": ev_bc, "lineage": ln_bc}, dict(sorted(c.items())),
                             {"relationship_kind": cells(conf), "status": cells(conf_status)}, sum(f1s) / len(f1s) if f1s else None, sorted(issues))


# ------------------------------------------------------------------ dataset level


def registries_from_dataset(dataset) -> dict:
    return {p.patient_id: registry_from_patient(p) for p in dataset.patients}


def evaluate_dataset(references, systems, registries, min_jaccard: float = DEFAULT_MIN_JACCARD) -> DatasetEvaluation:
    """`references`: iterable of reference timelines; `systems`: dict patient_id -> system timeline (or an iterable of timelines); `registries`: dict
    patient_id -> MentionRegistry. A patient without a system timeline is scored against an empty one (everything missed)."""
    if not isinstance(systems, dict):
        systems = {t.patient_id: t for t in systems}
    patients = []
    for ref in sorted(references, key=lambda t: t.patient_id):
        sysm = systems.get(ref.patient_id)
        ev = evaluate_patient(ref, sysm if sysm is not None else _empty_timeline(ref.patient_id), registries[ref.patient_id], min_jaccard)
        if sysm is None:
            ev.issues.append("no_system_timeline")
        patients.append(ev)
    extra = sorted(set(systems) - {p.patient_id for p in patients})
    keys = sorted({k for p in patients for k in p.prf})
    agg = {}
    for k in keys:
        rows = [p.prf[k] for p in patients if k in p.prf]
        macro = lambda attr: (sum(getattr(r, attr) for r in rows if getattr(r, attr) is not None) / n) if (n := sum(getattr(r, attr) is not None for r in rows)) else None
        agg[k] = AggregatePRF(prf(sum(r.tp for r in rows), sum(r.fp for r in rows), sum(r.fn for r in rows)), macro("precision"), macro("recall"),
                              macro("f1"), sum(r.f1 is not None for r in rows))
    bc = {}
    for k in ("event", "lineage"):
        rows = [p.bcubed[k] for p in patients if p.bcubed[k].f1 is not None]
        bc[k] = BCubed(*[(sum(getattr(r, a) for r in rows) / len(rows)) if rows else None for a in ("precision", "recall", "f1")])
    counts: Counter = Counter()
    for p in patients:
        counts.update(p.counts)
    for e in extra:
        counts["systems_without_reference"] += 1
    sm = [p.status_macro_f1 for p in patients if p.status_macro_f1 is not None]
    ct = counts
    rates = {
        "provenance_valid_rate": _div(ct["prov_valid"], ct["prov_relationships"]),
        "evidence_ref_valid_rate": None if not ct["prov_refs"] else 1 - ct["prov_refs_invalid"] / ct["prov_refs"],
        "unsupported_overreach_rate": _div(ct["unsupported_overreach"], ct["unsupported_ref"]),
        "unsupported_abstain_rate": _div(ct["unsupported_abstained"], ct["unsupported_ref"]),
        "over_deferral_rate": _div(ct["over_deferral"], ct["ref_relationships"]),
        "unevidenced_overreach_rate": _div(ct["comparisons_unevidenced_overreach"], ct["comparisons_unevidenced_ref"]),
        "evidenced_over_cautious_rate": _div(ct["comparisons_evidenced_over_cautious"], ct["comparisons_evidenced_ref"]),
        "value_choice_rate": _div(ct["fields_ambiguous_value_chosen"], ct["fields_ambiguous_ref"]),
        "over_withheld_rate": _div(ct["fields_agreed_over_withheld"], ct["fields_agreed_ref"]),
        "undated_preserved_rate": _div(ct["undated_preserved"], ct["undated_ref"]),
        "invented_status_rate": _div(ct["invented_status"], ct["standing_ref_unknown"]),
        "standing_agreement": _div(ct["standing_agree"], ct["standing_compared"]),
        "event_fragmentation_rate": _div(ct["event_fragmented_ref"], ct["event_ref_groups"]),
        "event_merge_rate": _div(ct["event_merged_sys"], ct["event_sys_groups"]),
        "lineage_fragmentation_rate": _div(ct["lineage_fragmented_ref"], ct["lineage_ref_groups"]),
        "lineage_merge_rate": _div(ct["lineage_merged_sys"], ct["lineage_sys_groups"]),
    }
    return DatasetEvaluation(EVALUATION_VERSION, min_jaccard, len(patients), agg, bc, dict(sorted(counts.items())), rates,
                             sum(sm) / len(sm) if sm else None, patients)


def evaluation_to_json(ev) -> str:
    """Canonical JSON (sorted keys, fixed separators, trailing newline)."""
    return json.dumps(to_jsonable(ev), sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"


def evaluation_hash(ev) -> str:
    return sha256_text(evaluation_to_json(ev))

"""From a planned timeline to sources, mentions (with evidence and corruption) and gold events. Text only.

For every planned item the builder renders one prescription line (and a second, differently written one for a designed duplicate), one
dictation clause, applies the symbolic corruption plan, attaches ground-truth evidence to every stated field, and assembles the gold
event. History records are built afterwards, per run, from the events of earlier encounters (protocol 1.1).
"""
from __future__ import annotations

import dataclasses

from ..rng import DetRng
from ..schema import (HISTORY, SCORED_FIELDS, UNMAPPED, CorruptionRecord, Duration, Encounter, Event, Evidence, EvidenceState, Frequency, HistoryInfo,
                      Ingredient, Mention, MentionMeta, Quantity, Source, SourceType, Status, best_state, fmt_value, sha256_text)
from . import catalog as C
from . import corrupt as X
from . import render as R
from .plan import Item, PatientPlan, Vals

SRC_CODE = {SourceType.RX_PRINTED: "RX", SourceType.RX_HANDWRITTEN: "RX", SourceType.DICTATION: "DI", SourceType.HISTORY_RECORD: "HI"}


# ------------------------------------------------------------------ value helpers


def product_of(v: Vals):
    return C.BY_KEY[v.product]


def ingredients_of(v: Vals, with_strength: bool, strength_idx: int | None = None) -> list[Ingredient]:
    if v.name_mode == "unmapped":
        return [Ingredient(UNMAPPED, None, None)]
    p = product_of(v)
    vals = p.strengths[v.strength_idx if strength_idx is None else strength_idx]
    return [Ingredient(g, float(s) if with_strength else None, p.unit if with_strength else None) for g, s in zip(p.generics, vals)]


def name_of(v: Vals, alt: bool = False) -> str:
    p = product_of(v)
    generic = "+".join(g.capitalize() for g in p.generics)
    if v.name_mode == "unmapped":
        return v.unmapped_name
    if v.name_mode == "brand":
        return generic if alt else v.brand
    return p.brands[0] if alt else generic


def frequency_of(key: str) -> Frequency:
    return dataclasses.replace(C.FREQUENCIES[key], slots=list(C.FREQUENCIES[key].slots) if C.FREQUENCIES[key].slots else None)


def disjoint_other_strength(v: Vals, rng) -> int:
    p = product_of(v)
    return rng.choice([i for i in range(len(p.strengths)) if i != v.strength_idx])


def other_frequency(key: str, rng) -> str:
    count = C.FREQUENCIES[key].times_per_day
    return rng.choice([k for k in ("OD", "BD", "TDS") if C.FREQUENCIES[k].times_per_day != count])


# ------------------------------------------------------------------ one encounter's own sources


class SourceBuilder:
    """Collects the lines of one source so that line indexes and dictation word offsets are known when evidence is built."""

    def __init__(self, source_id, source_type, patient_id, encounter_id, **ids):
        self.src = Source(source_id=source_id, source_type=source_type, patient_id=patient_id, encounter_id=encounter_id, lines=[], **ids)
        self.n_mentions = 0
        self.words = 0

    def next_index(self):
        return len(self.src.lines)


def stated_for(kind: str, item: Item, v: Vals, rng, force: set) -> set:
    st = {"identity"}
    cue_p = {Status.STOPPED: 1.0, Status.HELD: 1.0, Status.HISTORICAL: 1.0, Status.STARTED: 0.5, Status.CHANGED: 0.6, Status.ACTIVE: 0.3}[item.status]
    unmapped = v.name_mode == "unmapped"
    if kind in ("rx", "dup"):
        if not unmapped:
            st.add("strength")
        st.add("frequency")
        probs = {"formulation": 0.9, "dose_quantity": 0.5, "route": 0.1, "food_timing": 0.5 if v.food else 0.0, "duration": 0.7 if v.duration else 0.0}
    else:
        if not unmapped and rng.chance(0.85):
            st.add("strength")
        if rng.chance(0.9):
            st.add("frequency")
        probs = {"formulation": 0.7, "dose_quantity": 0.4, "route": 0.1, "food_timing": 0.6 if v.food else 0.0, "duration": 0.5 if v.duration else 0.0}
    for f, p in probs.items():
        if rng.chance(p):
            st.add(f)
    if kind != "dup" and rng.chance(cue_p):
        st.add("status")
    if kind == "dup":
        st -= {"formulation", "dose_quantity", "route", "food_timing", "duration"}
    st |= force
    if unmapped:
        st.discard("strength")
    return st


def build_encounter_items(pid, k, enc_id, enc_plan, plan: PatientPlan, rng: DetRng, event_counter: list, prev_events: dict):
    """Returns (sources, mentions, events, info) for the encounter's own sources."""
    rx_type = enc_plan.rx_type
    rx = SourceBuilder("S-%s-%d-RX" % (pid, k + 1), rx_type, pid, enc_id, layout_id=enc_plan.layout_id,
                       writer_id=enc_plan.writer_id if rx_type == SourceType.RX_HANDWRITTEN else None)
    di = SourceBuilder("S-%s-%d-DI" % (pid, k + 1), SourceType.DICTATION, pid, enc_id, voice_id=enc_plan.voice_id)
    mentions: list[Mention] = []
    events: list[Event] = []
    by_lineage = {}
    for order, item in enumerate(enc_plan.items):
        ir = rng.child("item", k, item.lineage)
        v = item.vals
        event_counter[0] += 1
        event_id = "EV-%s-%d-%d" % (pid, k + 1, event_counter[0])
        # --- what each mention states
        kinds = []
        if item.has_rx:
            kinds.append("rx")
        if item.scenario == "seeded_duplicate":
            kinds.append("dup")
        if item.has_dict:
            kinds.append("dict")
        force = {"rx": set(), "dup": set(), "dict": set()}
        if item.scenario == "seeded_contradiction":
            for kd in ("rx", "dict"):
                force[kd].add(item.disputed_field)
        if item.scenario == "injected_corruption" and v.name_mode != "unmapped":
            for kd in ("rx", "dict"):
                force[kd].add("strength")
        if item.force.get("mask_dictation_strength"):
            force["dict"].add("strength")
            force["rx"].add("strength")
        # --- per-mention values (a designed contradiction changes the dictation's value of one field)
        dict_v, dict_freq = v, None
        if item.scenario == "seeded_contradiction":
            if item.disputed_field == "strength":
                dict_v = dataclasses.replace(v, strength_idx=disjoint_other_strength(v, ir.child("disp")))
            else:
                dict_freq = other_frequency(v.freq, ir.child("disp"))
        built = []
        for kd in kinds:
            mr = ir.child("mention", kd)
            vv = dict_v if kd == "dict" else v
            alt_name = (kd == "dup") or (kd == "dict" and mr.chance(0.3))
            freq_key = vv.freq
            if kd == "dict":
                if dict_freq:
                    freq_key = dict_freq
                elif C.COARSER.get(freq_key) and mr.chance(0.5):
                    freq_key = C.COARSER[freq_key]
            st = stated_for(kd, item, vv, mr, force[kd])
            spec = R.Spec(name_text=name_of(vv, alt=alt_name), ingredients=ingredients_of(vv, True), formulation=product_of(vv).formulation, route="oral",
                          dose_qty=vv.dose, freq_key=freq_key, food=vv.food, duration=vv.duration, status=item.status, stated=st)
            if kd == "dict":
                text, spans = R.render_dictation(spec, enc_plan.language, mr)
            else:
                text, spans = R.render_rx(spec, mr.randint(0, 2), mr)
            built.append(dict(kind=kd, spec=spec, text=text, spans=spans, rng=mr, ops=[], freq_key=freq_key))
        # --- corruption plan
        plan_corruption(item, v, built, ir.child("corrupt"))
        # --- create mentions
        ev_mentions = []
        for b in built:
            sb = di if b["kind"] == "dict" else rx
            ev_mentions.append(make_own_mention(pid, k, enc_id, enc_plan, sb, b, item, event_id, v))
        mentions.extend(ev_mentions)
        ev = make_event(pid, k, enc_id, event_id, item, v, ev_mentions, order, by_lineage, prev_events, plan)
        events.append(ev)
        by_lineage[item.lineage] = ev
    sources = [s.src for s in (rx, di) if s.src.lines]
    return sources, mentions, events


def plan_corruption(item: Item, v: Vals, built: list, rng):
    """Decide the symbolic corruptions of this item's mentions (specification 7.4); store them as (field, operation) in built[i]['ops']."""
    def ctx_of(b):
        return {"brand": b["spec"].name_text if b["spec"].name_text in C.LOOKALIKE_BRANDS else None}

    def tok(b, f):
        a, e = b["spans"][f]
        return b["text"][a:e]

    if item.scenario == "injected_corruption":
        done = False
        iop, sop = item.force.get("identity_op"), item.force.get("strength_op")
        order = rng.shuffled(range(len(built)))
        if iop:
            for i in order:
                b = built[i]
                for op in (iop, "phonetic_neighbour"):
                    if X.applicable(op, tok(b, "identity"), ctx_of(b), rng):
                        b["ops"].append(("identity", op))
                        done = True
                        break
                if done:
                    break
        if not done and v.name_mode != "unmapped":
            for i in order:
                b = built[i]
                if b["kind"] == "dict" or "strength" not in b["spans"]:
                    continue
                op = sop if (sop and X.applicable(sop, tok(b, "strength"), ctx_of(b), rng)) else X.choose_substitution("strength", tok(b, "strength"), ctx_of(b), rng)
                if op:
                    b["ops"].append(("strength", op))
                    done = True
                    break
        if not done:
            for i in order:
                b = built[i]
                op = X.choose_substitution("identity", tok(b, "identity"), ctx_of(b), rng)
                if op:
                    b["ops"].append(("identity", op))
                    done = True
                    break
        if not done:
            raise RuntimeError("no substitution is applicable for item %s" % item.lineage)
    if item.force.get("mask_dictation_strength"):
        for b in built:
            if b["kind"] == "dict" and "strength" in b["spans"]:
                b["ops"].append(("strength", "mask"))
    for b in built:  # recoverable letter noise on a drug name
        if not any(f == "identity" for f, _ in b["ops"]) and b["rng"].child("noise").chance(0.10):
            if X.applicable("char_noise", tok(b, "identity"), ctx_of(b), b["rng"]):
                b["ops"].append(("identity", "char_noise"))


def make_own_mention(pid, k, enc_id, enc_plan, sb: SourceBuilder, b: dict, item: Item, event_id: str, v: Vals) -> Mention:
    spec, text, spans = b["spec"], b["text"], b["spans"]
    stated = {f for f in spans if f in SCORED_FIELDS}
    spec.stated = stated  # the renderer only emits spans for fields that have a value
    sb.n_mentions += 1
    mid = "M-%s-%d-%s-%d" % (pid, k + 1, SRC_CODE[sb.src.source_type], sb.n_mentions)
    line_index = sb.next_index()
    observed, records, states = X.corrupt(text, spans, b["ops"], {"brand": spec.name_text if spec.name_text in C.LOOKALIKE_BRANDS else None}, b["rng"].child("x"))
    evidence = {}
    word_offset = sb.words
    for f in SCORED_FIELDS:
        if f not in stated:
            continue
        a, e = spans[f]
        if sb.src.source_type == SourceType.DICTATION:
            w0, w1 = R.word_range(text, a, e)
            loc = R.span_locator(word_offset + w0, word_offset + w1)
        else:
            loc = R.box_locator(line_index, a, e)
        evidence[f] = Evidence(field=f, source_id=sb.src.source_id, source_type=sb.src.source_type, locator=loc, text_span=(a, e),
                               evidence_state=states.get(f, EvidenceState.CLEAR))
    sb.src.lines.append(text)
    sb.words += len(text.split())
    lang = enc_plan.language if sb.src.source_type == SourceType.DICTATION else "en"
    meta = MentionMeta(line_index=line_index, layout_id=sb.src.layout_id, writer_id=sb.src.writer_id, voice_id=sb.src.voice_id, language=lang,
                       code_switch_ratio=R.code_switch_ratio(text) if sb.src.source_type == SourceType.DICTATION else 0.0,
                       phrase_bank_verified=False, surface=b["kind"])
    ingredients = spec.ingredients if "strength" in stated else ingredients_of(dataclasses.replace(v, strength_idx=v.strength_idx), False)
    if v.name_mode == "unmapped":
        ingredients = [Ingredient(UNMAPPED, None, None)]
    return Mention(
        mention_id=mid, patient_id=pid, encounter_id=enc_id, source_id=sb.src.source_id, source_type=sb.src.source_type, event_id=event_id,
        intended_text=R.intended_text(spec), rendered_text=text, observed_text=observed, media_clean_ref=sha256_text(text),
        media_observed_ref=sha256_text(observed), corruption_mask=records, brand=spec.name_text if v.name_mode in ("brand", "unmapped") and spec.name_text == v.brand or v.name_mode == "unmapped" else None,
        ingredients=ingredients, formulation=spec.formulation if "formulation" in stated else None,
        route=spec.route if "route" in stated else None,
        dose_quantity=Quantity(spec.dose_qty[0], spec.dose_qty[1]) if "dose_quantity" in stated else None,
        frequency=frequency_of(spec.freq_key) if "frequency" in stated else None,
        food_timing=spec.food if "food_timing" in stated else None,
        duration=Duration(value=spec.duration[0], unit=spec.duration[1]) if "duration" in stated else None,
        status=item.status if "status" in stated else None, stated_date=None,
        field_state={f: ("stated" if f in stated else "not_stated") for f in SCORED_FIELDS}, evidence=evidence, meta=meta, history=None)


def _mention_value(m: Mention, f: str):
    if f == "strength":
        return m.ingredients if "strength" in m.evidence else None
    return {"formulation": m.formulation, "route": m.route, "dose_quantity": m.dose_quantity, "frequency": m.frequency, "food_timing": m.food_timing,
            "duration": m.duration, "status": m.status}.get(f)


def finest_frequency(ms: list[Mention]) -> Frequency | None:
    """The finest consistent stated frequency (protocol 4.8): a notation with slots over one without."""
    fs = [m.frequency for m in ms if m.frequency is not None]
    if not fs:
        return None
    return sorted(fs, key=lambda f: (0 if f.slots else 1, f.raw_notation))[0]


def make_event(pid, k, enc_id, event_id, item: Item, v: Vals, ms: list[Mention], order: int, by_lineage: dict, prev_events: dict, plan: PatientPlan) -> Event:
    stated = [f for f in SCORED_FIELDS if any(f in m.evidence for m in ms)]
    states = {f: best_state([m.evidence[f].evidence_state for m in ms if f in m.evidence]) for f in SCORED_FIELDS}
    disputed = {}
    if item.scenario == "seeded_contradiction":
        f = item.disputed_field
        vals = []
        for m in ms:
            if f in m.evidence:
                vals.append(fmt_value(f, _mention_value(m, f) if f != "strength" else m.ingredients))
        if len(set(vals)) >= 2:
            disputed[f] = sorted(set(vals))
    if v.name_mode == "unmapped":
        ingredients = [Ingredient(UNMAPPED, None, None)]
    else:
        ingredients = ingredients_of(v, "strength" in stated and "strength" not in disputed)
    prev = prev_events.get(item.lineage)
    pv = None
    if item.status == Status.CHANGED and item.prev_vals is not None:
        pv = {}
        pp = product_of(item.prev_vals)
        if item.prev_vals.strength_idx != v.strength_idx:
            pv["strength"] = fmt_value("strength", ingredients_of(item.prev_vals, True))
        if item.prev_vals.freq != v.freq:
            pv["frequency"] = item.prev_vals.freq
    e = Event(
        event_id=event_id, patient_id=pid, encounter_ref=enc_id, lineage_id=item.lineage, ingredients=ingredients,
        brand=v.brand if v.name_mode == "brand" else (v.unmapped_name if v.name_mode == "unmapped" else None),
        formulation=product_of(v).formulation if "formulation" in stated else None,
        route="oral" if "route" in stated else None,
        dose_quantity=Quantity(v.dose[0], v.dose[1]) if "dose_quantity" in stated else None,
        frequency=(None if "frequency" in disputed else finest_frequency(ms)) if "frequency" in stated else None,
        food_timing=v.food if "food_timing" in stated else None,
        duration=Duration(value=v.duration[0], unit=v.duration[1]) if "duration" in stated and v.duration else None,
        status=item.status, mention_ids=[m.mention_id for m in ms], history_mention_ids=[], stated_fields=stated, evidence_state=states,
        disputed_values=disputed, unmapped=v.name_mode == "unmapped",
        unobservable=(states["identity"] == EvidenceState.DESTROYED and states["strength"] in (EvidenceState.DESTROYED, EvidenceState.ABSENT)),
        previous_event_id=prev.event_id if prev is not None else None, previous_values=pv, canonical_order=order)
    return e


# ------------------------------------------------------------------ history records


def build_history_run(pid, k, enc_id, enc_plan, plan, events_by_enc, dates, own_events_k, rng, hist_counter, mentions_out, events_out):
    """History record of run k (k >= 1): one row per medication of the earlier encounters, plus a designed undated conflicting row.
    Rows of medications that are also in encounter k attach to that encounter's event; the others create HISTORY events."""
    last_event = {}  # lineage -> (encounter index, event)
    first_date = {}
    for j in range(k):
        for e in events_by_enc[j]:
            if e.status == Status.HISTORICAL:
                continue  # a dictation-only report of past use never enters the history record
            last_event[e.lineage_id] = (j, e)
            first_date.setdefault(e.lineage_id, dates[j])
    if not last_event:
        return None
    src = SourceBuilder("S-%s-%d-HI" % (pid, k + 1), SourceType.HISTORY_RECORD, pid, enc_id)
    own_by_lineage = {e.lineage_id: e for e in own_events_k}
    for lid, (j, e0) in sorted(last_event.items()):
        hr = rng.child("hist", k, lid)
        # the row's content is the earlier encounter's event, in the plan's values
        item0 = next(i for i in enc_plan_items(plan, j) if i.lineage == lid)
        stopped = item0.status == Status.STOPPED
        spec_v = item0.vals
        start = first_date[lid]
        stop = dates[j] if stopped else None
        stated = {"identity", "frequency", "status"}
        if spec_v.name_mode != "unmapped":
            stated.add("strength")
        if spec_v.duration and hr.chance(0.6):
            stated.add("duration")
        spec = R.Spec(name_text=name_of(spec_v, alt=hr.chance(0.4)), ingredients=ingredients_of(spec_v, True), formulation=product_of(spec_v).formulation, route=None,
                      dose_qty=None, freq_key=spec_v.freq, food=None, duration=spec_v.duration,
                      status=Status.STOPPED if stopped else (Status.HELD if item0.status == Status.HELD else Status.ACTIVE), stated=stated)
        ev_target = own_by_lineage.get(lid)
        hist_ev = None
        if ev_target is None:
            hist_counter[0] += 1
            status = Status.HISTORICAL if stopped else Status.UNKNOWN
            hist_ev = _history_event(pid, k, enc_id, lid, spec_v, hist_counter[0], status, e0)
            ev_target = hist_ev
        masked = plan.omitted.get(lid) == k and item0.mask_history_unobservable
        m = make_history_mention(pid, k, enc_id, src, spec, start, stop, ev_target.event_id, hr, e0, enc_index=j, dated=True, force_mask=masked, plan_flags=item0)
        mentions_out.append(m)
        if hist_ev is not None:
            _finish_history_event(hist_ev, [m])
            events_out.append(hist_ev)
        else:
            ev_target.history_mention_ids.append(m.mention_id)
    # designed undated conflicting entry (specification 6 rule 4, construction cause seeded_ambiguity)
    for item in enc_plan.items:
        if item.scenario == "seeded_ambiguity" and item.lineage in last_event:
            hr = rng.child("amb", k, item.lineage)
            v = item.vals
            alt_idx = disjoint_other_strength(v, hr)
            vv = dataclasses.replace(v, strength_idx=alt_idx)
            spec = R.Spec(name_text=name_of(vv, alt=hr.chance(0.4)), ingredients=ingredients_of(vv, True), formulation=product_of(vv).formulation, route=None,
                          dose_qty=None, freq_key=vv.freq, food=None, duration=None, status=None, stated={"identity", "strength", "frequency"})
            hist_counter[0] += 1
            hist_ev = _history_event(pid, k, enc_id, item.lineage + "-X", vv, hist_counter[0], Status.UNKNOWN, None)
            m = make_history_mention(pid, k, enc_id, src, spec, None, None, hist_ev.event_id, hr, None, enc_index=None, dated=False, force_mask=False, plan_flags=None)
            mentions_out.append(m)
            _finish_history_event(hist_ev, [m])
            events_out.append(hist_ev)
    return src.src


def enc_plan_items(plan, j):
    return plan.encounters[j].items


def _history_event(pid, k, enc_id, lineage, v, n, status, e0):
    return Event(event_id="EV-%s-%d-H%d" % (pid, k + 1, n), patient_id=pid, encounter_ref=HISTORY, lineage_id=lineage, ingredients=[], brand=None,
                 formulation=None, route=None, dose_quantity=None, frequency=None, food_timing=None, duration=None, status=status, mention_ids=[],
                 history_mention_ids=[], stated_fields=[], evidence_state={}, unmapped=v.name_mode == "unmapped", canonical_order=1000 + n)


def _finish_history_event(e: Event, ms: list[Mention]):
    """A HISTORY event is supported by history rows only (protocol 4.1); its values are those the rows state."""
    e.mention_ids = [m.mention_id for m in ms]
    e.stated_fields = [f for f in SCORED_FIELDS if any(f in m.evidence for m in ms)]
    e.evidence_state = {f: best_state([m.evidence[f].evidence_state for m in ms if f in m.evidence]) for f in SCORED_FIELDS}
    m = ms[0]
    e.ingredients = [Ingredient(i.generic_id, i.strength_value if "strength" in m.evidence else None, i.strength_unit if "strength" in m.evidence else None)
                     for i in m.ingredients]
    e.brand = m.brand
    e.frequency = m.frequency
    e.duration = m.duration
    e.unobservable = (e.evidence_state["identity"] == EvidenceState.DESTROYED and e.evidence_state["strength"] in (EvidenceState.DESTROYED, EvidenceState.ABSENT))
    if e.status == Status.UNKNOWN and "status" in m.evidence and m.status == Status.STOPPED:
        e.status = Status.HISTORICAL


def make_history_mention(pid, k, enc_id, sb: SourceBuilder, spec, start, stop, event_id, rng, e0, enc_index, dated, force_mask, plan_flags) -> Mention:
    fmt_i = rng.randint(0, 3)
    text, spans = R.render_history_row(spec, start, stop, fmt_i, rng.randint(0, 2), rng.chance(0.3))
    stated = set(spans)
    ops = []
    if force_mask:
        ops = [("identity", "mask"), ("strength", "mask")]
    elif rng.child("c").chance(0.08) and "strength" in stated:
        op = X.choose_substitution("strength", text[spans["strength"][0]:spans["strength"][1]], {}, rng.child("c2"))
        if op:
            ops = [("strength", op)]
    if not ops and rng.child("n").chance(0.08) and X.applicable("char_noise", text[spans["identity"][0]:spans["identity"][1]], {}, rng.child("n2")):
        ops = [("identity", "char_noise")]
    observed, records, states = X.corrupt(text, spans, ops, {"brand": None}, rng.child("x"))
    sb.n_mentions += 1
    rid = "H-%s-%d-%d" % (pid, k + 1, sb.n_mentions)
    mid = "M-%s-%d-HI-%d" % (pid, k + 1, sb.n_mentions)
    line_index = sb.next_index()
    evidence = {f: Evidence(field=f, source_id=sb.src.source_id, source_type=SourceType.HISTORY_RECORD,
                            locator=R.record_locator(rid, R.HISTORY_COLUMNS[f]), text_span=spans[f], evidence_state=states.get(f, EvidenceState.CLEAR))
                for f in SCORED_FIELDS if f in spans}
    sb.src.lines.append(text)
    v_ing = spec.ingredients if "strength" in stated else [Ingredient(i.generic_id, None, None) for i in spec.ingredients]
    unmapped = spec.name_text in C.UNMAPPED_NAMES
    if unmapped:
        v_ing = [Ingredient(UNMAPPED, None, None)]
    return Mention(
        mention_id=mid, patient_id=pid, encounter_id=enc_id, source_id=sb.src.source_id, source_type=SourceType.HISTORY_RECORD, event_id=event_id,
        intended_text=R.intended_text(spec), rendered_text=text, observed_text=observed, media_clean_ref=sha256_text(text), media_observed_ref=sha256_text(observed),
        corruption_mask=records, brand=spec.name_text if (spec.name_text in C.BRAND_TO_PRODUCT or unmapped) else None, ingredients=v_ing, formulation=None, route=None,
        dose_quantity=None, frequency=frequency_of(spec.freq_key) if "frequency" in stated else None, food_timing=None,
        duration=Duration(value=spec.duration[0], unit=spec.duration[1]) if "duration" in stated else None,
        status=spec.status if "status" in stated else None, stated_date=start,
        field_state={f: ("stated" if f in stated else "not_stated") for f in SCORED_FIELDS}, evidence=evidence,
        meta=MentionMeta(line_index=line_index, language="en", surface="history-undated" if not dated else "history"),
        history=HistoryInfo(record_id=rid, represents_event_id=e0.event_id if e0 is not None else None,
                            represents_encounter_id=("E%s-%d" % (pid[1:], enc_index + 1)) if enc_index is not None else None, start_date=start, stop_date=stop, dated=dated))

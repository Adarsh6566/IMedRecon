"""Timeline planning: for each synthetic patient, which medications exist at which encounter, with which regimen, status and designed
discrepancy (specification 7.1 "patient timeline -> per-encounter medication truth"). Pure planning, no text.

Statuses follow specification 2 by construction:
  new medication -> started | present again with identical fields -> active | strength or frequency changed -> changed
  stop / hold cue -> stopped / held | on the previous active list, absent now, no cue -> unknown (silent omission, a HISTORY event)
  dictation-only report of past use -> historical.
AMBIGUITY A4: rule 2 (identical fields -> active) and rule 3 (strength, dose, frequency, formulation or route differ -> changed) do not say
what happens when only duration or food timing differ. The planner never lets a continuing medication change duration or food timing.
"""
from __future__ import annotations

import dataclasses
import datetime
from dataclasses import dataclass, field

from ..rng import DetRng
from ..schema import SourceType, Status
from . import catalog as C

# hard-case coverage guaranteed by construction (specification 7.5 "hard-case quotas"), by patient index
FORCED = {
    0: {"seeded_contradiction", "injected_corruption"},
    1: {"unmapped_brand"},
    2: {"combination", "injected_corruption"},
    3: {"silent_omission"},
    4: {"held"},
    5: {"stopped_substitution"},
    6: {"historical_report", "changed"},
    7: {"seeded_contradiction"},
    8: {"seeded_duplicate"},
    9: {"seeded_ambiguity"},
    10: {"seeded_contradiction", "mask_destroyed"},
    11: {"seeded_duplicate", "changed"},
    12: {"seeded_ambiguity"},
    13: {"mask_destroyed", "injected_corruption"},
    14: {"strength_x10"},
    15: {"lasa_brand"},
    16: {"silent_omission", "unobservable"},
    17: {"changed", "held"},
}
NEEDS_THREE_ENCOUNTERS = {"silent_omission", "held", "stopped_substitution", "historical_report", "seeded_ambiguity", "changed", "unobservable"}
RANDOM_ACTIONS = (("continue", 50), ("change", 22), ("stop", 10), ("hold", 6), ("omit", 7))
RANDOM_SCENARIOS = (("none", 62), ("injected_corruption", 18), ("seeded_contradiction", 6), ("seeded_duplicate", 8), ("seeded_ambiguity", 6))


@dataclass(frozen=True)
class Vals:
    product: str
    strength_idx: int
    name_mode: str  # brand | generic | unmapped
    brand: str | None
    unmapped_name: str | None
    dose: tuple[float, str]
    freq: str
    food: str | None
    duration: tuple[float, str] | None
    route: str | None


@dataclass
class Item:
    lineage: str
    action: str  # start | continue | change | stop | hold | historical
    status: Status
    vals: Vals
    prev_vals: Vals | None
    has_rx: bool = True
    has_dict: bool = True
    scenario: str = "none"
    force: dict = field(default_factory=dict)  # forced corruption: strength_op, identity_op, mask_dictation_strength
    substitution_of: str | None = None
    disputed_field: str | None = None
    mask_history_unobservable: bool = False


@dataclass
class EncPlan:
    index: int
    date: str
    rx_type: SourceType
    layout_id: int
    writer_id: int
    voice_id: int
    language: str
    items: list[Item]


@dataclass
class PatientPlan:
    index: int
    tags: set
    encounters: list[EncPlan]
    unmapped_lineages: set = field(default_factory=set)
    omitted: dict = field(default_factory=dict)  # lineage -> encounter index of the silent omission


def _product_vals(rng, product, forced_unmapped=False, force_brand=None):
    p = C.BY_KEY[product] if isinstance(product, str) else product
    mode = "unmapped" if forced_unmapped else ("brand" if rng.chance(0.55) else "generic")
    if force_brand:
        mode = "brand"
    brand = None
    unmapped_name = None
    if mode == "brand":
        brand = force_brand or rng.choice(p.brands)
    if mode == "unmapped":
        unmapped_name = rng.choice(C.UNMAPPED_NAMES)
    if len(p.generics) > 1 and mode == "generic":
        mode, brand = "brand", p.brands[0]  # combination products are written by brand
    food = rng.weighted(list(C.FOOD_CHOICES)) if rng.chance(0.75) else None
    dur = rng.weighted(list(C.DURATION_CHOICES)) if rng.chance(0.8) else None
    return Vals(product=p.key, strength_idx=rng.randint(0, len(p.strengths) - 1), name_mode=mode, brand=brand, unmapped_name=unmapped_name,
                dose=rng.weighted(list(C.DOSE_CHOICES)), freq=rng.weighted(list(C.FREQ_CHOICES)), food=food, duration=dur, route=None)


def _pick_product(rng, taken, forced_combo=False, brand_with_lookalike=False):
    pool = list(C.COMBOS) if forced_combo else list(C.SINGLE)
    if brand_with_lookalike:
        pool = [p for p in C.PRODUCTS if any(b in C.LOOKALIKE_BRANDS for b in p.brands)]
    pool = [p for p in pool if p.key not in taken] or pool
    return rng.choice(pool)


def _changed(rng, v):
    p = C.BY_KEY[v.product]
    options = []
    if len(p.strengths) > 1:
        options.append("strength")
    options.append("frequency")
    what = rng.choice(options)
    if what == "strength":
        idx = rng.choice([i for i in range(len(p.strengths)) if i != v.strength_idx])
        return dataclasses.replace(v, strength_idx=idx)
    count = C.FREQUENCIES[v.freq].times_per_day
    new = rng.choice([k for k in C.FREQUENCIES if C.FREQUENCIES[k].times_per_day != count and k in ("OD", "BD", "TDS", "1-0-1", "1-1-1")])
    return dataclasses.replace(v, freq=new)


def plan_patient(seed: int, idx: int) -> PatientPlan:
    rng = DetRng(seed, "plan", idx)
    forced = set(FORCED.get(idx, set()))
    n_enc = rng.randint(2, 5)
    if forced & NEEDS_THREE_ENCOUNTERS:
        n_enc = max(n_enc, 3)
    d = datetime.date(2025, 1, 6) + datetime.timedelta(days=3 * idx)
    plan = PatientPlan(index=idx, tags=set(), encounters=[])
    live: dict[str, Item] = {}  # lineage -> latest own-source item of a lineage that is still in the regimen
    lcount = 0
    pending_resume: set = set()
    realised: set = set()
    for k in range(n_enc):
        if k:
            d = d + datetime.timedelta(days=rng.randint(30, 100))
        er = rng.child("enc", k)
        enc = EncPlan(index=k, date=d.isoformat(), rx_type=SourceType.RX_PRINTED if er.chance(0.5) else SourceType.RX_HANDWRITTEN,
                      layout_id=er.randint(1, 10), writer_id=er.randint(1, 4), voice_id=er.randint(1, 8),
                      language=er.weighted([("en", 5), ("hi-en", 3), ("te-en", 2)]), items=[])
        items: list[Item] = []
        # --- actions on lineages that are live
        for lid in list(live):
            prev = live[lid]
            ar = rng.child("act", k, lid)
            action = None
            if lid in pending_resume:
                action = "continue"
                pending_resume.discard(lid)
            elif k >= 1:
                if "silent_omission" in forced and "silent_omission" not in realised:
                    action = "omit"
                elif "held" in forced and "held" not in realised:
                    action = "hold"
                elif ("stopped_substitution" in forced and "stopped_substitution" not in realised
                      and C.SUBSTITUTES.get(C.BY_KEY[prev.vals.product].generics[0])):  # only a lineage with a designed switch partner
                    action = "stop"
                elif "changed" in forced and "changed" not in realised:
                    action = "change"
                else:
                    action = ar.weighted(list(RANDOM_ACTIONS))
            else:
                action = "continue"
            if action == "omit":
                if k < 1:
                    action = "continue"
                else:
                    plan.omitted[lid] = k
                    plan.tags.add("silent_omission")
                    realised.add("silent_omission")
                    if "unobservable" in forced:
                        prev.mask_history_unobservable = True
                        plan.tags.add("unobservable")
                    del live[lid]
                    continue
            if action == "hold":
                pending_resume.add(lid)
                realised.add("held")
                plan.tags.add("held")
            if action == "change":
                realised.add("changed")
            v = prev.vals
            status = {"continue": Status.ACTIVE, "hold": Status.HELD, "stop": Status.STOPPED}.get(action)
            if action == "change":
                v, status = _changed(ar, v), Status.CHANGED
            it = Item(lineage=lid, action=action, status=status, vals=v, prev_vals=prev.vals)
            if action in ("stop", "hold"):
                it.has_rx = ar.chance(0.6)
            items.append(it)
            if action == "stop":
                plan.tags.add("stop")
                if "stopped_substitution" in forced and "substitution" not in plan.tags:
                    sub = C.SUBSTITUTES.get(C.BY_KEY[v.product].generics[0])
                    if sub:
                        lcount += 1
                        nlid = "L-%04d-%d" % (idx, lcount)
                        nv = _product_vals(ar.child("sub"), C.BY_KEY[sub])
                        nv = dataclasses.replace(nv, strength_idx=min(nv.strength_idx, len(C.BY_KEY[sub].strengths) - 1))
                        nit = Item(lineage=nlid, action="start", status=Status.STARTED, vals=nv, prev_vals=None, substitution_of=lid)
                        items.append(nit)
                        live[nlid] = nit
                        plan.tags.add("substitution")
                        realised.add("stopped_substitution")
            if action == "stop":
                del live[lid]
            else:
                live[lid] = it
        # --- new lineages
        n_new = 0
        if k == 0:
            n_new = rng.randint(1, 3)
        elif rng.chance(0.25):
            n_new = 1
        for j in range(n_new):
            nr = rng.child("new", k, j)
            taken = {live[i].vals.product for i in live}
            fu = (k == 0 and j == 0 and "unmapped_brand" in forced)
            fc = (k == 0 and j == 0 and "combination" in forced)
            fl = (k == 0 and j == 0 and "lasa_brand" in forced)
            prod = _pick_product(nr, taken, forced_combo=fc, brand_with_lookalike=fl)
            force_brand = None
            if fl:
                force_brand = next(b for b in prod.brands if b in C.LOOKALIKE_BRANDS)
            v = _product_vals(nr, prod, forced_unmapped=fu, force_brand=force_brand)
            if fu:
                plan.tags.add("unmapped_brand")
            if fc:
                plan.tags.add("combination")
            lcount += 1
            lid = "L-%04d-%d" % (idx, lcount)
            it = Item(lineage=lid, action="start", status=Status.STARTED, vals=v, prev_vals=None)
            if fu:
                plan.unmapped_lineages.add(lid)
            items.append(it)
            live[lid] = it
        # --- dictation-only report of past use
        if k >= 1 and (("historical_report" in forced and "historical_report" not in realised) or rng.chance(0.06)):
            hr = rng.child("hist", k)
            prod = _pick_product(hr, {live[i].vals.product for i in live})
            lcount += 1
            hv = _product_vals(hr, prod)
            items.append(Item(lineage="L-%04d-%d" % (idx, lcount), action="historical", status=Status.HISTORICAL, vals=hv, prev_vals=None, has_rx=False))
            plan.tags.add("historical_report")
            realised.add("historical_report")
        # --- designed discrepancy per item
        last = (k == n_enc - 1)
        scen_items = [it for it in items if it.action not in ("historical",)]
        for pos, it in enumerate(scen_items):
            sr = rng.child("scen", k, it.lineage)
            if it.action in ("stop", "hold"):
                sc = sr.weighted([("none", 85), ("injected_corruption", 15)])
            else:
                sc = sr.weighted(list(RANDOM_SCENARIOS))
            it.scenario = sc
        first = scen_items[0] if scen_items else None
        if first is not None:
            for tag, k_ok, scen in (("seeded_contradiction", last, "seeded_contradiction"), ("seeded_duplicate", k == 0, "seeded_duplicate"),
                                     ("seeded_ambiguity", last and k >= 1, "seeded_ambiguity"),
                                     ("injected_corruption", k == 0, "injected_corruption"), ("strength_x10", k == 0, "injected_corruption"),
                                     ("lasa_brand", k == 0, "injected_corruption"), ("mask_destroyed", k == 0, None)):
                if tag in forced and k_ok and tag not in realised:
                    cands = [it for it in scen_items if it.action in ("start", "continue", "change")]
                    if tag == "seeded_ambiguity":
                        cands = [it for it in cands if len(C.BY_KEY[it.vals.product].strengths) >= 2 and it.vals.name_mode != "unmapped"]
                    if tag in ("seeded_contradiction", "seeded_duplicate", "strength_x10", "lasa_brand"):
                        cands = [it for it in cands if it.vals.name_mode != "unmapped"]
                    if tag == "mask_destroyed":
                        cands = [it for it in cands if it.vals.name_mode != "unmapped"]
                    if not cands:
                        continue
                    target = cands[0]
                    if scen is not None:
                        target.scenario = scen
                    if tag == "strength_x10":
                        target.force["strength_op"] = "x10"
                    if tag == "lasa_brand":
                        target.force["identity_op"] = "lookalike_brand"
                    if tag == "mask_destroyed":
                        target.force["mask_dictation_strength"] = True
                    plan.tags.add(tag)
                    realised.add(tag)
        for it in items:
            if it.scenario == "seeded_ambiguity" and (k < 1 or it.action in ("stop", "hold", "historical") or len(C.BY_KEY[it.vals.product].strengths) < 2
                                                      or it.vals.name_mode == "unmapped"):
                it.scenario = "none"
            if it.scenario == "seeded_contradiction":
                # only at the patient's last encounter and only for start/continue: no later event then compares itself with a disputed value
                if (not last) or it.action not in ("start", "continue") or it.vals.name_mode == "unmapped":
                    it.scenario = "none"
                else:
                    cands = ["frequency"] + (["strength"] if len(C.BY_KEY[it.vals.product].strengths) > 1 else [])
                    it.disputed_field = rng.child("disp", k, it.lineage).choice(cands)
            if it.scenario != "none":
                it.has_rx = it.has_dict = True
            if it.scenario == "seeded_duplicate" and it.action == "historical":
                it.scenario = "none"
            if it.action == "change":
                it.has_rx = True  # the changed value is always written on a prescription line
            if it.action == "historical":
                it.has_rx, it.has_dict = False, True
        enc.items = items
        plan.encounters.append(enc)
    return plan

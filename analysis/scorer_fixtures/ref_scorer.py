"""Reference implementation of the matching and scoring rules of docs/stage0/02-evaluation-protocol.md (v0.2).

PURPOSE: to check that the written rules are unambiguous and that the fixtures in cases.py follow from them. It is NOT the
benchmark scorer, handles only the structures used in the fixtures, and has no connection to any model or data.

Data conventions (see cases.py):
  gold event:   {id, enc, ing: [(generic, value, unit)], fields: {f: value}, state: {f: clear|degraded|destroyed|absent},
                 disputed: {f: [values]}, unresolved: [f], unmapped: bool, unobservable: bool, loc: [a, b] | None}
  system event: {id, enc, ing: [(generic, value, unit)], fields: {f: (value, score)}, id_score, st_score,
                 abstain: [f], flag: [f], conflict: [f], loc: [a, b] | None}
Scored fields: identity, strength (derived from ing), and the SIMPLE fields below.
"""
import hashlib
import json
from collections import defaultdict

SIMPLE = ["formulation", "route", "dose_quantity", "frequency", "food_timing", "duration", "status"]
SCORED = ["identity", "strength"] + SIMPLE
PASS2_FIELDS = ["strength", "formulation", "dose_quantity", "frequency", "duration", "food_timing", "route"]
BASE = {"mcg": 1, "mg": 1000, "g": 1000000}


def norm_strength(ing):
    """Per-ingredient (generic, normalised value) sorted by generic; mass units by exact arithmetic, other units as is."""
    out = []
    for g, v, u in sorted(ing):
        if u in BASE:
            out.append((g, round(float(v) * BASE[u], 6), "mass"))
        else:
            out.append((g, round(float(v), 6), u))
    return tuple(out)


def freq_parts(f):
    """'BD' -> (2, None); '1-0-1' -> (2, '101'); returns (count, slots)."""
    if f is None:
        return None
    f = str(f)
    if f.replace("-", "").isdigit() and "-" in f:
        slots = f.replace("-", "")
        return (sum(int(c) for c in slots), slots)
    table = {"OD": 1, "BD": 2, "BID": 2, "TDS": 3, "TID": 3, "QID": 4}
    return (table[f], None) if f in table else (f, None)


def freq_relation(gold, pred):
    """Directional comparison of a predicted frequency with the gold (intended) frequency (protocol 4.8).
    'exact'   same count and same slots (or neither has slots)
    'coarser' same count, the prediction omits slots the gold states: everything it says is supported
    'finer'   same count, the prediction adds slots the gold does not state: unsupported detail
    'mismatch' different count, or different slots when both state slots
    """
    pg, pp = freq_parts(gold), freq_parts(pred)
    if pg[0] != pp[0]:
        return "mismatch"
    if pg[1] == pp[1]:
        return "exact"
    if pg[1] is not None and pp[1] is None:
        return "coarser"
    if pg[1] is None and pp[1] is not None:
        return "finer"
    return "mismatch"


def values_equal(field, a, b):
    """Symmetric compatibility, used only by the value-assisted sensitivity variant. a = system, b = gold."""
    if a is None or b is None:
        return a is b
    if field == "frequency":
        return freq_relation(b, a) in ("exact", "coarser", "finer")
    return a == b


def strength_vals(ing):
    """Sorted (value, unit class) ignoring generic ids, for comparing events whose identities differ (pass 2)."""
    return tuple(sorted((x[1], x[2]) for x in norm_strength(ing)))


def ing_set(ing):
    return frozenset(g for g, _, _ in ing)


def canon_hash(ev):
    d = {k: v for k, v in ev.items() if k not in ("id", "mention_ids")}
    return hashlib.sha256(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()


def rank_score(ev):
    """Event rank score: the MINIMUM score over the event's non-null fields (weakest link). Unlike a mean it is preserved by
    any monotone recalibration applied to every score of the system, so claim order cannot be changed by recalibration."""
    s = []
    if ev["ing"]:
        s.append(ev.get("id_score", 1.0))
        if any(v is not None for _, v, _ in ev["ing"]):
            s.append(ev.get("st_score", 1.0))
    for f, (val, sc) in ev["fields"].items():
        if val is not None:
            s.append(sc)
    return min(s) if s else 0.0


def iou(a, b):
    if a is None or b is None:
        return 0.0
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    inter = max(0.0, hi - lo)
    union = (a[1] - a[0]) + (b[1] - b[0]) - inter
    return inter / union if union > 0 else 0.0


def sys_value(ev, f):
    if f == "identity":
        return ing_set(ev["ing"]) if ev["ing"] else None
    if f == "strength":
        return norm_strength(ev["ing"]) if ev["ing"] and any(v is not None for _, v, _ in ev["ing"]) else None
    return ev["fields"].get(f, (None, 0.0))[0]


def sys_score(ev, f):
    if f == "identity":
        return ev.get("id_score", 1.0)
    if f == "strength":
        return ev.get("st_score", 1.0)
    return ev["fields"].get(f, (None, 0.0))[1]


def gold_value(g, f):
    if f == "identity":
        return ing_set(g["ing"])
    if f == "strength":
        return norm_strength(g["ing"])
    return g["fields"].get(f)


def accepted(ev, f, tau):
    v = sys_value(ev, f)
    if v is None or f in ev.get("abstain", []) or f in ev.get("flag", []) or f in ev.get("conflict", []):
        return False
    return sys_score(ev, f) >= tau


def agree_fields(ev, g, fields):
    n = 0
    for f in fields:
        if f == "strength":
            a = strength_vals(ev["ing"]) if ev["ing"] and any(v is not None for _, v, _ in ev["ing"]) else None
            b = strength_vals(g["ing"]) if g["ing"] and any(v is not None for _, v, _ in g["ing"]) else None
            n += int(a is not None and a == b)
            continue
        a, b = sys_value(ev, f), gold_value(g, f)
        if a is None or b is None:
            continue
        n += int(values_equal(f, a, b))
    return n


def match_va(gold, pred, use_pass2=True, strength_blind=False):
    """VALUE-ASSISTED matching (the v0.2 rules, protocol 4.10): sensitivity analysis only.
    Return (pairs [(pred_idx, gold_idx, kind)], value_assisted_count)."""
    pairs, used_g, used_p, va = [], set(), set(), 0
    groups = defaultdict(lambda: ([], []))
    for i, g in enumerate(gold):
        groups[(g["enc"], ing_set(g["ing"]))][1].append(i)
    for j, p in enumerate(pred):
        groups[(p["enc"], ing_set(p["ing"]))][0].append(j)
    for (enc, key), (ps, gs) in groups.items():
        if not gs or not ps:
            continue
        order = sorted(ps, key=lambda j: (-rank_score(pred[j]), canon_hash(pred[j])))
        if len(ps) == 1 and len(gs) == 1:
            pairs.append((ps[0], gs[0], "pass1"))
            used_p.add(ps[0]); used_g.add(gs[0])
            continue
        class_assisted = False
        for j in order:
            free = [i for i in gs if i not in used_g]
            if not free:
                break

            def key_of(i):
                loc = iou(pred[j].get("loc"), gold[i].get("loc"))
                sa = 0 if strength_blind else int(sys_value(pred[j], "strength") == gold_value(gold[i], "strength"))
                return (loc, sa, -i)
            best = max(free, key=key_of)
            ks = [key_of(i) for i in free]
            if len(free) > 1 and len({k[0] for k in ks}) == 1 and len({k[1] for k in ks}) > 1:
                class_assisted = True  # strength agreement decided this claim
            pairs.append((j, best, "pass1"))
            used_p.add(j); used_g.add(best)
        if class_assisted:
            va += len([1 for (pj, gi, kind) in pairs if kind == "pass1" and gi in gs])
    if use_pass2:
        left_p = [j for j in range(len(pred)) if j not in used_p]
        left_g = [i for i in range(len(gold)) if i not in used_g]
        for j in sorted(left_p, key=lambda j: (-rank_score(pred[j]), canon_hash(pred[j]))):
            cands = []
            for i in left_g:
                if i in used_g or gold[i]["enc"] != pred[j]["enc"]:
                    continue
                a_set, b_set = ing_set(pred[j]["ing"]), ing_set(gold[i]["ing"])
                if a_set < b_set or b_set < a_set:
                    continue  # nested sets: a combination split or merge is not an identity misread
                lo = iou(pred[j].get("loc"), gold[i].get("loc"))
                if pred[j].get("loc") is not None and gold[i].get("loc") is not None:
                    if lo >= 0.5:
                        cands.append(((lo, agree_fields(pred[j], gold[i], PASS2_FIELDS), -i), i, False))
                else:
                    ag = agree_fields(pred[j], gold[i], PASS2_FIELDS)
                    if ag >= 2 and not strength_blind:
                        cands.append(((0.0, ag, -i), i, True))
            if cands:
                _, i, assisted = max(cands)
                pairs.append((j, i, "pass2"))
                used_p.add(j); used_g.add(i)
                va += int(assisted)
    return pairs, va


ANCHOR = 0.5


def claim_order(pred, idxs):
    return sorted(idxs, key=lambda j: (-rank_score(pred[j]), canon_hash(pred[j])))


def match(gold, pred, use_pass2=True):
    """PRIMARY matching (protocol 4.3, 4.4, v0.3.2): ingredient set and evidence-locator anchors only.
    Returns (pairs, value_assisted_count (always 0), unanchored_count)."""
    pairs, used_g, used_p, unanchored = [], set(), set(), 0
    groups = defaultdict(lambda: ([], []))
    for i, g in enumerate(gold):
        groups[(g["enc"], ing_set(g["ing"]))][1].append(i)
    for j, p in enumerate(pred):
        groups[(p["enc"], ing_set(p["ing"]))][0].append(j)
    for (enc, key), (ps, gs) in groups.items():
        if not gs or not ps:
            continue
        for j in claim_order(pred, ps):
            free = [i for i in gs if i not in used_g]
            if not free:
                break
            if len(gs) == 1:  # only one gold event can be meant: no anchor needed
                best = free[0]
            else:
                ov = {i: iou(pred[j].get("loc"), gold[i].get("loc")) for i in free}
                ok = [i for i in free if ov[i] >= ANCHOR]
                if not ok:
                    unanchored += 1
                    continue
                best = max(ok, key=lambda i: (ov[i], -i))
            pairs.append((j, best, "pass1"))
            used_p.add(j); used_g.add(best)
    if use_pass2:
        left_p = [j for j in range(len(pred)) if j not in used_p]
        for j in claim_order(pred, left_p):
            cands = []
            for i in range(len(gold)):
                if i in used_g or gold[i]["enc"] != pred[j]["enc"]:
                    continue
                a_set, b_set = ing_set(pred[j]["ing"]), ing_set(gold[i]["ing"])
                if a_set < b_set or b_set < a_set:
                    continue
                lo = iou(pred[j].get("loc"), gold[i].get("loc"))
                if lo >= ANCHOR:
                    cands.append((lo, -i, i))
            if cands:
                i = max(cands)[2]
                pairs.append((j, i, "pass2"))
                used_p.add(j); used_g.add(i)
    return pairs, 0, unanchored


def score(gold, pred, tau=0.5, use_pass2=True, strict_evidence=False, strength_blind=False, matching="anchor"):
    if matching == "anchor":
        pairs, va, unanchored = match(gold, pred, use_pass2)
    else:
        pairs, va = match_va(gold, pred, use_pass2, strength_blind)
        unanchored = 0
    pm = {j: (i, kind) for j, i, kind in pairs}
    gm = {i: j for j, i, kind in pairs}
    res = dict(N_opp=0, A=0, I=0, A_opp=0, R=0, R_dispute=0, value_assisted=va, unanchored=unanchored, surplus=0, missed=0,
               outcomes={}, matches=sorted((pred[j]["id"], gold[i]["id"], kind) for j, i, kind in pairs),
               diag=defaultdict(int))
    # surplus predicted events
    for j, p in enumerate(pred):
        if j in pm:
            continue
        res["surplus"] += 1
        for f in SCORED:
            if sys_value(p, f) is not None and accepted(p, f, tau):
                res["A"] += 1
                res["I"] += 1
                res["outcomes"][(p["id"], f)] = "unsupported"
    # duplicates
    seen = defaultdict(int)
    for j, p in enumerate(pred):
        seen[(p["enc"], ing_set(p["ing"]))] += 1
    for (enc, key), n in seen.items():
        gcount = sum(1 for g in gold if g["enc"] == enc and ing_set(g["ing"]) == key)
        if gcount and n > gcount:
            res["diag"]["duplicate_unmerged"] += n - gcount
    # combination diagnostics
    for i, g in enumerate(gold):
        if len(g["ing"]) > 1 and i not in gm:
            parts = [p for p in pred if p["enc"] == g["enc"] and len(p["ing"]) == 1 and ing_set(p["ing"]) < ing_set(g["ing"])]
            if len(parts) >= 2:
                res["diag"]["split_combination"] += 1
    for j, p in enumerate(pred):
        if len(p["ing"]) > 1 and j not in pm:
            parts = [g for g in gold if g["enc"] == p["enc"] and len(g["ing"]) == 1 and ing_set(g["ing"]) < ing_set(p["ing"])]
            if len(parts) >= 2:
                res["diag"]["merged_combination"] += 1
    # gold events
    for i, g in enumerate(gold):
        p = pred[gm[i]] if i in gm else None
        kind = pm[gm[i]][1] if i in gm else None
        review_required_event = g.get("unmapped") or g.get("unobservable")
        id_ok = False
        if p is not None:
            if g.get("unmapped"):
                id_ok = False
            else:
                id_ok = sys_value(p, "identity") == gold_value(g, "identity")
        for f in SCORED:
            st = g["state"].get(f, "clear")
            if st == "absent":
                if p is not None and sys_value(p, f) is not None and accepted(p, f, tau):
                    res["A"] += 1; res["I"] += 1
                    res["outcomes"][(g["id"], f)] = "unsupported"
                continue
            res["N_opp"] += 1
            disputed = f in g.get("disputed", {}) or f in g.get("unresolved", []) or review_required_event or \
                (f == "identity" and g.get("unmapped"))
            has_out = p is not None and sys_value(p, f) is not None
            acc = has_out and accepted(p, f, tau)
            if disputed:
                if acc:
                    res["A"] += 1; res["I"] += 1; res["A_opp"] += 1
                    res["outcomes"][(g["id"], f)] = "accepted_disputed"
                else:
                    res["R"] += 1; res["R_dispute"] += 1
                    res["outcomes"][(g["id"], f)] = "routed_disputed"
                continue
            recoverable = st in ("clear", "degraded")
            if p is None or not has_out or (f in p.get("abstain", [])):
                out = "missed_extraction" if recoverable else "correct_abstention"
            elif not recoverable:
                out = "unsupported"
            else:
                if f == "strength":
                    same_id = sys_value(p, "identity") == gold_value(g, "identity")
                    ok = (sys_value(p, f) == gold_value(g, f)) if same_id else (strength_vals(p["ing"]) == strength_vals(g["ing"]))
                elif f == "identity":
                    ok = sys_value(p, f) == gold_value(g, f)
                elif f == "frequency":
                    rel = freq_relation(gold_value(g, f), sys_value(p, f))
                    ok = rel in ("exact", "coarser")
                    if rel == "coarser":
                        res["diag"]["frequency_coarser"] += 1
                else:
                    ok = values_equal(f, sys_value(p, f), gold_value(g, f))
                out = "correct" if ok else "misrecognised"
                if f == "frequency" and rel == "finer":
                    out = "unsupported"  # adds schedule detail the source does not state
                if ok and strict_evidence and not (p.get("loc") and g.get("loc") and iou(p["loc"], g["loc"]) >= 0.5):
                    out = "unsupported"  # strict variant: a correct but unlocated or unsupported field
            res["outcomes"][(g["id"], f)] = out
            if acc:
                res["A"] += 1; res["A_opp"] += 1
                bad = out in ("misrecognised", "unsupported") or (p is not None and not id_ok)
                res["I"] += int(bad)
            else:
                res["R"] += 1
    res["diag"] = dict(res["diag"])
    res["IAR"] = (res["I"] / res["A"]) if res["A"] else None
    res["review_rate"] = (res["R"] / res["N_opp"]) if res["N_opp"] else None
    return res


# ---------------- B1 agreement fraction (protocol 3.4) ----------------
def agreement_fraction(samples, det=None):
    """samples: five values; None = null, 'UNPARSEABLE' = unparseable (both count as the null value for agreement).
    Returns (kept_value, score, abstain)."""
    vals = [None if s in (None, "UNPARSEABLE") else s for s in samples]
    counts = defaultdict(int)
    for v in vals:
        counts[v] += 1
    top = max(counts.values())
    tied = [v for v, c in counts.items() if c == top]
    if len(tied) == 1:
        kept = tied[0]
    elif det in tied:
        kept = det
    else:
        kept = sorted((v for v in tied), key=lambda v: "" if v is None else str(v))[0] if tied else None
    return kept, top / len(samples), kept is None

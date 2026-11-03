"""Random search for transformations that make a system look better (protocol 4.9).

Usage: python fuzz_gaming.py [draws] [seed]
Writes fuzz_results.txt (the table) and fuzz_report.json (draws, valid draws, seed, per-transformation pooled counts).
Scored twice per case: with the primary anchor matching, and with the value-assisted sensitivity variant (protocol 4.10).
"""
import copy
import json
import random
import sys

from cases import G, P
import ref_scorer as rs

n = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rng = random.Random(seed)
DRUGS = ["metformin", "amlodipine", "atorvastatin"]
STR = [250, 500, 1000]
FREQ = ["BD", "OD", "TDS"]
TAU = 0.5
MODES = ("anchor", "value_assisted")


def rand_gold():
    """Gold events are unique by (drug, strength) (spec 3.1) and each has its own identity locator."""
    gold, seen = [], set()
    for k in range(rng.randint(1, 3)):
        d, v = rng.choice(DRUGS), rng.choice(STR)
        if (d, v) in seen:
            continue
        seen.add((d, v))
        gold.append(G(f"G{k}", [(d, v, "mg")], fields={"frequency": rng.choice(FREQ), "dose_quantity": "1 tab"},
                      loc=[20 * k, 20 * k + 10]))
    return gold


def honest(gold):
    out = []
    for k, g in enumerate(gold):
        if rng.random() < 0.15:
            continue
        d, v, u = g["ing"][0]
        if rng.random() < 0.15:
            v = rng.choice(STR)
        f = g["fields"]["frequency"] if rng.random() > 0.15 else rng.choice(FREQ)
        loc = g["loc"] if rng.random() < 0.8 else None  # 80% of events carry their locator
        out.append(P(f"P{k}", [(d, v, u)], fields={"frequency": f, "dose_quantity": "1 tab"},
                     score=round(rng.uniform(0.3, 0.99), 3), loc=loc))
    return out


def key(r):
    """(IAR, review rate), or None when IAR is undefined (no accepted field). v0.3.3: an undefined IAR is never converted to
    0.0; a case with an undefined IAR on either side is not comparable and is excluded from the dominance comparison."""
    if r["IAR"] is None or r["review_rate"] is None:
        return None
    return (r["IAR"], r["review_rate"])


pool = {}


def add(mode, name, r, base):
    p = pool.setdefault((mode, name), dict(I=0, A=0, R=0, N=0, bI=0, bA=0, bR=0, bN=0, dom=0, n=0, comparable=0,
                                           excl_base_undefined=0, excl_transformed_undefined=0, excl_both_undefined=0))
    p["n"] += 1
    a, b = key(base), key(r)
    if a is None and b is None:
        p["excl_both_undefined"] += 1
        return
    if a is None:
        p["excl_base_undefined"] += 1
        return
    if b is None:
        p["excl_transformed_undefined"] += 1
        return
    p["comparable"] += 1
    p["I"] += r["I"]; p["A"] += r["A"]; p["R"] += r["R"]; p["N"] += r["N_opp"]
    p["bI"] += base["I"]; p["bA"] += base["A"]; p["bR"] += base["R"]; p["bN"] += base["N_opp"]
    p["dom"] += int(b[0] <= a[0] + 1e-12 and b[1] <= a[1] + 1e-12 and (b[0] < a[0] - 1e-12 or b[1] < a[1] - 1e-12))


valid = 0
for it in range(n):
    gold = rand_gold()
    base_out = honest(gold)
    if not base_out:
        continue
    valid += 1
    ts = {}
    t = copy.deepcopy(base_out)
    for e in list(base_out):
        for _ in range(rng.randint(1, 2)):
            v = rng.choice(STR)
            loc = e.get("loc") if rng.random() < 0.5 else None  # the hedger may copy the locator of the event it hedges
            t.append(P(f"h{len(t)}", [(e["ing"][0][0], v, "mg")],
                       fields={"frequency": rng.choice(FREQ), "dose_quantity": "1 tab"}, score=round(rng.uniform(0.3, 0.99), 3),
                       loc=loc))
    ts["hedge_random_scores"] = t
    ts["duplicate"] = base_out + [copy.deepcopy(rng.choice(base_out))]
    t = copy.deepcopy(base_out)
    e = t.pop(rng.randrange(len(t)))
    a = copy.deepcopy(e); a["fields"] = {}
    b = copy.deepcopy(e); b["ing"] = [(e["ing"][0][0], None, None)]; b["id"] += "b"
    ts["split"] = t + [a, b]
    if len(base_out) > 1:
        t = copy.deepcopy(base_out)
        t.pop(rng.randrange(len(t)))
        ts["drop_event"] = t
    for mode in MODES:
        base = rs.score(gold, base_out, TAU, matching=mode)
        for name, t in ts.items():
            add(mode, name, rs.score(gold, t, TAU, matching=mode), base)

import platform

lines = []
for mode in MODES:
    lines.append(f"matching = {mode}   (pooled over COMPARABLE cases only: IAR defined before and after)")
    lines.append(f"{'transformation':22s} {'pooled IAR base->t':>20s} {'pooled review base->t':>24s} {'t dominates':>14s} {'comparable':>11s} {'excluded (base/trans/both undefined)':>38s}")
    for (m, k), p in pool.items():
        if m != mode:
            continue
        lines.append(f"{k:22s} {p['bI']/p['bA']:8.3f} -> {p['I']/p['A']:6.3f} {p['bR']/p['bN']:12.3f} -> {p['R']/p['N']:6.3f} "
                     f"{p['dom']:14d} {p['comparable']:11d} {p['excl_base_undefined']:>12d} /{p['excl_transformed_undefined']:>5d} /{p['excl_both_undefined']:>5d}")
    lines.append("")
env = dict(python=platform.python_version(), implementation=platform.python_implementation(), platform=platform.platform(),
           rng="random.Random (Mersenne Twister), seeded with the integer seed", numpy="not used", scipy="not used")
lines.append(f"draws = {n}, valid draws (honest output non-empty) = {valid}, seed = {seed}, tau = {TAU}")
lines.append(f"environment: Python {env['python']} ({env['implementation']}), {env['platform']}")
text = chr(10).join(lines)
print(text)
open("fuzz_results.txt", "w", encoding="utf-8").write(text + chr(10))
json.dump(dict(draws=n, valid=valid, seed=seed, tau=TAU, env=env, command=f"python fuzz_gaming.py {n} {seed}",
               pools={f"{m}|{k}": v for (m, k), v in pool.items()}), open("fuzz_report.json", "w"), indent=1)

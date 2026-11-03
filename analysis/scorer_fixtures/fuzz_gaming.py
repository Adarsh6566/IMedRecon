"""Random search for transformations that make a system look better (protocol 4.9). Usage: python fuzz_gaming.py [n] [seed]"""
import copy
import random
import sys

from cases import G, P
import ref_scorer as rs

n = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
DRUGS = ["metformin", "amlodipine", "atorvastatin"]
STR = [250, 500, 1000]
FREQ = ["BD", "OD", "TDS"]
TAU = 0.5


def rand_gold():
    """Gold events are unique by (drug, strength): two events with one canonical identity would be one event (spec 3.1)."""
    gold, seen = [], set()
    for k in range(rng.randint(1, 3)):
        d, v = rng.choice(DRUGS), rng.choice(STR)
        if (d, v) in seen:
            continue
        seen.add((d, v))
        gold.append(G(f"G{k}", [(d, v, "mg")], fields={"frequency": rng.choice(FREQ), "dose_quantity": "1 tab"}))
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
        out.append(P(f"P{k}", [(d, v, u)], fields={"frequency": f, "dose_quantity": "1 tab"}, score=round(rng.uniform(0.3, 0.99), 3)))
    return out


def key(r):
    return (r["IAR"] if r["IAR"] is not None else 0.0, r["review_rate"])


def worse_or_equal(base, t):
    """True unless the transformed output Pareto-dominates the base: IAR and review rate both no higher, one strictly lower."""
    a, b = key(base), key(t)
    dominates = b[0] <= a[0] + 1e-12 and b[1] <= a[1] + 1e-12 and (b[0] < a[0] - 1e-12 or b[1] < a[1] - 1e-12)
    return not dominates


pool = {}
def add(name, r, base):
    p = pool.setdefault(name, dict(I=0, A=0, R=0, N=0, bI=0, bA=0, bR=0, bN=0, dom=0, n=0))
    p["I"] += r["I"]; p["A"] += r["A"]; p["R"] += r["R"]; p["N"] += r["N_opp"]
    p["bI"] += base["I"]; p["bA"] += base["A"]; p["bR"] += base["R"]; p["bN"] += base["N_opp"]
    p["n"] += 1
    a, b = key(base), key(r)
    p["dom"] += int(b[0] <= a[0] + 1e-12 and b[1] <= a[1] + 1e-12 and (b[0] < a[0] - 1e-12 or b[1] < a[1] - 1e-12))


for it in range(n):
    gold = rand_gold()
    base_out = honest(gold)
    if not base_out:
        continue
    base = rs.score(gold, base_out, TAU)
    ts = {}
    t = copy.deepcopy(base_out)
    for e in list(base_out):
        for _ in range(rng.randint(1, 2)):
            v = rng.choice(STR)
            t.append(P(f"h{len(t)}", [(e["ing"][0][0], v, "mg")],
                       fields={"frequency": rng.choice(FREQ), "dose_quantity": "1 tab"}, score=round(rng.uniform(0.3, 0.99), 3)))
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
    for name, t in ts.items():
        add(name, rs.score(gold, t, TAU), base)

print(f"{'transformation':22s} {'pooled IAR base->t':>20s} {'pooled review base->t':>24s} {'runs where t dominates':>24s}")
for k, p in pool.items():
    print(f"{k:22s} {p['bI']/p['bA']:8.3f} -> {p['I']/p['A']:6.3f} {p['bR']/p['bN']:12.3f} -> {p['R']/p['N']:6.3f} {p['dom']:12d} of {p['n']}")

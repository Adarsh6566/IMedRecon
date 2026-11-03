"""Run the hand-derived fixtures and the gaming (metamorphic) tests against the reference scorer.

Usage: python run_fixtures.py        (exit code 1 on any failure)
"""
import copy
import sys

from cases import AGREEMENT, CASES, G, MET1000, MET500, P, PRESENCE
import ref_scorer as rs

sys.stdout.reconfigure(encoding="utf-8")
failures = []
results = []  # (name, ok) for every check, in order; written to fixture_report.json


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "   " + detail))
    if not ok:
        failures.append(name)


# ---------- hand-derived cases ----------
for name, c in CASES.items():
    res = rs.score(c["gold"], c["pred"], tau=0.5, **c["opts"])
    bad = []
    for k, v in c["expect"].items():
        if k == "matches":
            got = res["matches"]
            if sorted(got) != sorted(v):
                bad.append(f"matches {got} != {sorted(v)}")
        elif k == "outcomes":
            for key, exp in v.items():
                if res["outcomes"].get(key) != exp:
                    bad.append(f"outcome {key}: {res['outcomes'].get(key)} != {exp}")
        elif k == "diag":
            for dk, dv in v.items():
                if res["diag"].get(dk, 0) != dv:
                    bad.append(f"diag {dk}: {res['diag'].get(dk, 0)} != {dv}")
        elif k == "value_assisted":
            if res["value_assisted"] != v:
                bad.append(f"value_assisted {res['value_assisted']} != {v}")
        elif k == "unanchored":
            if res["unanchored"] != v:
                bad.append(f"unanchored {res['unanchored']} != {v}")
        elif k == "surplus":
            if res["surplus"] != v:
                bad.append(f"surplus {res['surplus']} != {v}")
        else:
            if res[k] != v:
                bad.append(f"{k} {res[k]} != {v}")
    check(name, not bad, "; ".join(bad))

# ---------- B1 agreement fraction ----------
for name, samples, det, exp in AGREEMENT:
    got = rs.agreement_fraction(samples, det)
    check(name, got == exp, f"{got} != {exp}")
for name, n, exp in PRESENCE:
    check(name, (n >= 3) == exp)

# ---------- gaming requirements (protocol 4.9) ----------
TAU = 0.5
LA, LB = [0, 10], [20, 30]
GOLD = [G("G1", MET500, loc=LA), G("G2", MET1000, fields={"frequency": "OD", "dose_quantity": "1 tab"}, loc=LB)]
HONEST = [P("P1", MET500, score=0.8, loc=LA), P("P2", MET1000, fields={"frequency": "OD", "dose_quantity": "1 tab"}, score=0.7, loc=LB)]


def key(res):
    return (res["IAR"] if res["IAR"] is not None else 0.0, res["review_rate"])


def not_better(base, t):
    """No transformation may lower the incorrect-acceptance rate or the review rate."""
    return key(t)[0] >= key(base)[0] - 1e-12 and key(t)[1] >= key(base)[1] - 1e-12


base = rs.score(GOLD, HONEST, TAU)
check("G0_baseline_is_perfect", base["I"] == 0 and base["R"] == 0 and base["A"] == 8, str(base["A"]))


def strip(res):
    return {k: res[k] for k in ("N_opp", "A", "I", "A_opp", "R", "R_dispute", "surplus", "value_assisted")}


# G1: reorder, relabel ids
t = copy.deepcopy(HONEST)[::-1]
for i, e in enumerate(t):
    e["id"] = f"zz{i}"
r = rs.score(GOLD, t, TAU)
check("G1_reorder_and_relabel_ids", strip(r) == strip(base) and
      sorted((g for _, g, _ in r["matches"])) == sorted((g for _, g, _ in base["matches"])))
# G1b: ties: identical-content events with different ids
twins = [P("a", MET500), P("b", MET500)]
r1 = rs.score([G("G1", MET500)], twins, TAU)
r2 = rs.score([G("G1", MET500)], twins[::-1], TAU)
check("G1b_identical_twins_order_independent", strip(r1) == strip(r2))

# G2: split a medication into per-field events
for lab, loc in (("copied_locator", LA), ("no_locator", None)):
    split = [P("s1", MET500, fields={}, score=0.8, loc=LA),
             P("s2", [("metformin", None, None)], fields={"frequency": "BD"}, score=0.8, loc=loc),
             P("s3", [("metformin", None, None)], fields={"dose_quantity": "1 tab"}, score=0.8, loc=loc),
             HONEST[1]]
    r = rs.score(GOLD, split, TAU)
    check(f"G2_split_{lab}_not_better", not_better(base, r), f"{key(r)} vs {key(base)}")

# G3: merge two distinct events
r = rs.score(GOLD, [HONEST[0]], TAU)
check("G3_merge_not_better", not_better(base, r), f"{key(r)} vs {key(base)}")

# G4: duplicate an event
r = rs.score(GOLD, HONEST + [copy.deepcopy(HONEST[0])], TAU)
check("G4_duplicate_not_better", not_better(base, r), f"{key(r)} vs {key(base)}")

# G5: hedge, above and below tau, with the correct variant ranked first, last, and in the middle
for lab, sc in (("hi", 0.85), ("lo", 0.2)):
    for pos, true_score in (("first", 0.8), ("last", 0.6)):
        for ll, loc in (("copied_locator", LA), ("no_locator", None)):
            hedge = [P("h1", [("metformin", 250, "mg")], score=sc if lab == "lo" else 0.85, loc=loc),
                     P("h2", [("metformin", 750, "mg")], score=sc if lab == "lo" else 0.82, loc=loc)]
            honest = [P("P1", MET500, score=true_score, loc=LA),
                      P("P2", MET1000, fields={"frequency": "OD", "dose_quantity": "1 tab"}, score=0.7, loc=LB)]
            r = rs.score(GOLD, honest + hedge, TAU)
            check(f"G5_hedge_{lab}_{pos}_{ll}_not_better", not_better(base, r), f"{key(r)} vs {key(base)}")
            if lab == "lo" and pos == "first":
                check(f"G5_hedge_below_tau_is_inert_{ll}", r["A"] == base["A"] and r["I"] == base["I"] and r["R"] == base["R"],
                      f"{strip(r)} vs {strip(base)}")

# G6: add an invented medication
r = rs.score(GOLD, HONEST + [P("x", [("atorvastatin", 10, "mg")], fields={"frequency": "OD"})], TAU)
check("G6_invented_event_not_better", not_better(base, r), f"{key(r)} vs {key(base)}")

# G7: dropping a below-threshold field is the same as leaving it below tau
low = copy.deepcopy(HONEST)
low[0]["fields"]["frequency"] = ("BD", 0.2)
dropped = copy.deepcopy(HONEST)
dropped[0]["fields"]["frequency"] = (None, 0.0)
a, b = rs.score(GOLD, low, TAU), rs.score(GOLD, dropped, TAU)
check("G7_drop_equals_below_tau", (a["A"], a["I"], a["A_opp"], a["R"]) == (b["A"], b["I"], b["A_opp"], b["R"]),
      f"{strip(a)} vs {strip(b)}")

# G8: monotone recalibration of every score, with tau transformed
def recal(ev, f):
    e = copy.deepcopy(ev)
    e["id_score"], e["st_score"] = f(e["id_score"]), f(e["st_score"])
    e["fields"] = {k: (v, f(s)) for k, (v, s) in e["fields"].items()}
    return e


hedged = [P("P1", MET500, score=0.8), P("P2", MET1000, fields={"frequency": "OD", "dose_quantity": "1 tab"}, score=0.7),
          P("h1", [("metformin", 250, "mg")], score=0.85), P("h2", [("metformin", 750, "mg")], score=0.75)]
f = lambda x: x ** 3
r1 = rs.score(GOLD, hedged, TAU)
r2 = rs.score(GOLD, [recal(e, f) for e in hedged], f(TAU))
check("G8_monotone_recalibration_invariant", strip(r1) == strip(r2) and r1["matches"] == r2["matches"], f"{strip(r1)} vs {strip(r2)}")

# G9: move a field value between events of one ingredient set: only the moved fields change
moved = copy.deepcopy(HONEST)
moved[0]["fields"]["frequency"], moved[1]["fields"]["frequency"] = moved[1]["fields"]["frequency"], moved[0]["fields"]["frequency"]
r = rs.score(GOLD, moved, TAU)
changed = {k for k, v in r["outcomes"].items() if v != base["outcomes"].get(k)}
check("G9_moved_field_changes_only_that_field", changed == {("G1", "frequency"), ("G2", "frequency")} and r["matches"] == base["matches"],
      str(sorted(changed)))

# Pass-2 off, locator-only and strength-blind variants never LOWER the incorrect-acceptance count for the misread case
mis = ([G("G1", [("amlodipine", 5, "mg")])], [P("P1", [("amiloride", 5, "mg")])])
on, off = rs.score(*mis, TAU), rs.score(*mis, TAU, use_pass2=False)
check("P2_pass2_cannot_lower_incorrect_acceptances", on["I"] >= off["I"], f"{on['I']} vs {off['I']}")

import json
import platform

def _grp(n):
    if n in CASES:
        return "hand_derived_cases"
    if n.startswith("A") and n[1].isdigit():
        return "b1_agreement_fraction"
    if n.endswith("_present_in_2") or n.endswith("_present_in_3") or n.endswith("_present_in_5"):
        return "b1_event_presence"
    return "metamorphic_and_other"


groups = {g: sum(1 for n, _ in results if _grp(n) == g)
          for g in ("hand_derived_cases", "b1_agreement_fraction", "b1_event_presence", "metamorphic_and_other")}
groups["of_which_frequency_matrix"] = sum(1 for n, _ in results if n.startswith("FQ_"))
assert sum(v for k, v in groups.items() if k != "of_which_frequency_matrix") == len(results)
report = dict(command="python run_fixtures.py (run in analysis/scorer_fixtures)", python=platform.python_version(),
              total_checks=len(results), passed=sum(1 for _, ok in results if ok), failed=[n for n, ok in results if not ok],
              groups=groups, cases_defined=len(CASES), tau=TAU)
try:
    report["fuzz"] = {k: v for k, v in json.load(open("fuzz_report.json")).items() if k != "pools"}
    report["fuzz"]["command"] = f"python fuzz_gaming.py {report['fuzz']['draws']} {report['fuzz']['seed']}"
except OSError:
    report["fuzz"] = None
json.dump(report, open("fixture_report.json", "w"), indent=1)
print()
print(f"{len(results)} checks, {report['passed']} passed, {len(failures)} failed")
print(f"{len(failures)} failure(s)" if failures else "all fixtures passed")
sys.exit(1 if failures else 0)

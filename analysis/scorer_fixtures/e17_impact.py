"""Stylised impact of missing locators under the primary anchor matching (input to the E17 decision note, docs/stage0/02c).

A PERFECT system (every value right, every score 0.9, tau 0.5) is scored on encounters of two kinds:
  distinct   : 2 gold events with different ingredient sets (no ambiguity in matching)
  ambiguous  : 2 gold events with the same ingredient set and different strengths (the class needs an anchor)
and a fraction q of its events carry no locator. The result shows only what the matching rules do to a flawless system; it is
NOT a forecast, because the real share of ambiguous encounters is a generator parameter that does not exist yet.

Usage: python e17_impact.py        (prints a table, writes e17_impact.json)
"""
import json

from cases import G, P
import ref_scorer as rs

FREQ_OD = {"frequency": "OD", "dose_quantity": "1 tab"}
L1, L2 = [0, 10], [20, 30]


def encounter(kind, with_loc):
    if kind == "distinct":
        gold = [G("G1", [("metformin", 500, "mg")], loc=L1), G("G2", [("amlodipine", 5, "mg")], fields=FREQ_OD, loc=L2)]
        pred = [P("P1", [("metformin", 500, "mg")], loc=L1 if with_loc else None),
                P("P2", [("amlodipine", 5, "mg")], fields=FREQ_OD, loc=L2 if with_loc else None)]
    else:
        gold = [G("G1", [("metformin", 500, "mg")], loc=L1), G("G2", [("metformin", 1000, "mg")], fields=FREQ_OD, loc=L2)]
        pred = [P("P1", [("metformin", 500, "mg")], loc=L1 if with_loc else None),
                P("P2", [("metformin", 1000, "mg")], fields=FREQ_OD, loc=L2 if with_loc else None)]
    return gold, pred


rows = []
for kind in ("distinct", "ambiguous"):
    for with_loc in (True, False):
        for mode in ("anchor", "value_assisted"):
            gold, pred = encounter(kind, with_loc)
            r = rs.score(gold, pred, 0.5, matching=mode)
            rows.append(dict(encounter=kind, locators=with_loc, matching=mode, N_opp=r["N_opp"], A=r["A"], I=r["I"], R=r["R"],
                             IAR=r["IAR"], review_rate=r["review_rate"], unanchored=r["unanchored"],
                             value_assisted=r["value_assisted"]))
for r in rows:
    print(r)
mix = []
for f in (0.05, 0.10, 0.25):
    a = [x for x in rows if x["encounter"] == "ambiguous" and not x["locators"] and x["matching"] == "anchor"][0]
    d = [x for x in rows if x["encounter"] == "distinct" and not x["locators"] and x["matching"] == "anchor"][0]
    A = f * a["A"] + (1 - f) * d["A"]
    mix.append(dict(share_ambiguous=f, IAR=(f * a["I"] + (1 - f) * d["I"]) / A,
                    review_rate=(f * a["R"] + (1 - f) * d["R"]) / (f * a["N_opp"] + (1 - f) * d["N_opp"])))
print(mix)
json.dump(dict(rows=rows, mix_no_locators_anchor_matching=mix), open("e17_impact.json", "w"), indent=1)

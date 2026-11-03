"""Exports the fixtures as language-neutral JSON (fixtures_export.json) and checks that the export is faithful.

The export contains inputs (gold, system output, tau, options) and the hand-derived expected results only. It contains no scorer
code, so an independent implementer can load it from any language. Fidelity check: the JSON is converted back to the reference
scorer's structures and every expectation is re-verified; the script exits with code 1 if the export and the fixtures disagree.

Usage: python export_fixtures.py
"""
import json
import sys

from cases import AGREEMENT, CASES, PRESENCE
import ref_scorer as rs

TAU = 0.5


def ing_out(ing):
    return [{"generic_id": g, "strength_value": v, "strength_unit": u} for g, v, u in ing]


def ing_in(ing):
    return [(x["generic_id"], x["strength_value"], x["strength_unit"]) for x in ing]


def gold_out(g):
    d = {"event_id": g["id"], "encounter_ref": g["enc"], "ingredients": ing_out(g["ing"]), "field_values": g["fields"],
         "evidence_state": g["state"], "identity_locator": g.get("loc")}
    if g.get("disputed"):
        d["disputed_values"] = g["disputed"]
    if g.get("unresolved"):
        d["unresolved_fields"] = g["unresolved"]
    for k in ("unmapped", "unobservable"):
        if g.get(k):
            d[k] = True
    return d


def pred_out(p):
    d = {"event_id": p["id"], "encounter_ref": p["enc"], "ingredients": ing_out(p["ing"]),
         "identity_score": p.get("id_score", 1.0), "strength_score": p.get("st_score", 1.0),
         "fields": {f: {"value": v, "score": s} for f, (v, s) in p["fields"].items()},
         "abstain_fields": p.get("abstain", []), "flag_review_fields": p.get("flag", []),
         "conflict": {"present": bool(p.get("conflict")), "fields": p.get("conflict", [])},
         "identity_locator": p.get("loc")}
    return d


def gold_in(d):
    g = dict(id=d["event_id"], enc=d["encounter_ref"], ing=ing_in(d["ingredients"]), fields=d["field_values"],
             state=d["evidence_state"], loc=d.get("identity_locator"))
    if "disputed_values" in d:
        g["disputed"] = d["disputed_values"]
    if "unresolved_fields" in d:
        g["unresolved"] = d["unresolved_fields"]
    for k in ("unmapped", "unobservable"):
        if d.get(k):
            g[k] = True
    return g


def pred_in(d):
    p = dict(id=d["event_id"], enc=d["encounter_ref"], ing=ing_in(d["ingredients"]), id_score=d["identity_score"],
             st_score=d["strength_score"], fields={f: (x["value"], x["score"]) for f, x in d["fields"].items()},
             loc=d.get("identity_locator"))
    if d["abstain_fields"]:
        p["abstain"] = d["abstain_fields"]
    if d["flag_review_fields"]:
        p["flag"] = d["flag_review_fields"]
    if d["conflict"]["present"]:
        p["conflict"] = d["conflict"]["fields"]
    return p


def expect_out(e):
    d = {k: v for k, v in e.items() if k not in ("matches", "outcomes", "diag")}
    if "matches" in e:
        d["matches"] = [{"pred": a, "gold": b, "pass": c.replace("pass", "")} for a, b, c in e["matches"]]
    if "outcomes" in e:
        d["field_outcomes"] = [{"gold_event": k[0], "field": k[1], "outcome": v} for k, v in e["outcomes"].items()]
    if "diag" in e:
        d["diagnostics"] = e["diag"]
    if "IAR" in e:
        d["IAR"] = "undefined"
    return d


export = dict(
    description="Hand-derived scorer fixtures, v0.3.3 behaviour. tau = 0.5. See docs/stage0/02d-scorer-contract.md.",
    conventions=dict(
        tau=TAU, accepted_iff="value non-null, not abstained, not flagged, not in conflict fields, and score >= tau",
        locator="[start, end] interval; overlap = intersection / union; an anchor needs overlap >= 0.5",
        counts="N_opp, A, I, A_opp, R, R_dispute; surplus and value_assisted and unanchored are diagnostics",
        matching_default="anchor (primary); 'value_assisted' is the sensitivity variant of protocol 4.10",
        strength_value_units="mg, mcg, g converted exactly to a base unit; other units compared as written"),
    cases=[], b1_agreement_fraction=[], b1_event_presence=[])
for name, c in CASES.items():
    opts = dict(c["opts"])
    export["cases"].append(dict(id=name, description=c["desc"], tau=TAU,
                                matching=opts.get("matching", "anchor"), pass2=opts.get("use_pass2", True),
                                strict_evidence=opts.get("strict_evidence", False),
                                gold=[gold_out(g) for g in c["gold"]], system_output=[pred_out(p) for p in c["pred"]],
                                expected=expect_out(c["expect"])))
for name, samples, det, exp in AGREEMENT:
    export["b1_agreement_fraction"].append(dict(id=name, samples=samples, deterministic_value=det, unparseable_marker="UNPARSEABLE",
                                                expected=dict(kept_value=exp[0], score=exp[1], abstain=exp[2])))
for name, n, emit in PRESENCE:
    export["b1_event_presence"].append(dict(id=name, samples_containing_event=n, of=5, emitted=emit))
json.dump(export, open("fixtures_export.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)

# ---- fidelity: reload the JSON, rebuild the structures, re-verify the expectations with the reference scorer
data = json.load(open("fixtures_export.json", encoding="utf-8"))
bad = []
for c in data["cases"]:
    gold = [gold_in(g) for g in c["gold"]]
    pred = [pred_in(p) for p in c["system_output"]]
    r = rs.score(gold, pred, c["tau"], use_pass2=c["pass2"], strict_evidence=c["strict_evidence"], matching=c["matching"])
    e = c["expected"]
    for k in ("N_opp", "A", "I", "A_opp", "R", "R_dispute", "surplus", "value_assisted", "unanchored"):
        if k in e and r[k] != e[k]:
            bad.append((c["id"], k, r[k], e[k]))
    if "matches" in e and sorted((m["pred"], m["gold"], "pass" + m["pass"]) for m in e["matches"]) != sorted(r["matches"]):
        bad.append((c["id"], "matches"))
    for o in e.get("field_outcomes", []):
        if r["outcomes"].get((o["gold_event"], o["field"])) != o["outcome"]:
            bad.append((c["id"], "outcome", o))
    if e.get("IAR") == "undefined" and r["IAR"] is not None:
        bad.append((c["id"], "IAR"))
for a in data["b1_agreement_fraction"]:
    got = rs.agreement_fraction(a["samples"], a["deterministic_value"])
    if got != (a["expected"]["kept_value"], a["expected"]["score"], a["expected"]["abstain"]):
        bad.append((a["id"], got))
print(f"exported {len(data['cases'])} cases, {len(data['b1_agreement_fraction'])} agreement cases, "
      f"{len(data['b1_event_presence'])} presence cases; fidelity failures: {len(bad)}")
for b in bad:
    print("  ", b)
sys.exit(1 if bad else 0)

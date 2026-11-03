"""v0.3.5: what the exported fixtures actually exercise (read-only scan of fixtures_export.json).
Usage: python trace_coverage_v035.py  -> prints the coverage facts used by the traceability matrix; writes trace_coverage_v035.json"""
import json
from collections import defaultdict

d = json.load(open("fixtures_export.json", encoding="utf-8"))
cov = defaultdict(set)
for c in d["cases"]:
    cid = c["id"]
    e = c["expected"]
    for o in e.get("field_outcomes", []):
        cov["outcome_asserted:" + o["outcome"]].add(cid)
    for g in c["gold"]:
        for k in ("disputed_values", "unresolved_fields", "unmapped", "unobservable"):
            if g.get(k):
                cov["gold_flag:" + k].add(cid)
        for f, s in g["evidence_state"].items():
            cov["evidence_state:" + s].add(cid)
        if g.get("identity_locator"):
            cov["gold_has_locator"].add(cid)
        for i in g["ingredients"]:
            cov["unit:" + str(i["strength_unit"])].add(cid)
        cov["encounter_ref:" + g["encounter_ref"]].add(cid)
        cov["gold_fields:" + ",".join(sorted(g["field_values"]))].add(cid)
    for p in c["system_output"]:
        cov["encounter_ref_pred:" + p["encounter_ref"]].add(cid)
        if p["abstain_fields"]:
            cov["pred_abstain"].add(cid)
        if p["flag_review_fields"]:
            cov["pred_flag_review"].add(cid)
        if p["conflict"]["present"]:
            cov["pred_conflict_present"].add(cid)
        if p["identity_locator"]:
            cov["pred_has_locator"].add(cid)
        for f, x in p["fields"].items():
            cov["pred_field:" + f].add(cid)
            cov["freq_value:" + str(x["value"])].add(cid) if f == "frequency" else None
        for s in (p["identity_score"], p["strength_score"], *[x["score"] for x in p["fields"].values()]):
            if s == c["tau"]:
                cov["score_equals_tau"].add(cid)
        for i in p["ingredients"]:
            cov["unit:" + str(i["strength_unit"])].add(cid)
    cov["matching:" + c["matching"]].add(cid)
    cov["pass2:" + str(c["pass2"])].add(cid)
    cov["strict:" + str(c["strict_evidence"])].add(cid)
    cov["n_gold:%d" % len(c["gold"])].add(cid)
    for k, v in e.items():
        if k in ("surplus", "unanchored", "value_assisted"):
            cov["asserts_" + k].add(cid)
    if "diagnostics" in e:
        for k in e["diagnostics"]:
            cov["asserts_diag:" + k].add(cid)
    # locator geometry: all fixtures use one 1-D interval per event
    for x in (*c["gold"], *c["system_output"]):
        loc = x.get("identity_locator")
        if loc is not None:
            cov["locator_shape:1-D interval[%d]" % len(loc)].add(cid)
cov["cases_total"] = {str(len(d["cases"]))}
out = {k: sorted(v) for k, v in sorted(cov.items())}
json.dump(out, open("trace_coverage_v035.json", "w", encoding="utf-8"), indent=1)
for k, v in out.items():
    print(f"{k:42s} {len(v):3d}  {', '.join(v[:6])}{' ...' if len(v) > 6 else ''}")

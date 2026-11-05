"""Before / after comparison for a parser change: the extraction audit (same corpus, same scorer) and the end-to-end conditions re-scored from the SAME stored engine outputs.
Nothing is re-recognised, so any difference is due to the extraction code. SYNTHETIC - not evidence of clinical or real-world performance."""
from __future__ import annotations

import json
from collections import Counter

from . import SYNTHETIC_LABEL

OUTCOMES = ("correct", "correct_partial_drop", "silent_drop", "wrong_value", "flagged", "resolved")


def _rows(audit_doc: dict) -> dict:
    return {(r["id"], i): (r, a) for r in audit_doc["results"] for i, a in enumerate(r["attributes"])}


def audit_delta(before: dict, after: dict) -> dict:
    b, a = before["summary"], after["summary"]
    rb, ra = _rows(before), _rows(after)
    changed = []
    for key in sorted(rb):
        (pb, ab), (pa, aa) = rb[key], ra[key]
        if ab["outcome"] != aa["outcome"]:
            changed.append({"probe": key[0], "category": pb["category"], "text": pb["text"], "field": ab["field"], "surface": ab["surface"], "before": ab["outcome"], "after": aa["outcome"],
                            "stated_before": ab["stated"], "stated_after": aa["stated"], "unaccounted_before": ab["unaccounted_words"], "unaccounted_after": aa["unaccounted_words"]})
    def row(s):
        o = Counter(s["outcomes"])
        return {"attributes": s["attributes"], "silent_drops": s["silent_drops"], "silent_drop": o["silent_drop"], "correct_partial_drop": o["correct_partial_drop"], "wrong_value": o["wrong_value"],
                "flagged": o["flagged"], "resolved": o["resolved"], "correct": o["correct"], "spurious_statements": s["statements"]["spurious"], "missing_statements": s["statements"]["missing"],
                "silent_drop_rate": s["silent_drop_rate"], "probes_with_a_silent_drop": s["probes_with_a_silent_drop"]}
    return {"label": SYNTHETIC_LABEL, "before": row(b), "after": row(a), "changed_attributes": changed}


def conditions_delta(before: dict, after: dict) -> list:
    out = []
    for k in before:
        tb, ta = before[k]["field_totals"], after[k]["field_totals"]
        g = tb["gold"]
        r = {"condition": k.split(" (")[0], "gold_fields": g, "extra_before": tb["extra"], "extra_after": ta["extra"]}
        for f in ("correct", "wrong", "missed_flagged", "missed_silent", "no_statement"):
            r[f + "_before"], r[f + "_after"] = tb[f] / g, ta[f] / g
        r["e3_unchanged"] = before[k]["e3"] == after[k]["e3"]
        out.append(r)
    return out


def tables(ad: dict, cd: list) -> str:
    b, a = ad["before"], ad["after"]
    L = ["> **%s**" % SYNTHETIC_LABEL, "", "### Extraction audit `imr-extraction-audit` 1.0.0, before and after (same 66 probes, 160 attributes, same scorer)", "",
         "| measure | before | after |", "|---|---|---|"]
    for lab, key in (("silent drops (silent_drop + correct_partial_drop)", "silent_drops"), ("  of which silent_drop", "silent_drop"), ("  of which correct_partial_drop", "correct_partial_drop"),
                     ("wrong values", "wrong_value"), ("spurious statements", "spurious_statements"), ("missing statements", "missing_statements"), ("flagged (explicit, conservative)", "flagged"),
                     ("resolved (allowed value stated)", "resolved"), ("correct", "correct"), ("probes with a silent drop", "probes_with_a_silent_drop")):
        L.append("| %s | %s | %s |" % (lab, b[key], a[key]))
    L.append("| silent-drop rate | %.2f%% | %.2f%% |" % (100 * b["silent_drop_rate"], 100 * a["silent_drop_rate"]))
    L += ["", "Attributes whose outcome changed:", "", "| probe | text | field | before | after |", "|---|---|---|---|---|"]
    for c in ad["changed_attributes"]:
        L.append("| %s | %s | %s (%s) | %s | %s |" % (c["probe"], c["text"], c["field"], c["surface"], c["before"], c["after"]))
    L += ["", "### End-to-end conditions re-scored from the same stored engine outputs (share of %d gold fields)" % cd[0]["gold_fields"], "",
          "| condition | correct before -> after | wrong | missed, flagged | missed, SILENT | no statement for the line | extra statements | E3 unchanged |", "|---|---|---|---|---|---|---|---|"]
    for r in cd:
        p = lambda f: "%.1f%% -> %.1f%%" % (100 * r[f + "_before"], 100 * r[f + "_after"])
        L.append("| %s | %s | %s | %s | %s | %s | %d -> %d | %s |" % (r["condition"], p("correct"), p("wrong"), p("missed_flagged"), p("missed_silent"), p("no_statement"), r["extra_before"], r["extra_after"], r["e3_unchanged"]))
    return "\n".join(L) + "\n"


def run(before_audit: str, after_audit: str, before_results: str, after_conditions: str) -> tuple:
    load = lambda p: json.load(open(p, encoding="utf-8"))
    ad = audit_delta(load(before_audit), load(after_audit))
    cd = conditions_delta(load(before_results)["conditions"], load(after_conditions)["conditions"])
    return {"audit": ad, "conditions": cd}, tables(ad, cd)

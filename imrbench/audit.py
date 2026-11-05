"""Extraction audit corpus runner and scorer.

Each probe is authored text with an explicit expectation per attribute (what the text states). The current extraction code is run on it exactly as the pipeline runs it (with the
IMR-DrugLex known-name anchor). Every attribute ends in one outcome:
  correct               stated with the right value, every word of the phrase accounted for
  correct_partial_drop  stated with the right value but some words of the phrase are not accounted for (a silent loss, counted as such)
  wrong_value           stated with a wrong value (a misread), or a value that must never be stated
  flagged               not stated, and the words are accounted for (unresolved item, unparsed residual, or an excluded statement) - the conservative behaviour
  resolved              a value the corpus allows but does not require
  silent_drop           not stated and the words are not accounted for anywhere
Token accounting: a word of the phrase is accounted for if it lies inside a stated field, inside an unresolved item, is listed as unparsed residual, lies in an excluded statement,
or is an ignorable function word. "Zero silent drops" is the acceptance target on THIS versioned corpus only; it says nothing about unseen text.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter

from imedrecon.ingest.adapters.static import text_unit_with_geometry
from imedrecon.ingest.druglex import DrugLex
from imedrecon.ingest.parse import ExtractionConfig, extract_statements

from . import AUDIT_ID, AUDIT_VERSION, SYNTHETIC_LABEL

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "extraction_audit_v1.json")
IGNORABLE = {"and", "the", "of", "a", "an", "to", "is", "are", "was", "were", "be", "on", "in", "at", "with", "by", "or"}
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'./-]*")


def load(path: str = DATA) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def field_json(field: str, fv):
    """A stated field in the same JSON shape as the corpus expectations."""
    v = fv.value
    if field == "strength":
        nums, unit = v
        return [*[float(n) for n in nums], unit]
    if field == "dose_quantity":
        return [float(v.value), v.unit]
    if field == "frequency":
        return {"tpd": v.times_per_day, "prn": bool(v.prn)}
    if field == "duration":
        return ["ongoing"] if v.ongoing else [float(v.value), v.unit]
    if field == "status":
        return getattr(v, "value", v)
    return str(v)


def _matches(field: str, got, want) -> bool:
    if field == "frequency":
        return all(got.get(k) == want[k] for k in want)
    if field in ("strength", "dose_quantity", "duration"):
        return len(got) == len(want) and all((a == b) if isinstance(a, str) or isinstance(b, str) else abs(float(a) - float(b)) < 1e-9 for a, b in zip(got, want))
    return str(got).lower() == str(want).lower()


def _spans(stmt, text: str) -> tuple:
    """(consumed spans, unresolved spans, residual words) of one statement."""
    cons = [(fv.start, fv.end) for fv in stmt.fields.values()]
    unres = []
    for u in stmt.unresolved:
        if u.start is not None and u.end is not None:
            unres.append((u.start, u.end))
        elif u.raw:
            i = text.find(u.raw)
            if i >= 0:
                unres.append((i, i + len(u.raw)))
    resid = set()
    for fl in stmt.flags:
        if fl.startswith("unparsed_residual:"):
            resid |= {w.lower() for w in fl.split(":", 1)[1].split(",")}
    if stmt.excluded_reason:
        unres.append((stmt.start, stmt.end))
    return cons, unres, resid


def accounted(surface_span: tuple, text: str, stmts: list) -> tuple:
    """(fully accounted?, unaccounted words) for the words in text[a:b] given the statements that may account for them."""
    a, b = surface_span
    cons, unres, resid = [], [], set()
    for s in stmts:
        c, u, r = _spans(s, text)
        cons += c
        unres += u
        resid |= r
    missing = []
    for m in WORD.finditer(text, a, b):
        raw = m.group()
        w = raw.lower().strip("./-'")
        if w in IGNORABLE or not w:
            continue
        end = m.start() + len(raw.rstrip("./-'"))                # trailing punctuation is not part of the word
        if any(x <= m.start() and end <= y for x, y in cons + unres) or w in resid:
            continue
        missing.append(raw)
    return not missing, missing


def run_probe(probe: dict, cfg: ExtractionConfig, extractor=extract_statements) -> dict:
    text = probe["text"]
    stmts = extractor(text_unit_with_geometry("AUDIT", 0, text, "document"), cfg)
    live = [s for s in stmts if not s.excluded_reason]
    names = sorted(s.fields["identity"].value.lower() for s in live)
    want = sorted(probe["statements"])
    got_c, want_c = Counter(names), Counter(want)
    st_missing = sum((want_c - got_c).values())
    st_spurious = sum((got_c - want_c).values())
    rows = []
    for at in probe["attributes"]:
        i = text.find(at["surface"])
        span = (i, i + len(at["surface"])) if i >= 0 else (0, 0)
        target = [s for s in live if s.fields["identity"].value.lower() == at.get("name", "")]
        if target and len(target) > 1:
            target = sorted(target, key=lambda s: abs(s.start - span[0]))[:1]
        scope = target if target else stmts
        fv = target[0].fields.get(at["field"]) if target else None
        stated = field_json(at["field"], fv) if fv is not None else None
        full, missing = accounted(span, text, scope)
        kind = at["kind"]
        if kind == "value":
            if stated is None:
                out = "flagged" if full else "silent_drop"
            elif _matches(at["field"], stated, at["value"]):
                out = "correct" if full else "correct_partial_drop"
            else:
                out = "wrong_value"
        elif kind == "flag":
            forbid = at.get("forbid")
            if stated is not None:
                bad = forbid == "any" or (isinstance(forbid, list) and any(_matches(at["field"], stated, f) for f in forbid))
                out = "wrong_value" if bad else "resolved"
            else:
                out = "flagged" if full else "silent_drop"
        else:                                       # absent: no statement may state this field from these words
            if any((fvv := s.fields.get(at["field"])) is not None and fvv.start < span[1] and fvv.end > span[0] for s in live):
                out = "wrong_value"
            else:
                out = "flagged" if full else "silent_drop"
        rows.append({"name": at.get("name"), "field": at["field"], "surface": at["surface"], "kind": kind, "outcome": out, "stated": stated, "unaccounted_words": missing})
    hedged_ok = None
    if probe["category"] == "hedge":
        hedged_ok = any(s.hedged for s in stmts)
    return {"id": probe["id"], "category": probe["category"], "text": text, "statements_expected": want, "statements_found": names, "statements_missing": st_missing,
            "statements_spurious": st_spurious, "hedge_flag_present": hedged_ok, "attributes": rows}


def run(audit: dict | None = None) -> dict:
    audit = audit or load()
    cfg = ExtractionConfig(known_name=DrugLex.load().knows)
    results = [run_probe(p, cfg) for p in audit["probes"]]
    attrs = [(r, a) for r in results for a in r["attributes"]]
    c = Counter(a["outcome"] for _, a in attrs)
    n = sum(c.values())
    by_cat = {}
    for r in results:
        d = by_cat.setdefault(r["category"], Counter())
        for a in r["attributes"]:
            d[a["outcome"]] += 1
    silent = c["silent_drop"] + c["correct_partial_drop"]
    by_field = {}
    for _, a in attrs:
        d = by_field.setdefault(a["field"], Counter())
        d["attributes"] += 1
        d[a["outcome"]] += 1
        d["kind_" + a["kind"]] += 1
    field_table = {}
    for f, d in sorted(by_field.items()):
        nv = d["kind_value"]
        correct = d["correct"] + d["correct_partial_drop"]
        stated_value = correct + sum(1 for _, a in attrs if a["field"] == f and a["kind"] == "value" and a["outcome"] == "wrong_value")
        wrong_v = stated_value - correct
        field_table[f] = {"attributes": d["attributes"], "value_attributes": nv, "correct": correct, "wrong_value_on_value": wrong_v,
                          "wrong_value_on_flag_or_absent": d["wrong_value"] - wrong_v, "flagged": d["flagged"], "resolved": d["resolved"], "silent_drops": d["silent_drop"] + d["correct_partial_drop"],
                          "precision_of_stated_values": None if stated_value == 0 else correct / stated_value, "recall_of_value_attributes": None if nv == 0 else correct / nv}
    neg = [r for r in results if r["category"] in ("negation", "allergy") and not r["statements_expected"]]
    neg_ok = [r for r in neg if not r["statements_found"]]
    temporal_cats = ("past_reference", "duration_abbrev", "duration_forms")
    tc = Counter(a["outcome"] for r in results if r["category"] in temporal_cats for a in r["attributes"])
    kinds = Counter(a["kind"] for _, a in attrs)
    summary = {"label": SYNTHETIC_LABEL, "audit_id": AUDIT_ID, "audit_version": AUDIT_VERSION, "probes": len(results), "attributes": n,
               "denominator": {"attributes": n, "by_kind": dict(kinds), "probes": len(results),
                               "rule": "every authored attribute expectation of every probe counts once; probes with no attributes (pure exclusion probes) add no attribute to the denominator"},
               "outcomes": dict(c), "silent_drop_rate": silent / n if n else None, "silent_drops": silent,
               "silent_drop_breakdown": {"silent_drop": c["silent_drop"], "correct_partial_drop": c["correct_partial_drop"]},
               "probes_with_a_silent_drop": sum(1 for r in results if any(a["outcome"] in ("silent_drop", "correct_partial_drop") for a in r["attributes"])),
               "wrong_value_rate": c["wrong_value"] / n if n else None,
               "statements": {"missing": sum(r["statements_missing"] for r in results), "spurious": sum(r["statements_spurious"] for r in results)},
               "negation": {"probes_expecting_no_prescribed_statement": len(neg), "correctly_produced_none": len(neg_ok), "recall": None if not neg else len(neg_ok) / len(neg)},
               "temporality": {"categories": list(temporal_cats), "attributes": sum(tc.values()), "outcomes": dict(tc),
                               "wrong_value_rate": None if not sum(tc.values()) else tc["wrong_value"] / sum(tc.values())},
               "hedge_flag_missing": sum(1 for r in results if r["hedge_flag_present"] is False),
               "by_field": field_table, "by_category": {k: dict(v) for k, v in sorted(by_cat.items())}}
    return {"summary": summary, "results": results}

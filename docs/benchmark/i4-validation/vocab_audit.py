"""Audit of the per-case prompt vocabulary of the Day 7b validation: where do the prompt names come from, and could a real worker have had them when it transcribed the dictation?

For every dictation source (encounter e of a patient) it finds the medication names the UNCHANGED parser extracts from the patient's NON-dictation sources (prescription text, history rows) and
classifies each dictated name (the gold name is used ONLY to count coverage, never to build a list) by where it first occurs:
  same_encounter  - in a non-dictation source of the same encounter
  earlier_only    - only in earlier encounters
  later_only      - only in later encounters (a worker that transcribes the dictation before those documents exist could not have used it)
  nowhere         - in no other source of the patient

usage: PYTHONPATH="src;." python docs/benchmark/i4-validation/vocab_audit.py [--json OUT]
Synthetic benchmark data only. The non-dictation sources are the clean benchmark text, standing in for OCR output.
"""
import argparse
import collections
import json
import sys

sys.path[:0] = ["src", "."]
from imrbench import evaluate as E                      # noqa: E402
from imrbench.corpus import DEFAULT_SEED               # noqa: E402,F401
from imedrecon.ingest import parse                     # noqa: E402
from imedrecon.pilot.generate import generate_pilot    # noqa: E402


def names_of_source(src):
    out = set()
    for u in src.units:
        for st in parse.extract_statements(u):
            fv = st.fields.get("identity")
            if fv is not None and isinstance(fv.value, str):
                for part in fv.value.replace("+", " ").replace("/", " ").split():
                    if len(part) >= 4 and part.lower() not in ("tablet", "capsule", "tab", "cap"):
                        out.add(part.lower().strip(".,"))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--corpus-plan", default="imrbench/corpus/imr-mm-bench-1.0.0.plan.json")
    a = ap.parse_args(argv)
    plan = json.load(open(a.corpus_plan, encoding="utf-8"))
    ds = generate_pilot(plan["seed"], plan["n_patients"])
    gold = collections.defaultdict(list)                  # (patient, encounter) -> dictated name surfaces (measurement only)
    for it in plan["audios"]:
        if it["profile"] == "A0":
            for ln in it["lines"]:
                if ln.get("name_surface"):
                    gold[(it["patient_id"], it["encounter_id"])].append(ln["name_surface"].lower())
    cats = collections.Counter()
    used_kinds = collections.Counter()
    sizes = []
    for p in ds.patients:
        view = E.system_view(p, "rendered_text")
        enc_order = [e[0] for e in sorted(view["encounters"], key=lambda e: e[2])]
        per_enc = collections.defaultdict(set)
        for enc in E.build_inputs(view, "rendered_text", {}):
            for s in enc.sources:
                if s.modality == "speech":                  # the dictation itself is never read
                    continue
                used_kinds[s.modality] += 1
                per_enc[enc.encounter_id] |= names_of_source(s)
        allnames = set().union(*per_enc.values()) if per_enc else set()
        sizes.append(len(allnames))
        for k, eid in enumerate(enc_order):
            for nm in gold.get((p.patient_id, eid), []):
                parts = nm.split("-")
                def has(names):
                    return nm in names or any(x in names for x in parts if len(x) >= 4)
                if has(per_enc.get(eid, set())):
                    cats["same_encounter"] += 1
                elif any(has(per_enc.get(e, set())) for e in enc_order[:k]):
                    cats["earlier_only"] += 1
                elif any(has(per_enc.get(e, set())) for e in enc_order[k + 1:]):
                    cats["later_only"] += 1
                else:
                    cats["nowhere"] += 1
    total = sum(cats.values())
    res = {"dictated_name_occurrences": total, "coverage": dict(cats), "sources_read_by_modality": dict(used_kinds), "dictation_sources_read": 0,
           "vocabulary_sizes_per_patient": sizes}
    res["coverage_pct"] = {k: round(100.0 * v / total, 1) for k, v in cats.items()}
    print(json.dumps(res, indent=1, sort_keys=True))
    if a.json:
        json.dump(res, open(a.json, "w", encoding="utf-8", newline="\n"), indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

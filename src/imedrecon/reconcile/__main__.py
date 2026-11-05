"""python -m imedrecon.reconcile demo [--out DIR]   ingest synthetic document + dictation + history inputs with the real engines, then reconcile
python -m imedrecon.reconcile pilot [--seed N] [--patients N]   reconcile the E1 pilot's recognised text and score it (no OCR / ASR)"""
import argparse
import json
import os
import sys

from ..schema import to_jsonable


def _short(refs) -> str:
    return "; ".join("%s [%s %s %s]" % (r.value, r.role, r.source_id.split("-")[-1], r.evidence_state) for r in refs)


def format_reconciliation(rec, record=None, detail: bool = False) -> str:
    L = ["patient %s: %d medication findings, %d lineage steps, %d pair findings, %d cases" % (rec.patient_id, len(rec.medications), len(rec.steps), len(rec.pairs), len(rec.cases))]
    by_enc = {}
    for m in rec.medications:
        by_enc.setdefault(m.encounter_id, []).append(m)
    for enc, meds in by_enc.items():
        L.append("encounter %s" % enc)
        for m in meds:
            head = "  %-24s status=%-10s sources=%d%s" % (m.identity, m.status, len(m.sources), ("  [" + ",".join(m.flags) + "]") if m.flags else "")
            L.append(head)
            for f, ff in m.fields.items():
                if ff.outcome.value in ("missing",) or (ff.outcome.value == "single_source" and not ff.missing_from and f not in ("strength", "frequency")):
                    continue
                L.append("      %-14s %-22s %s%s%s" % (f, ff.outcome.value + (" (weak)" if ff.weak else ""), _short(ff.values) if ff.values else "", ("  <- " + ff.reason) if ff.reason and ff.outcome.value not in ("agreement", "single_source") else "",
                                                  ("  [WARNING possible_recognition_error: %s]" % "; ".join(ff.warning_detail)) if ff.warnings else ""))
    if rec.steps:
        L.append("across encounters")
        for s in rec.steps:
            ch = ["%s:%s%s" % (c.field, c.outcome, "[possible_recognition_error]" if c.warnings else "") for c in s.changes if c.outcome not in ("unchanged", "not_comparable")]
            L.append("  %-26s %s -> %s  %s (supported=%s) status:%s  %s" % (s.lineage_id, s.earlier_encounter, s.later_encounter, s.transition_kind, s.transition_supported, s.status_outcome, ", ".join(ch)))
    L.append("pair relations: %s" % rec.summary["pairs"])
    L.append("cases (conflicts and unresolved items are reported, never settled):")
    shown = [c for c in rec.cases if detail or not c.routine]
    for c in shown:
        L.append("  %-16s %-26s %s %s  %s%s" % (c.category, c.kind, c.encounter_id, c.subject_id, c.detail, ("  [" + ",".join(c.warnings) + "]") if c.warnings else ""))
    hidden = len(rec.cases) - len(shown)
    if hidden:
        L.append("  (+ %d routine 'missing' cases hidden: a source omits formulation, food timing, route, dose or duration that another source states; all are in reconciliation.json, or use --detail)" % hidden)
    return chr(10).join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m imedrecon.reconcile")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo")
    d.add_argument("--out", default="artifacts/reconcile_demo")
    d.add_argument("--whisper-model", default="small")
    d.add_argument("--detail", action="store_true", help="also list routine missing-field cases (they are always in reconciliation.json)")
    p = sub.add_parser("pilot")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--patients", type=int, default=20)
    a = ap.parse_args(argv)
    if a.cmd == "pilot":
        from .pilot import report
        print(report(a.seed, a.patients))
        return 0
    from ..ingest.demo import make_demo_inputs, run_manifest
    from ..ingest.druglex import DrugLex
    from .engine import reconcile
    manifest = make_demo_inputs(a.out)
    with open(os.path.join(a.out, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    out = run_manifest(manifest, a.out, a.whisper_model, DrugLex.load())
    rec = reconcile(out["result"].record, out["timeline"])
    with open(os.path.join(a.out, "reconciliation.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(to_jsonable(rec), sort_keys=True, ensure_ascii=False, indent=1) + chr(10))
    print(format_reconciliation(rec, out["result"].record, a.detail))
    print(chr(10) + "files written to %s: reconciliation.json (+ patient_record.json, ingest_report.json, timeline.json and the synthetic inputs)" % a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

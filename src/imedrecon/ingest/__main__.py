"""python -m imedrecon.ingest demo [--out DIR]          synthetic end-to-end demonstration with the real OCR / ASR adapters
python -m imedrecon.ingest run MANIFEST.json --out DIR  ingest your own files (see README, Ingestion, for the manifest)
python -m imedrecon.ingest pilot [--seed N] [--patients N]  ingest the E1 pilot's recognised text and score the result with E3 (no OCR / ASR)"""
import argparse
import json
import sys

from .demo import make_demo_inputs, run_manifest, summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m imedrecon.ingest")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo")
    d.add_argument("--out", default="artifacts/ingest_demo")
    d.add_argument("--whisper-model", default="small")
    r = sub.add_parser("run")
    r.add_argument("manifest")
    r.add_argument("--out", default="artifacts/ingest_run")
    r.add_argument("--whisper-model", default="small")
    r.add_argument("--lexicon", default=None, help="JSON {written name: [generic ids]}; without it every identity stays UNMAPPED")
    p = sub.add_parser("pilot")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--patients", type=int, default=20)
    a = ap.parse_args(argv)
    if a.cmd == "demo":
        manifest = make_demo_inputs(a.out)
        with open(a.out + "/manifest.json", "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=1)
        out = run_manifest(manifest, a.out, a.whisper_model)
        print(summary(out["result"], out["timeline"]))
        print("\nfiles written to %s: patient_record.json, ingest_report.json, timeline.json (+ the synthetic inputs and manifest.json)" % a.out)
        return 0
    if a.cmd == "run":
        from .to_schema import Lexicon
        with open(a.manifest, encoding="utf-8") as fh:
            manifest = json.load(fh)
        out = run_manifest(manifest, a.out, a.whisper_model, Lexicon.from_json(a.lexicon) if a.lexicon else None)
        print(summary(out["result"], out["timeline"]))
        return 0
    from .pilot_bridge import pilot_report
    print(pilot_report(a.seed, a.patients))
    return 0


if __name__ == "__main__":
    sys.exit(main())

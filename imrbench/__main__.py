"""python -m imrbench <command>

  plan      [--seed N --patients N] [--check]   print the machine-independent corpus plan hash (and compare it with the committed plan)
  build     --out DIR [--seed N --patients N]   render the images and audio and write DIR/manifest.json
  audit     [--json FILE]                       run the extraction audit corpus on the current parser
  evaluate  --corpus DIR --out DIR              run the current pipeline on the built corpus, write DIR/results.json
  tables    --results FILE                      print the baseline tables as markdown
  compare   --a RUN --b RUN [--out FILE]        reproducibility comparison of two runs on the same manifest
  reanalyse --corpus DIR --run RUN              recompute the end-to-end conditions from a stored run (no engines) and compare with its results
  rescore   --corpus DIR --run RUN --out FILE   score a stored run's recognition outputs with the CURRENT parser (no engines); for before/after parser comparisons
  delta     --before-audit F --after-audit F --before-results F --after-conditions F [--out FILE]   parser before/after tables
  isolation [--out FILE]                        evidence that gold labels are not reachable from prediction code

All outputs are SYNTHETIC and labelled as such."""
import argparse
import json
import os
import sys

from . import SYNTHETIC_LABEL
from .corpus import DEFAULT_PATIENTS, DEFAULT_SEED, build, plan

COMMITTED_PLAN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus", "imr-mm-bench-1.0.0.plan.json")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m imrbench", description=SYNTHETIC_LABEL)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p.add_argument("--patients", type=int, default=DEFAULT_PATIENTS)
    p.add_argument("--check", action="store_true")
    p.add_argument("--write", action="store_true", help="write the plan JSON to the committed location")
    b = sub.add_parser("build")
    b.add_argument("--out", required=True)
    b.add_argument("--seed", type=int, default=DEFAULT_SEED)
    b.add_argument("--patients", type=int, default=DEFAULT_PATIENTS)
    a = sub.add_parser("audit")
    a.add_argument("--json")
    e = sub.add_parser("evaluate")
    e.add_argument("--corpus", required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--whisper-model", default="small")
    e.add_argument("--no-conditions", action="store_true")
    t = sub.add_parser("tables")
    t.add_argument("--results", required=True)
    c = sub.add_parser("compare")
    c.add_argument("--a", required=True)
    c.add_argument("--b", required=True)
    c.add_argument("--out")
    r = sub.add_parser("reanalyse")
    r.add_argument("--corpus", required=True)
    r.add_argument("--run", required=True)
    q = sub.add_parser("rescore")
    q.add_argument("--corpus", required=True)
    q.add_argument("--run", required=True)
    q.add_argument("--out", required=True)
    d = sub.add_parser("delta")
    for name in ("before-audit", "after-audit", "before-results", "after-conditions"):
        d.add_argument("--" + name, required=True)
    d.add_argument("--out")
    i = sub.add_parser("isolation")
    i.add_argument("--out")
    n = ap.parse_args(argv)
    if n.cmd == "plan":
        core = plan(n.seed, n.patients)
        print("%s %s  gold_hash=%s  images=%d audios=%d controls=%d" % (core["corpus_id"], core["corpus_version"], core["gold_hash"], len(core["images"]), len(core["audios"]), len(core["controls"])))
        if n.write:
            os.makedirs(os.path.dirname(COMMITTED_PLAN), exist_ok=True)
            with open(COMMITTED_PLAN, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(core, fh, sort_keys=True, ensure_ascii=False, indent=1)
                fh.write("\n")
            print("written", COMMITTED_PLAN)
        if n.check:
            with open(COMMITTED_PLAN, encoding="utf-8") as fh:
                committed = json.load(fh)
            same = committed["gold_hash"] == core["gold_hash"]
            print("matches the committed plan" if same else "DIFFERS from the committed plan")
            return 0 if same else 1
        return 0
    if n.cmd == "build":
        m = build(n.out, n.seed, n.patients)
        print("built %d images, %d audio clips, %d controls into %s (gold_hash %s, render_hash %s)" % (len(m["plan"]["images"]), len(m["plan"]["audios"]), len(m["plan"]["controls"]), n.out,
                                                                                                         m["plan"]["gold_hash"][:12], m["render_hash"][:12]))
        return 0
    if n.cmd == "audit":
        from .audit import run
        r = run()
        if n.json:
            with open(n.json, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(r, fh, sort_keys=True, ensure_ascii=False, indent=1)
                fh.write("\n")
        s = r["summary"]
        print(SYNTHETIC_LABEL)
        print("probes %d, attributes %d: %s" % (s["probes"], s["attributes"], s["outcomes"]))
        print("silent drops %d (%.1f%% of attributes); wrong values %d; spurious statements %d, missing statements %d" % (s["silent_drops"], 100 * s["silent_drop_rate"], s["outcomes"].get("wrong_value", 0),
                                                                                                                         s["statements"]["spurious"], s["statements"]["missing"]))
        return 0
    if n.cmd == "evaluate":
        from .audit import run as run_audit
        from .evaluate import Run, load_manifest
        man = load_manifest(n.corpus)
        os.makedirs(n.out, exist_ok=True)
        res = Run(n.corpus, man, n.whisper_model, n.out).evaluate(with_conditions=not n.no_conditions)
        import hashlib
        with open(os.path.join(n.corpus, "manifest.json"), "rb") as fh:
            mhash = hashlib.sha256(fh.read()).hexdigest()
        res["corpus"] = {"id": man["plan"]["corpus_id"], "version": man["plan"]["corpus_version"], "gold_hash": man["plan"]["gold_hash"], "render_hash": man["render_hash"], "seed": man["plan"]["seed"],
                         "manifest_file_sha256": mhash, "pilot_dataset_hash": man["plan"]["pilot_dataset_hash"],
                         "n_patients": man["plan"]["n_patients"], "images": len(man["plan"]["images"]), "audios": len(man["plan"]["audios"]), "totals": man["plan"]["totals"],
                         "not_rendered": man["plan"]["not_rendered"], "environment": man["environment"]}
        audit_run = run_audit()
        res["audit"] = audit_run["summary"]
        with open(os.path.join(n.out, "audit_results.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(audit_run, fh, sort_keys=True, ensure_ascii=False, indent=1)
            fh.write("\n")
        with open(os.path.join(n.out, "results.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(res, fh, sort_keys=True, ensure_ascii=False, indent=1)
            fh.write("\n")
        print("results written to %s" % os.path.join(n.out, "results.json"))
        return 0
    if n.cmd == "compare":
        from .reproduce import compare_runs
        out = compare_runs(n.a, n.b)
        text = json.dumps(out, sort_keys=True, ensure_ascii=False, indent=1)
        if n.out:
            with open(n.out, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text + "\n")
        print("manifest hashes identical: %s | recognition files byte-different: %d | prediction hashes identical: %s | metrics identical (excluding wall time): %s" % (
            all(out["same_manifest_hashes"].values()), len(out["recognition_files"]["byte_different"]), out["prediction_hashes_identical"], out["metrics_identical"]))
        for d in out["metric_differences_excluding_volatile"][:20]:
            print("  diff", d)
        return 0 if out["metrics_identical"] and out["prediction_hashes_identical"] else 1
    if n.cmd == "reanalyse":
        from .evaluate import Run, load_manifest
        from .reproduce import verify_reanalysis
        man = load_manifest(n.corpus)
        with open(os.path.join(n.run, "results.json"), encoding="utf-8") as fh:
            res = json.load(fh)
        out = verify_reanalysis(Run(n.corpus, man, "small", None), n.run, res)
        print("re-analysis from stored recognition outputs identical to the recorded conditions: %s (%d conditions)" % (out["identical"], out["conditions"]))
        for d in out["differences"]:
            print("  diff", d)
        return 0 if out["identical"] else 1
    if n.cmd == "rescore":
        from .evaluate import Run, load_manifest
        out = Run(n.corpus, load_manifest(n.corpus), "small", None).reanalyse(n.run)
        out["label"] = SYNTHETIC_LABEL
        out["source_run"] = n.run
        with open(n.out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(out, fh, sort_keys=True, ensure_ascii=False, indent=1)
            fh.write("\n")
        print("written", n.out)
        return 0
    if n.cmd == "delta":
        from .delta import run as delta_run
        out, md = delta_run(n.before_audit, n.after_audit, n.before_results, n.after_conditions)
        if n.out:
            with open(n.out, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(out, fh, sort_keys=True, ensure_ascii=False, indent=1)
                fh.write("\n")
        sys.stdout.reconfigure(encoding="utf-8")
        print(md)
        return 0
    if n.cmd == "isolation":
        from .isolation import evidence
        ev = evidence()
        text = json.dumps(ev, sort_keys=True, indent=1)
        if n.out:
            with open(n.out, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text + "\n")
        ok = not ev["static"]["violations"] and not ev["dynamic"]["outside_allowed"] and all(v["identical"] for v in ev["poison"].values())
        print("static violations: %s | attributes read by system_view: %s | poisoned-gold predictions identical: %s" % (ev["static"]["violations"] or "none", ev["dynamic"]["attributes_read"],
                                                                                                                       {k: v["identical"] for k, v in ev["poison"].items()}))
        return 0 if ok else 1
    if n.cmd == "tables":
        from .report import tables
        with open(n.results, encoding="utf-8") as fh:
            res = json.load(fh)
        print(tables(res))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

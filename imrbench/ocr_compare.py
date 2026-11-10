"""OCR engine comparison on the I-1 printed-prescription images (196 images: 49 sources x profiles P0-P3). SYNTHETIC; read-only consumer of the frozen scoring code.

    python -m imrbench.ocr_compare run     --engine tesseract|rapidocr [--psm 6 --scale 1] --out DIR [--profiles P0 P1] [--limit N] [--no-conditions]
    python -m imrbench.ocr_compare windows --out DIR                      # re-score the stored I-1 Windows OCR output with the same code (no engine is run)
    python -m imrbench.ocr_compare report  --runs DIR DIR ... [--out FILE.md]

The images are the committed `imr-mm-bench-1.0.0.images.zip` (bit-identical to the I-1 renders; every file is checked against the baseline manifest's SHA-256). Scoring reuses
`imrbench.evaluate` unchanged (`ocr_item_metrics`, `summarize_ocr`, `run_condition`): CER, line exact, digit sequences, drug names, document outcomes, and the extraction conditions through the
CURRENT parser (so the stored Windows output and the new engines are scored by the same code). Added here: speed, memory, locator quality (are the reported boxes where the line really is),
and a word-level confidence reliability check.

All numbers are synthetic-benchmark numbers; see `docs/benchmark/I-3_linux_ocr_report.md` for what they do and do not say.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import sys
import tempfile
import time
import zipfile
from collections import defaultdict

from imedrecon.ingest.contract import AdapterError, RecognizedSource
from imedrecon.ingest.druglex import DrugLex
from imedrecon.pilot.generate import generate_pilot

from . import SYNTHETIC_LABEL, metrics as M
from .evaluate import dump, load_recognized, ocr_item_metrics, run_condition, summarize_ocr, tokens_of

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE_DIR = os.path.join(HERE, "baselines", "imr-mm-bench-1.0.0")
IMAGES_ZIP = os.path.join(HERE, "corpus", "imr-mm-bench-1.0.0.images.zip")
CLEAR_THRESHOLD = 0.85            # the pipeline's own ExtractionConfig.clear_threshold: below it (or unknown) evidence is DEGRADED


def load_baseline_manifest() -> dict:
    with open(os.path.join(BASELINE_DIR, "manifest.json"), encoding="utf-8") as fh:
        return json.load(fh)


def unpack_images(zip_path: str, manifest: dict, dest: str) -> None:
    """Extract the committed images and verify every one against the baseline manifest."""
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(dest)
    for it in manifest["plan"]["images"]:
        r = manifest["renders"][it["id"]]
        with open(os.path.join(dest, r["file"]), "rb") as fh:
            if hashlib.sha256(fh.read()).hexdigest() != r["sha256"]:
                raise SystemExit("image %s differs from the I-1 baseline render" % it["id"])


def peak_rss_mb() -> dict:
    try:
        import resource
    except ImportError:
        return {"self": None, "children": None}
    scale = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0
    return {"self": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale, 1), "children": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / scale, 1)}


def hardware() -> dict:
    cpu = None
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as fh:
            cpu = next((l.split(":", 1)[1].strip() for l in fh if l.lower().startswith("model name")), None)
    except OSError:
        pass
    mem = None
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            mem = round(int(fh.readline().split()[1]) / 1048576.0, 1)
    except (OSError, ValueError, IndexError):
        pass
    return {"platform": platform.platform(), "python": sys.version.split()[0], "cpu": cpu, "cpus": os.cpu_count(), "memory_gb": mem}


def make_reader(engine: str, psm: int, scale: float, clean: bool = False, deskew: bool = False):
    if engine == "tesseract":
        from .candidates.tesseract import TesseractReader
        return TesseractReader(psm=psm, scale=scale, clean=clean, deskew=deskew)
    if engine == "production":                                   # the adapter that ships (imedrecon.ingest.adapters.tesseract_ocr), not a candidate
        from imedrecon.ingest.adapters.tesseract_ocr import TesseractOcrReader
        reader = TesseractOcrReader(psm=psm, clean=clean, deskew=deskew)
        reader.config = "production-" + reader.config
        return reader
    if engine == "rapidocr":
        from .candidates.rapidocr import RapidOcrReader
        return RapidOcrReader(scale=scale, clean=clean, deskew=deskew)
    raise SystemExit("unknown engine %r" % engine)


# ------------------------------------------------------------------ running

def run_reader(reader, plan: dict, manifest: dict, img_dir: str, profiles=None, limit=None, save_dir=None) -> dict:
    recognized, failures, timings = {}, {}, []
    rss0 = peak_rss_mb()
    items = [it for it in plan["images"] if not profiles or it["profile"] in profiles]
    if limit:
        items = items[:limit]
    for it in items:
        path = os.path.join(img_dir, manifest["renders"][it["id"]]["file"])
        t = time.perf_counter()
        try:
            rs = reader.read(path, it["source_id"])
        except AdapterError as exc:
            failures[it["id"]] = str(exc)
            rs = RecognizedSource(it["source_id"], "document", path, "", getattr(reader, "name", "?"), None, [], False, {}, ["engine failure: %s" % exc])
        timings.append({"id": it["id"], "profile": it["profile"], "seconds": time.perf_counter() - t})
        if len(timings) % 20 == 0:
            print("  %d images, %.1f s so far" % (len(timings), sum(x["seconds"] for x in timings)), file=sys.stderr, flush=True)
        rs.source_id = it["source_id"]
        recognized[it["id"]] = rs
        if save_dir:
            os.makedirs(os.path.join(save_dir, "recognized"), exist_ok=True)
            with open(os.path.join(save_dir, "recognized", it["id"] + ".json"), "w", encoding="utf-8", newline="\n") as fh:
                json.dump(dump(rs), fh, sort_keys=True, ensure_ascii=False)
    return {"recognized": recognized, "failures": failures, "timings": timings, "rss_before": rss0, "rss_after": peak_rss_mb()}


def speed_summary(timings: list) -> dict:
    s = [t["seconds"] for t in timings]
    if not s:
        return {}
    warm = s[1:] or s
    by = defaultdict(list)
    for t in timings:
        by[t["profile"]].append(t["seconds"])
    return {"images": len(s), "first_image_seconds": round(s[0], 3), "mean_seconds": round(statistics.mean(warm), 3), "median_seconds": round(statistics.median(warm), 3),
            "p95_seconds": round(sorted(warm)[min(len(warm) - 1, int(0.95 * len(warm)))], 3), "total_seconds": round(sum(s), 2),
            "mean_seconds_by_profile": {k: round(statistics.mean(v), 3) for k, v in sorted(by.items())}}


# ------------------------------------------------------------------ scoring

def locator_quality(plan: dict, manifest: dict, recognized: dict) -> dict:
    """For every gold line: the union of the boxes of the words assigned to it versus the line's true (degradation-transformed) box. Reports box coverage by the true box's centre and IoU."""
    ious, covered, total, misplaced, words = [], 0, 0, 0, 0
    for it in plan["images"]:
        if it["id"] not in recognized:
            continue
        boxes = [b["bbox"] for b in manifest["renders"][it["id"]]["boxes"]]
        per = [[] for _ in boxes]
        for text, loc, conf, _ in tokens_of(recognized[it["id"]]):
            words += 1
            c = M.center(loc.bbox)
            hit = [i for i, b in enumerate(boxes) if M.inside(c, b, pad=0.45 * b[3])]
            if hit:
                per[min(hit, key=lambda i: abs(c[1] - (boxes[i][1] + boxes[i][3] / 2.0)))].append(loc.bbox)
            else:
                misplaced += 1
        for ln, b, toks in zip(it["lines"], boxes, per):
            if ln["role"] != "gold":
                continue
            total += 1
            if not toks:
                continue
            x0, y0 = min(t[0] for t in toks), min(t[1] for t in toks)
            x1, y1 = max(t[0] + t[2] for t in toks), max(t[1] + t[3] for t in toks)
            covered += 1
            ious.append(M.iou([x0, y0, x1 - x0, y1 - y0], b))
    return {"gold_lines": total, "lines_with_a_located_word": covered, "mean_iou_of_line_union": round(statistics.mean(ious), 4) if ious else None,
            "median_iou_of_line_union": round(statistics.median(ious), 4) if ious else None, "words": words, "words_outside_every_gold_line": misplaced,
            "share_words_outside_every_gold_line": M.rate(misplaced, words)}


def confidence_reliability(plan: dict, manifest: dict, recognized: dict) -> dict:
    """Is the engine's word confidence informative? A recognised word counts as correct if it occurs (case-folded, punctuation stripped) among the words of the gold line it falls in.
    Reported against the pipeline's own clear threshold: how many words are CLEAR, and how many of the CLEAR words are wrong (confidently wrong) versus the below-threshold words."""
    def norm(w):
        return "".join(ch for ch in w.casefold() if ch.isalnum() or ch in ".%/-")
    clear = {"n": 0, "wrong": 0}
    unsure = {"n": 0, "wrong": 0}
    unknown = {"n": 0, "wrong": 0}
    confs, correct = [], []
    for it in plan["images"]:
        if it["id"] not in recognized:
            continue
        boxes = [b["bbox"] for b in manifest["renders"][it["id"]]["boxes"]]
        gold_words = [set(norm(w) for w in ln["text"].split()) for ln in it["lines"]]
        for text, loc, conf, _ in tokens_of(recognized[it["id"]]):
            c = M.center(loc.bbox)
            hit = [i for i, b in enumerate(boxes) if M.inside(c, b, pad=0.45 * b[3]) and it["lines"][i]["role"] == "gold"]
            if not hit:
                continue
            i = min(hit, key=lambda k: abs(c[1] - (boxes[k][1] + boxes[k][3] / 2.0)))
            ok = norm(text) in gold_words[i]
            bucket = unknown if conf is None else (clear if conf >= CLEAR_THRESHOLD else unsure)
            bucket["n"] += 1
            bucket["wrong"] += 0 if ok else 1
            if conf is not None:
                confs.append(conf)
                correct.append(1 if ok else 0)
    total = clear["n"] + unsure["n"] + unknown["n"]
    return {"words_scored": total, "threshold": CLEAR_THRESHOLD,
            "clear": dict(clear, share=M.rate(clear["n"], total), wrong_rate=M.rate(clear["wrong"], clear["n"])),
            "below_threshold": dict(unsure, share=M.rate(unsure["n"], total), wrong_rate=M.rate(unsure["wrong"], unsure["n"])),
            "no_confidence": dict(unknown, share=M.rate(unknown["n"], total), wrong_rate=M.rate(unknown["wrong"], unknown["n"])),
            "ece": M.ece(confs, correct)[0] if confs else None, "reliability_table": M.ece(confs, correct)[1] if confs else []}


def image_conditions(plan: dict, manifest: dict, recognized: dict) -> dict:
    """The I-1 end-to-end image conditions through the CURRENT parser: engine-read printed prescriptions replace the text of that source, everything else is clean text."""
    ds = generate_pilot(plan["seed"], plan["n_patients"])
    lex = DrugLex.load()
    geo, by = defaultdict(dict), defaultdict(dict)
    for it in plan["images"]:
        if it["id"] in recognized:
            geo[it["profile"]][it["source_id"]] = [(b["bbox"], ln.get("mention_id")) for ln, b in zip(it["lines"], manifest["renders"][it["id"]]["boxes"])]
            by[it["profile"]][it["source_id"]] = recognized[it["id"]]
    out = {"TXT-clean": run_condition("TXT-clean", ds, "rendered_text", {}, {}, {}, lex)}
    for prof in plan["image_profiles"]:
        if by[prof]:
            rec = dict(by[prof])
            out["IMG-" + prof] = run_condition("IMG-" + prof, ds, "rendered_text", rec, {sid: "ocr" for sid in rec}, geo[prof], lex)
    return out


def condition_row(c: dict) -> dict:
    t, e = c["field_totals"], c["e3"]
    g = t["gold"] or 1
    return {"gold_fields": t["gold"], "correct": round(t["correct"] / g, 4), "wrong": round(t["wrong"] / g, 4), "missed_flagged": round(t["missed_flagged"] / g, 4),
            "missed_silent": round(t["missed_silent"] / g, 4), "no_statement": round(t["no_statement"] / g, 4), "extra": t["extra"], "spurious_statements": c["stats"].get("spurious_statements", 0),
            "all_fields_f1": (c.get("field_totals_prf") or {}).get("f1"), "event_pair_f1": e["event_pairs_f1"], "relationship_f1": e["relationships_f1"],
            "per_field_f1": {f: v.get("f1") for f, v in c["field_prf"].items()}}


def score(plan: dict, manifest: dict, recognized: dict, failures: dict, with_conditions: bool = True) -> dict:
    by_prof = defaultdict(list)
    for it in plan["images"]:
        if it["id"] in recognized:
            by_prof[it["profile"]].append(ocr_item_metrics(it, manifest["renders"][it["id"]], recognized[it["id"]], it["id"] in failures))
    out = {"ocr": {p: summarize_ocr(items) for p, items in sorted(by_prof.items())}, "locator_quality": locator_quality(plan, manifest, recognized),
           "confidence_reliability": confidence_reliability(plan, manifest, recognized), "failures": failures}
    if with_conditions:
        out["conditions"] = {k: condition_row(v) for k, v in image_conditions(plan, manifest, recognized).items()}
    return out


# ------------------------------------------------------------------ report

def _p(x):
    return "-" if x is None else "%.1f%%" % (100 * x)


def markdown(runs: list) -> str:
    L = ["# OCR engine comparison (SYNTHETIC benchmark; see the report for scope)", "", SYNTHETIC_LABEL, ""]
    for r in runs:
        L.append("* **%s** - %s; hardware: %s" % (r["label"], r["engine_version"], r["hardware"].get("cpu") or r["hardware"]["platform"]))
    L += ["", "## Recognition quality by profile", "", "| engine | profile | CER | line exact | digit sequences exact | drug name exact | docs perfect/good/degraded/severe/empty/failed | severe-failure rate | words without confidence |", "|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        for prof, s in r["score"]["ocr"].items():
            d = s["documents"]
            L.append("| %s | %s | %s | %s | %s | %s | %d/%d/%d/%d/%d/%d | %s | %s |" % (r["label"], prof, _p(s["cer"]), _p(s["line_exact_match"]), _p(s["digit_sequence_exact"]), _p(s["drug_name"]["exact"]),
                                                                                       d["perfect"], d["good"], d["degraded"], d["severe"], d["empty"], d["engine_failure"], _p(s["severe_failure_rate"]), _p(s["tokens_without_confidence"])))
    L += ["", "## Extraction impact (printed Rx via OCR, rest clean text; CURRENT parser)", "", "| engine | condition | correct | wrong | missed, flagged | missed, SILENT | no statement for the line | all-field F1 | event-pair F1 | relationship F1 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        for name, c in (r["score"].get("conditions") or {}).items():
            L.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (r["label"], name, _p(c["correct"]), _p(c["wrong"]), _p(c["missed_flagged"]), _p(c["missed_silent"]), _p(c["no_statement"]),
                                                                              "-" if c["all_fields_f1"] is None else "%.3f" % c["all_fields_f1"], "%.3f" % c["event_pair_f1"], "%.3f" % c["relationship_f1"]))
    L += ["", "## Speed, memory, locator quality, confidence", "", "| engine | mean s/image (warm) | median | p95 | first image (cold) | peak RSS MB (self / children) | line-union IoU (mean) | words outside every gold line | CLEAR words wrong | below-threshold words wrong | ECE |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        sp, lq, cr = r.get("speed") or {}, r["score"]["locator_quality"], r["score"]["confidence_reliability"]
        rss = r.get("memory") or {}
        L.append("| %s | %s | %s | %s | %s | %s / %s | %s | %s | %s | %s | %s |" % (r["label"], sp.get("mean_seconds", "-"), sp.get("median_seconds", "-"), sp.get("p95_seconds", "-"), sp.get("first_image_seconds", "-"),
                                                                                rss.get("self", "-"), rss.get("children", "-"), lq["mean_iou_of_line_union"], _p(lq["share_words_outside_every_gold_line"]),
                                                                                _p(cr["clear"]["wrong_rate"]), _p(cr["below_threshold"]["wrong_rate"]), "-" if cr["ece"] is None else "%.3f" % cr["ece"]))
    return "\n".join(L)


# ------------------------------------------------------------------ command line

def _prepare(args):
    manifest = load_baseline_manifest()
    tmp = tempfile.mkdtemp(prefix="ocr-images-")
    unpack_images(args.images, manifest, tmp)
    return manifest, tmp


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m imrbench.ocr_compare", description=SYNTHETIC_LABEL)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--engine", required=True)
    r.add_argument("--psm", type=int, default=6)
    r.add_argument("--scale", type=float, default=1.0)
    r.add_argument("--clean", action="store_true")
    r.add_argument("--deskew", action="store_true")
    r.add_argument("--out", required=True)
    r.add_argument("--profiles", nargs="*")
    r.add_argument("--limit", type=int)
    r.add_argument("--no-conditions", action="store_true")
    r.add_argument("--images", default=IMAGES_ZIP)
    w = sub.add_parser("windows")
    w.add_argument("--out", required=True)
    w.add_argument("--no-conditions", action="store_true")
    p = sub.add_parser("report")
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--out")
    a = ap.parse_args(argv)
    if a.cmd == "report":
        runs = []
        for d in a.runs:
            with open(os.path.join(d, "result.json"), encoding="utf-8") as fh:
                runs.append(json.load(fh))
        text = markdown(runs)
        if a.out:
            with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text + "\n")
        print(text)
        return 0
    os.makedirs(a.out, exist_ok=True)
    if a.cmd == "windows":
        manifest = load_baseline_manifest()
        plan = manifest["plan"]
        recognized = {}
        for it in plan["images"]:
            with open(os.path.join(BASELINE_DIR, "recognized", it["id"] + ".json"), encoding="utf-8") as fh:
                recognized[it["id"]] = load_recognized(json.load(fh))
        failed = {k: v.notes[0] for k, v in recognized.items() if v.notes and v.notes[0].startswith("engine failure")}      # the stored dumps record engine failures as notes
        result = {"label": "windows-media-ocr (stored I-1 run)", "engine_version": "Windows.Media.Ocr, run once for the I-1 baseline (not re-run; scored here by the same code)", "hardware": hardware(),
                  "score": score(plan, manifest, recognized, failed, not a.no_conditions), "note": "no speed or memory: the engine was not run in this evaluation"}
    else:
        manifest, tmp = _prepare(a)
        plan = manifest["plan"]
        reader = make_reader(a.engine, a.psm, a.scale, a.clean, a.deskew)
        run = run_reader(reader, plan, manifest, tmp, a.profiles, a.limit, a.out)
        first = next(iter(run["recognized"].values()), None)
        result = {"label": "%s [%s]" % (reader.name, reader.config), "engine": reader.name, "config": reader.config, "engine_version": (first.engine_version if first else None) or "unknown",
                  "hardware": hardware(), "speed": speed_summary(run["timings"]), "memory": {"self": run["rss_after"]["self"], "children": run["rss_after"]["children"],
                                                                                         "self_before_engine": run["rss_before"]["self"]},
                  "score": score(plan, manifest, run["recognized"], run["failures"], not a.no_conditions), "timings": run["timings"]}
    with open(os.path.join(a.out, "result.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(result, fh, sort_keys=True, indent=1, default=str)
    print(markdown([result]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

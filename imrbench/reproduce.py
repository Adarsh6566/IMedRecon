"""Reproducibility checks between two runs on the same manifest, and re-analysis of a stored run.

Volatile fields (wall-clock times and speed) are excluded from the metric comparison and reported separately; everything else must match exactly, and any difference is listed with
its path rather than summarised.
"""
from __future__ import annotations

import hashlib
import json
import os

VOLATILE = ("wall_seconds", "wall_seconds_total", "seconds_wall", "real_time_factor")


def _sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def diff(a, b, path="", out=None, skip=VOLATILE):
    out = [] if out is None else out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k in skip:
                continue
            if k not in a or k not in b:
                out.append("%s/%s: present in only one run" % (path, k))
            else:
                diff(a[k], b[k], "%s/%s" % (path, k), out, skip)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append("%s: length %d vs %d" % (path, len(a), len(b)))
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                diff(x, y, "%s[%d]" % (path, i), out, skip)
    elif a != b:
        out.append("%s: %r vs %r" % (path, a if not isinstance(a, (list, dict)) else "...", b if not isinstance(b, (list, dict)) else "..."))
    return out


def compare_runs(dir_a: str, dir_b: str) -> dict:
    with open(os.path.join(dir_a, "results.json"), encoding="utf-8") as fh:
        a = json.load(fh)
    with open(os.path.join(dir_b, "results.json"), encoding="utf-8") as fh:
        b = json.load(fh)
    files_a = sorted(os.listdir(os.path.join(dir_a, "recognized")))
    files_b = sorted(os.listdir(os.path.join(dir_b, "recognized")))
    rec_diff = [f for f in files_a if f in files_b and _sha(os.path.join(dir_a, "recognized", f)) != _sha(os.path.join(dir_b, "recognized", f))]
    ctl_a, ctl_b = os.path.join(dir_a, "negative_controls"), os.path.join(dir_b, "negative_controls")
    ctl_files = sorted(os.listdir(ctl_a)) if os.path.isdir(ctl_a) else []
    ctl_diff = [f for f in ctl_files if _sha(os.path.join(ctl_a, f)) != _sha(os.path.join(ctl_b, f))]
    metric_diffs = diff({k: v for k, v in a.items() if k != "wall_seconds_total"}, {k: v for k, v in b.items() if k != "wall_seconds_total"})
    pred_a = {k: v["prediction_hash"] for k, v in a.get("conditions", {}).items()}
    pred_b = {k: v["prediction_hash"] for k, v in b.get("conditions", {}).items()}
    rtf = {p: (a["asr"][p]["real_time_factor"], b["asr"][p]["real_time_factor"]) for p in a["asr"]}
    return {"corpus_a": a["corpus"], "corpus_b": b["corpus"], "same_manifest_hashes": {k: a["corpus"][k] == b["corpus"][k] for k in ("gold_hash", "render_hash", "manifest_file_sha256", "pilot_dataset_hash")},
            "recognition_files": {"a": len(files_a), "b": len(files_b), "byte_different": rec_diff},
            "negative_control_audio": {"files": len(ctl_files), "byte_different": ctl_diff},
            "prediction_hashes_identical": pred_a == pred_b, "prediction_hashes": {k: pred_a[k] == pred_b.get(k) for k in pred_a},
            "metric_differences_excluding_volatile": metric_diffs, "metrics_identical": not metric_diffs,
            "volatile_wall_time_real_time_factor_by_audio_profile": rtf,
            "wall_seconds_total": [a.get("wall_seconds_total"), b.get("wall_seconds_total")]}


def verify_reanalysis(run, run_dir: str, results: dict) -> dict:
    """Recompute the conditions from the stored recognition dumps and compare with what the run recorded."""
    again = run.reanalyse(run_dir)["conditions"]
    d = diff(results["conditions"], again, skip=())
    return {"identical": not d, "differences": d[:20], "conditions": len(again)}

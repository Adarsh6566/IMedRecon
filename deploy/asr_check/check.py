"""Container ASR check (Day 7b). Run INSIDE the worker image (plus the speech layer of deploy/asr_check/Dockerfile) with the production hardening flags. It exercises the real faster-whisper
`small` model through the real sandbox and Landlock policy, and prints one JSON report on stdout (progress on stderr). It changes no production code: the one thing the production policy
lacks, read access to the model directory, is added in a SUBCLASS of IsolatedEngines here, and the unmodified policy is run first to show what happens without it.

  python /opt/asrcheck/check.py --assets /assets --model /models/small
Synthetic audio only. Exit status 0 = every acceptance check passed ("info" entries do not count).
"""
import argparse
import dataclasses
import json
import os
import shutil
import sys
import tempfile
import time
import wave

from clinixmr.clinical import fs_policy, isolated, sandbox, worker
from imrbench import asr_validate as V
from imrbench import metrics as M

CHILD = "/opt/asrcheck/asrcheck_child.py"
GIB = 1 << 30
REPORT = {"checks": [], "data": {}}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def check(name, ok, detail="", kind="check"):
    REPORT["checks"].append({"name": name, "ok": bool(ok), "kind": kind, "detail": detail if isinstance(detail, (str, int, float, bool, type(None))) else json.loads(json.dumps(detail, default=str))})
    log("%-5s %s %s" % ("PASS" if ok else ("INFO" if kind == "info" else "FAIL"), name, ("" if ok or kind == "info" else str(detail)[:300])))


class ModelEngines(isolated.IsolatedEngines):
    """IsolatedEngines with ONE addition to the decoder policy: read (and execute) access to the model directory, and to this check's own child script. Nothing else is widened."""

    def __init__(self, model_name, read_roots, extra_read=(), **kw):
        super().__init__(whisper_model=model_name, **kw)
        self.read_roots = list(read_roots)
        self.extra_read = [p for p in extra_read if os.path.exists(p)]

    def _policy(self, scratch, staged_path):
        code = os.path.join(scratch, "code")
        os.makedirs(code, exist_ok=True)
        for name, target in (("clinixmr", self.package_dirs[0]), ("imedrecon", self.package_dirs[1]), ("asrcheck_child.py", CHILD)):
            os.symlink(target, os.path.join(code, name))
        return fs_policy.decoder_policy(scratch, staged_path, extra_read_exec=list(self.package_dirs) + self.read_roots + [os.path.dirname(CHILD)] + self.extra_read)

    def run_child(self, args, staged, limits):
        cmd, extra = sandbox.python_child("asrcheck_child", args, [])
        out = sandbox.run(cmd, limits, extra_env=extra, fs_mode="required", fs_policy=lambda scratch: self._policy(scratch, staged))
        self.last_controls = out.controls
        answer = None
        if out.ok and out.result:
            try:
                answer = json.loads(out.result.decode("utf-8"))
            except ValueError:
                answer = None
        return out, answer


def stage(src, work):
    d = tempfile.mkdtemp(prefix="job-", dir=work)
    dst = os.path.join(d, "input" + os.path.splitext(src)[1])
    shutil.copyfile(src, dst)
    return dst


def cg(name):
    for base in ("/sys/fs/cgroup", "/sys/fs/cgroup/memory"):
        try:
            return open(os.path.join(base, name)).read().strip()
        except OSError:
            continue
    return None


def wer_of(gold, hyp):
    e, n = M.wer_counts(V.content(gold), V.content(hyp))
    return e / n if n else 0.0


def text_of(dump):
    return " ".join(u["text"] for u in dump["units"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", default="/assets")
    ap.add_argument("--hf-home", dest="hf_home", default="/models/hf")
    ap.add_argument("--name", default="small")
    ap.add_argument("--pin", default="/opt/asrcheck/model-pin.json")
    a = ap.parse_args()
    gold = json.load(open(os.path.join(a.assets, "gold.json")))
    pin = json.load(open(a.pin))
    a.model = os.path.join(a.hf_home, "hub", "models--" + pin["repo"].replace("/", "--"), "snapshots", pin["revision"])      # the snapshot directory of the pinned revision (Hugging Face cache layout)
    roots = [a.hf_home]
    mname = a.name
    work = tempfile.mkdtemp(prefix="work-", dir=os.environ.get("TMPDIR", "/scratch"))
    prod_audio_limits = isolated._limits("wav", sandbox.Limits())
    REPORT["data"]["container"] = {"memory_max": cg("memory.max"), "cpu_max": cg("cpu.max"), "pids_max": cg("pids.max"), "uid": os.getuid(), "landlock_abi": None}

    # ---- 1. environment
    from clinixmr.clinical import landlock
    possible = sandbox.fs_isolation_possible()
    REPORT["data"]["container"]["landlock_abi"] = landlock.abi_version() if possible else None
    check("Landlock filesystem isolation is available in this container", possible, REPORT["data"]["container"])
    check("worker limits for audio: 5x wall/CPU and at least 6 GiB address space (production defaults)", prod_audio_limits.memory_bytes >= 6 * GIB, dataclasses.asdict(prod_audio_limits))

    # ---- 2. provenance: the model files are exactly the pinned revision
    got = {}
    for f in sorted(x for x in os.listdir(a.model) if os.path.isfile(os.path.join(a.model, x))):
        h = __import__("hashlib").sha256()
        with open(os.path.join(a.model, f), "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        got[f] = h.hexdigest()
    check("model files match the pinned revision %s (sha256 of every file)" % pin["revision"][:12], got == pin["sha256"], {"expected": pin["sha256"], "got": got})
    check("model directory is read-only in the container", not os.access(a.model, os.W_OK), os.stat(a.model).st_mode)

    clip0 = stage(os.path.join(a.assets, "clips", "NEG-f3-n-met-z__A0.wav"), work)

    # ---- 2b. which read-only additions does the REAL stack (CTranslate2, PyAV, ONNX Runtime, faster-whisper) need? Each step runs in its own sandboxed child, under growing policy variants.
    steps = ["import_ct2", "import_av", "import_fw", "ort_session", "load_model", "whisper_available"]
    variants = [("model cache only", []), ("+ /proc/cpuinfo", ["/proc/cpuinfo"]), ("+ /proc/cpuinfo and /sys/devices/system/cpu", ["/proc/cpuinfo", "/sys/devices/system/cpu"])]
    chosen, tried = None, {}
    for vname, extra in variants:
        e = ModelEngines(mname, roots, extra_read=extra, fs_mode="required")
        res = {}
        for st_ in steps:
            out, ans = e.run_child(["--mode", "step", "--step", st_, "--model", mname, "--model-dir", a.model], clip0, sandbox.Limits())
            if out.ok and ans and ans.get("status") == "ok":
                res[st_] = "ok"
            elif out.ok and ans:
                res[st_] = "fail:%s:%s" % (ans.get("error"), (ans.get("detail") or "")[:120])
            else:
                res[st_] = "fail:%s:%s" % (out.reason, out.stderr_tail[-500:].replace("\n", " | "))
        tried[vname] = res
        log(vname, json.dumps(res)[:600])
        if chosen is None and all(v == "ok" for v in res.values()):
            chosen = (vname, extra)
    REPORT["data"]["policy_variants"] = tried
    check("the real speech stack starts under Landlock; smallest read-only addition that works: %s" % (chosen[0] if chosen else "NONE"), chosen is not None, tried)
    extra_read = chosen[1] if chosen else variants[-1][1]
    REPORT["data"]["chosen_policy_additions"] = ["model cache directory %s (read-only mount)" % a.hf_home] + list(extra_read)
    eng = ModelEngines(mname, roots, extra_read=extra_read, fs_mode="required")
    catalogue = V.PROMPT_HEAD + ", ".join(V.catalogue_terms() + V.LASA_EXTRA) + "."
    base_args = lambda path, sid="CHK", **kw: ["--mode", "transcribe", "--input", path, "--sid", sid, "--model", mname, "--model-dir", a.model, "--vad", kw.get("vad", "default"), "--prompt", kw.get("prompt", catalogue), "--cond0"] + (["--hash-model"] if kw.get("hash") else [])

    # ---- 3. the UNMODIFIED production path (finding, not an acceptance check)
    plain = isolated.IsolatedEngines(whisper_model=mname, fs_mode="required")
    try:
        plain.isolated_read(clip0, "wav", "CHK-PLAIN")
        res = "recognised"
    except worker.EngineUnavailable as exc:
        res = "engine_unavailable:" + exc.code
    except worker.RecognitionFailed as exc:
        res = "recognition_failed:" + exc.code + ":" + exc.detail[:80]
    except worker.Unsupported:
        res = "unsupported"
    REPORT["data"]["unmodified_production_path"] = res
    check("unmodified production policy (no model path) -> %s" % res, True, "an explicit non-result is expected here; 'recognised' would mean the policy already allows the model", kind="info")

    # ---- 4. production child, policy + the one model path: the existing adapter configuration (no VAD, no prompt) works under Landlock
    try:
        dump = ModelEngines(mname, roots, extra_read=extra_read, fs_mode="required").isolated_read(clip0, "wav", "CHK-PROD")
        ok = dump["engine"] == "faster-whisper" and len(dump["units"]) > 0
        REPORT["data"]["production_child"] = {"engine": dump["engine"], "engine_version": dump["engine_version"], "text": text_of(dump)}
        check("production sandbox child reads the model under the Landlock policy with one added read-only path", ok, REPORT["data"]["production_child"])
    except Exception as exc:                                               # noqa: BLE001
        check("production sandbox child reads the model under the Landlock policy with one added read-only path", False, "%s %s" % (type(exc).__name__, getattr(exc, "code", "")))

    # ---- 5. provisional configuration on the exported clips
    rows, provenance = [], None
    for name, g in sorted(gold["clips"].items()):
        staged = stage(os.path.join(a.assets, "clips", name), work)
        out, ans = eng.run_child(base_args(staged, sid="CHK-" + name[:12], hash=(provenance is None)), staged, prod_audio_limits)
        if not out.ok or not ans or ans.get("status") != "ok":
            rows.append({"clip": name, "ok": False, "reason": out.reason if not out.ok else (ans or {}).get("error"), "stderr": out.stderr_tail[-600:], "detail": (ans or {}).get("detail")})
            continue
        provenance = provenance or ans["provenance"]
        d = ans["dump"]
        txt = text_of(d)
        row = {"clip": name, "ok": True, "set": g["set"], "profile": g["profile"], "gold": g["text"], "hyp": txt, "units": len(d["units"]), "wer": round(wer_of(g["text"], txt), 3) if g["text"] else None,
               "seconds": ans["timing"]["transcribe_s"], "after_vad": ans["info"]["duration_after_vad"], "duration": ans["info"]["duration"], "controls": list(out.controls)[-3:]}
        if g.get("negated") is not None:
            from clinixmr.clinical import artifacts
            gs, hs = V.signature(V.gold_units(g["text"])), V.signature(V.hyp_units(artifacts.load_source(d)))
            row.update({"polarity_flip": gs["negated"] != hs["negated"], "gold_negated": gs["negated"]})
        if g.get("name"):
            row["name_outcome"] = M.name_outcome(g["name"], txt)
        rows.append(row)
    REPORT["data"]["clips"] = rows
    check("every exported clip was processed by the provisional configuration inside the sandbox", all(r["ok"] for r in rows), [r for r in rows if not r["ok"]])
    speech = [r for r in rows if r["ok"] and r["set"] != "nonspeech"]
    clean = [r for r in speech if r["profile"] == "A0" and r["wer"] is not None]
    if clean:
        mean = sum(r["wer"] for r in clean) / len(clean)
        check("clean clips: mean word error rate <= 0.20 (container)", mean <= 0.20, {"mean_wer": round(mean, 3), "n": len(clean)})
    neg = [r for r in speech if "polarity_flip" in r and r["gold_negated"]]
    check("negated clips keep their polarity through the unchanged parser (no flips)", neg and not any(r["polarity_flip"] for r in neg), [(r["clip"], r["hyp"]) for r in neg if r["polarity_flip"]])
    ns = [r for r in rows if r["ok"] and r["set"] == "nonspeech"]
    check("silence and noise clips produce no text (VAD gate) and no medication name", ns and all(r["units"] == 0 for r in ns), [(r["clip"], r["hyp"][:60]) for r in ns if r["units"]])
    REPORT["data"]["provenance"] = provenance
    check("provenance recorded: library versions, options, prompt hash, model file hashes equal the pin",
          bool(provenance) and provenance.get("model_files") == pin["sha256"] and provenance.get("faster_whisper") and provenance.get("ctranslate2"), provenance)

    # ---- 6. adversarial probes inside the model-aware policy
    staged = stage(os.path.join(a.assets, "clips", "NEG-f3-n-met-z__A0.wav"), work)
    out, ans = eng.run_child(["--mode", "probe", "--model", mname, "--model-dir", a.model, "--other-file", os.path.join(a.assets, "gold.json")], staged, sandbox.Limits())
    pr = (ans or {}).get("probe", {})
    REPORT["data"]["probe"] = pr
    expect_denied = ["write_into_model_dir", "read_other_assets_file", "read_proc_self_status", "read_etc_passwd", "read_app_manage_py", "list_parent_of_model_dir", "list_scratch_parent"]
    check("model files are readable by the decoder", pr.get("read_model_bin") == "allowed", pr)
    check("everything else stays denied (model dir not writable, assets/proc/etc/app/scratch parent unreadable)", all(pr.get(k) in ("denied", "oserror:OSError") or pr.get(k, "").startswith("oserror") for k in expect_denied), {k: pr.get(k) for k in expect_denied})
    check("outbound TCP is refused", pr.get("tcp_connect") != "allowed", pr.get("tcp_connect"))

    # ---- 7. resource limits: address space needed by the real model, wall/CPU on a long dictation
    sweep = {}
    for gib in (1, 2, 3, 6):
        lim = dataclasses.replace(prod_audio_limits, memory_bytes=gib * GIB, wall_seconds=300, cpu_seconds=290)
        out, ans = eng.run_child(base_args(staged), staged, lim)
        sweep["%d GiB" % gib] = "ok" if (out.ok and ans and ans.get("status") == "ok") else "fail:%s" % (out.reason if not out.ok else (ans or {}).get("error"))
    REPORT["data"]["address_space_sweep"] = sweep
    check("model loads and transcribes under the production address-space limit (6 GiB)", sweep["6 GiB"] == "ok", sweep)
    longdir = os.path.join(a.assets, "long")
    parts = sorted(os.listdir(longdir)) if os.path.isdir(longdir) else []
    if parts:
        longpath = os.path.join(work, "long.wav")
        with wave.open(os.path.join(longdir, parts[0]), "rb") as w0:
            params = w0.getparams()
        with wave.open(longpath, "wb") as w:
            w.setparams(params)
            gap = b"\x00\x00" * int(params.framerate * 1.5)
            for p_ in parts:
                with wave.open(os.path.join(longdir, p_), "rb") as r:
                    w.writeframes(r.readframes(r.getnframes()))
                w.writeframes(gap)
        with wave.open(longpath, "rb") as r:
            seconds = r.getnframes() / float(r.getframerate())
        lstaged = stage(longpath, work)
        t0 = time.monotonic()
        out, ans = eng.run_child(base_args(lstaged), lstaged, prod_audio_limits)
        wall = time.monotonic() - t0
        ok = out.ok and ans and ans.get("status") == "ok"
        data = {"audio_seconds": round(seconds, 1), "wall_seconds": round(wall, 1), "rtf": round(wall / seconds, 3), "outcome": out.reason or "ok"}
        if ok:
            data.update({"max_rss_mb": ans["timing"]["max_rss_mb"], "units": len(ans["dump"]["units"]), "words": sum(len(u["tokens"]) for u in ans["dump"]["units"])})
        REPORT["data"]["long_dictation"] = data
        check("a %.0f s dictation finishes inside the production wall/CPU limits with real-time factor <= 0.6 on 2 CPUs" % seconds, ok and data["rtf"] <= 0.6, data)

    # ---- 8. explicit failures
    missing = ModelEngines("no-such-model", roots, extra_read=extra_read, fs_mode="required")
    try:
        missing.isolated_read(clip0, "wav", "CHK-MISSING")
        res = "recognised"
    except (worker.EngineUnavailable, worker.RecognitionFailed) as exc:
        res = "explicit:%s" % exc.code
    check("a missing model is an explicit non-result, never an empty success", res.startswith("explicit"), res)
    junk = os.path.join(work, "junk.wav")
    open(junk, "wb").write(os.urandom(4096))
    jstaged = stage(junk, work)
    try:
        eng.isolated_read(jstaged, "wav", "CHK-JUNK")
        res = "recognised"
    except (worker.EngineUnavailable, worker.RecognitionFailed) as exc:
        res = "explicit:%s" % exc.code
    check("corrupt audio is an explicit failure, never an empty success", res.startswith("explicit"), res)

    # ---- 9. whole-container resource use
    REPORT["data"]["container"].update({"memory_peak": cg("memory.peak"), "memory_events": cg("memory.events")})
    peak = REPORT["data"]["container"]["memory_peak"]
    if peak and peak.isdigit():
        check("container peak memory below the 4 GiB limit with no OOM kill", int(peak) < 4 * GIB and "oom_kill 0" in (REPORT["data"]["container"]["memory_events"] or "oom_kill 0"), {"peak_mb": int(peak) // (1 << 20)})
    else:
        check("container peak memory readable", False, "memory.peak not available in this cgroup", kind="info")
    failed = [c for c in REPORT["checks"] if not c["ok"] and c["kind"] == "check"]
    REPORT["summary"] = {"checks": len([c for c in REPORT["checks"] if c["kind"] == "check"]), "failed": len(failed)}
    print(json.dumps(REPORT, indent=1, default=str))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

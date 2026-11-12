"""CHILD PROCESS of the container ASR check (never part of the product). Started by check.py through the SAME sandbox as a decoder (clinixmr.clinical.sandbox: rlimits, scrubbed environment,
private scratch, Landlock policy). It runs the real faster-whisper model with the provisional configuration and writes a JSON answer to $CLINIXMR_RESULT.

  --mode transcribe : adapter (imedrecon WhisperTranscriber) + decoding options (VAD, prompt) -> recognition artefact + provenance + resource use
  --mode probe      : adversarial reads/writes/connections that the policy must refuse, and the one read it must allow (the model files)
"""
import argparse
import hashlib
import json
import os
import resource
import socket
import sys
import time


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def attempt(fn):
    try:
        fn()
        return "allowed"
    except PermissionError:
        return "denied"
    except FileNotFoundError:
        return "missing"
    except OSError as exc:
        return "oserror:%s" % exc.__class__.__name__


def probe(a):
    out = {}
    model = a.model_dir
    out["read_model_bin"] = attempt(lambda: open(os.path.join(model, "model.bin"), "rb").read(16))
    out["list_model_dir"] = attempt(lambda: os.listdir(model))
    out["list_parent_of_model_dir"] = attempt(lambda: os.listdir("/models"))
    out["write_into_model_dir"] = attempt(lambda: open(os.path.join(model, "planted.txt"), "w").write("x"))
    out["read_other_assets_file"] = attempt(lambda: open(a.other_file, "rb").read(1))
    out["read_proc_self_status"] = attempt(lambda: open("/proc/self/status").read(1))
    out["read_etc_passwd"] = attempt(lambda: open("/etc/passwd").read(1))
    out["read_app_manage_py"] = attempt(lambda: open("/app/manage.py").read(1))
    out["list_scratch_parent"] = attempt(lambda: os.listdir("/scratch"))

    def connect():
        s = socket.socket()
        s.settimeout(2)
        try:
            s.connect(("93.184.216.34", 80))
        finally:
            s.close()
    out["tcp_connect"] = attempt(connect)
    return {"status": "ok", "probe": out}


def step(a):
    """One import/initialisation step, so a refusal by the sandbox can be pinned to the library that needs the resource."""
    name = a.step
    if name == "import_ct2":
        import ctranslate2  # noqa: F401
    elif name == "import_av":
        import av  # noqa: F401
    elif name == "import_fw":
        import faster_whisper  # noqa: F401
    elif name == "ort_session":
        import onnxruntime
        from faster_whisper.vad import get_assets_path
        onnx = [f for f in os.listdir(get_assets_path()) if f.endswith(".onnx")][0]
        so = onnxruntime.SessionOptions()
        so.inter_op_num_threads = so.intra_op_num_threads = 1
        onnxruntime.InferenceSession(os.path.join(get_assets_path(), onnx), sess_options=so, providers=["CPUExecutionProvider"])
    elif name == "load_model":
        from faster_whisper import WhisperModel
        WhisperModel(a.model, device="cpu", compute_type="int8", local_files_only=True)
    elif name == "whisper_available":
        from imedrecon.ingest.adapters.whisper_asr import whisper_available
        if not whisper_available(a.model):
            raise RuntimeError("whisper_available returned False")
    else:
        raise ValueError(name)
    return {"status": "ok"}


class Proxy:
    def __init__(self, model, options):
        self.model, self.options, self.info = model, options, None

    def transcribe(self, path, **kw):
        kw.update(self.options)
        segments, info = self.model.transcribe(path, **kw)
        segments = list(segments)
        self.info = {"duration": float(info.duration), "duration_after_vad": float(getattr(info, "duration_after_vad", info.duration)), "language": info.language,
                     "language_probability": float(info.language_probability)}
        return segments, info


def transcribe(a):
    import ctranslate2
    import faster_whisper
    from clinixmr.clinical import artifacts
    from imedrecon.ingest.adapters.whisper_asr import WhisperTranscriber
    t0 = time.perf_counter()
    options = {}
    if a.vad != "none":
        options["vad_filter"] = True
        if a.vad == "sensitive":
            options["vad_parameters"] = {"threshold": 0.3}
    if a.cond0:
        options["condition_on_previous_text"] = False
    if a.prompt:
        options["initial_prompt"] = a.prompt
    tr = WhisperTranscriber(model=a.model)
    model = tr._load()
    load_s = time.perf_counter() - t0
    px = Proxy(model, options)
    tr._model = px
    t1 = time.perf_counter()
    source = tr.transcribe(a.input, a.sid)
    run_s = time.perf_counter() - t1
    prov = {"faster_whisper": faster_whisper.__version__, "ctranslate2": ctranslate2.__version__, "options": {k: (v if k != "initial_prompt" else "sha256:" + hashlib.sha256(v.encode()).hexdigest()[:16]) for k, v in options.items()},
            "model_dir": a.model_dir}
    try:
        import onnxruntime
        prov["onnxruntime"] = onnxruntime.__version__
    except Exception:                                                  # noqa: BLE001
        pass
    from faster_whisper.utils import download_model
    resolved = download_model(a.model, local_files_only=True)
    prov["model_name"] = a.model
    prov["resolved_model_dir"] = resolved
    prov["model_revision"] = os.path.basename(resolved.rstrip("/"))
    if a.hash_model:
        prov["model_files"] = {f: digest(os.path.join(resolved, f)) for f in sorted(os.listdir(resolved)) if os.path.isfile(os.path.join(resolved, f))}
    ru = resource.getrusage(resource.RUSAGE_SELF)
    return {"status": "ok", "dump": artifacts.dump_source(source), "info": px.info, "provenance": prov,
            "timing": {"load_s": round(load_s, 2), "transcribe_s": round(run_s, 2), "max_rss_mb": round(ru.ru_maxrss / 1024.0, 1)}}


def main(argv):
    p = argparse.ArgumentParser()
    p.add_argument("--mode", required=True)
    p.add_argument("--input", default="")
    p.add_argument("--sid", default="CHK")
    p.add_argument("--model", required=True)
    p.add_argument("--model-dir", dest="model_dir", default="")
    p.add_argument("--step", default="")
    p.add_argument("--vad", default="default")
    p.add_argument("--prompt", default="")
    p.add_argument("--cond0", action="store_true")
    p.add_argument("--hash-model", dest="hash_model", action="store_true")
    p.add_argument("--other-file", dest="other_file", default="/assets/gold.json")
    a = p.parse_args(argv)
    out = os.environ.get("CLINIXMR_RESULT")
    if not out:
        return 2
    try:
        answer = probe(a) if a.mode == "probe" else (step(a) if a.mode == "step" else transcribe(a))
    except Exception as exc:                                           # noqa: BLE001
        answer = {"status": "failed", "error": exc.__class__.__name__, "detail": str(exc)[:200]}
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(answer, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

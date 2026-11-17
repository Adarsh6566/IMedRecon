"""Verification of the speech model that the worker image carries. Worker side only (standard library: it never imports the intelligence package or the speech libraries).

The image is built with a PINNED model revision (deploy/asr_check/model-pin.json: repository, revision and the SHA-256 of every file). When speech recognition is switched on the worker
re-hashes the files it will load before taking its first job and refuses to start on any difference, so a nonfunctional or altered model is never offered as "available"; the digest of
the weights actually loaded is also recorded with every transcript (whisper_validated notes).
"""
import hashlib
import json
import os

DEFAULT_PIN = "/opt/asr/model-pin.json"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def snapshot_dir(home, pin):
    return os.path.join(home, "hub", "models--" + pin["repo"].replace("/", "--"), "snapshots", pin["revision"])


def verify(home=None, pin_path=None) -> dict:
    """{"ok": bool, "revision", "repo", "files": {name: sha256}, "problems": [...]} for the model in the Hugging Face cache layout under `home` (HF_HOME)."""
    home = home or os.environ.get("HF_HOME") or ""
    pin_path = pin_path or os.environ.get("CLINIXMR_ASR_PIN") or DEFAULT_PIN
    problems, files = [], {}
    try:
        with open(pin_path, encoding="utf-8") as fh:
            pin = json.load(fh)
    except (OSError, ValueError):
        return {"ok": False, "revision": None, "repo": None, "files": {}, "problems": ["the model pin file %s is missing or unreadable" % pin_path]}
    snap = snapshot_dir(home, pin) if home else ""
    if not home or not os.path.isdir(snap):
        problems.append("no model snapshot for revision %s under %s" % (pin["revision"][:12], home or "(HF_HOME is not set)"))
    else:
        for name, want in sorted(pin["sha256"].items()):
            path = os.path.join(snap, name)
            try:
                got = _sha256(path)
            except OSError:
                problems.append("%s is missing" % name)
                continue
            files[name] = got
            if got != want:
                problems.append("%s differs from the pinned file (sha256 %s, expected %s)" % (name, got[:12], want[:12]))
    return {"ok": not problems, "revision": pin["revision"], "repo": pin["repo"], "files": files, "problems": problems}

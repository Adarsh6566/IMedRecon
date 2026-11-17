"""Build-time step of the worker-asr image target: download the PINNED model revision into a Hugging Face cache under $HF_HOME, point refs/main at it, and verify the SHA-256 of every file
against deploy/asr_check/model-pin.json. A mismatch fails the image build. Nothing is downloaded when the container runs (the worker network is internal and the cache is read-only).

usage (in the image build):  HF_HOME=/opt/asr/hf CLINIXMR_ASR_PIN=/opt/asr/model-pin.json python /opt/asr/install_model.py
"""
import importlib.util
import json
import os
import sys

from huggingface_hub import snapshot_download


def main():
    home, pin_path = os.environ["HF_HOME"], os.environ.get("CLINIXMR_ASR_PIN", "/opt/asr/model-pin.json")
    pin = json.load(open(pin_path, encoding="utf-8"))
    snapshot_download(pin["repo"], revision=pin["revision"], cache_dir=os.path.join(home, "hub"), allow_patterns=sorted(pin["sha256"]))
    refs = os.path.join(home, "hub", "models--" + pin["repo"].replace("/", "--"), "refs")
    os.makedirs(refs, exist_ok=True)
    with open(os.path.join(refs, "main"), "w", encoding="utf-8") as fh:                  # "main" resolves to the pinned revision: the adapter asks for the model by its name
        fh.write(pin["revision"])
    spec = importlib.util.spec_from_file_location("asr_model", "/app/clinixmr/clinical/asr_model.py")
    asr_model = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(asr_model)
    report = asr_model.verify(home, pin_path)
    for name, digest in sorted(report["files"].items()):
        print("%-18s %s" % (name, digest))
    if not report["ok"]:
        print("MODEL VERIFICATION FAILED: " + "; ".join(report["problems"]), file=sys.stderr)
        return 1
    print("model %s revision %s verified" % (report["repo"], report["revision"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

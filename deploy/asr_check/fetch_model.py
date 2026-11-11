"""Download the pinned model revision (CI host only, never inside the worker container: the container has no network) and verify every file against model-pin.json.
usage: python deploy/asr_check/fetch_model.py DEST_DIR"""
import hashlib
import json
import os
import sys

from huggingface_hub import hf_hub_download


def main(dest):
    here = os.path.dirname(os.path.abspath(__file__))
    pin = json.load(open(os.path.join(here, "model-pin.json")))
    os.makedirs(dest, exist_ok=True)
    bad = 0
    for name, want in sorted(pin["sha256"].items()):
        path = hf_hub_download(pin["repo"], name, revision=pin["revision"], local_dir=dest)
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        ok = h.hexdigest() == want
        bad += not ok
        print("%-5s %s %d bytes" % ("OK" if ok else "BAD", name, os.path.getsize(path)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

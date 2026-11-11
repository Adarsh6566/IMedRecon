import json, os, sys, time
sys.path[:0] = [r"C:\Users\DELL\Projects\ClinixMR\src", r"C:\Users\DELL\Projects\ClinixMR"]
from imrbench.corpus import build
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audio-corpus")
t = time.time()
m = build(out, n_patients=30, with_images=False)
base = json.load(open(r"C:\Users\DELL\Projects\ClinixMR\imrbench\baselines\imr-mm-bench-1.0.0\manifest.json", encoding="utf-8"))
aud = [k for k in m["renders"] if k.startswith(("AUD", "CTL", "NEG")) or "audio/" in m["renders"][k]["file"]]
same = sum(1 for k in aud if base["renders"].get(k, {}).get("sha256") == m["renders"][k]["sha256"])
print("built", len(aud), "audio files in %.0fs; byte-identical to the I-1 manifest hashes: %d" % (time.time() - t, same))
print("gold_hash same:", m["plan"]["gold_hash"] == base["plan"]["gold_hash"], "| env now:", m["environment"].get("tts"))

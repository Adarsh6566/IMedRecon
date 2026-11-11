"""Day 7 probe (scratch, not production code): run faster-whisper configurations over the rebuilt I-1 audio and score them with the UNCHANGED imrbench scorer.
usage: python -I asr_probe.py NAME MODEL [--vad] [--hotwords] [--prompt] [--nocond]"""
import argparse, collections, ctypes, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [r"C:\Users\DELL\Projects\ClinixMR\src", r"C:\Users\DELL\Projects\ClinixMR"]
from imrbench import evaluate as E, metrics as M
from imrbench.corpus import DEFAULT_SEED
from imedrecon.ingest.adapters.whisper_asr import WhisperTranscriber
from imedrecon.ingest.druglex import DrugLex
from imedrecon.pilot.generate import generate_pilot

ap = argparse.ArgumentParser()
ap.add_argument("name"); ap.add_argument("model")
ap.add_argument("--vad", action="store_true"); ap.add_argument("--hotwords", action="store_true"); ap.add_argument("--prompt", action="store_true"); ap.add_argument("--nocond", action="store_true")
ap.add_argument("--stored", help="rescore stored recognition dumps from this directory instead of running an engine")
ap.add_argument("--cpus", type=int, default=0)
ap.add_argument("--limit", type=int, default=0, help="timing mode: only the first N clips of A0, no controls, no conditions")
a = ap.parse_args()
if a.cpus:
    ctypes.windll.kernel32.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    ctypes.windll.kernel32.SetProcessAffinityMask(ctypes.windll.kernel32.GetCurrentProcess(), (1 << a.cpus) - 1)
corpus = os.path.join(HERE, "audio-corpus")
out = os.path.join(HERE, "asr-runs", a.name)
os.makedirs(out, exist_ok=True)
manifest = json.load(open(os.path.join(corpus, "manifest.json"), encoding="utf-8"))
plan = manifest["plan"]

lex = json.load(open(r"C:\Users\DELL\Projects\ClinixMR\src\imedrecon\ingest\data\imr_druglex_v1.json", encoding="utf-8"))
terms = [g["id"] for g in lex["generics"]] + [b["text"] for b in lex["brands"]]
known = {t.lower() for t in terms} | {s.lower() for g in lex["generics"] for s in g.get("synonyms", [])}


class Proxy:
    def __init__(self, m, extra): self.m, self.extra = m, extra
    def transcribe(self, path, **kw):
        kw.update(self.extra)
        return self.m.transcribe(path, **kw)


extra = {}
if a.vad:
    extra["vad_filter"] = True
if a.nocond:
    extra["condition_on_previous_text"] = False
if a.hotwords:
    extra["hotwords"] = " ".join(terms)
if a.prompt:
    extra["initial_prompt"] = "Medication dictation: " + ", ".join(terms) + "."
res = {"name": a.name, "model": a.model, "extra": {k: (v if k not in ("hotwords", "initial_prompt") else "<%d terms>" % len(terms)) for k, v in extra.items()}}

run = E.Run(corpus, manifest, a.model, out)
t0 = time.perf_counter()
if a.stored:
    asr, secs, fail = {}, {}, {}
    for it in plan["audios"]:
        asr[it["id"]] = E.load_recognized(json.load(open(os.path.join(a.stored, it["id"] + ".json"), encoding="utf-8")))
        secs[it["id"]] = 0.0
    run.asr = None
else:
    tr = WhisperTranscriber(model=a.model)
    m = tr._load()
    res["load_seconds"] = round(time.perf_counter() - t0, 2)
    tr._model = Proxy(m, extra)
    run.asr = tr
    if a.limit:
        plan["audios"] = [it for it in plan["audios"] if it["profile"] == "A0"][:a.limit]
        plan["audio_profiles"] = {"A0": plan["audio_profiles"]["A0"]}
    asr, secs, fail = run.run_asr()
res["engine_failures"] = fail

names_of = {ln["mention_id"]: ln.get("name_surface") for it in plan["audios"] for ln in it["lines"]}
CUES = {"stop", "stopped", "hold", "start", "started", "continue", "increase", "decrease", "resume", "discontinue", "not", "no", "never", "without"}
res["asr"] = {}
cue_tot, cue_hit, cue_ins, cue_examples = collections.Counter(), collections.Counter(), collections.Counter(), []
split = {"in_lexicon": collections.Counter(), "held_out": collections.Counter()}
for prof in plan["audio_profiles"]:
    items = [E.asr_item_metrics(it, manifest["renders"][it["id"]], asr[it["id"]], secs[it["id"]], it["id"] in fail) for it in plan["audios"] if it["profile"] == prof]
    s = E.summarize_asr(items)
    s.pop("reliability", None); s.pop("worst_lines", None)
    res["asr"][prof] = s
    for it in items:
        for r in it["lines"]:
            ref, hyp = M.normalize_spoken(r["gold"]), M.normalize_spoken(r["hyp"])
            rc, hc = collections.Counter(w for w in ref if w in CUES), collections.Counter(w for w in hyp if w in CUES)
            cue_tot[prof] += sum(rc.values()); cue_hit[prof] += sum(min(v, hc[k]) for k, v in rc.items()); cue_ins[prof] += sum(max(0, v - rc[k]) for k, v in hc.items())
            if rc != hc and len(cue_examples) < 8 and prof == "A0":
                cue_examples.append({"gold": r["gold"], "hyp": r["hyp"]})
            nm = names_of.get(r["mention_id"])
            if nm and r["name"]:
                split["in_lexicon" if nm.lower() in known else "held_out"][prof + ":" + r["name"]] += 1
res["cues"] = {p: {"gold_cues": cue_tot[p], "kept": cue_hit[p], "inserted_not_in_gold": cue_ins[p]} for p in plan["audio_profiles"]}
res["cue_examples_A0"] = cue_examples
res["names_by_lexicon_membership"] = {k: dict(v) for k, v in split.items()}
if not a.limit:
    res["controls"] = run.run_controls(plan["seed"]) if not a.stored else None
    if res["controls"]:
        res["controls"].pop("clips_detail", None)
    ds = generate_pilot(plan["seed"], plan["n_patients"])
    lx = DrugLex.load()
    aud_geo = collections.defaultdict(dict)
    for it in plan["audios"]:
        aud_geo[it["profile"]][it["source_id"]] = [((s0, s1), ln["mention_id"]) for ln, (s0, s1) in zip(it["lines"], manifest["renders"][it["id"]]["spans"])]
    res["conditions"] = {}
    for prof in plan["audio_profiles"]:
        rec, kinds, geo = {}, {}, {}
        for it in plan["audios"]:
            if it["profile"] == prof:
                rec[it["source_id"]], kinds[it["source_id"]], geo[it["source_id"]] = asr[it["id"]], "asr", aud_geo[prof][it["source_id"]]
        res["conditions"]["AUD-" + prof] = E.run_condition("AUD-" + prof, ds, "rendered_text", rec, kinds, geo, lx)
res["wall_seconds"] = round(time.perf_counter() - t0, 1)


class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong), ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


pm = PMC(); pm.cb = ctypes.sizeof(pm)
ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pm), pm.cb)
res["peak_working_set_mb"] = round(pm.PeakWorkingSetSize / 1e6)
json.dump(res, open(os.path.join(HERE, "asr-runs", a.name + ".json"), "w", encoding="utf-8"), indent=1, default=str)
print(a.name, "done", res["wall_seconds"], "s; peak MB", res["peak_working_set_mb"])

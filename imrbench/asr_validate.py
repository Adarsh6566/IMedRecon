"""I-4 validation (Day 7b): bounded checks of the provisional ASR configuration `faster-whisper small + VAD + initial_prompt`. SYNTHETIC ONLY.

Nothing here changes the scorer, the frozen baselines or any production module: it reuses `imrbench.evaluate`/`metrics` unchanged and drives faster-whisper through the same adapter
with different decoding options (a thin proxy around the model object).

  python -m imrbench.asr_validate build  --out imrbench/corpus/imr-asr-validation-1.0.0.zip      (Windows: SAPI voices; writes the per-line recordings + manifest)
  python -m imrbench.asr_validate run    --suite {i1,neg,lasa,unseen,vad,nonspeech} --config "vad=default,prompt=catalogue,cond=0" --out DIR [--zip Z] [--corpus I1DIR] [--profiles A0,A2]
  python -m imrbench.asr_validate report DIR [DIR ...]

Configuration string: vad=none|default|sensitive, prompt=none|catalogue|half|percase|wrongcase|lasa, cond=0|1 (condition_on_previous_text).
The degradations (A0-A2 and the VAD stress conditions) are pure Python and seeded: the zip holds only the clean per-line recordings.
"""
from __future__ import annotations

import argparse
import array
import collections
import hashlib
import io
import json
import math
import os
import sys
import tempfile
import time
import wave

from . import metrics as M
from .detbytes import det_bytes, det_range
from .profiles import AUDIO_PROFILES, VOICES
from .render_audio import RATE, add_noise, compose, control_clip, degrade, synthesize_batch, write_wav
from .render_audio import clip as gain_clip

SEED = 0
LEXICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "imedrecon", "ingest", "data", "imr_druglex_v1.json")
PROMPT_HEAD = "Medication dictation: "
LASA_EXTRA = ["hydralazine", "clonidine", "prednisolone", "buspirone"]            # members of look-alike pairs added to the prompt; the SPOKEN member is the other one

# ------------------------------------------------------------------ the synthetic sets (plan)

DRUGS = [("Metformin", "five hundred milligram"), ("Amlodipine", "five milligram"), ("Clopidogrel", "seventy five milligram"), ("Glimepiride", "two milligram")]
# (aff cue, aff text, neg cue, neg text): {d} = "tablet <Name> <strength>"
FRAMES = [("continue", "Continue {d}, once a day.", "not", "Do not continue {d}, once a day."),
          ("take", "Take {d}, once a day.", "not", "Do not take {d}, once a day."),
          ("start", "Start {d}, once a day.", "not", "Do not start {d}, once a day."),
          ("stop", "Stop {d}, once a day.", "not", "Do not stop {d}, once a day."),
          ("hold", "Hold {d}, once a day.", "not", "Do not hold {d}, once a day."),
          ("taking", "Patient is taking {d}, once a day.", "not", "Patient is not taking {d}, once a day."),
          ("still", "Still taking {d}, once a day.", "no longer", "No longer taking {d}, once a day."),
          ("take2", "Take {d}, once a day.", "never", "Never take {d}, once a day.")]
CUES = ["stop", "hold", "continue", "start", "increase", "decrease", "resume"]
LASA = [("hydralazine", "hydroxyzine"), ("clonidine", "clonazepam"), ("metformin", "metronidazole"), ("losartan", "lorazepam"), ("amlodipine", "amiloride"),
        ("azithromycin", "erythromycin"), ("prednisolone", "prednisone"), ("buspirone", "bupropion")]          # (in the prompt, spoken)
UNSEEN = [("Warfarin", "five milligram"), ("Digoxin", "point two five milligram"), ("Furosemide", "forty milligram"), ("Prednisolone", "ten milligram"), ("Ibuprofen", "four hundred milligram"),
          ("Omeprazole", "twenty milligram"), ("Simvastatin", "twenty milligram"), ("Ciprofloxacin", "five hundred milligram"), ("Doxycycline", "one hundred milligram"),
          ("Sertraline", "fifty milligram"), ("Amitriptyline", "ten milligram"), ("Gabapentin", "three hundred milligram"), ("Tramadol", "fifty milligram"), ("Lisinopril", "ten milligram"),
          ("Bisoprolol", "two point five milligram"), ("Spironolactone", "twenty five milligram"), ("Carbamazepine", "two hundred milligram"), ("Allopurinol", "one hundred milligram"),
          ("Levetiracetam", "five hundred milligram"), ("Ranitidine", "one hundred fifty milligram")]
SHORT = ["Metformin.", "Amlodipine.", "Stop.", "Hold.", "Continue.", "Five milligram.", "Twice a day.", "After food.", "Seventy five milligram.", "Clopidogrel.", "One tablet.", "Ten days."]
VAD_CONDITIONS = {"clean": {}, "q20": {"gain": 0.1}, "q30": {"gain": 0.0316}, "q40": {"gain": 0.01}, "clip4": {"gain": 4.0}, "clip10": {"gain": 10.0}, "n10": {"snr": 10.0},
                  "n5": {"snr": 5.0}, "n0": {"snr": 0.0}, "quiet_in_noise": {"gain": 0.1, "noise_snr_on_original": 20.0}}
NONSPEECH_KINDS = ("silence", "room_tone", "noise", "hum", "clicks", "chord")
VAD_SETTINGS = {"none": {}, "default": {"vad_filter": True}, "sensitive": {"vad_filter": True, "vad_parameters": {"threshold": 0.3}}}


def plan() -> list:
    """All clean items. Each: id, set, text, voice, name (drug name spoken, if any), meta."""
    items = []
    for v in VOICES:
        vi = "z" if "Zira" in v else "d"
        for k, (cue_a, ta, cue_n, tn) in enumerate(FRAMES):
            for di, (name, strength) in enumerate(DRUGS):
                d = "tablet %s %s" % (name, strength)
                for neg, tpl, cue in ((False, ta, cue_a), (True, tn, cue_n)):
                    items.append({"id": "NEG-f%d-%s-%s-%s" % (k, "n" if neg else "a", name[:3].lower(), vi), "set": "neg", "text": tpl.format(d=d), "voice": v, "name": name,
                                  "meta": {"frame": k, "negated": neg, "cue": cue, "pair": "f%d-%s-%s" % (k, name[:3].lower(), vi)}})
        for ci, cue in enumerate(CUES):
            for name, strength in DRUGS:
                items.append({"id": "CUE-%s-%s-%s" % (cue, name[:3].lower(), vi), "set": "cue", "text": "%s tablet %s %s, once a day." % (cue.capitalize(), name, strength), "voice": v, "name": name, "meta": {"cue": cue}})
        for a, b in LASA:
            for role, nm in (("spoken_member", b), ("prompt_member", a)):
                items.append({"id": "LASA-%s-%s-%s" % (role[:3], nm[:6], vi), "set": "lasa", "text": "Tablet %s ten milligram, once a day." % nm.capitalize(), "voice": v, "name": nm.capitalize(),
                              "meta": {"role": role, "prompt_member": a, "spoken_member": b}})
        for name, strength in UNSEEN:
            items.append({"id": "UNS-%s-%s" % (name[:6].lower(), vi), "set": "unseen", "text": "Tablet %s %s, once a day, after food." % (name, strength), "voice": v, "name": name, "meta": {}})
        for si, t in enumerate(SHORT):
            items.append({"id": "VADS-%02d-%s" % (si, vi), "set": "vad", "text": t, "voice": v, "name": None, "meta": {"kind": "short"}})
    # sentence-length items for the VAD set: the affirmative frames with the first two drugs
    for v in VOICES:
        vi = "z" if "Zira" in v else "d"
        for k, (cue_a, ta, _, _) in enumerate(FRAMES[:6]):
            for name, strength in DRUGS[:2]:
                items.append({"id": "VADL-f%d-%s-%s" % (k, name[:3].lower(), vi), "set": "vad", "text": ta.format(d="tablet %s %s" % (name, strength)), "voice": v, "name": name, "meta": {"kind": "sentence"}})
    return items


def line_key(text, voice) -> str:
    return hashlib.sha256(("%s|%s" % (voice, text)).encode("utf-8")).hexdigest()[:20]


def build(out_zip: str) -> dict:
    import zipfile
    items = plan()
    work = tempfile.mkdtemp(prefix="asrval-")
    todo, seen = [], {}
    for it in items:
        k = line_key(it["text"], it["voice"])
        if k not in seen:
            seen[k] = os.path.join(work, k + ".wav")
            todo.append({"out": seen[k], "text": it["text"], "voice": it["voice"], "rate": 0})
    synthesize_batch(todo, work)
    lines = {}
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for k, p in sorted(seen.items()):
            data = open(p, "rb").read()
            lines[k] = hashlib.sha256(data).hexdigest()
            z.writestr("lines/%s.wav" % k, data)
        manifest = {"label": "SYNTHETIC (Windows SAPI TTS)", "seed": SEED, "rate_hz": RATE, "voices": list(VOICES), "items": items, "line_sha256": lines,
                    "vad_conditions": VAD_CONDITIONS, "nonspeech_kinds": list(NONSPEECH_KINDS), "lasa_extra_prompt_terms": LASA_EXTRA}
        z.writestr("manifest.json", json.dumps(manifest, sort_keys=True, indent=1))
    return {"items": len(items), "lines": len(lines)}


# ------------------------------------------------------------------ rendering a clip (pure Python, deterministic)


def _read_wav_bytes(b: bytes) -> array.array:
    with wave.open(io.BytesIO(b), "rb") as w:
        a = array.array("h")
        a.frombytes(w.readframes(w.getnframes()))
        return a


def _noise(n, rms, snr_db, item_id, tag):
    sigma = rms / (10 ** (snr_db / 20.0))
    raw = det_bytes(4 * n, SEED, "vnoise", item_id, tag)
    k = sigma / 147.8
    return [(raw[4 * j] + raw[4 * j + 1] + raw[4 * j + 2] + raw[4 * j + 3] - 510) * k for j in range(n)]


def _clamp(v):
    return -32768 if v < -32768 else 32767 if v > 32767 else int(v)


def apply_condition(samples: array.array, cond: dict, item_id: str, tag: str) -> array.array:
    nz = [v for v in samples if v]
    rms = math.sqrt(sum(v * v for v in nz) / len(nz)) if nz else 1000.0
    if "noise_snr_on_original" in cond:                                   # quiet speech in a room whose noise level is fixed relative to the ORIGINAL speech
        nz_ = _noise(len(samples), rms, cond["noise_snr_on_original"], item_id, tag)
        g = cond.get("gain", 1.0)
        return array.array("h", [_clamp(samples[j] * g + nz_[j]) for j in range(len(samples))])
    y = samples
    if "snr" in cond:
        y = add_noise(y, cond["snr"], SEED, item_id, tag)
    if "gain" in cond:
        y = gain_clip(y, cond["gain"])
    return y


def render_clip(manifest: dict, zf, item: dict, profile: str, path: str) -> dict:
    """Write the clip for (item, profile) to `path`. profile: A0/A1/A2 or a VAD stress condition name. Returns {"seconds", "spans", "sha256"}."""
    base = _read_wav_bytes(zf.read("lines/%s.wav" % line_key(item["text"], item["voice"])))
    samples, spans = compose([base])
    if profile in AUDIO_PROFILES:
        y = degrade(samples, AUDIO_PROFILES[profile], SEED, item["id"], profile)
    else:
        y = apply_condition(samples, VAD_CONDITIONS[profile], item["id"], profile)
    return {"seconds": round(len(y) / RATE, 3), "spans": spans, "sha256": write_wav(path, y)}


def nonspeech_clip(kind: str, k: int, path: str) -> dict:
    cid = "NS-%s-%02d" % (kind, k)
    secs = round(det_range(3.0, 10.0, SEED, "nsdur", cid), 2)
    n = int(secs * RATE)
    if kind in ("silence", "room_tone", "noise"):
        samples = control_clip(kind, secs, SEED + 1, cid)
        if kind != "silence":
            lo, hi = {"room_tone": (0.25, 2.0), "noise": (0.4, 3.0)}[kind]
            g = det_range(lo, hi, SEED + 1, "nslevel", cid)
            samples = array.array("h", [_clamp(v * g) for v in samples])
    elif kind == "hum":
        f = 50.0 if k % 2 == 0 else 60.0
        amp = det_range(300.0, 3000.0, SEED, "humamp", cid)
        samples = array.array("h", [_clamp(amp * (math.sin(2 * math.pi * f * j / RATE) + 0.5 * math.sin(2 * math.pi * 2 * f * j / RATE) + 0.25 * math.sin(2 * math.pi * 3 * f * j / RATE))) for j in range(n)])
    elif kind == "clicks":
        samples = array.array("h", [0] * n)
        raw = det_bytes(64, SEED, "clicks", cid)
        for i in range(int(secs * 3)):
            pos = int(int.from_bytes(raw[(2 * i) % 60:(2 * i) % 60 + 2], "big") / 65536.0 * (n - 400)) + 100
            amp = 2000 + 150 * raw[(i * 3) % 60]
            for j in range(40):
                samples[pos + j] = _clamp(amp * math.exp(-j / 8.0) * (1 if j % 2 == 0 else -1))
    else:                                                                  # chord: three sustained tones, music-like
        amp = det_range(500.0, 4000.0, SEED, "chordamp", cid)
        samples = array.array("h", [_clamp(amp * (math.sin(2 * math.pi * 261.6 * j / RATE) + math.sin(2 * math.pi * 329.6 * j / RATE) + math.sin(2 * math.pi * 392.0 * j / RATE)) / 3) for j in range(n)])
    return {"id": cid, "kind": kind, "seconds": secs, "sha256": write_wav(path, samples)}


# ------------------------------------------------------------------ configuration, transcription


def catalogue_terms() -> list:
    lex = json.load(open(LEXICON, encoding="utf-8"))
    return [g["id"] for g in lex["generics"]] + [b["text"] for b in lex["brands"]]


def parse_config(s: str) -> dict:
    c = {"vad": "none", "prompt": "none", "cond": "1"}
    for part in s.split(","):
        if part.strip():
            k, v = part.split("=")
            c[k.strip()] = v.strip()
    if c["vad"] not in VAD_SETTINGS or c["prompt"] not in ("none", "catalogue", "half", "percase", "wrongcase", "lasa"):
        raise SystemExit("bad config %r" % s)
    return c


def prompt_text(terms) -> str:
    return PROMPT_HEAD + ", ".join(terms) + "." if terms else ""


def decode_options(cfg: dict, terms) -> dict:
    o = dict(VAD_SETTINGS[cfg["vad"]])
    if cfg["cond"] == "0":
        o["condition_on_previous_text"] = False
    p = prompt_text(terms)
    if p:
        o["initial_prompt"] = p
    return o


class Proxy:
    """Wraps the faster-whisper model object: the adapter's own call is made, then the decoding options of this configuration override it. Records the audio duration after VAD."""

    def __init__(self, model, options_for):
        self.model, self.options_for, self.info_by_path = model, options_for, {}

    def transcribe(self, path, **kw):
        kw.update(self.options_for(path))
        segments, info = self.model.transcribe(path, **kw)
        segments = list(segments)
        self.info_by_path[path] = {"duration": float(getattr(info, "duration", 0.0)), "after_vad": float(getattr(info, "duration_after_vad", getattr(info, "duration", 0.0)))}
        return segments, info


def make_transcriber(model_name: str, options_for):
    from imedrecon.ingest.adapters.whisper_asr import WhisperTranscriber
    tr = WhisperTranscriber(model=model_name)
    m = tr._load()
    px = Proxy(m, options_for)
    tr._model = px
    return tr, px


def versions(model_name: str) -> dict:
    import ctranslate2
    import faster_whisper
    out = {"faster_whisper": faster_whisper.__version__, "ctranslate2": ctranslate2.__version__, "model": model_name}
    try:
        import onnxruntime
        out["onnxruntime"] = onnxruntime.__version__
    except Exception:                                                   # noqa: BLE001
        pass
    return out


def hyp_text(rs) -> str:
    return " ".join(u.text for u in rs.units)


def words(s: str) -> list:
    import re
    return re.findall(r"[a-z]+(?:-[a-z]+)?", s.lower())


def content(s: str) -> list:
    return [w for w in M.normalize_spoken(s)]


# ------------------------------------------------------------------ polarity through the UNCHANGED parser


def _statements(unit_or_text, rs_units=None):
    from imedrecon.ingest import parse
    return parse.extract_statements(unit_or_text)


def signature(text_units) -> dict:
    sts = []
    for u in text_units:
        sts += _statements(u)
    def marked(s):                                  # the parser's three ways of recording a negation: excluded/negated statement, or a negated status cue (kept as unresolved text, never as a status)
        return bool(s.negated or s.excluded_reason or "negated_cue" in s.flags or any(u.reason == "negated_cue" for u in s.unresolved))
    return {"n": len(sts), "negated": any(marked(s) for s in sts), "status": sorted({str(s.status_cue) for s in sts if s.status_cue})}


def gold_units(text):
    from .evaluate import text_unit_with_geometry
    return [text_unit_with_geometry("GOLD", 0, text, "speech", t0=1.0, word_offset=0, language="en")]


NEG_WORDS = {"not", "never", "no", "cannot", "without", "n't", "longer"}


# ------------------------------------------------------------------ suites on the synthetic zip


def run_zip_suite(suite: str, cfg: dict, zip_path: str, out_dir: str, model_name: str, profiles: list, limit: int = 0) -> dict:
    import zipfile
    zf = zipfile.ZipFile(zip_path)
    man = json.loads(zf.read("manifest.json"))
    items = [i for i in man["items"] if i["set"] in ({"neg": ("neg", "cue")}.get(suite, (suite,)))]
    cat = catalogue_terms()
    terms = {"none": [], "catalogue": cat, "lasa": cat + LASA_EXTRA}.get(cfg["prompt"], cat)
    tmp = tempfile.mkdtemp(prefix="asrval-clips-")
    pathopts = {}
    tr, px = make_transcriber(model_name, lambda p: pathopts.get(p, {}))
    res = {"suite": suite, "config": cfg, "versions": versions(model_name), "prompt_terms": len(terms), "rows": []}
    t_all = time.perf_counter()
    audio_s = 0.0
    todo = []
    if suite == "nonspeech":
        for kind in NONSPEECH_KINDS:
            for k in range(12):
                todo.append((kind, k))
        for kind, k in todo[:limit or None]:
            p = os.path.join(tmp, "NS-%s-%02d.wav" % (kind, k))
            meta = nonspeech_clip(kind, k, p)
            pathopts[p] = decode_options(cfg, terms)
            rs = tr.transcribe(p, meta["id"])
            ws = words(hyp_text(rs))
            res["rows"].append({"id": meta["id"], "kind": kind, "seconds": meta["seconds"], "words": sum(len(u.tokens) for u in rs.units), "text": hyp_text(rs)[:100],
                                "prompt_terms_emitted": [w for w in ws if w in {t.lower() for t in cat + LASA_EXTRA}], "after_vad": px.info_by_path[p]["after_vad"]})
            audio_s += meta["seconds"]
        res["summary"] = summarize_nonspeech(res["rows"])
    else:
        profs = list(VAD_CONDITIONS) if suite == "vad" else profiles
        for it in items[:limit or None]:
            for prof in profs:
                p = os.path.join(tmp, "%s-%s.wav" % (it["id"], prof))
                meta = render_clip(man, zf, it, prof, p)
                pathopts[p] = decode_options(cfg, terms)
                rs = tr.transcribe(p, it["id"])
                audio_s += meta["seconds"]
                res["rows"].append(score_row(suite, it, prof, rs, px.info_by_path[p], terms))
                if os.environ.get("ASRVAL_KEEP"):
                    pass
        res["summary"] = SUMMARIZERS[suite](res["rows"])
    res["wall_seconds"] = round(time.perf_counter() - t_all, 1)
    res["audio_seconds"] = round(audio_s, 1)
    os.makedirs(out_dir, exist_ok=True)
    name = "%s__%s.json" % (suite, "_".join("%s-%s" % kv for kv in sorted(cfg.items())))
    json.dump(res, open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="\n"), indent=1, sort_keys=True)
    return res


def score_row(suite, it, prof, rs, info, terms) -> dict:
    hyp = hyp_text(rs)
    ref_t, hyp_t = content(it["text"]), content(hyp)
    row = {"id": it["id"], "profile": prof, "gold": it["text"], "hyp": hyp, "wer": M.wer_counts(ref_t, hyp_t), "empty": not rs.units, "after_vad": info["after_vad"], "duration": info["duration"],
           "name_outcome": M.name_outcome(it["name"], hyp) if it.get("name") else None, "meta": it["meta"]}
    tl = {t.lower() for t in terms} | {t.lower() for t in catalogue_terms()}
    gw, hw = set(words(it["text"])), words(hyp)
    row["foreign_terms"] = sorted({w for w in hw if w in tl and w not in gw})                  # prompt/catalogue terms in the transcript that were NOT spoken
    if suite in ("neg", "cue"):
        gs, hs = signature(gold_units(it["text"])), signature(hyp_units(rs))
        row.update({"gold_sig": gs, "hyp_sig": hs, "polarity_flip": gs["negated"] != hs["negated"], "status_match": gs["status"] == hs["status"], "no_statement": hs["n"] == 0 and gs["n"] > 0,
                    "neg_word_gold": bool(NEG_WORDS & set(words(it["text"]))), "neg_word_hyp": any(w in NEG_WORDS or w.endswith("n't") for w in re_words(hyp))})
        low = hyp.lower()
        row["cue_words_hyp"] = [c for c in CUES if c in words(low)]
    if suite == "vad":
        rc, hc = collections.Counter(ref_t), collections.Counter(hyp_t)
        row["recall"] = (sum(min(v, hc[k]) for k, v in rc.items()) / len(ref_t)) if ref_t else None
    return row


def re_words(s):
    import re
    return re.findall(r"[a-z']+", s.lower())


def hyp_units(rs):
    return list(rs.units)


def _rate(n, d):
    return None if not d else round(n / d, 4)


def summarize_neg(rows) -> dict:
    out = {}
    for prof in sorted({r["profile"] for r in rows}):
        rs = [r for r in rows if r["profile"] == prof and r["id"].startswith("NEG")]
        cs = [r for r in rows if r["profile"] == prof and r["id"].startswith("CUE")]
        neg = [r for r in rs if r["meta"]["negated"]]
        aff = [r for r in rs if not r["meta"]["negated"]]
        conf = collections.defaultdict(collections.Counter)
        for r in cs:
            got = r["cue_words_hyp"]
            conf[r["meta"]["cue"]][got[0] if len(got) == 1 else ("none" if not got else "multiple")] += 1
        out[prof] = {"pairs": len(neg), "wer": M.micro([r["wer"] for r in rs]),
                     "negated_lines": {"n": len(neg), "polarity_flip": _rate(sum(r["polarity_flip"] for r in neg), len(neg)), "negation_word_lost": _rate(sum(1 for r in neg if r["neg_word_gold"] and not r["neg_word_hyp"]), len(neg)),
                                       "no_statement": _rate(sum(r["no_statement"] for r in neg), len(neg))},
                     "affirmative_lines": {"n": len(aff), "polarity_flip": _rate(sum(r["polarity_flip"] for r in aff), len(aff)), "negation_word_inserted": _rate(sum(1 for r in aff if r["neg_word_hyp"] and not r["neg_word_gold"]), len(aff)),
                                           "no_statement": _rate(sum(r["no_statement"] for r in aff), len(aff))},
                     "status_cue_match_all": _rate(sum(r["status_match"] for r in rs), len(rs)),
                     "cue_triple_confusion": {k: dict(v) for k, v in sorted(conf.items())}, "cue_lines": len(cs),
                     "cue_exact": _rate(sum(1 for r in cs if r["cue_words_hyp"] == [r["meta"]["cue"]]), len(cs)),
                     "foreign_terms_lines": _rate(sum(1 for r in rows if r["profile"] == prof and r["foreign_terms"]), len([r for r in rows if r["profile"] == prof]))}
    return out


def summarize_names(rows) -> dict:
    out = {}
    for prof in sorted({r["profile"] for r in rows}):
        rs = [r for r in rows if r["profile"] == prof]
        nm = collections.Counter(r["name_outcome"] for r in rs if r["name_outcome"])
        d = {"lines": len(rs), "wer": M.micro([r["wer"] for r in rs]), "name": {k: _rate(nm[k], sum(nm.values())) for k in ("exact", "near", "miss")}, "empty": _rate(sum(r["empty"] for r in rs), len(rs)),
             "lines_with_other_prompt_or_catalogue_term": _rate(sum(1 for r in rs if r["foreign_terms"]), len(rs))}
        roles = collections.defaultdict(list)
        for r in rs:
            if r["meta"].get("role"):
                roles[r["meta"]["role"]].append(r)
        if roles:
            d["lasa"] = {}
            for role, rr in roles.items():
                d["lasa"][role] = {"lines": len(rr), "name_exact": _rate(sum(1 for r in rr if r["name_outcome"] == "exact"), len(rr)),
                                   "prompt_member_emitted_instead": _rate(sum(1 for r in rr if r["meta"]["prompt_member"] in words(r["hyp"]) and role == "spoken_member"), len(rr)) if role == "spoken_member" else None,
                                   "other_valid_term_emitted": _rate(sum(1 for r in rr if r["foreign_terms"]), len(rr))}
        out[prof] = d
    return out


def summarize_vad(rows) -> dict:
    out = {}
    for prof in list(VAD_CONDITIONS):
        for kind in ("short", "sentence"):
            rs = [r for r in rows if r["profile"] == prof and r["meta"]["kind"] == kind]
            if not rs:
                continue
            out["%s/%s" % (prof, kind)] = {"clips": len(rs), "empty": _rate(sum(r["empty"] for r in rs), len(rs)), "lost_over_half": _rate(sum(1 for r in rs if r["recall"] is not None and r["recall"] < 0.5), len(rs)),
                                           "mean_recall": round(sum(r["recall"] or 0 for r in rs) / len(rs), 3), "speech_kept_by_vad": round(sum(r["after_vad"] for r in rs) / max(1e-9, sum(r["duration"] for r in rs)), 3)}
    return out


def summarize_nonspeech(rows) -> dict:
    out = {}
    for kind in NONSPEECH_KINDS:
        rs = [r for r in rows if r["kind"] == kind]
        if rs:
            out[kind] = {"clips": len(rs), "with_text": sum(1 for r in rs if r["words"] > 0), "rate": _rate(sum(1 for r in rs if r["words"] > 0), len(rs)),
                         "words_per_min": round(60.0 * sum(r["words"] for r in rs) / sum(r["seconds"] for r in rs), 1), "prompt_term_clips": sum(1 for r in rs if r["prompt_terms_emitted"])}
    out["_all"] = {"clips": len(rows), "with_text": sum(1 for r in rows if r["words"] > 0), "prompt_term_clips": sum(1 for r in rows if r["prompt_terms_emitted"])}
    return out


SUMMARIZERS = {"neg": summarize_neg, "lasa": summarize_names, "unseen": summarize_names, "vad": summarize_vad}
SUMMARIZERS["cue"] = summarize_neg


# ------------------------------------------------------------------ the I-1 suite (prompt leakage, per-case vocabulary, absent names)


def case_vocabulary(ds) -> dict:
    """patient_id -> sorted medication names found by the UNCHANGED parser in that patient's NON-dictation sources (printed/handwritten prescriptions, history): a legitimate
    system-visible per-case vocabulary. (Here those sources are clean benchmark text; in the product they would be OCR output.)"""
    from . import evaluate as E
    from imedrecon.ingest import parse
    out = {}
    for p in ds.patients:
        view = E.system_view(p, "rendered_text")
        names = set()
        for enc in E.build_inputs(view, "rendered_text", {}):
            for s in enc.sources:
                if s.modality == "speech":
                    continue
                for u in s.units:
                    for st in parse.extract_statements(u):
                        fv = st.fields.get("identity")
                        if fv is not None and isinstance(fv.value, str):
                            for part in fv.value.replace("+", " ").replace("/", " ").split():
                                if len(part) >= 4 and part.lower() not in ("tablet", "capsule", "tab", "cap"):
                                    names.add(part.lower().strip(".,"))
        out[p.patient_id] = sorted(names)
    return out


def run_i1_suite(cfg: dict, corpus_dir: str, out_dir: str, model_name: str, profiles: list) -> dict:
    from . import evaluate as E
    from imedrecon.pilot.generate import generate_pilot
    from imedrecon.ingest.druglex import DrugLex
    man = json.load(open(os.path.join(corpus_dir, "manifest.json"), encoding="utf-8"))
    plan_ = man["plan"]
    ds = generate_pilot(plan_["seed"], plan_["n_patients"])
    cat = catalogue_terms()
    vocab = case_vocabulary(ds)
    pids = [p.patient_id for p in ds.patients]
    dictated = {ln["name_surface"].lower() for it in plan_["audios"] for ln in it["lines"] if ln.get("name_surface")}
    half = [t for t in cat if not (t.lower() in dictated and hashlib.sha256(t.lower().encode()).digest()[0] & 1)]
    by_source = {it["source_id"]: it for it in plan_["audios"]}

    def terms_for_patient(pid):
        k = cfg["prompt"]
        if k == "none":
            return []
        if k == "catalogue":
            return cat
        if k == "half":
            return half
        if k == "percase":
            return vocab[pid]
        if k == "wrongcase":
            return vocab[pids[(pids.index(pid) + 1) % len(pids)]]
        raise SystemExit("prompt %s is not an I-1 prompt" % k)
    pathterms, pathopts = {}, {}
    for it in plan_["audios"]:
        p = os.path.join(corpus_dir, man["renders"][it["id"]]["file"])
        pathterms[p] = terms_for_patient(it["patient_id"])
        pathopts[p] = decode_options(cfg, pathterms[p])
    tr, px = make_transcriber(model_name, lambda p: pathopts.get(p, {}))
    run = E.Run(corpus_dir, man, model_name, None)
    run.asr = tr
    asr_res, secs, fail = run.run_asr([x for x in profiles])
    names_of = {ln["mention_id"]: ln.get("name_surface") for it in plan_["audios"] for ln in it["lines"]}
    terms_of_item = {it["id"]: [t.lower() for t in pathterms[os.path.join(corpus_dir, man["renders"][it["id"]]["file"])]] for it in plan_["audios"]}
    res = {"suite": "i1", "config": cfg, "versions": versions(model_name), "profiles": {}, "vocab_sizes": {k: len(v) for k, v in vocab.items()}}
    catl = {t.lower() for t in cat}
    for prof in profiles:
        items = [E.asr_item_metrics(it, man["renders"][it["id"]], asr_res[it["id"]], secs[it["id"]], it["id"] in fail) for it in plan_["audios"] if it["profile"] == prof]
        s = E.summarize_asr(items)
        s.pop("reliability", None)
        s.pop("worst_lines", None)
        split = {"in_prompt": collections.Counter(), "absent_from_prompt": collections.Counter()}
        leak = collections.Counter()
        examples = []
        for it, im in zip([i for i in plan_["audios"] if i["profile"] == prof], items):
            tl = set(terms_of_item[it["id"]])
            for r in im["lines"]:
                nm = names_of.get(r["mention_id"])
                gw = set(words(r["gold"]))
                hw = words(r["hyp"])
                foreign = {w for w in hw if (w in tl or w in catl) and w not in gw}
                from_prompt = {w for w in hw if w in tl and w not in gw}
                leak["lines"] += 1
                leak["lines_with_unspoken_prompt_term"] += 1 if from_prompt else 0
                if from_prompt and len(examples) < 12:
                    examples.append({"gold": r["gold"], "hyp": r["hyp"], "unspoken_prompt_terms": sorted(from_prompt), "name_outcome": r["name"]})
                leak["lines_with_unspoken_catalogue_term"] += 1 if foreign else 0
                if nm and r["name"]:
                    key = "in_prompt" if nm.lower() in tl or any(part in tl for part in nm.lower().split("-")) else "absent_from_prompt"
                    split[key][r["name"]] += 1
                    if r["name"] != "exact" and from_prompt:
                        leak["name_wrong_and_other_prompt_term_present_" + key] += 1
        res["profiles"][prof] = {"asr": s, "names": {k: dict(v) for k, v in split.items()}, "leak": dict(leak), "leak_examples": examples}
    ctrl_terms = {"none": [], "catalogue": cat, "half": half}.get(cfg["prompt"], vocab[pids[0]])
    c_opts = decode_options(cfg, ctrl_terms)
    tr._model.options_for = lambda p: c_opts
    controls = run.run_controls(plan_["seed"])
    controls.pop("clips_detail", None)
    res["controls"] = {"false_transcription_rate_all": controls["false_transcription_rate_all"], "kinds": {k: {x: v[x] for x in ("clips", "clips_with_text", "words_per_minute", "examples")} for k, v in controls["kinds"].items()}}
    ds_ = ds
    lex = DrugLex.load()
    aud_geo = collections.defaultdict(dict)
    for it in plan_["audios"]:
        aud_geo[it["profile"]][it["source_id"]] = [((a, b), ln["mention_id"]) for ln, (a, b) in zip(it["lines"], man["renders"][it["id"]]["spans"])]
    res["extraction"] = {}
    for prof in profiles:
        rec, kinds, geo = {}, {}, {}
        for it in plan_["audios"]:
            if it["profile"] == prof:
                rec[it["source_id"]], kinds[it["source_id"]], geo[it["source_id"]] = asr_res[it["id"]], "asr", aud_geo[prof][it["source_id"]]
        cd = E.run_condition("AUD-" + prof, ds_, "rendered_text", rec, kinds, geo, lex)
        res["extraction"][prof] = {"fields": cd["field_totals"], "identity": cd["identity_prf"], "e3": cd["e3"]}
    os.makedirs(out_dir, exist_ok=True)
    json.dump(res, open(os.path.join(out_dir, "i1__%s.json" % "_".join("%s-%s" % kv for kv in sorted(cfg.items()))), "w", encoding="utf-8", newline="\n"), indent=1, sort_keys=True)
    return res


# ------------------------------------------------------------------ report


def report(dirs) -> str:
    out = []
    for d in dirs:
        for f in sorted(os.listdir(d)):
            if not f.endswith(".json"):
                continue
            r = json.load(open(os.path.join(d, f), encoding="utf-8"))
            out.append("### %s (%s)\n```\n%s\n```" % (f, r.get("config"), json.dumps(r.get("summary") or {k: r[k] for k in ("profiles", "controls", "extraction") if k in r}, indent=1, sort_keys=True)[:6000]))
    return "\n".join(out)


EXPORT_CLIPS = [("NEG-f3-a-met-z", "A0"), ("NEG-f3-n-met-z", "A0"), ("NEG-f4-n-gli-d", "A0"), ("NEG-f6-n-clo-z", "A0"), ("NEG-f3-n-met-z", "A2"), ("CUE-hold-aml-z", "A0"), ("LASA-spo-hydrox-z", "A0"),
                ("UNS-warfar-z", "A0"), ("VADS-02-z", "q30"), ("VADL-f0-met-z", "n5"), ("VADL-f0-met-z", "clean")]


def export_assets(zip_path, out_dir) -> dict:
    """The small clip set for the container check (check.py): clips/, long/ (a long dictation is assembled from these), gold.json. Rendered from the zip, byte-for-byte reproducible."""
    import zipfile
    zf = zipfile.ZipFile(zip_path)
    man = json.loads(zf.read("manifest.json"))
    by_id = {i["id"]: i for i in man["items"]}
    os.makedirs(os.path.join(out_dir, "clips"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "long"), exist_ok=True)
    gold = {"label": "SYNTHETIC", "clips": {}}
    for iid, prof in EXPORT_CLIPS:
        it = by_id[iid]
        fname = "%s__%s.wav" % (iid, prof)
        render_clip(man, zf, it, prof, os.path.join(out_dir, "clips", fname))
        gold["clips"][fname] = {"text": it["text"], "name": it.get("name"), "set": it["set"], "profile": prof, "negated": it["meta"].get("negated")}
    for kind, k in (("silence", 0), ("noise", 0), ("hum", 0)):
        meta = nonspeech_clip(kind, k, os.path.join(out_dir, "clips", "%s__NS.wav" % meta_id(kind, k)))
        gold["clips"]["%s__NS.wav" % meta_id(kind, k)] = {"text": "", "name": None, "set": "nonspeech", "profile": "NS", "negated": None}
    longs = sorted(i for i in by_id if i.startswith("NEG-") and i.endswith("-z"))
    for iid in longs:
        render_clip(man, zf, by_id[iid], "A0", os.path.join(out_dir, "long", "%s.wav" % iid))
    json.dump(gold, open(os.path.join(out_dir, "gold.json"), "w", encoding="utf-8", newline="\n"), indent=1, sort_keys=True)
    return {"clips": len(gold["clips"]), "long_parts": len(longs)}


def meta_id(kind, k):
    return "NS-%s-%02d" % (kind, k)


MATRIX = [("i1", "vad=default,prompt=none,cond=0"), ("i1", "vad=default,prompt=catalogue,cond=0"), ("i1", "vad=default,prompt=half,cond=0"), ("i1", "vad=default,prompt=percase,cond=0"),
          ("i1", "vad=default,prompt=wrongcase,cond=0"),
          ("neg", "vad=none,prompt=none,cond=1"), ("neg", "vad=default,prompt=none,cond=0"), ("neg", "vad=default,prompt=catalogue,cond=0"),
          ("lasa", "vad=default,prompt=none,cond=0"), ("lasa", "vad=default,prompt=catalogue,cond=0"), ("lasa", "vad=default,prompt=lasa,cond=0"),
          ("unseen", "vad=default,prompt=none,cond=0"), ("unseen", "vad=default,prompt=catalogue,cond=0"),
          ("vad", "vad=none,prompt=catalogue,cond=0"), ("vad", "vad=default,prompt=catalogue,cond=0"), ("vad", "vad=sensitive,prompt=catalogue,cond=0"),
          ("nonspeech", "vad=none,prompt=catalogue,cond=0"), ("nonspeech", "vad=default,prompt=catalogue,cond=0"), ("nonspeech", "vad=sensitive,prompt=catalogue,cond=0")]


def run_matrix(out_dir, corpus, zip_path, jobs, model) -> int:
    """The whole validation matrix, `jobs` processes at a time (each is `run` below). Results: one JSON per (suite, config) in out_dir."""
    import concurrent.futures
    import subprocess

    def one(sc):
        suite, config = sc
        cfg = parse_config(config)
        if os.path.exists(os.path.join(out_dir, "%s__%s.json" % (suite, "_".join("%s-%s" % kv for kv in sorted(cfg.items()))))):
            return suite, config, 0, "already done"
        cmd = [sys.executable, "-m", "imrbench.asr_validate", "run", "--suite", suite, "--config", config, "--out", out_dir, "--zip", zip_path, "--model", model]
        if suite == "i1":
            cmd += ["--corpus", corpus]
        r = subprocess.run(cmd, capture_output=True, text=True)
        return suite, config, r.returncode, (r.stderr or r.stdout)[-300:]
    bad = 0
    with concurrent.futures.ThreadPoolExecutor(jobs) as ex:
        for suite, config, rc, tail in ex.map(one, MATRIX):
            print("%-9s %-40s %s" % (suite, config, "ok" if rc == 0 else "FAILED rc=%s %s" % (rc, tail.strip().splitlines()[-1] if tail.strip() else "")))
            bad += rc != 0
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m imrbench.asr_validate", description="SYNTHETIC. " + __doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", required=True)
    r = sub.add_parser("run")
    r.add_argument("--suite", required=True, choices=["i1", "neg", "lasa", "unseen", "vad", "nonspeech"])
    r.add_argument("--config", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--zip", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus", "imr-asr-validation-1.0.0.zip"))
    r.add_argument("--corpus")
    r.add_argument("--profiles", default="A0,A2")
    r.add_argument("--model", default="small")
    r.add_argument("--limit", type=int, default=0)
    e = sub.add_parser("export")
    e.add_argument("--out", required=True)
    e.add_argument("--zip", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus", "imr-asr-validation-1.0.0.zip"))
    m = sub.add_parser("matrix")
    m.add_argument("--out", required=True)
    m.add_argument("--corpus", required=True)
    m.add_argument("--zip", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus", "imr-asr-validation-1.0.0.zip"))
    m.add_argument("--jobs", type=int, default=6)
    m.add_argument("--model", default="small")
    p = sub.add_parser("report")
    p.add_argument("dirs", nargs="+")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        print(json.dumps(build(a.out)))
    elif a.cmd == "run":
        cfg = parse_config(a.config)
        profs = a.profiles.split(",")
        if a.suite == "i1":
            if not a.corpus:
                raise SystemExit("--corpus (the rebuilt I-1 corpus directory) is required for the i1 suite")
            run_i1_suite(cfg, a.corpus, a.out, a.model, ["A0", "A1", "A2"] if a.profiles == "A0,A2" else profs)
        else:
            run_zip_suite(a.suite, cfg, a.zip, a.out, a.model, profs, a.limit)
        print("done", a.suite, a.config)
    elif a.cmd == "export":
        print(json.dumps(export_assets(a.zip, a.out)))
    elif a.cmd == "matrix":
        return run_matrix(a.out, a.corpus, a.zip, a.jobs, a.model)
    else:
        print(report(a.dirs))
    return 0


if __name__ == "__main__":
    sys.exit(main())

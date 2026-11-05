"""Corpus plan and builder. The PLAN (what is rendered and the gold truth) is machine independent and hashed (`gold_hash`); the RENDERS (image and audio files) depend on the
fonts, Pillow and speech engine of the machine and are recorded with their own hashes (`render_hash`, informational).

Ground truth is never altered: every gold line is the pilot mention's `rendered_text` (the clean text before the pilot's text-level corruption) with the mention's intended
fields. Real recognition errors come from the real engines, not from simulated corruption.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sys

from imedrecon.compare import intended
from imedrecon.pilot.generate import dataset_hash, generate_pilot
from imedrecon.schema import SCORED_FIELDS, SourceType, to_jsonable

from . import AUDIT_ID, CORPUS_ID, CORPUS_VERSION, SYNTHETIC_LABEL
from .detbytes import det_choice
from .profiles import AUDIO_PROFILES, FONTS, IMAGE_PROFILES, VOICE_RATES, VOICES
from .render_audio import RATE, compose, control_clip, degrade, read_wav, synthesize_batch, write_wav
from .render_image import draw_params, font_hash, render_lines

DEFAULT_SEED = 0
DEFAULT_PATIENTS = 20
CONTROLS = (("silence", 8.0), ("room_tone", 8.0), ("noise", 8.0))


def gold_fields(m) -> dict:
    """The mention's intended, stated fields as plain JSON (what the system is supposed to extract from the rendered line)."""
    out = {}
    for f in SCORED_FIELDS:
        if f in m.evidence:
            out[f] = to_jsonable(intended(m, f))
    return out


def name_surface(m) -> str | None:
    """The medication name exactly as written in the rendered text (brand or generic), or None if neither can be located."""
    text = m.rendered_text
    low = text.lower()
    cands = ([m.brand] if m.brand else []) + [i.generic_id for i in m.ingredients]
    for c in cands:
        if c and c.lower() in low:
            i = low.index(c.lower())
            return text[i:i + len(c)]
    return None


def _line(m, role="gold") -> dict:
    return {"role": role, "text": m.rendered_text, "mention_id": m.mention_id, "line_index": m.meta.line_index, "intended_text": m.intended_text,
            "name_surface": name_surface(m), "fields": gold_fields(m)}


def plan(seed: int = DEFAULT_SEED, n_patients: int = DEFAULT_PATIENTS, image_profiles=None, audio_profiles=None) -> dict:
    """The machine-independent plan: items to render with their gold lines, and an explicit account of everything not rendered."""
    ds = generate_pilot(seed, n_patients)
    image_profiles = list(image_profiles or IMAGE_PROFILES)
    audio_profiles = list(audio_profiles or AUDIO_PROFILES)
    images, audios = [], []
    excl = {"rx_handwritten_lines": 0, "dictation_non_english_lines": 0, "dictation_non_english_sources": 0, "history_lines": 0}
    totals = {"mentions": 0, "rx_printed_lines": 0, "dictation_en_lines": 0}
    for p in ds.patients:
        by_src = {}
        for m in sorted(p.mentions, key=lambda x: (x.source_id, x.meta.line_index)):
            by_src.setdefault(m.source_id, []).append(m)
            totals["mentions"] += 1
        enc_date = {e.encounter_id: e.date for e in p.encounters}
        for s in p.sources:
            ms = by_src.get(s.source_id, [])
            if s.source_type == SourceType.RX_HANDWRITTEN:
                excl["rx_handwritten_lines"] += len(ms)
            elif s.source_type == SourceType.HISTORY_RECORD:
                excl["history_lines"] += len(ms)
            elif s.source_type == SourceType.RX_PRINTED:
                totals["rx_printed_lines"] += len(ms)
                lines = ([{"role": "furniture", "text": "Clinic OPD     Date: %s" % enc_date[s.encounter_id]}] + [_line(m) for m in ms] +
                         [{"role": "furniture", "text": "Signature: ____________"}])
                for prof in image_profiles:
                    iid = "IMG-%s-%s" % (s.source_id, prof)
                    images.append({"id": iid, "patient_id": p.patient_id, "encounter_id": s.encounter_id, "source_id": s.source_id, "profile": prof, "lines": lines})
            elif s.source_type == SourceType.DICTATION:
                if any(m.meta.language != "en" for m in ms):
                    excl["dictation_non_english_lines"] += len(ms)
                    excl["dictation_non_english_sources"] += 1
                    continue
                totals["dictation_en_lines"] += len(ms)
                voice = det_choice(VOICES, seed, "voice", s.source_id)
                rate = det_choice(VOICE_RATES, seed, "rate", s.source_id)
                for prof in audio_profiles:
                    aid = "AUD-%s-%s" % (s.source_id, prof)
                    audios.append({"id": aid, "patient_id": p.patient_id, "encounter_id": s.encounter_id, "source_id": s.source_id, "profile": prof, "voice": voice, "rate": rate,
                                   "lines": [_line(m) for m in ms]})
    controls = [{"id": "CTL-%s" % k, "kind": k, "seconds": sec} for k, sec in CONTROLS]
    core = {"corpus_id": CORPUS_ID, "corpus_version": CORPUS_VERSION, "label": SYNTHETIC_LABEL, "seed": seed, "n_patients": n_patients, "pilot_dataset_hash": dataset_hash(ds),
            "image_profiles": {k: IMAGE_PROFILES[k] for k in image_profiles}, "audio_profiles": {k: AUDIO_PROFILES[k] for k in audio_profiles}, "fonts_requested": list(FONTS),
            "voices_requested": list(VOICES), "images": images, "audios": audios, "controls": controls, "not_rendered": excl, "totals": totals}
    core["gold_hash"] = hashlib.sha256(json.dumps(core, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return core


def environment() -> dict:
    return {"python": sys.version.split()[0], "platform": platform.platform(), "pillow": _pillow_version(), "fonts": {f: font_hash(f) for f in FONTS},
            "tts": "Windows System.Speech (SAPI)", "audio_rate_hz": RATE}


def _pillow_version() -> str:
    import importlib
    return importlib.import_module("PIL").__version__


def build(out_dir: str, seed: int = DEFAULT_SEED, n_patients: int = DEFAULT_PATIENTS, image_profiles=None, audio_profiles=None, with_audio: bool = True, with_images: bool = True,
          expected: dict | None = None) -> dict:
    """Render the corpus into `out_dir` and return the manifest ({"plan": ..., "renders": ..., "environment": ...}). If `expected` (an earlier manifest) is given, font hashes are
    compared and a mismatch is reported in `environment_differences` (pixel hashes will then differ; gold does not)."""
    core = plan(seed, n_patients, image_profiles, audio_profiles)
    os.makedirs(os.path.join(out_dir, "images"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "audio"), exist_ok=True)
    env = environment()
    renders = {}
    if with_images:
        for it in core["images"]:
            params = draw_params(seed, it["source_id"], it["profile"])
            ext = "jpg" if params["jpeg"] else "png"
            rel = "images/%s.%s" % (it["id"], ext)
            res = render_lines([{"role": ln["role"], "text": ln["text"]} for ln in it["lines"]], params, seed, it["id"], os.path.join(out_dir, rel))
            renders[it["id"]] = {"file": rel, "sha256": res["sha256"], "size": res["size"], "params": params,
                                 "boxes": [{"bbox": ln["bbox"], "bbox_clean": ln["bbox_clean"], "polygon": ln["polygon"]} for ln in res["lines"]]}
    if with_audio:
        tts_dir = os.path.join(out_dir, "_tts")
        base_items, seen = [], {}
        for it in core["audios"]:
            for ln in it["lines"]:
                key = (it["source_id"], ln["line_index"])
                if key not in seen:
                    out = os.path.join(tts_dir, "%s_%d.wav" % (it["source_id"], ln["line_index"]))
                    seen[key] = out
                    base_items.append({"out": os.path.abspath(out), "text": ln["text"], "voice": it["voice"], "rate": it["rate"]})
        os.makedirs(tts_dir, exist_ok=True)
        synthesize_batch(base_items, tts_dir)
        base_by_source = {}
        for it in core["audios"]:
            if it["source_id"] in base_by_source:
                continue
            samples, spans = compose([read_wav(seen[(it["source_id"], ln["line_index"])]) for ln in it["lines"]])
            base_by_source[it["source_id"]] = (samples, spans)
        for it in core["audios"]:
            samples, spans = base_by_source[it["source_id"]]
            deg = degrade(samples, AUDIO_PROFILES[it["profile"]], seed, it["source_id"], it["profile"])
            rel = "audio/%s.wav" % it["id"]
            digest = write_wav(os.path.join(out_dir, rel), deg)
            renders[it["id"]] = {"file": rel, "sha256": digest, "seconds": round(len(deg) / RATE, 3), "spans": [list(s) for s in spans]}
        for c in core["controls"]:
            rel = "audio/%s.wav" % c["id"]
            digest = write_wav(os.path.join(out_dir, rel), control_clip(c["kind"], c["seconds"], seed, c["id"]))
            renders[c["id"]] = {"file": rel, "sha256": digest, "seconds": c["seconds"]}
    render_hash = hashlib.sha256(json.dumps({k: v["sha256"] for k, v in sorted(renders.items())}).encode("utf-8")).hexdigest()
    manifest = {"plan": core, "renders": renders, "render_hash": render_hash, "environment": env, "audit_corpus": AUDIT_ID}
    if expected is not None:
        diff = {f: (expected["environment"]["fonts"].get(f), h) for f, h in env["fonts"].items() if expected["environment"]["fonts"].get(f) != h}
        manifest["environment_differences"] = diff
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, sort_keys=True, ensure_ascii=False, indent=1)
        fh.write("\n")
    return manifest


def verify_gold(core: dict) -> list:
    """Ground-truth integrity: every gold line equals the pilot mention it came from (text, intended text, fields, source and line index). Returns problems (empty = intact)."""
    ds = generate_pilot(core["seed"], core["n_patients"])
    men = {m.mention_id: m for p in ds.patients for m in p.mentions}
    problems = []
    if dataset_hash(ds) != core["pilot_dataset_hash"]:
        problems.append("pilot dataset hash differs from the plan")
    for kind in ("images", "audios"):
        for it in core[kind]:
            for ln in it["lines"]:
                if ln["role"] != "gold":
                    continue
                m = men.get(ln["mention_id"])
                if m is None:
                    problems.append("%s: unknown mention %s" % (it["id"], ln["mention_id"]))
                    continue
                if ln["text"] != m.rendered_text or ln["intended_text"] != m.intended_text or ln["fields"] != gold_fields(m):
                    problems.append("%s: gold line differs from mention %s" % (it["id"], m.mention_id))
                if m.source_id != it["source_id"] or m.meta.line_index != ln["line_index"]:
                    problems.append("%s: source/line of %s differs" % (it["id"], m.mention_id))
    return problems

"""Run the CURRENT pipeline (Windows OCR, faster-whisper `small`, the rule-based parser, IMR-DrugLex, E1 -> E2 -> reconciliation) on the built corpus and compute stage metrics.

TWO LAYERS, kept apart on purpose:
  PREDICTION   `system_view`, `build_inputs`, `predict` (and the OCR/ASR engines) - they see file paths, source ids, line indexes, encounter dates and the TEXT of lines that are fed
               as text. They never receive labels: no intended text, fields, event ids, pair labels or lineage ids. tests/test_benchmark_isolation.py enforces this by AST inspection
               of these functions and by poisoning every gold label and checking that predictions do not change.
  SCORING      everything else here. Only this layer reads the gold dataset, after predictions exist.

Stages scored: OCR (CER, WER, digits, names, document outcomes, locator validity), ASR (WER, CER, names, numbers with units, boundaries, calibration, speed, negative controls),
extraction (per-field precision/recall/F1, silent vs flagged misses, identity), end to end (E3 timeline evaluation of full patient records) and propagation of engine errors.
"""
from __future__ import annotations

import hashlib
import importlib.metadata as md
import json
import os
import time
from collections import Counter, defaultdict

from imedrecon.compare import agree
from imedrecon.evaluation import evaluate_dataset, registry_from_patient
from imedrecon.ingest import pilot_bridge as B
from imedrecon.ingest.adapters.static import text_unit_with_geometry
from imedrecon.ingest.adapters.whisper_asr import WhisperTranscriber
from imedrecon.ingest.adapters.windows_ocr import WindowsOcrReader
from imedrecon.ingest.contract import AdapterError, RecognizedSource, TextUnit, Token
from imedrecon.ingest.druglex import DrugLex
from imedrecon.ingest.history import rows_to_source
from imedrecon.ingest.pipeline import IngestPipeline, RecognizedEncounter
from imedrecon.pilot.generate import generate_pilot
from imedrecon.schema import Locator, LocatorKind, SourceType, to_jsonable
from imedrecon.timeline import build_timeline, build_timelines

from . import SYNTHETIC_LABEL, metrics as M
from .detbytes import det_range
from .render_audio import control_clip, write_wav

FIELDS = tuple(B.FIELD_VALUE)
CONTROL_KINDS = (("silence", 12), ("room_tone", 12), ("noise", 12))     # supplementary negative controls (not part of the main manifest)


def load_manifest(corpus_dir: str) -> dict:
    with open(os.path.join(corpus_dir, "manifest.json"), encoding="utf-8") as fh:
        return json.load(fh)


def engine_versions(whisper_model: str) -> dict:
    out = {"ocr": "windows-media-ocr (Windows.Media.Ocr via PowerShell)", "asr": "faster-whisper model=%s device=cpu int8, beam 5, temperature 0, no VAD, no hotwords" % whisper_model}
    for pkg in ("faster-whisper", "ctranslate2", "Pillow", "av", "onnxruntime"):
        try:
            out[pkg] = md.version(pkg)
        except md.PackageNotFoundError:
            out[pkg] = None
    return out


# ------------------------------------------------------------------ recognised sources: tokens, dump, load


def tokens_of(rs: RecognizedSource) -> list:
    """[(text, locator, confidence, unit language)] for every recognised word."""
    return [(u.text[t.start:t.end], t.locator, t.confidence, u.language) for u in rs.units for t in u.tokens]


def dump(rs: RecognizedSource) -> dict:
    """Everything the pipeline reads from a recognised source, so a stored run can be re-analysed without re-running the engines."""
    return {"source_id": rs.source_id, "modality": rs.modality, "path": os.path.basename(rs.path), "sha256": rs.sha256, "engine": rs.engine, "engine_version": rs.engine_version,
            "text_exact": rs.text_exact, "page_units": {str(k): v for k, v in rs.page_units.items()}, "notes": list(rs.notes),
            "units": [{"unit_id": u.unit_id, "index": u.index, "text": u.text, "language": u.language, "language_probability": u.language_probability, "confidence": u.confidence,
                       "extras": to_jsonable(u.extras), "tokens": [{"start": t.start, "end": t.end, "conf": t.confidence, "loc": to_jsonable(t.locator)} for t in u.tokens]} for u in rs.units]}


def load_recognized(d: dict) -> RecognizedSource:
    def loc(x):
        if x is None:
            return None
        x = dict(x)
        x["kind"] = LocatorKind(x["kind"])
        return Locator(**x)
    units = [TextUnit(u["unit_id"], u["index"], u["text"], [Token(t["start"], t["end"], loc(t["loc"]), t["conf"]) for t in u["tokens"]], u["confidence"], u["language"],
                      u["language_probability"], u["extras"]) for u in d["units"]]
    return RecognizedSource(d["source_id"], d["modality"], d["path"], d["sha256"], d["engine"], d["engine_version"], units, d["text_exact"],
                            {int(k): v for k, v in d["page_units"].items()}, d["notes"])


# ------------------------------------------------------------------ OCR stage (scoring layer)


def ocr_item_metrics(item: dict, render: dict, rs: RecognizedSource, failed: bool) -> dict:
    """Score one image: assign recognised words to the gold line whose (degraded) box contains their centre."""
    boxes = [b["bbox"] for b in render["boxes"]]
    per_line = [[] for _ in boxes]
    unassigned = []
    for text, loc, conf, _ in tokens_of(rs):
        c = M.center(loc.bbox)
        best, bd = None, None
        for i, b in enumerate(boxes):
            if M.inside(c, b, pad=0.45 * b[3]):
                d = abs(c[1] - (b[1] + b[3] / 2.0))
                if bd is None or d < bd:
                    best, bd = i, d
        (per_line[best] if best is not None else unassigned).append((loc.bbox[0], text, conf))
    rows = []
    for i, ln in enumerate(item["lines"]):
        if ln["role"] != "gold":
            continue
        toks = sorted(per_line[i])
        hyp = " ".join(t[1] for t in toks)
        e, n = M.cer_counts(ln["text"], hyp)
        ec, nc = M.cer_counts(ln["text"], hyp, casefold=True)
        dm, dt = M.digit_match(ln["text"], hyp)
        rows.append({"mention_id": ln["mention_id"], "gold": ln["text"], "hyp": hyp, "cer": (e, n), "cer_cf": (ec, nc), "wer": M.wer_counts(ln["text"].split(), hyp.split()), "digits": (dm, dt),
                     "name": M.name_outcome(ln.get("name_surface"), hyp), "empty": not toks, "exact": M.collapse(hyp) == M.collapse(ln["text"])})
    doc_edits, doc_len = sum(r["cer"][0] for r in rows), sum(r["cer"][1] for r in rows)
    doc_cer = doc_edits / doc_len if doc_len else None
    if failed:
        outcome = "engine_failure"
    elif rows and all(r["empty"] for r in rows):
        outcome = "empty"
    elif rows and all(r["exact"] for r in rows):
        outcome = "perfect"
    elif doc_cer is not None and doc_cer <= 0.05:
        outcome = "good"
    elif doc_cer is not None and doc_cer <= 0.50:
        outcome = "degraded"
    else:
        outcome = "severe"
    return {"id": item["id"], "profile": item["profile"], "lines": rows, "unassigned_tokens": len(unassigned), "n_tokens": len(tokens_of(rs)), "doc_outcome": outcome, "doc_cer": doc_cer,
            "confidences": [c for _, _, c, _ in tokens_of(rs) if c is not None], "n_conf_none": sum(1 for _, _, c, _ in tokens_of(rs) if c is None)}


def summarize_ocr(items: list) -> dict:
    rows = [r for it in items for r in it["lines"]]
    names = Counter(r["name"] for r in rows if r["name"])
    nn = sum(names.values())
    docs = Counter(it["doc_outcome"] for it in items)
    cer = M.micro([r["cer"] for r in rows])
    severe = docs["engine_failure"] + docs["empty"] + docs["severe"]
    return {"images": len(items), "gold_lines": len(rows), "cer": cer, "character_accuracy": None if cer is None else max(0.0, 1.0 - cer), "cer_casefold": M.micro([r["cer_cf"] for r in rows]),
            "wer": M.micro([r["wer"] for r in rows]), "line_exact_match": M.rate(sum(1 for r in rows if r["exact"]), len(rows)),
            "lines_with_no_text": M.rate(sum(1 for r in rows if r["empty"]), len(rows)),
            "digit_sequence_exact": M.rate(sum(r["digits"][0] for r in rows), sum(r["digits"][1] for r in rows)),
            "drug_name": {"exact": M.rate(names["exact"], nn), "near_1_edit": M.rate(names["near"], nn), "miss": M.rate(names["miss"], nn), "n": nn},
            "documents": {k: docs.get(k, 0) for k in ("perfect", "good", "degraded", "severe", "empty", "engine_failure")},
            "document_success_rate": M.rate(docs["perfect"], len(items)), "document_usable_rate": M.rate(docs["perfect"] + docs["good"], len(items)),
            "severe_failure_rate": M.rate(severe, len(items)),
            "spurious_tokens_per_image": M.rate(sum(it["unassigned_tokens"] for it in items), len(items)),
            "tokens_without_confidence": M.rate(sum(it["n_conf_none"] for it in items), sum(it["n_conf_none"] + len(it["confidences"]) for it in items)),
            "worst_lines": [{"gold": r["gold"], "hyp": r["hyp"], "edits": r["cer"][0]} for r in sorted(rows, key=lambda r: -r["cer"][0])[:6]],
            "digit_error_examples": [{"gold": r["gold"], "hyp": r["hyp"]} for r in rows if r["digits"][0] < r["digits"][1] and not r["empty"]][:6]}


# ------------------------------------------------------------------ ASR stage (scoring layer)

_ALPHA_SKIP = ("point", "hundred", "thousand")


def asr_item_metrics(item: dict, render: dict, rs: RecognizedSource, seconds: float, failed: bool) -> dict:
    spans = render["spans"]
    per_line = [[] for _ in spans]
    gaps = []
    langs = Counter(u.language for u in rs.units)
    for text, loc, conf, _ in tokens_of(rs):
        mid = (loc.t_start + loc.t_end) / 2.0
        best, bd = None, None
        for i, (a, b) in enumerate(spans):
            if a - 0.35 <= mid <= b + 0.35:
                d = 0 if a <= mid <= b else min(abs(mid - a), abs(mid - b))
                if bd is None or d < bd:
                    best, bd = i, d
        (per_line[best] if best is not None else gaps).append((loc.t_start, loc.t_end, text, conf))
    rows, cal_conf, cal_ok = [], [], []
    for i, ln in enumerate(item["lines"]):
        toks = sorted(per_line[i])
        hyp_raw = " ".join(t[2] for t in toks)
        ref_t, hyp_t = M.normalize_spoken(ln["text"]), M.normalize_spoken(hyp_raw)
        pm, pt = M.pair_match(ref_t, hyp_t)
        ref_a = [x for x in ref_t if x.isalpha() and x not in M.UNIT_WORDS and x not in _ALPHA_SKIP]
        hyp_pairs = [(x, t[3]) for t in toks for x in M.normalize_spoken(t[2]) if x.isalpha() and x not in M.UNIT_WORDS and x not in _ALPHA_SKIP]
        if hyp_pairs and ref_a:
            for (x, c), st in zip(hyp_pairs, M.align(ref_a, [x for x, _ in hyp_pairs])):
                if c is not None:
                    cal_conf.append(float(c))
                    cal_ok.append(st == "match")
        rows.append({"mention_id": ln["mention_id"], "gold": ln["text"], "hyp": hyp_raw, "wer": M.wer_counts(ref_t, hyp_t), "cer": M.cer_counts(" ".join(ref_t), " ".join(hyp_t)),
                     "pairs": (pm, pt), "name": M.name_outcome(ln.get("name_surface"), hyp_raw), "empty": not toks,
                     "start_err": abs(toks[0][0] - spans[i][0]) if toks else None, "end_err": abs(toks[-1][1] - spans[i][1]) if toks else None})
    exact = bool(rows) and all(r["wer"][0] == 0 for r in rows)
    return {"id": item["id"], "profile": item["profile"], "lines": rows, "gap_words": len(gaps), "seconds_audio": render["seconds"], "seconds_wall": seconds, "languages": dict(langs),
            "cal_conf": cal_conf, "cal_ok": cal_ok, "failed": failed, "perfect": exact}


def summarize_asr(items: list) -> dict:
    rows = [r for it in items for r in it["lines"]]
    names = Counter(r["name"] for r in rows if r["name"])
    nn = sum(names.values())
    conf = [c for it in items for c in it["cal_conf"]]
    ok = [o for it in items for o in it["cal_ok"]]
    e, table = M.ece(conf, ok)
    langs = Counter()
    for it in items:
        langs.update(it["languages"])
    se = [r["start_err"] for r in rows if r["start_err"] is not None]
    ee = [r["end_err"] for r in rows if r["end_err"] is not None]
    audio, wall = sum(it["seconds_audio"] for it in items), sum(it["seconds_wall"] for it in items)
    pu = sum(r["pairs"][1] for r in rows)
    cer = M.micro([r["cer"] for r in rows])
    return {"clips": len(items), "gold_lines": len(rows), "wer": M.micro([r["wer"] for r in rows]), "cer": cer, "character_accuracy": None if cer is None else max(0.0, 1.0 - cer),
            "clips_perfect": M.rate(sum(1 for it in items if it["perfect"]), len(items)), "lines_with_no_text": M.rate(sum(1 for r in rows if r["empty"]), len(rows)),
            "drug_name": {"exact": M.rate(names["exact"], nn), "near_1_edit": M.rate(names["near"], nn), "miss": M.rate(names["miss"], nn), "n": nn},
            "number_unit_error_rate": None if pu == 0 else 1 - M.rate(sum(r["pairs"][0] for r in rows), pu), "number_unit_pairs": pu,
            "median_start_error_s": M.median(se), "median_end_error_s": M.median(ee), "gap_words_per_clip": M.rate(sum(it["gap_words"] for it in items), len(items)),
            "language_en_fraction": M.rate(langs.get("en", 0), sum(langs.values())), "language_counts": dict(langs), "ece": e, "reliability": table, "calibration_words": len(conf),
            "real_time_factor": M.rate(wall, audio) if audio else None, "audio_seconds": audio, "wall_seconds": wall,
            "worst_lines": [{"gold": r["gold"], "hyp": r["hyp"], "edits": r["wer"][0]} for r in sorted(rows, key=lambda r: -r["wer"][0])[:6]]}


def summarize_controls(clips: list) -> dict:
    """Negative controls: audio with no speech. Any word is a false transcription."""
    by = defaultdict(list)
    for c in clips:
        by[c["kind"]].append(c)
    out = {"label": "negative controls (no speech)", "kinds": {}, "clips": len(clips)}
    for k, cs in sorted(by.items()):
        out["kinds"][k] = {"clips": len(cs), "clips_with_text": sum(1 for c in cs if c["words"] > 0), "false_transcription_rate": M.rate(sum(1 for c in cs if c["words"] > 0), len(cs)),
                           "words_total": sum(c["words"] for c in cs), "chars_total": sum(c["chars"] for c in cs), "seconds_total": sum(c["seconds"] for c in cs),
                           "words_per_minute": M.rate(60.0 * sum(c["words"] for c in cs), sum(c["seconds"] for c in cs)), "languages": dict(Counter(c["language"] for c in cs if c["language"])),
                           "examples": [c["text"] for c in cs if c["words"] > 0][:3]}
    out["false_transcription_rate_all"] = M.rate(sum(1 for c in clips if c["words"] > 0), len(clips))
    return out


# ------------------------------------------------------------------ PREDICTION layer: what the system is allowed to see


def system_view(patient, attr: str) -> dict:
    """The system-visible view of one patient: ids, dates, source types and line texts. NOTHING else is read from the gold dataset here (enforced by tests)."""
    lines = defaultdict(list)
    for m in patient.mentions:
        lines[m.source_id].append((m.meta.line_index, getattr(m, attr)))
    return {"patient_id": patient.patient_id,
            "encounters": [(e.encounter_id, e.date, e.index) for e in patient.encounters],
            "sources": [{"source_id": s.source_id, "kind": s.source_type.value, "encounter_id": s.encounter_id, "lines": sorted(lines.get(s.source_id, []))} for s in patient.sources]}


def _history_source(src: dict):
    rows = [[c.strip() for c in text.split(",")] for _, text in src["lines"]]
    return rows_to_source(rows, src["source_id"], src["source_id"], "benchmark-text", columns=B.DEFAULT_COLUMNS, engine="benchmark-history-cells")


def _text_source(src: dict, modality: str, attr: str):
    units, words = [], 0
    for idx, t in src["lines"]:
        units.append(text_unit_with_geometry(src["source_id"], idx, t, modality, t0=1.0, word_offset=words, language="en"))
        words += len(t.split())
    return RecognizedSource(src["source_id"], modality, src["source_id"], "benchmark-text", "benchmark-text-%s" % attr, None, units, False, {1: "virtual"} if modality == "document" else {})


def build_inputs(view: dict, attr: str, overrides: dict) -> list:
    """Recognised encounters for the pipeline. Sources in `overrides` come from the engines; the others are fed as text."""
    out = []
    for enc_id, date, _ in sorted(view["encounters"], key=lambda e: e[2]):
        srcs = []
        for src in [s for s in view["sources"] if s["encounter_id"] == enc_id]:
            if src["source_id"] in overrides:
                srcs.append(overrides[src["source_id"]])
            elif src["kind"] == SourceType.HISTORY_RECORD.value:
                srcs.append(_history_source(src))
            else:
                srcs.append(_text_source(src, "speech" if src["kind"] == SourceType.DICTATION.value else "document", attr))
        out.append(RecognizedEncounter(enc_id, date, srcs))
    return out


def predict(view: dict, attr: str, overrides: dict, pipeline: IngestPipeline):
    """The system's prediction for one patient. Takes the system view only."""
    return pipeline.ingest_recognized(view["patient_id"], build_inputs(view, attr, overrides))


PREDICTION_FUNCTIONS = ("system_view", "build_inputs", "predict", "_history_source", "_text_source")
FORBIDDEN_IN_PREDICTION = ("intended_text", "ingredients", "event_id", "events", "pairs", "evidence", "field_state", "corruption_mask", "brand", "formulation", "route", "dose_quantity",
                           "frequency", "food_timing", "duration", "status", "stated_date", "media_clean_ref", "media_observed_ref", "history", "relation", "gold_label", "lineage_id",
                           "substitution_of", "previous_event_id", "mention_id", "determinable", "cause")


# ------------------------------------------------------------------ SCORING layer


def map_mentions(record, patient, override_kind: dict, gold_geometry: dict) -> tuple:
    """system mention id -> gold mention id (1-1 only). OCR sources by box centre in the gold line box, ASR sources by time, others by (source, line index)."""
    gold_at = defaultdict(list)
    for m in patient.mentions:
        gold_at[(m.source_id, m.meta.line_index)].append(m.mention_id)
    cand = defaultdict(list)
    spurious = 0
    for sm in record.mentions:
        kind = override_kind.get(sm.source_id)
        gid = None
        if kind == "ocr":
            c = M.center(sm.evidence["identity"].locator.bbox)
            for box, mid in gold_geometry[sm.source_id]:
                if mid is not None and M.inside(c, box, pad=0.45 * box[3]):
                    gid = mid
                    break
        elif kind == "asr":
            loc = sm.evidence["identity"].locator
            mid_t = (loc.t_start + loc.t_end) / 2.0
            for (a, b), mid in gold_geometry[sm.source_id]:
                if a - 0.35 <= mid_t <= b + 0.35:
                    gid = mid
                    break
        else:
            g = gold_at.get((sm.source_id, sm.meta.line_index), [])
            gid = g[0] if len(g) == 1 else None
        if gid is None:
            spurious += 1
        else:
            cand[gid].append(sm.mention_id)
    mapping, ambiguous = {}, 0
    for gid, sms in cand.items():
        if len(sms) == 1:
            mapping[sms[0]] = gid
        else:
            ambiguous += len(sms)
    return mapping, spurious, ambiguous


def field_prf(c: dict) -> dict:
    """Per-field precision/recall/F1 over aligned gold fields. TP = correct; FP = wrong + extra (a stated value that is not the gold value, or one the gold does not state);
    FN = wrong + missed (the gold value was not produced). A wrong value is therefore both a false positive and a false negative."""
    tp, fp = c.get("correct", 0), c.get("wrong", 0) + c.get("extra", 0)
    fn = c.get("wrong", 0) + c.get("missed_flagged", 0) + c.get("missed_silent", 0) + c.get("no_statement", 0)
    return M.prf(tp, fp, fn)


def identity_prf(i: dict) -> dict:
    """Identity: positives are gold identities that are resolved (not UNMAPPED). TP = resolved correctly; FP = resolved to the wrong identity; FN = wrong + left unresolved."""
    tp, w, left = i.get("resolved_correct", 0), i.get("wrong", 0), i.get("left_unresolved", 0)
    return M.prf(tp, w, w + left)


def run_condition(name: str, dataset, attr: str, recognized: dict, kinds: dict, geometry: dict, lexicon) -> dict:
    """One condition: engine sources replace the text of that source. Predictions are made from the system view only; then they are scored against the gold."""
    pipe = IngestPipeline(lexicon=lexicon)
    refs, systems, regs = build_timelines(dataset), {}, {}
    fields = {f: Counter() for f in FIELDS}
    ident, stats = Counter(), Counter()
    examples, outcomes, engine_mentions = [], {}, []
    pred_hash = hashlib.sha256()
    for p in dataset.patients:
        overrides = {sid: rs for sid, rs in recognized.items() if sid.startswith("S-" + p.patient_id + "-")}
        res = predict(system_view(p, attr), attr, overrides, pipe)                      # prediction: no gold object is passed
        pred_hash.update(canonical_prediction(res).encode("utf-8"))
        mapping, spurious, ambiguous = map_mentions(res.record, p, {sid: kinds[sid] for sid in overrides}, geometry)
        stats["system_mentions"] += len(res.record.mentions)
        stats["gold_mentions"] += len(p.mentions)
        stats["aligned"] += len(mapping)
        stats["spurious_statements"] += spurious
        stats["ambiguous_statements"] += ambiguous
        stats["unresolved_items"] += len(res.report.unresolved)
        stats["excluded_statements"] += len(res.report.excluded)
        stats["ignored_units"] += len(res.report.ignored)
        stats["validation_problems"] += len(res.report.validation_problems)
        flagged = {(u.mention_id, u.field) for u in res.report.unresolved}
        by_gold = {mapping[s.mention_id]: s for s in res.record.mentions if s.mention_id in mapping}
        for gm in p.mentions:
            if gm.source_id in overrides:
                engine_mentions.append(gm.mention_id)
            sm = by_gold.get(gm.mention_id)
            for f, get in B.FIELD_VALUE.items():
                if f not in gm.evidence:
                    if sm is not None and f in sm.evidence:
                        fields[f]["extra"] += 1
                    continue
                gv = get(gm)
                key = "%s|%s" % (gm.mention_id, f)
                if gm.meta.language != "en":                                    # code-switched dictation: out of scope for the English parser; counted, not scored
                    stats["unsupported_language_gold_fields"] += 1
                    outcomes[key] = "U"
                    continue
                c = fields[f]
                c["gold"] += 1
                if sm is None:
                    c["no_statement"] += 1
                    outcomes[key] = "NS"
                    continue
                sv = get(sm) if f in sm.evidence else None
                if sv is None:
                    kind = "missed_flagged" if (sm.mention_id, f) in flagged else "missed_silent"
                    c[kind] += 1
                    outcomes[key] = "MF" if kind == "missed_flagged" else "MS"
                    if kind == "missed_silent" and len(examples) < 60:
                        examples.append({"kind": kind, "field": f, "source_type": gm.source_type.value, "gold_text": gm.rendered_text, "system_text": sm.rendered_text, "gold": str(gv)[:60]})
                elif (agree("frequency", gv, sv) if f == "frequency" else gv == sv):
                    c["correct"] += 1
                    outcomes[key] = "C"
                else:
                    c["wrong"] += 1
                    outcomes[key] = "W"
                    if len(examples) < 60:
                        examples.append({"kind": "wrong", "field": f, "source_type": gm.source_type.value, "gold_text": gm.rendered_text, "system_text": sm.rendered_text,
                                         "gold": str(gv)[:60], "system": str(sv)[:60]})
        for k, v in B.identity_scores(p, res.record, mapping).items():
            ident[k] += v
        mapped_gold = set(mapping.values())
        for m in p.mentions:
            if m.source_id in overrides and m.mention_id not in mapped_gold:
                stats["gold_lines_without_statement"] += 1
        rec = B.rekey(res.record, mapping)
        systems[p.patient_id] = build_timeline(rec)
        regs[p.patient_id] = registry_from_patient(rec)
    ev = evaluate_dataset(refs, systems, regs)
    f1 = lambda k: ev.prf[k].micro.f1
    totals = {k: sum(c[k] for c in fields.values()) for k in ("gold", "correct", "wrong", "missed_flagged", "missed_silent", "no_statement", "extra")}
    return {"condition": name, "text_attribute": attr, "engine_sources": len(recognized), "stats": dict(stats), "prediction_hash": pred_hash.hexdigest(),
            "fields": {f: dict(c) for f, c in fields.items()}, "field_prf": {f: field_prf(c) for f, c in fields.items()}, "field_totals": totals, "field_totals_prf": field_prf(totals),
            "identity": dict(ident), "identity_prf": identity_prf(ident), "examples": examples, "outcomes": outcomes, "engine_mentions": engine_mentions,
            "e3": {"event_pairs_f1": f1("event_pairs"), "lineage_pairs_f1": f1("lineage_pairs"), "relationships_f1": f1("relationships"),
                   "provenance_valid_rate": ev.rates["provenance_valid_rate"], "invented_status_rate": ev.rates["invented_status_rate"], "value_choice_rate": ev.rates["value_choice_rate"]}}


def canonical_prediction(res) -> str:
    """The full prediction (record and report) as canonical JSON, with file paths reduced to base names so that a stored run and a re-analysis hash identically."""
    d = {"record": to_jsonable(res.record), "report": to_jsonable(res.report)}
    for s in d["report"]["sources"]:
        s["path"] = os.path.basename(s["path"])
    return json.dumps(d, sort_keys=True, ensure_ascii=False)


def propagation(base: dict, cond: dict) -> dict:
    """How engine errors propagate into structured extraction: for the gold fields of the engine-read lines that the clean-text baseline got right, what became of them?"""
    eng = set(cond["engine_mentions"])
    keys = [k for k in base["outcomes"] if k.split("|")[0] in eng and base["outcomes"][k] == "C" and cond["outcomes"].get(k) not in (None, "U")]
    c = Counter(cond["outcomes"][k] for k in keys)
    n = len(keys)
    names = {"C": "preserved", "W": "misread (wrong value stated)", "MF": "dropped but flagged unresolved", "MS": "dropped silently", "NS": "whole line produced no statement"}
    return {"base_correct_fields": n, "outcomes": {names[k]: c.get(k, 0) for k in names}, "rates": {names[k]: M.rate(c.get(k, 0), n) for k in names}}


# ------------------------------------------------------------------ the whole run


class Run:
    def __init__(self, corpus_dir: str, manifest: dict, whisper_model: str = "small", out_dir: str | None = None):
        self.dir, self.manifest, self.plan = corpus_dir, manifest, manifest["plan"]
        self.whisper_model, self.out_dir = whisper_model, out_dir
        self.ocr_reader = WindowsOcrReader()
        self.asr = WhisperTranscriber(model=whisper_model)

    def _save(self, name, rs):
        if self.out_dir:
            d = os.path.join(self.out_dir, "recognized")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, name + ".json"), "w", encoding="utf-8", newline="\n") as fh:
                json.dump(dump(rs), fh, sort_keys=True, ensure_ascii=False)

    def run_ocr(self, profiles=None) -> tuple:
        """(recognised sources by item id, failures by item id). An engine failure is a RESULT (recorded; the source is then empty), not a crash of the benchmark."""
        res, failures = {}, {}
        for it in self.plan["images"]:
            if profiles and it["profile"] not in profiles:
                continue
            path = os.path.join(self.dir, self.manifest["renders"][it["id"]]["file"])
            try:
                rs = self.ocr_reader.read(path, it["source_id"])
            except AdapterError as exc:
                failures[it["id"]] = str(exc)
                rs = RecognizedSource(it["source_id"], "document", path, "", self.ocr_reader.name, None, [], False, {}, ["engine failure: %s" % exc])
            rs.source_id = it["source_id"]
            res[it["id"]] = rs
            self._save(it["id"], rs)
        return res, failures

    def run_asr(self, profiles=None) -> tuple:
        res, secs, failures = {}, {}, {}
        for it in self.plan["audios"]:
            if profiles and it["profile"] not in profiles:
                continue
            path = os.path.join(self.dir, self.manifest["renders"][it["id"]]["file"])
            t = time.perf_counter()
            try:
                rs = self.asr.transcribe(path, it["source_id"])
            except AdapterError as exc:
                failures[it["id"]] = str(exc)
                rs = RecognizedSource(it["source_id"], "speech", path, "", self.asr.name, None, [], False, {}, ["engine failure: %s" % exc])
            secs[it["id"]] = time.perf_counter() - t
            res[it["id"]] = rs
            self._save(it["id"], rs)
        return res, secs, failures

    def run_controls(self, seed: int) -> dict:
        """Supplementary negative controls: 12 silence, 12 room-tone and 12 noise clips (seeded durations and levels). Not part of the main manifest; hashed on their own."""
        cdir = os.path.join(self.out_dir or self.dir, "negative_controls")
        os.makedirs(cdir, exist_ok=True)
        clips, hashes = [], {}
        for kind, n in CONTROL_KINDS:
            for k in range(n):
                cid = "NEG-%s-%02d" % (kind, k)
                secs = round(det_range(3.0, 10.0, seed, "negdur", cid), 2)
                samples = control_clip(kind, secs, seed, cid)
                if kind != "silence":                                              # level varies per clip, within a stated range
                    lo, hi = {"room_tone": (0.25, 2.0), "noise": (0.4, 3.0)}[kind]
                    g = det_range(lo, hi, seed, "neglevel", cid)
                    samples = type(samples)("h", [max(-32768, min(32767, int(v * g))) for v in samples])
                path = os.path.join(cdir, cid + ".wav")
                hashes[cid] = write_wav(path, samples)
                rs = self.asr.transcribe(path, cid)
                txt = " ".join(u.text for u in rs.units)
                clips.append({"id": cid, "kind": kind, "seconds": secs, "words": sum(len(u.tokens) for u in rs.units), "chars": len(txt), "text": txt[:80],
                              "language": rs.units[0].language if rs.units else None})
        out = summarize_controls(clips)
        out["controls_hash"] = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode("utf-8")).hexdigest()
        out["clips_detail"] = clips
        return out

    def evaluate(self, with_conditions: bool = True) -> dict:
        t0 = time.perf_counter()
        ocr, ocr_fail = self.run_ocr()
        asr, secs, asr_fail = self.run_asr()
        controls = self.run_controls(self.plan["seed"])
        out = {"label": SYNTHETIC_LABEL, "engines": engine_versions(self.whisper_model), "ocr": {}, "asr": {}}
        for prof in self.plan["image_profiles"]:
            items = [ocr_item_metrics(it, self.manifest["renders"][it["id"]], ocr[it["id"]], it["id"] in ocr_fail) for it in self.plan["images"] if it["profile"] == prof]
            out["ocr"][prof] = summarize_ocr(items)
            nf = [i for i in ocr_fail if i.endswith("-" + prof)]
            out["ocr"][prof]["engine_failures"] = {"count": len(nf), "of": len(items), "ids": nf, "reasons": sorted({ocr_fail[i].split(" for ")[0] for i in nf})}
        for prof in self.plan["audio_profiles"]:
            items = [asr_item_metrics(it, self.manifest["renders"][it["id"]], asr[it["id"]], secs[it["id"]], it["id"] in asr_fail) for it in self.plan["audios"] if it["profile"] == prof]
            out["asr"][prof] = summarize_asr(items)
            nf = [i for i in asr_fail if i.endswith("-" + prof)]
            out["asr"][prof]["engine_failures"] = {"count": len(nf), "of": len(items), "ids": nf}
        out["asr_negative_controls"] = controls
        mc = {}
        for c in self.plan["controls"]:                                             # the three controls of the main manifest
            rs = self.asr.transcribe(os.path.join(self.dir, self.manifest["renders"][c["id"]]["file"]), c["id"])
            mc[c["kind"]] = {"words": sum(len(u.tokens) for u in rs.units), "seconds": c["seconds"]}
        out["asr_manifest_controls"] = mc
        if with_conditions:
            out["conditions"] = self.conditions(ocr, asr)
            base = next(v for k, v in out["conditions"].items() if k.startswith("TXT-clean"))
            out["propagation"] = {k: propagation(base, v) for k, v in out["conditions"].items() if v["engine_sources"]}
        out["wall_seconds_total"] = time.perf_counter() - t0
        return out

    def geometry(self) -> tuple:
        img, aud = defaultdict(dict), defaultdict(dict)
        for it in self.plan["images"]:
            boxes = self.manifest["renders"][it["id"]]["boxes"]
            img[it["profile"]][it["source_id"]] = [(b["bbox"], ln.get("mention_id")) for ln, b in zip(it["lines"], boxes)]
        for it in self.plan["audios"]:
            spans = self.manifest["renders"][it["id"]]["spans"]
            aud[it["profile"]][it["source_id"]] = [((a, b), ln["mention_id"]) for ln, (a, b) in zip(it["lines"], spans)]
        return img, aud

    def conditions(self, ocr: dict, asr: dict) -> dict:
        ds = generate_pilot(self.plan["seed"], self.plan["n_patients"])
        lex = DrugLex.load()
        img_geo, aud_geo = self.geometry()
        by_img, by_aud = defaultdict(dict), defaultdict(dict)
        for it in self.plan["images"]:
            by_img[it["profile"]][it["source_id"]] = ocr[it["id"]]
        for it in self.plan["audios"]:
            by_aud[it["profile"]][it["source_id"]] = asr[it["id"]]

        def cond(name, attr, img_prof=None, aud_prof=None):
            rec, kinds, geo = {}, {}, {}
            if img_prof:
                for sid, rs in by_img[img_prof].items():
                    rec[sid], kinds[sid], geo[sid] = rs, "ocr", img_geo[img_prof][sid]
            if aud_prof:
                for sid, rs in by_aud[aud_prof].items():
                    rec[sid], kinds[sid], geo[sid] = rs, "asr", aud_geo[aud_prof][sid]
            return run_condition(name, ds, attr, rec, kinds, geo, lex)
        res = {"TXT-observed (pilot text with simulated corruption, existing harness)": cond("TXT-observed", "observed_text"),
               "TXT-clean (gold rendered text, parser upper bound)": cond("TXT-clean", "rendered_text")}
        for prof in self.plan["image_profiles"]:
            res["IMG-%s (printed Rx via OCR, rest clean text)" % prof] = cond("IMG-" + prof, "rendered_text", img_prof=prof)
        for prof in self.plan["audio_profiles"]:
            res["AUD-%s (English dictation via ASR, rest clean text)" % prof] = cond("AUD-" + prof, "rendered_text", aud_prof=prof)
        ip, ap = list(self.plan["image_profiles"]), list(self.plan["audio_profiles"])
        if len(ip) > 1 and len(ap) > 1:
            res["MM-mild (IMG-%s + AUD-%s)" % (ip[1], ap[1])] = cond("MM-mild", "rendered_text", ip[1], ap[1])
            res["MM-heavy (IMG-%s + AUD-%s)" % (ip[-1], ap[-1])] = cond("MM-heavy", "rendered_text", ip[-1], ap[-1])
        return res

    def reanalyse(self, run_dir: str) -> dict:
        """Recompute the conditions from a stored run's recognition dumps (no engine is run): the scoring layer is a pure function of the stored outputs."""
        ocr, asr = {}, {}
        for it in self.plan["images"]:
            with open(os.path.join(run_dir, "recognized", it["id"] + ".json"), encoding="utf-8") as fh:
                ocr[it["id"]] = load_recognized(json.load(fh))
        for it in self.plan["audios"]:
            with open(os.path.join(run_dir, "recognized", it["id"] + ".json"), encoding="utf-8") as fh:
                asr[it["id"]] = load_recognized(json.load(fh))
        return {"conditions": self.conditions(ocr, asr)}

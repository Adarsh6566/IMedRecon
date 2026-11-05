"""Synthetic end-to-end demonstration: authored inputs (an image, a text-layer PDF, an image-only PDF, three synthetic-voice dictations, two history CSVs) are written
to a folder, read by the real adapters (Windows OCR, Ghostscript, faster-whisper) and ingested, then a timeline is built. No real patient data; the names are ordinary
generic drug names used only as strings, and nothing here is clinical guidance.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys

from ..schema import PilotDataset, SCHEMA_VERSION, dataset_to_json, to_jsonable
from ..timeline import build as _timeline_build
from .pipeline import EncounterInput, IngestPipeline

RX1 = ["Tab. Metformin 500 mg 1 tab BD after food x 30 days", "Tab. Amlodipine 5 mg OD", "Cap. Omeprazole 20 mg OD before food"]
RX2 = ["Tab. Metformin 1000 mg 1 tab BD after food", "STOP Tab. Amlodipine 5 mg", "Cap. Omeprazole 20 mg OD before food"]
RX3 = ["Cap. Omeprazole 40 mg OD before food", "Tab. Paracetamol 500 mg TDS x 5 days"]
DICT1 = "Start tablet metformin 500 milligram twice a day after food for thirty days. Start amlodipine 5 milligram once daily."
DICT2 = "Increase metformin to one thousand milligram twice a day. Stop amlodipine. Continue omeprazole twenty milligram once daily."
DICT3 = "Do not take amlodipine. Omeprazole twenty milligram once daily. Start paracetamol five hundred milligram three times a day."
HIST2 = "date,drug,strength,frequency,duration,status\n2025-01-06,Metformin,500 mg,BD,30 days,Active\n2025-01-06,Amlodipine,5 mg,OD,,Active\n2025-01-06,Omeprazole,20 mg,OD,,Active\n"
HIST3 = ("date,drug,strength,frequency,duration,status,stop\n2025-01-06,Metformin,1000 mg,BD,,Active,\n2025-01-06,Amlodipine,5 mg,OD,,Stopped,2025-04-07\n"
         "2025-01-06,Omeprazole,20 mg,OD,,Active,\n")


def write_image(path: str, lines: list):
    Image, ImageDraw, ImageFont = (importlib.import_module("PIL." + n) for n in ("Image", "ImageDraw", "ImageFont"))     # Pillow: optional, demo only
    font = ImageFont.truetype("arial.ttf", 30)
    img = Image.new("RGB", (1100, 40 + 70 * len(lines)), "white")
    d = ImageDraw.Draw(img)
    for i, t in enumerate(lines):
        d.text((40, 30 + i * 70), t, fill="black", font=font)
    img.save(path)
    return img


def write_text_pdf(path: str, lines: list):
    """A one-page PDF with a real text layer (Helvetica), written by hand so that no PDF library is needed."""
    ops = ["BT /F1 14 Tf 50 780 Td 24 TL"] + ["(%s) Tj T*" % l.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for l in lines] + ["ET"]
    stream = "\n".join(ops).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % n + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    with open(path, "wb") as fh:
        fh.write(bytes(out))


def synthesize_speech(path: str, text: str, voice: str = "Microsoft Zira Desktop"):
    """Offline Windows speech synthesis (System.Speech) -> WAV. Synthetic voice only."""
    env = dict(os.environ, CLINIXMR_TTS_TEXT=text, CLINIXMR_TTS_OUT=os.path.abspath(path), CLINIXMR_TTS_VOICE=voice)
    script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SelectVoice($env:CLINIXMR_TTS_VOICE); "
              "$s.SetOutputToWaveFile($env:CLINIXMR_TTS_OUT); $s.Speak($env:CLINIXMR_TTS_TEXT); $s.Dispose()")
    run = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, env=env, timeout=120)
    if run.returncode != 0:
        raise RuntimeError("speech synthesis failed: %s" % run.stderr.decode("utf-8", "replace")[:300])


def make_demo_inputs(out_dir: str) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    j = lambda n: os.path.join(out_dir, n)
    write_image(j("e1_prescription.png"), RX1)
    write_text_pdf(j("e2_prescription.pdf"), RX2)
    img = write_image(j("_e3_scan.png"), RX3)
    img.save(j("e3_scanned_prescription.pdf"))            # an image-only PDF: no text layer, so it is rasterised and read by OCR
    os.remove(j("_e3_scan.png"))
    for n, t in (("e1_dictation.wav", DICT1), ("e2_dictation.wav", DICT2), ("e3_dictation.wav", DICT3)):
        synthesize_speech(j(n), t)
    for n, t in (("e2_history.csv", HIST2), ("e3_history.csv", HIST3)):
        with open(j(n), "w", encoding="utf-8", newline="") as fh:
            fh.write(t)
    return {"patient_id": "DEMO1", "encounters": [
        {"encounter_id": "E1", "date": "2025-01-06", "documents": [j("e1_prescription.png")], "dictations": [j("e1_dictation.wav")], "history": []},
        {"encounter_id": "E2", "date": "2025-04-07", "documents": [j("e2_prescription.pdf")], "dictations": [j("e2_dictation.wav")], "history": [j("e2_history.csv")]},
        {"encounter_id": "E3", "date": "2025-07-14", "documents": [j("e3_scanned_prescription.pdf")], "dictations": [j("e3_dictation.wav")], "history": [j("e3_history.csv")]}]}


def run_manifest(manifest: dict, out_dir: str, whisper_model: str = "small", lexicon=None) -> dict:
    from .adapters.whisper_asr import WhisperTranscriber
    pipe = IngestPipeline(transcriber=WhisperTranscriber(model=whisper_model), lexicon=lexicon, history_columns=manifest.get("history_columns"))
    encs = [EncounterInput(e["encounter_id"], e.get("date"), e.get("documents", []), e.get("dictations", []), e.get("history", [])) for e in manifest["encounters"]]
    result = pipe.ingest(manifest["patient_id"], encs)
    timeline = result.timeline()
    os.makedirs(out_dir, exist_ok=True)
    ds = PilotDataset(SCHEMA_VERSION, 0, "imedrecon.ingest", [result.record], ["System-produced record from ingested inputs; there are no pair labels."])
    with open(os.path.join(out_dir, "patient_record.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(dataset_to_json(ds))
    with open(os.path.join(out_dir, "ingest_report.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(to_jsonable(result.report), sort_keys=True, ensure_ascii=False, indent=1) + "\n")
    with open(os.path.join(out_dir, "timeline.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_timeline_build.timeline_to_json(timeline))
    return {"result": result, "timeline": timeline}


def summary(result, timeline) -> str:
    rec, rep = result.record, result.report
    names = {e.event_id: e for e in rec.events}
    lines = ["patient %s: %d encounters, %d sources, %d mentions, %d events" % (rec.patient_id, len(rec.encounters), len(rec.sources), len(rec.mentions), len(rec.events))]
    for s in rep.sources:
        lines.append("  source %-22s %-8s %-22s units=%d mentions=%d  %s" % (s.source_id, s.modality, s.engine, s.n_units, s.n_mentions, os.path.basename(s.path)))
    basis = {n.event_id: n for n in rep.events}
    for pt in timeline.points:
        lines.append("encounter %s (%s)" % (pt.encounter_id, pt.date))
        for en in pt.entries:
            ev = names[en.event_id]
            vals = []
            for f in ("strength", "formulation", "dose_quantity", "frequency", "food_timing", "duration"):
                fv = en.fields.get(f)
                if fv is not None:
                    vals.append("%s=%s" % (f, fv.value if fv.resolution == "agreed" else "<%s: %s>" % (fv.resolution, "/".join(c.value for c in fv.candidates))))
            ident = en.fields["identity"]
            lines.append("  %-9s %-28s status=%-10s [%s] %s%s" % (en.origin.value, ident.candidates[0].value if ident.candidates else "?", en.status.value, basis[en.event_id].status_basis,
                                                                 "; ".join(vals), ("  UNRESOLVED:" + ",".join(ev.unresolved_fields)) if ev.unresolved_fields else ""))
    if rep.excluded:
        lines.append("excluded statements (not medications):")
        lines += ["  %s: %r (%s)" % (x.source_id, x.text, x.reason) for x in rep.excluded]
    if rep.unresolved:
        lines.append("unresolved items:")
        lines += ["  %s unit %d field=%s reason=%s raw=%r%s" % (x.source_id, x.unit_index, x.field, x.reason, x.raw, (" candidates=%s" % x.candidates) if x.candidates else "") for x in rep.unresolved]
    res = [m.resolution for m in rep.mentions if m.resolution]
    if res:
        from collections import Counter
        c = Counter((r["status"], r["method"] or r["reason"]) for r in res)
        lines.append("identity resolution (%s): %s" % (res[0]["lexicon"], "; ".join("%s/%s x%d" % (k[0], k[1], v) for k, v in sorted(c.items(), key=str))))
    lines.append("timeline issues: %s" % ([(i.code, i.subject_id) for i in timeline.issues] or "none"))
    lines.append("schema validation problems: %s" % (rep.validation_problems or "none"))
    return "\n".join(lines)


SHOWCASE = (("Metformin", "document", None), ("Metformin Hydrochloride", "document", "Tab Metformin Hydrochloride SR 500 mg BD"), ("Acetaminophen", "document", None),
            ("Pyrexin", "document", None), ("Glucora-G", "document", None), ("Glumera", "document", None), ("Amlodobene", "speech", None), ("Amlodobene", "document", None),
            ("Glim", "document", None), ("Telmi", "document", None), ("Metforix", "document", None), ("Zentora", "document", None))


def resolution_showcase(lexicon) -> str:
    """Names (as OCR / ASR might hand them over) through IMR-DrugLex: what each resolves to, by which method, and what stays unresolved. No engines needed."""
    lines = ["IMR-DrugLex resolution examples (%s):" % lexicon.version]
    for name, modality, ctx in SHOWCASE:
        r = lexicon.lookup(name, modality, ctx)
        out = "+".join(r.ids) if r.ids else "UNRESOLVED(%s)" % (r.reason or r.status)
        extra = ("  release=" + ",".join(x["type"] for x in r.release_types)) if r.release_types else ""
        extra += ("  candidates=" + ",".join(r.candidates)) if r.candidates else ""
        lines.append("  %-26s %-8s -> %-28s %s%s" % (name, modality, out, r.method or r.status, extra))
    return chr(10).join(lines)

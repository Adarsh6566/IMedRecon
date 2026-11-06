"""Preloaded demonstration case built from the existing ingestion demo data (imedrecon.ingest.demo) plus one extra pair of E2 sources that disagree on a strength.

Two modes, same content:
  real    the synthetic files are written (image, PDFs, synthetic-voice dictations, history CSVs) and read by the real engines (Windows OCR, Ghostscript, faster-whisper);
  replay  the recognised text of those same files is replayed without any engine (instant, works on any machine; no original media to play).
What it shows: metformin strength 500 -> 1000 mg; amlodipine stopped; omeprazole 40 mg vs 20 mg at E3 (a possible OCR/ASR slip, flagged but not resolved); aspirin 150 mg vs
75 mg at E2 (a genuine contradiction, both sources kept); omeprazole's E1 status and metformin's silent omission at E3 (unresolved, never turned into a stop).
"""
from __future__ import annotations

import importlib
import os

from ..ingest import demo as D
from .service import Case, Engines, ReplayEngines

PATIENT = "DEMO1"
EXTRA_RX_E2 = ["Tab. Aspirin 150 mg OD"]
EXTRA_DICT_E2 = "Start aspirin seventy five milligram once daily."
DATES = {"E1": "2025-01-06", "E2": "2025-04-07", "E3": "2025-07-14"}

# file name -> recognised content (what the engines return for the synthetic files; used for replay)
DOCUMENTS = {"e1_prescription.png": D.RX1, "e2_prescription.pdf": D.RX2, "e2_clinic_note.png": EXTRA_RX_E2, "e3_scanned_prescription.pdf": D.RX3}
DICTATIONS = {"e1_dictation.wav": [D.DICT1], "e2_dictation.wav": [D.DICT2], "e2_dictation_b.wav": [EXTRA_DICT_E2], "e3_dictation.wav": [D.DICT3]}
PLAN = {"E1": ["e1_prescription.png", "e1_dictation.wav"],
        "E2": ["e2_prescription.pdf", "e2_clinic_note.png", "e2_dictation.wav", "e2_dictation_b.wav", "e2_history.csv"],
        "E3": ["e3_scanned_prescription.pdf", "e3_dictation.wav", "e3_history.csv"]}
HISTORY = {"e2_history.csv": D.HIST2, "e3_history.csv": D.HIST3}


def real_available() -> bool:
    try:
        importlib.import_module("PIL")
    except ImportError:
        return False
    from ..ingest.adapters.ghostscript_pdf import ghostscript_available
    from ..ingest.adapters.whisper_asr import whisper_available
    from ..ingest.adapters.windows_ocr import windows_ocr_available
    return windows_ocr_available() and ghostscript_available() and whisper_available() and os.name == "nt"


def _write_files(folder: str, real: bool) -> dict:
    """Write the demo inputs; returns file name -> path. Replay mode writes only the (real) history CSVs; the recognised content of the rest is replayed."""
    os.makedirs(folder, exist_ok=True)
    paths = {n: os.path.join(folder, n) for e in PLAN.values() for n in e}
    for n, text in HISTORY.items():
        with open(paths[n], "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    if real:
        D.write_image(paths["e1_prescription.png"], D.RX1)
        D.write_text_pdf(paths["e2_prescription.pdf"], D.RX2)
        D.write_image(paths["e2_clinic_note.png"], EXTRA_RX_E2)
        img = D.write_image(os.path.join(folder, "_scan.png"), D.RX3)
        img.save(paths["e3_scanned_prescription.pdf"])
        os.remove(os.path.join(folder, "_scan.png"))
        for n, segs in DICTATIONS.items():
            if not os.path.isfile(paths[n]):
                D.synthesize_speech(paths[n], segs[0])
    return paths


def build_demo_case(root: str, mode: str = "auto", clock=None, whisper_model: str = "small") -> Case:
    """Create the demo case (inputs registered, not yet analysed). `mode`: real | replay | auto (real when every engine is present)."""
    real = real_available() if mode == "auto" else mode == "real"
    folder = os.path.join(root, "demo_inputs")
    paths = _write_files(folder, real)
    case = Case(root, PATIENT, clock, label="demo (%s)" % ("real OCR/ASR on synthetic files" if real else "replayed recognised text, no engines"))
    case.set_inputs([{"id": e, "date": DATES[e], "files": [{"name": n, "path": paths[n], "kind": ("history" if n.endswith(".csv") else "dictation" if n.endswith(".wav") else "document")}
                                                         for n in PLAN[e]]} for e in ("E1", "E2", "E3")])
    case.demo_engines = Engines(whisper_model) if real else ReplayEngines(DOCUMENTS, DICTATIONS)
    case.demo_engines.label = "real engines" if real else "replay"
    return case

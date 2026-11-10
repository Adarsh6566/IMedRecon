"""Candidate: Tesseract through its command line (TSV output). OMP_THREAD_LIMIT=1: its OpenMP threads oversubscribe small machines and made a page take seconds. Evaluation only. Apache-2.0 engine; Linux package `tesseract-ocr` (+ `tesseract-ocr-eng`).

Word boxes and per-word confidence (0-100 in the TSV, scaled to 0-1) come straight from the engine. Page segmentation mode and an optional upscale are parameters so the benchmark can
compare them; the choice made there is recorded in the report (it is tuned on the same synthetic corpus it is scored on, which makes the number optimistic).
"""
from __future__ import annotations

import os
import shutil
import subprocess

from imedrecon.ingest.contract import AdapterError

from .common import prepare, source_from_lines


def tesseract_exe():
    return shutil.which("tesseract")


def tesseract_version() -> str:
    exe = tesseract_exe()
    if not exe:
        return "unavailable"
    out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30)
    return (out.stdout or out.stderr).strip().splitlines()[0]


class TesseractReader:
    def __init__(self, psm: int = 3, scale: float = 1.0, lang: str = "eng", timeout: float = 120.0, page: int = 1, clean: bool = False, deskew: bool = False):
        self.psm, self.scale, self.lang, self.timeout, self.page = psm, scale, lang, timeout, page
        self.clean, self.deskew = clean, deskew
        self.name = "tesseract"
        self.config = "psm%d-scale%g%s%s" % (psm, scale, "-clean" if clean else "", "-deskew" if deskew else "")
        self._version = None

    def read(self, path: str, source_id: str):
        exe = tesseract_exe()
        if not exe:
            raise AdapterError("tesseract is not installed")
        prepared = prepare(path, self.scale, self.clean, self.deskew)
        try:
            try:
                run = subprocess.run([exe, prepared.path, "stdout", "-l", self.lang, "--psm", str(self.psm), "--dpi", "300", "tsv"], capture_output=True, timeout=self.timeout, env=dict(os.environ, OMP_THREAD_LIMIT="1"))
            except subprocess.TimeoutExpired as exc:
                raise AdapterError("tesseract timed out on %s" % path) from exc
            if run.returncode != 0:
                raise AdapterError("tesseract failed on %s: %s" % (path, run.stderr.decode("utf-8", "replace").strip()[:300]))
            rows = [r.split("\t") for r in run.stdout.decode("utf-8", "replace").splitlines()[1:] if r.strip()]
            lines, current, key = [], None, None
            for r in rows:
                if len(r) < 12 or r[0] != "5" or not r[11].strip():
                    continue
                k = (r[2], r[3], r[4])                                  # block, paragraph, line
                x, y, w, h = (float(v) for v in r[6:10])
                conf = None if float(r[10]) < 0 else float(r[10]) / 100.0
                if k != key:
                    current = {"words": [], "conf": None}
                    lines.append(current)
                    key = k
                current["words"].append((r[11].strip(), prepared.to_original(x, y, w, h), conf))
            for ln in lines:
                cs = [c for _, _, c in ln["words"] if c is not None]
                ln["conf"] = sum(cs) / len(cs) if cs else None
            if self._version is None:
                self._version = tesseract_version()
            notes = [("deskewed by %.2f degrees" % prepared.angle)] if prepared.angle else []
            return source_from_lines(self.name, "%s [%s]" % (self._version, self.config), path, source_id, lines, self.page, notes)
        finally:
            prepared.close()

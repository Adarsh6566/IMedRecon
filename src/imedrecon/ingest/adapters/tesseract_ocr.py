"""Image OCR through Tesseract (Apache-2.0), called as a command-line program: the Linux image reader.

Selected on measured results (docs/benchmark/I-3_linux_ocr_report.md): on the I-1 printed-prescription corpus it is more accurate than the Windows engine on mild and moderate scans,
fast (about 0.15 s per page), small (about 40 MB), and, unlike the Windows engine, reports a per-word confidence that separates reliable words from unreliable ones. Nothing is trained
or downloaded: the engine and its language data come from the operating-system package (`tesseract-ocr`, `tesseract-ocr-eng`).

What the adapter guarantees:
  * every word has a box in the pixel grid of the image it was given (pre-processing, if any, is undone by `ocr_prep.Prepared.to_original`) and its own confidence in [0, 1]
    (None only if the engine gave none);
  * an unreadable or oversized image, a crash, a time-out, a missing engine or missing language data is an `AdapterError` (an explicit failure), never an empty result;
  * a BLANK page is returned with no units (explicit "no text found" downstream); a page with content on which no word could be recognised is an `AdapterError`, so a noisy scan is
    never mistaken for an empty page; no text is ever invented;
  * low-confidence words are KEPT with their confidence, never dropped or silently corrected: the extraction stage marks evidence below its clear threshold as degraded.
Limits: printed text only (no handwriting), Latin script with the installed language data (English), no table structure (cells read as lines of words), pages rotated by 90/180 degrees
are not detected, and heavily noisy scans can come back empty.
"""
from __future__ import annotations

import functools
import os
import shutil
import subprocess

from ..contract import AdapterError, RecognizedSource, TextUnit, Token, box, file_sha256
from . import ocr_prep

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif")
PSM = 3                         # fully automatic page segmentation
LANGUAGE = "eng"
MAX_PIXELS = 60_000_000


def _exe():
    return os.environ.get("CLINIXMR_TESSERACT") or shutil.which("tesseract")


@functools.lru_cache(maxsize=4)
def _info(exe: str, lang: str) -> tuple:
    """(version line, language available?) - probed once per process."""
    try:
        v = subprocess.run([exe, "--version"], capture_output=True, timeout=30)
        version = ((v.stdout or v.stderr).decode("utf-8", "replace").strip().splitlines() or ["tesseract"])[0]
        langs = subprocess.run([exe, "--list-langs"], capture_output=True, timeout=30)
        listed = (langs.stdout or langs.stderr).decode("utf-8", "replace").split()
        return version, lang in listed
    except (OSError, subprocess.SubprocessError):
        return "unavailable", False


def tesseract_available(lang: str = LANGUAGE) -> bool:
    exe = _exe()
    return bool(exe) and _info(exe, lang)[1]


class TesseractOcrReader:
    name = "tesseract"

    def __init__(self, language: str = LANGUAGE, psm: int = PSM, clean: bool = False, deskew: bool = False, timeout: float = 120.0, page: int = 1):
        self.language, self.psm, self.clean, self.deskew, self.timeout, self.page = language, psm, clean, deskew, timeout, page
        self.config = "psm%d%s%s" % (psm, "-clean" if clean else "", "-deskew" if deskew else "")

    def read(self, path: str, source_id: str) -> RecognizedSource:
        exe = _exe()
        if not exe:
            raise AdapterError("Tesseract is not installed")
        version, have_lang = _info(exe, self.language)
        if not have_lang:
            raise AdapterError("Tesseract has no %r language data installed" % self.language)
        try:
            prepared = ocr_prep.prepare(path, 1.0, self.clean, self.deskew)
            w, h = prepared.size_original
        except Exception as exc:                                         # noqa: BLE001  Pillow raises many types for unreadable or oversized images
            raise AdapterError("image %s could not be opened (%s)" % (os.path.basename(path), type(exc).__name__)) from exc
        try:
            if w * h > MAX_PIXELS:
                raise AdapterError("image %s is too large to read (%d x %d pixels)" % (os.path.basename(path), w, h))
            try:
                run = subprocess.run([exe, prepared.path, "stdout", "-l", self.language, "--psm", str(self.psm), "--dpi", "300", "tsv"], capture_output=True, timeout=self.timeout,
                                     env=dict(os.environ, OMP_THREAD_LIMIT="1"))
            except subprocess.TimeoutExpired as exc:
                raise AdapterError("Tesseract timed out on %s" % os.path.basename(path)) from exc
            except OSError as exc:
                raise AdapterError("Tesseract could not be started (%s)" % type(exc).__name__) from exc
            if run.returncode != 0:
                raise AdapterError("Tesseract failed on %s: %s" % (os.path.basename(path), run.stderr.decode("utf-8", "replace").strip()[:200]))
            lines, key = [], None
            for row in run.stdout.decode("utf-8", "replace").splitlines()[1:]:
                r = row.split("\t")
                if len(r) < 12 or r[0] != "5" or not r[11].strip():
                    continue
                try:
                    x, y, bw, bh = (float(v) for v in r[6:10])
                    conf = float(r[10])
                except ValueError:
                    continue
                k = (r[2], r[3], r[4])                                   # block, paragraph, line
                if k != key:
                    lines.append([])
                    key = k
                lines[-1].append((r[11].strip(), prepared.to_original(x, y, bw, bh), None if conf < 0 else min(1.0, conf / 100.0)))
            units = []
            for words in lines:
                text, tokens, pos = "", [], 0
                for wd, (x, y, bw, bh), conf in words:
                    if text:
                        text += " "
                        pos += 1
                    tokens.append(Token(pos, pos + len(wd), box(self.page, x, y, bw, bh), conf))
                    text += wd
                    pos += len(wd)
                cs = [t.confidence for t in tokens if t.confidence is not None]
                units.append(TextUnit("%s:p%d:l%d" % (source_id, self.page, len(units)), len(units), text, tokens, (sum(cs) / len(cs)) if cs and len(cs) == len(tokens) else None, None, None, {"exact": False}))
            notes = []
            if prepared.angle:
                notes.append("page straightened by %.2f degrees before reading; boxes are in the original page's pixels" % prepared.angle)
            if not units:
                if ocr_prep.has_content(path):         # something is on the page but the engine found no words: that is a failed read, not an empty page
                    raise AdapterError("no text could be recognised on %s although the page is not blank (heavy noise, very small text or a layout this reader does not handle)" % os.path.basename(path))
                notes.append("no text was recognised on this page (the page is blank)")
            return RecognizedSource(source_id, "document", path, file_sha256(path), self.name, "%s, language %s, %s" % (version, self.language, self.config), units, False,
                                    {self.page: "px"}, notes)
        finally:
            prepared.close()

"""PDF reading with Ghostscript: the digital text layer with character-accurate boxes (txtwrite), and a rasterise-then-OCR fallback for pages without text.

Ghostscript is an external program found on PATH, in `CLINIXMR_GS`, or in `Program Files\\gs` (AGPL, not bundled). The text layer is read as is: it is exact
digital text (`extras["exact"] = True`), not a recognition result, but whether it is *correct* is the producer's responsibility.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from ..contract import AdapterError, DocumentReader, RecognizedSource, TextUnit, Token, box, file_sha256


def find_ghostscript():
    env = os.environ.get("CLINIXMR_GS")
    if env and os.path.exists(env):
        return env
    for name in ("gswin64c", "gswin32c", "gs"):
        found = shutil.which(name)
        if found:
            return found
    hits = sorted(glob.glob(r"C:\Program Files\gs\gs*\bin\gswin64c.exe") + glob.glob(r"C:\Program Files (x86)\gs\gs*\bin\gswin32c.exe"))
    return hits[-1] if hits else None


def ghostscript_available() -> bool:
    return find_ghostscript() is not None


class GhostscriptPdfReader:
    name = "ghostscript-pdf"

    def __init__(self, image_reader: DocumentReader | None = None, dpi: int = 200, gs: str | None = None, timeout: float = 180.0):
        self.image_reader, self.dpi, self.gs, self.timeout = image_reader, dpi, gs or find_ghostscript(), timeout

    def _run(self, args):
        if not self.gs:
            raise AdapterError("Ghostscript was not found (set CLINIXMR_GS or put gs on PATH)")
        try:
            run = subprocess.run([self.gs, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER"] + args, capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as exc:
            raise AdapterError("Ghostscript timed out") from exc
        if run.returncode != 0:
            raise AdapterError("Ghostscript failed: %s" % run.stderr.decode("utf-8", "replace").strip()[:300])
        return run

    def read(self, path: str, source_id: str) -> RecognizedSource:
        with tempfile.TemporaryDirectory() as tmp:
            xml_path = os.path.join(tmp, "text.xml")
            self._run(["-sDEVICE=txtwrite", "-dTextFormat=0", "-sOutputFile=" + xml_path, os.path.abspath(path)])
            with open(xml_path, "rb") as fh:
                raw = fh.read().decode("utf-8", "replace")
            try:
                root = ET.fromstring("<root>" + raw + "</root>")
            except ET.ParseError as exc:
                raise AdapterError("Ghostscript text output of %s could not be parsed" % path) from exc
            units, notes, page_units = [], [], {}
            for page_no, page in enumerate(root.findall("page"), 1):
                lines = self._lines(page)
                page_units[page_no] = "pt"
                if lines:
                    for text, tokens in lines:
                        units.append(TextUnit("%s:p%d:l%d" % (source_id, page_no, len(units)), len(units),
                                              text, [Token(a, b, box(page_no, *r), None) for a, b, r in tokens], None, None, None, {"exact": True}))
                    continue
                if self.image_reader is None:
                    notes.append("page %d has no text layer and no image reader is configured" % page_no)
                    continue
                png = os.path.join(tmp, "page%d.png" % page_no)
                self._run(["-sDEVICE=png16m", "-r%d" % self.dpi, "-dFirstPage=%d" % page_no, "-dLastPage=%d" % page_no, "-sOutputFile=" + png, os.path.abspath(path)])
                try:
                    sub = self.image_reader.read(png, "%s:p%d" % (source_id, page_no))
                except AdapterError as exc:             # one unreadable page must not lose the pages that were read: it is recorded, and the document is reported as partly read
                    notes.append("page %d could not be read: %s" % (page_no, str(exc)[:160]))
                    continue
                page_units[page_no] = "px@%ddpi" % self.dpi
                notes.append("page %d: no text layer, rasterised at %d dpi and read by %s" % (page_no, self.dpi, sub.engine))
                for u in sub.units:
                    for t in u.tokens:
                        if t.locator is not None:
                            t.locator.page = page_no
                    units.append(TextUnit("%s:p%d:l%d" % (source_id, page_no, len(units)), len(units), u.text, u.tokens, u.confidence, u.language,
                                          u.language_probability, {"exact": False, "engine": sub.engine}))
            if not units and any("could not be read" in n for n in notes):
                raise AdapterError("no page of %s could be read: %s" % (os.path.basename(path), "; ".join(n for n in notes if "could not be read" in n)[:240]))
            return RecognizedSource(source_id, "document", path, file_sha256(path), self.name, "ghostscript text layer; rasterise+OCR fallback", units, False, page_units, notes)

    @staticmethod
    def _lines(page):
        """Group the characters of a page into lines (same baseline) and words. Returns [(text, [(start, end, (x, y, w, h)), ...])], boxes in points."""
        chars = []   # (baseline y, x0, x1, size, char)
        for span in page.iter("span"):
            size = float(span.get("size", "10") or 10)
            for ch in span.findall("char"):
                x0, y0, x1, y1 = (float(v) for v in ch.get("bbox").split())
                chars.append((round(max(y0, y1), 1), x0, x1, size, ch.get("c") or ""))
        by_line: dict = {}
        for c in chars:
            by_line.setdefault(c[0], []).append(c)
        out = []
        for y in sorted(by_line):
            text, geo, prev_x1 = [], [], None
            for (_, x0, x1, size, ch) in sorted(by_line[y], key=lambda c: c[1]):
                if prev_x1 is not None and x0 - prev_x1 > 0.3 * size and text and text[-1] != " ":
                    text.append(" ")
                    geo.append(None)
                text.append(ch if ch else " ")
                geo.append((x0, x1, size))
                prev_x1 = x1
            line = "".join(text)
            tokens = []
            for m in re.finditer(r"\S+", line):
                g = [geo[i] for i in range(m.start(), m.end()) if geo[i] is not None]
                if g:
                    x0, x1, size = min(a for a, _, _ in g), max(b for _, b, _ in g), max(c for _, _, c in g)
                    tokens.append((m.start(), m.end(), (x0, y - size, x1 - x0, size)))
            if line.strip():
                out.append((line, tokens))
        return out

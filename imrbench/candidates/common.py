"""Shared helpers of the candidate OCR adapters (evaluation only): pre-processing that keeps a mapping back to the ORIGINAL image's pixel grid, and assembly of a RecognizedSource.

Every box an adapter reports must be in the coordinates of the image it was given (the canonical page), whatever pre-processing it did internally. `Prepared.to_original` is the one
place that conversion happens; tests and the benchmark's locator-quality metric check it against the known position of every rendered line.
"""
from __future__ import annotations

import os
import re
import tempfile

from imedrecon.ingest.contract import RecognizedSource, TextUnit, Token, box, file_sha256


class Prepared:
    """An image prepared for an engine, plus the transform back to the original pixel grid. Only a uniform scale is applied here (the benchmark shows whether more is worth it)."""

    def __init__(self, path: str, scale: float, size_original: tuple, size_prepared: tuple, temp_dir=None):
        self.path, self.scale, self.size_original, self.size_prepared, self._tmp = path, scale, size_original, size_prepared, temp_dir

    def to_original(self, x: float, y: float, w: float, h: float) -> tuple:
        s = self.scale
        x0, y0, x1, y1 = x / s, y / s, (x + w) / s, (y + h) / s
        W, H = self.size_original
        x0, y0 = max(0.0, min(x0, W)), max(0.0, min(y0, H))
        x1, y1 = max(x0, min(x1, W)), max(y0, min(y1, H))
        return x0, y0, max(1.0, x1 - x0), max(1.0, y1 - y0)

    def close(self):
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None


def prepare(path: str, scale: float = 1.0) -> Prepared:
    from PIL import Image
    with Image.open(path) as img:
        img.load()
        size = img.size
        if scale == 1.0:
            return Prepared(path, 1.0, size, size)
        tmp = tempfile.TemporaryDirectory(prefix="ocrprep-")
        out = os.path.join(tmp.name, "prepared.png")
        big = img.convert("RGB").resize((max(1, round(size[0] * scale)), max(1, round(size[1] * scale))), Image.LANCZOS)
        big.save(out, "PNG")
        return Prepared(out, scale, size, big.size, tmp)


def split_words(text: str) -> list:
    return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]


def source_from_lines(name: str, version: str, path: str, source_id: str, lines: list, page: int = 1, notes=None) -> RecognizedSource:
    """lines: [{"words": [(text, (x, y, w, h), conf or None)], "conf": line confidence or None}] in reading order, boxes in the ORIGINAL image's pixels."""
    units = []
    for i, ln in enumerate(lines):
        text, tokens, pos = "", [], 0
        for w, (x, y, bw, bh), conf in ln["words"]:
            if text:
                text += " "
                pos += 1
            tokens.append(Token(pos, pos + len(w), box(page, x, y, bw, bh), conf))
            text += w
            pos += len(w)
        if text:
            units.append(TextUnit("%s:p%d:l%d" % (source_id, page, len(units)), len(units), text, tokens, ln.get("conf"), None, None, {"exact": False}))
    return RecognizedSource(source_id, "document", path, file_sha256(path), name, version, units, False, {page: "px"}, list(notes or []))

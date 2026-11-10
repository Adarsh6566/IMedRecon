"""Candidate: RapidOCR (PP-OCR detection + recognition models run through ONNX Runtime, Apache-2.0). Evaluation only.

The engine returns one entry per detected text line: a four-point polygon, the text and a score. There is no per-word box or score, so words are located by dividing the line's box in
proportion to character counts (declared in the unit extras: `geometry = proportional_words`) and every word of a line carries the line's score.
"""
from __future__ import annotations

import importlib
import importlib.metadata as md

from imedrecon.ingest.contract import AdapterError

from .common import prepare, source_from_lines, split_words


def rapidocr_version() -> str:
    for name in ("rapidocr-onnxruntime", "rapidocr"):
        try:
            return "%s %s, onnxruntime %s" % (name, md.version(name), md.version("onnxruntime"))
        except md.PackageNotFoundError:
            continue
    return "unavailable"


class RapidOcrReader:
    def __init__(self, scale: float = 1.0, page: int = 1, clean: bool = False, deskew: bool = False):
        self.scale, self.page, self.clean, self.deskew = scale, page, clean, deskew
        self.name = "rapidocr"
        self.config = "scale%g%s%s" % (scale, "-clean" if clean else "", "-deskew" if deskew else "")
        self._engine = None

    def _load(self):
        if self._engine is None:
            for mod, cls in (("rapidocr_onnxruntime", "RapidOCR"), ("rapidocr", "RapidOCR")):
                try:
                    self._engine = getattr(importlib.import_module(mod), cls)()
                    break
                except ImportError:
                    continue
            if self._engine is None:
                raise AdapterError("rapidocr is not installed")
        return self._engine

    @staticmethod
    def _entries(result):
        """Normalise the two package generations to [(polygon, text, score)]."""
        if result is None:
            return []
        if isinstance(result, tuple):                                    # rapidocr-onnxruntime: (list, elapse)
            result = result[0]
        if result is None:
            return []
        if hasattr(result, "boxes"):                                     # rapidocr >= 2: RapidOCROutput
            boxes, txts, scores = result.boxes, result.txts, result.scores
            if boxes is None or txts is None:
                return []
            return list(zip(boxes, txts, scores))
        return [(r[0], r[1], r[2]) for r in result]

    def read(self, path: str, source_id: str):
        engine = self._load()
        prepared = prepare(path, self.scale, self.clean, self.deskew)
        try:
            try:
                entries = self._entries(engine(prepared.path))
            except Exception as exc:                                     # noqa: BLE001  the engine's own failures become explicit adapter failures
                raise AdapterError("rapidocr failed on %s: %s" % (path, type(exc).__name__)) from exc
            lines = []
            for poly, text, score in entries:
                text = str(text).strip()
                if not text:
                    continue
                xs, ys = [float(p[0]) for p in poly], [float(p[1]) for p in poly]
                x, y, w, h = prepared.to_original(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
                conf = float(score)
                words = []
                n = max(1, len(text))
                for a, b in split_words(text):
                    words.append((text[a:b], (x + w * a / n, y, max(1.0, w * (b - a) / n), h), conf))
                lines.append({"words": words, "conf": conf, "y": y, "x": x})
            lines.sort(key=lambda l: (round(l["y"] / 8), l["x"]))        # reading order: top to bottom, then left to right
            return source_from_lines(self.name, "%s [%s]" % (rapidocr_version(), self.config), path, source_id, lines, self.page, ["word boxes are proportional shares of the line box"])
        finally:
            prepared.close()

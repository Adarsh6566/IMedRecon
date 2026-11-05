"""Engine-free readers for tests, for replaying recorded recognition output, and for text that already exists (no OCR or ASR is run)."""
from __future__ import annotations

import hashlib
import re

from ..contract import RecognizedSource, TextUnit, Token, box, time_span


def text_unit_with_geometry(source_id: str, index: int, text: str, modality: str, *, page: int = 1, row_height: int = 48, char_width: int = 14, left: int = 100,
                            top: int = 250, word_seconds: float = 0.4, t0: float = 0.0, confidence: float | None = None, word_confidence: float | None = None,
                            language: str | None = "en", exact: bool = False, word_offset: int = 0) -> TextUnit:
    """A unit for text without real geometry: boxes from a fixed character grid, or times from a fixed word rate. The geometry is declared, not recognised."""
    tokens = []
    for k, m in enumerate(re.finditer(r"\S+", text)):
        if modality == "speech":
            t = t0 + word_seconds * (word_offset + k)
            loc = time_span(t, t + word_seconds)
        else:
            loc = box(page, left + char_width * m.start(), top + row_height * index, char_width * (m.end() - m.start()), row_height)
        tokens.append(Token(m.start(), m.end(), loc, word_confidence))
    return TextUnit("%s:u%d" % (source_id, index), index, text, tokens, confidence, language, None, {"exact": exact})


class StaticDocumentReader:
    """`pages_by_path[path]` is a list of line lists (one list per page). Reads no file; the hash is that of the given text."""
    name = "static-document"

    def __init__(self, pages_by_path: dict, confidence: float | None = None, exact: bool = False):
        self.pages_by_path, self.confidence, self.exact = pages_by_path, confidence, exact

    def read(self, path: str, source_id: str) -> RecognizedSource:
        pages = self.pages_by_path[path]
        units, page_units = [], {}
        for pno, lines in enumerate(pages, 1):
            page_units[pno] = "px"
            for line in lines:
                units.append(text_unit_with_geometry(source_id, len(units), line, "document", page=pno, confidence=self.confidence, word_confidence=self.confidence, exact=self.exact))
        digest = hashlib.sha256("\n".join("\n".join(p) for p in pages).encode("utf-8")).hexdigest()
        return RecognizedSource(source_id, "document", path, digest, self.name, None, units, self.exact, page_units)


class StaticTranscriber:
    """`segments_by_path[path]` is a list of segment texts, or of (text, word_confidence) pairs. Reads no audio."""
    name = "static-speech"

    def __init__(self, segments_by_path: dict, language: str | None = "en", word_seconds: float = 0.4):
        self.segments_by_path, self.language, self.word_seconds = segments_by_path, language, word_seconds

    def transcribe(self, path: str, source_id: str) -> RecognizedSource:
        units, clock, words = [], 0.0, 0
        for seg in self.segments_by_path[path]:
            text, conf = seg if isinstance(seg, tuple) else (seg, None)
            units.append(text_unit_with_geometry(source_id, len(units), text, "speech", t0=clock, word_seconds=self.word_seconds, confidence=conf, word_confidence=conf,
                                                 language=self.language))
            clock += self.word_seconds * (len(text.split()) + 1)
        digest = hashlib.sha256("\n".join(u.text for u in units).encode("utf-8")).hexdigest()
        return RecognizedSource(source_id, "speech", path, digest, self.name, None, units, False, {})

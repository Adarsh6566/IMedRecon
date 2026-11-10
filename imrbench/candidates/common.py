"""Shared helpers of the candidate OCR adapters (evaluation only): assembly of a RecognizedSource from lines of words. Pre-processing and the mapping of boxes back to the original page
live in the PRODUCTION module `imedrecon.ingest.adapters.ocr_prep` so that the code being evaluated is the code that would ship."""
from __future__ import annotations

import re

from imedrecon.ingest.adapters.ocr_prep import Prepared, prepare  # noqa: F401  (re-exported)
from imedrecon.ingest.contract import RecognizedSource, TextUnit, Token, box, file_sha256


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

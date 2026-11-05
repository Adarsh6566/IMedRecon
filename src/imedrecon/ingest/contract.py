"""Shared extraction contract of the ingestion layer.

Every reader (document OCR, PDF text layer, speech recogniser, structured history) hands the rest of the system the same thing: a
`RecognizedSource` made of `TextUnit`s (an OCR line, a speech segment, a record row), each with character-addressed `Token`s that carry their own
locator (page box or time span) and recognition confidence. Everything downstream (statement extraction, schema mapping, event assembly) sees only
this contract, so OCR and ASR engines are replaceable by writing one small adapter.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from ..schema import Locator, LocatorKind

CONTRACT_VERSION = "ingest-1"


class AdapterError(RuntimeError):
    """A reader could not process its input (missing component, unreadable file). Never swallowed into an empty result."""


@dataclass
class Token:
    """A span of the unit's text with its own evidence geometry. `confidence` is None when the engine reports none."""
    start: int
    end: int
    locator: Locator | None
    confidence: float | None = None


@dataclass
class TextUnit:
    unit_id: str
    index: int                       # position of the unit in its source (line index, segment index, row index)
    text: str
    tokens: list[Token]
    confidence: float | None = None  # unit level (for example exp(avg_logprob) of a speech segment)
    language: str | None = None
    language_probability: float | None = None
    extras: dict = field(default_factory=dict)


@dataclass
class RecognizedSource:
    source_id: str
    modality: str                    # "document" | "speech" | "history"
    path: str
    sha256: str                      # of the input file bytes
    engine: str
    engine_version: str | None
    units: list[TextUnit]
    text_exact: bool = False         # digital text (PDF text layer, structured record): no recognition error is possible
    page_units: dict = field(default_factory=dict)   # page -> coordinate unit of the boxes, for example "px" or "pt"
    notes: list[str] = field(default_factory=list)


@runtime_checkable
class DocumentReader(Protocol):
    name: str

    def read(self, path: str, source_id: str) -> RecognizedSource: ...


@runtime_checkable
class SpeechTranscriber(Protocol):
    name: str

    def transcribe(self, path: str, source_id: str) -> RecognizedSource: ...


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def box(page: int, x: float, y: float, w: float, h: float) -> Locator:
    """A page box with integer pixels/points, at least 1 wide and high (the E1 locator rules)."""
    return Locator(kind=LocatorKind.BOX, page=page, bbox=[max(0, int(round(x))), max(0, int(round(y))), max(1, int(round(w))), max(1, int(round(h)))])


def time_span(t_start: float, t_end: float) -> Locator:
    t0 = max(0.0, round(float(t_start), 3))
    return Locator(kind=LocatorKind.SPAN, t_start=t0, t_end=max(round(float(t_end), 3), round(t0 + 0.001, 3)))


def merge_locators(locs: list) -> Locator | None:
    """The smallest locator covering the given ones (same kind): union box on the first page, or the covering time span."""
    locs = [l for l in locs if l is not None]
    if not locs:
        return None
    if locs[0].kind == LocatorKind.SPAN:
        return time_span(min(l.t_start for l in locs), max(l.t_end for l in locs))
    if locs[0].kind == LocatorKind.BOX:
        page = locs[0].page
        same = [l for l in locs if l.page == page]
        x0 = min(l.bbox[0] for l in same)
        y0 = min(l.bbox[1] for l in same)
        x1 = max(l.bbox[0] + l.bbox[2] for l in same)
        y1 = max(l.bbox[1] + l.bbox[3] for l in same)
        return box(page, x0, y0, x1 - x0, y1 - y0)
    return locs[0]


def locate_span(unit: TextUnit, start: int, end: int) -> tuple:
    """(locator, min token confidence, exact) for the characters [start, end) of a unit: the union of the tokens that overlap them.
    Falls back to every token of the unit (flag `unit_level_locator`) if no token overlaps."""
    hit = [t for t in unit.tokens if t.start < end and t.end > start]
    flag = None
    if not hit:
        hit, flag = list(unit.tokens), "unit_level_locator"
    confs = [t.confidence for t in hit if t.confidence is not None]
    conf = min(confs) if confs else None
    if len(confs) < len(hit) and confs:
        conf = None        # some tokens have no confidence: the span has none
    return merge_locators([t.locator for t in hit]), conf, flag

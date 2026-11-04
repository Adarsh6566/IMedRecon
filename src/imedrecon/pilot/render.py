"""Text rendering of a medication instruction with per-field character spans, and the synthetic evidence locators derived from them.

There is no image, audio or CSV file in E1. The "virtual media" are text lines, and each field's ground-truth locator is computed from
its character span with the fixed geometry below, so that a locator can be recomputed (and tested) from the text alone:

  prescription page : A4 at 150 dpi (1240 x 1754 px); a line is 48 px high, starts 250 px from the top and 100 px from the left;
                      a character is 14 px wide; 28 lines per page; line L is on page 1 + L // 28 at row L % 28.
                      bbox = [100 + 14 * start, 250 + 48 * row, 14 * (end - start), 48]
  dictation         : speech starts at 1.0 s; every whitespace-separated word lasts 0.4 s; a field covering words w0..w1 (end
                      exclusive) of the whole dictation text is the span [1.0 + 0.4 * w0, 1.0 + 0.4 * w1]
  history record    : locator = {record_id, column}, column being the name of the cell
"""
from __future__ import annotations

from dataclasses import dataclass

from ..schema import Ingredient, Locator, LocatorKind, Status
from . import catalog as C

# geometry (documented above and recomputed independently in the tests)
LEFT, TOP, CHAR_W, LINE_H, LINES_PER_PAGE = 100, 250, 14, 48, 28
SPEECH_START, WORD_SECONDS = 1.0, 0.4


def box_locator(line_index: int, col_start: int, col_end: int) -> Locator:
    page, row = 1 + line_index // LINES_PER_PAGE, line_index % LINES_PER_PAGE
    return Locator(kind=LocatorKind.BOX, page=page, bbox=[LEFT + CHAR_W * col_start, TOP + LINE_H * row, CHAR_W * (col_end - col_start), LINE_H])


def span_locator(word_start: int, word_end: int) -> Locator:
    return Locator(kind=LocatorKind.SPAN, t_start=round(SPEECH_START + WORD_SECONDS * word_start, 3), t_end=round(SPEECH_START + WORD_SECONDS * word_end, 3))


def record_locator(record_id: str, column: str) -> Locator:
    return Locator(kind=LocatorKind.RECORD, record_id=record_id, column=column)


def word_range(text: str, start: int, end: int) -> tuple[int, int]:
    """Indices of the whitespace-separated words that a character span covers: (first word, one past the last word)."""
    first = len(text[:start].split())
    last = len(text[:end].split())
    return first, max(last, first + 1)


class TextBuilder:
    def __init__(self):
        self.parts: list[str] = []
        self.spans: dict[str, tuple[int, int]] = {}
        self._n = 0

    def add(self, s: str, field: str | None = None):
        if not s:
            return self
        if field is not None and field not in self.spans:
            self.spans[field] = (self._n, self._n + len(s))
        self.parts.append(s)
        self._n += len(s)
        return self

    @property
    def text(self) -> str:
        return "".join(self.parts)


@dataclass
class Spec:
    """What one mention says: the values to render and the set of stated fields."""
    name_text: str  # the drug name as written or spoken: a brand, a generic name, or an unmapped brand-like string
    ingredients: list[Ingredient]
    formulation: str
    route: str | None
    dose_qty: tuple[float, str] | None
    freq_key: str | None
    food: str | None
    duration: tuple[float, str] | None
    status: Status | None  # the status cue to render, if any
    stated: set


def num(v: float) -> str:
    return "%g" % v


def strength_text(ings: list[Ingredient]) -> str:
    unit = ings[0].strength_unit
    return "/".join(num(i.strength_value) for i in ings) + " " + unit


def strength_spoken(ings: list[Ingredient]) -> str:
    unit = C.UNIT_SPOKEN[ings[0].strength_unit]
    return " slash ".join(C.NUMBER_WORDS[i.strength_value] for i in ings) + " " + unit


def duration_rx(d: tuple[float, str], style: int) -> str:
    v, u = d
    unit = u + ("s" if v != 1 else "")
    return ("x %s %s" % (num(v), unit)) if style % 2 == 0 else ("for %s %s" % (num(v), unit))


def intended_text(spec: Spec) -> str:
    """Clean canonical instruction (specification 1.1 `intended_text`): stated fields only, independent of the rendering style."""
    toks = []
    if "status" in spec.stated and spec.status is not None:
        toks.append("[%s]" % spec.status.value)
    toks.append(spec.name_text)
    if "formulation" in spec.stated:
        toks.append(spec.formulation)
    if "strength" in spec.stated:
        toks.append(strength_text(spec.ingredients))
    if "dose_quantity" in spec.stated and spec.dose_qty:
        toks.append("%s %s" % (num(spec.dose_qty[0]), spec.dose_qty[1]))
    if "frequency" in spec.stated and spec.freq_key:
        toks.append(spec.freq_key)
    if "food_timing" in spec.stated and spec.food:
        toks.append(spec.food)
    if "route" in spec.stated and spec.route:
        toks.append(spec.route)
    if "duration" in spec.stated and spec.duration:
        toks.append("%s %s" % (num(spec.duration[0]), spec.duration[1]))
    return " ".join(toks)


# ---------------------------------------------------------------- prescription line


def render_rx(spec: Spec, style: int, rng):
    tb = TextBuilder()
    st = spec.stated
    cue = C.CUE_RX.get(spec.status.value) if ("status" in st and spec.status is not None) else None
    form = C.FORM_WORD_RX.get(spec.formulation, "Tab")
    sep = " - " if style == 2 else " "
    first = True

    def gap():
        nonlocal first
        if not first:
            tb.add(sep)
        first = False

    if cue:
        gap()
        tb.add(cue, "status")
    if style != 1 and "formulation" in st:
        gap()
        tb.add(form, "formulation")
    gap()
    tb.add(spec.name_text.upper() if style == 2 else spec.name_text, "identity")
    if "strength" in st:
        gap()
        tb.add(strength_text(spec.ingredients), "strength")
    if "dose_quantity" in st and spec.dose_qty:
        gap()
        tb.add("%s %s" % (num(spec.dose_qty[0]), spec.dose_qty[1]), "dose_quantity")
    if "route" in st and spec.route:
        gap()
        tb.add("PO" if spec.route == "oral" else spec.route, "route")
    if "frequency" in st and spec.freq_key:
        gap()
        tb.add(spec.freq_key, "frequency")
    if "food_timing" in st and spec.food:
        gap()
        long_form, short_form = C.FOOD_RX[spec.food]
        tb.add(short_form if style == 1 else long_form, "food_timing")
    if "duration" in st and spec.duration:
        gap()
        tb.add(duration_rx(spec.duration, style), "duration")
    return tb.text, tb.spans


# ---------------------------------------------------------------- dictation clause


def render_dictation(spec: Spec, lang: str, rng):
    """One spoken clause with field spans. Punctuation lies outside the spans."""
    tb = TextBuilder()
    st = spec.stated
    parts: list[tuple[str, str | None]] = []
    if "status" in st and spec.status is not None:
        parts.append((C.CUE_WORDS[lang][spec.status.value], "status"))
    if "formulation" in st:
        parts.append((C.FORM_WORD_SPOKEN.get(spec.formulation, "tablet"), "formulation"))
    parts.append((spec.name_text, "identity"))
    if "strength" in st:
        parts.append((strength_spoken(spec.ingredients), "strength"))
    if "dose_quantity" in st and spec.dose_qty:
        q, u = spec.dose_qty
        parts.append(("%s %s" % (C.NUMBER_WORDS[q], {"tab": "tablet" if q == 1 else "tablets"}.get(u, u)), "dose_quantity"))
    if "route" in st and spec.route:
        parts.append(("by mouth" if spec.route == "oral" else spec.route, "route"))
    if "frequency" in st and spec.freq_key:
        parts.append((C.FREQ_PHRASES[lang][spec.freq_key], "frequency"))
    if "food_timing" in st and spec.food:
        parts.append((C.FOOD_PHRASES[lang][spec.food], "food_timing"))
    if "duration" in st and spec.duration:
        v, u = spec.duration
        uw = C.DURATION_UNIT_WORDS[lang][u]
        parts.append((("for %s %s" % (C.NUMBER_WORDS[v], uw)) if lang == "en" else ("%s %s" % (C.NUMBER_WORDS[v], uw)), "duration"))
    # leading words (cue, form, name, strength) are space separated; the rest are comma separated
    lead = [p for p in parts if p[1] in ("status", "formulation", "identity", "strength")]
    rest = [p for p in parts if p[1] not in ("status", "formulation", "identity", "strength")]
    for i, (s, f) in enumerate(lead):
        if i:
            tb.add(" ")
        tb.add(s, f)
    for s, f in rest:
        tb.add(", ")
        tb.add(s, f)
    tb.add(".")
    return tb.text, tb.spans


def code_switch_ratio(text: str) -> float:
    toks = [t.strip(".,").lower() for t in text.split()]
    toks = [t for t in toks if t]
    if not toks:
        return 0.0
    return round(sum(1 for t in toks if t in C.FOREIGN_TOKENS) / len(toks), 3)


# ---------------------------------------------------------------- history record row

HISTORY_COLUMNS = {"identity": "drug", "strength": "strength", "frequency": "frequency", "duration": "duration", "status": "status"}
DATE_FORMATS = ("%d/%m/%Y", "%d-%b-%y", "%Y-%m-%d", "%m/%d/%Y")  # format noise (specification 7.3), including an ambiguous day/month order


def format_date(iso: str, fmt_index: int) -> str:
    y, m, d = (int(x) for x in iso.split("-"))
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    fmt = DATE_FORMATS[fmt_index % len(DATE_FORMATS)]
    return fmt.replace("%d", "%02d" % d).replace("%m", "%02d" % m).replace("%Y", "%04d" % y).replace("%y", "%02d" % (y % 100)).replace("%b", months[m - 1])


STATUS_CELL = {Status.ACTIVE: ("ACTIVE", "Active", "cont."), Status.STOPPED: ("STOPPED", "Stopped", "disc."), Status.HELD: ("HELD", "Held", "on hold")}


def render_history_row(spec: Spec, start_date: str | None, stop_date: str | None, fmt_index: int, cell_style: int, abbreviate: bool):
    """A CSV row: date,drug,strength,frequency,duration,status[,stop date]. Spans are character spans of the row;
    columns map each stated field to its cell name. Format noise: date format, brand or generic name, abbreviations, case."""
    tb = TextBuilder()
    st = spec.stated
    tb.add(format_date(start_date, fmt_index) if start_date else "")
    tb.add(",")
    name = spec.name_text
    tb.add(("Tab. " + name) if abbreviate else name, "identity")
    tb.add(",")
    if "strength" in st:
        tb.add(strength_text(spec.ingredients).replace(" mg", "MG" if abbreviate else " mg"), "strength")
    tb.add(",")
    if "frequency" in st and spec.freq_key:
        tb.add(spec.freq_key, "frequency")
    tb.add(",")
    if "duration" in st and spec.duration:
        v, u = spec.duration
        tb.add("%s %s" % (num(v), u + ("s" if v != 1 else "")), "duration")
    tb.add(",")
    if "status" in st and spec.status in STATUS_CELL:
        tb.add(STATUS_CELL[spec.status][cell_style % 3], "status")
    if stop_date:
        tb.add(",stop:" + format_date(stop_date, fmt_index))
    return tb.text, tb.spans

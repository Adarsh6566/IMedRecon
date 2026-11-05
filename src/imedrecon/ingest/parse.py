"""Medication statement extraction from one recognised text unit (an OCR line or a speech segment). English only, rule based, no drug lexicon.

What it returns is deliberately conservative:
  * a field is filled only from text that says it; nothing is inferred (no default dose, frequency, route, status);
  * a field that is mentioned but cannot be read, or that has conflicting readings, becomes an `Unresolved` item with the raw text and its locator, never a value;
  * negated, prohibited, allergic and hedged statements are marked, and negated ones are returned as excluded, not as medications;
  * any word the parser does not recognise inside a statement is reported (`unparsed_residual`), because an unrecognised word may be a stop or change cue.
A medication is anchored by a dosage form word ("Tab"), a status cue ("Stop"), or a name directly followed by a strength ("Metformin 500 mg").
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..schema import Duration, Frequency, Locator, Quantity, Status
from .contract import TextUnit, locate_span
from .numbers import NUMBER_RX, value_of

NUM = NUMBER_RX
FORMS = {"tab": "tablet", "tabs": "tablet", "tablet": "tablet", "tablets": "tablet", "cap": "capsule", "caps": "capsule", "capsule": "capsule", "capsules": "capsule",
         "syp": "syrup", "syrup": "syrup", "susp": "suspension", "suspension": "suspension", "inj": "injection", "injection": "injection", "drops": "drops", "drop": "drops",
         "oint": "ointment", "ointment": "ointment", "cream": "cream", "inhaler": "inhaler", "sachet": "sachet", "gel": "other", "lotion": "other", "patch": "other"}
CUES = [  # (status, regex); conflicts between different statuses in one statement are reported, not resolved
    (Status.ACTIVE, r"\bno change\b|\b(?:continue[ds]?|continuing|cont|resume[ds]?|resuming|maintain(?:ed)?|same as before)\b"),
    (Status.STARTED, r"\b(?:start(?:ed)?|begin|initiate[ds]?|commence[ds]?|new|restart(?:ed)?)\b"),
    (Status.CHANGED, r"\b(?:increase[ds]?|decrease[ds]?|reduce[ds]?|(?:up|down)[- ]?titrate[ds]?|chang(?:e|ed|ing)(?: to| from)?|switch(?:ed)?(?: to)?|instead of|adjust(?:ed)?)\b"),
    (Status.STOPPED, r"\b(?:stop(?:ped)?|discontinue[ds]?|d/c|dc'?d|cease[ds]?|withdraw[n]?)\b"),
    (Status.HELD, r"\b(?:hold|held|withhold|withheld|pause[ds]?|suspend(?:ed)?|on hold)\b"),
    (Status.HISTORICAL, r"\b(?:was (?:on|taking)|used to (?:take|be on)|previously|in the past|history of|formerly|took)\b"),
]
CUE_RX = [(s, re.compile(rx, re.I)) for s, rx in CUES]
NEGATION = {"no", "not", "never", "without", "denies", "denied", "declined", "refuses", "refused", "off", "isn't", "wasn't", "don't", "dont", "doesn't", "didn't", "cannot", "can't", "avoid", "nil"}
ALLERGY = {"allergic", "allergy", "allergies", "intolerant", "intolerance", "anaphylaxis", "reaction"}
PROHIBITION = {"don't", "dont", "avoid", "never"}
HEDGE_RX = re.compile(r"\b(?:maybe|perhaps|possibly|probably|likely|approx(?:imately)?|about|around|roughly|i think|not sure|unsure|uncertain|unclear|might|could be|seems?)\b|\?", re.I)
LEAD_WORDS = {"do", "does", "did", "no", "longer", "patient", "is", "on", "to", "taking", "was", "were", "used", "history", "of", "previously", "formerly", "in", "the", "past",
              "and", "or", "then", "but"}
TAKE_WORDS = {"take", "takes", "taking", "taken", "took", "on", "use", "using", "used", "give", "given"}
ABBREV = {"tab", "cap", "syp", "inj", "cont", "susp", "oint", "dr", "no", "approx", "d/c"}

NONNAME = (set(FORMS) | {"stop", "stopped", "start", "started", "continue", "continued", "hold", "held", "increase", "decrease", "change", "changed", "switch", "resume", "new", "cont",
                         "discontinue", "discontinued", "restart", "begin", "cease", "withdraw", "pause", "suspend", "adjust", "maintain", "reduce", "instead", "titrate"}
           | NEGATION | ALLERGY
           | {"mg", "mcg", "gram", "grams", "gm", "milligram", "milligrams", "microgram", "micrograms", "ml", "iu", "unit", "units", "international", "percent"}
           | {"od", "qd", "bd", "bid", "tds", "tid", "qds", "qid", "hs", "sos", "prn", "stat", "nocte", "mane", "ow", "once", "twice", "daily", "day", "days", "week", "weeks", "weekly",
              "month", "months", "monthly", "hour", "hours", "every", "times", "time", "per", "night", "morning", "evening", "afternoon", "bedtime", "noon", "nightly"}
           | {"po", "oral", "orally", "iv", "im", "sc", "sq", "topical", "inhaled", "eye", "eyes", "ear", "nasal", "mouth", "apply", "intravenous", "intramuscular", "subcutaneous"}
           | {"after", "before", "with", "food", "meal", "meals", "empty", "stomach", "eating", "breakfast", "lunch", "dinner", "water"}
           | {"the", "a", "an", "and", "or", "of", "to", "for", "by", "at", "in", "on", "from", "is", "are", "was", "were", "be", "been", "it", "its", "this", "that", "then", "also", "plus",
              "please", "patient", "pt", "take", "takes", "taking", "took", "give", "given", "use", "using", "dose", "doses", "dosage", "total", "next", "till", "until", "x", "as", "needed",
              "required", "when", "if", "only", "same", "before", "again", "now", "today", "tomorrow", "he", "she", "they", "his", "her", "their", "has", "have", "had", "will", "should",
              "must", "may", "can", "advised", "advise", "prescribed", "prescription", "medication", "medicine", "medicines", "tablet", "continue", "regular", "regularly", "half",
              "active", "current", "completed", "inactive"}
           | {"maybe", "perhaps", "possibly", "probably", "likely", "approximately", "about", "around", "roughly", "think", "sure", "unsure", "uncertain", "unclear", "might", "seems", "seem"}
           | {"previously", "formerly", "history", "past", "ongoing", "long", "term", "lifelong", "indefinitely", "follow", "review", "further", "notice", "directed", "other", "alternate"})
NUMWORDS = set("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy "
               "eighty ninety hundred thousand point oh".split())
NONNAME |= NUMWORDS
NONNAME |= {"slash", "point", "over", "with", "after", "before", "food", "meal", "meals", "empty", "stomach", "b/f", "a/f", "w/f", "for", "the", "and", "then", "from", "into", "by"}

QTY_FORM_RX = re.compile(r"\s+\d+(?:\.\d+)?\s*(?:tabs?|tablets?|caps?|capsules?)(?![a-z])", re.I)
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'’]*(?:[-/+][A-Za-z0-9]+)*")
UNIT_MASS = r"(?:milligrams?|micrograms?|mcg|mg|µg|ug|grams?|gm|g|iu|international units?|%)"
STRENGTH_RX = re.compile(r"(?P<n1>%s)(?:\s*/\s*(?P<n2>%s))?\s*(?P<u>%s)(?![A-Za-z])" % (NUM, NUM, UNIT_MASS), re.I)
CONC_RX = re.compile(r"\s*/\s*(?P<d>\d+(?:\.\d+)?)\s*ml\b", re.I)
UNIT_NORM = {"mg": "mg", "milligram": "mg", "milligrams": "mg", "mcg": "mcg", "ug": "mcg", "µg": "mcg", "microgram": "mcg", "micrograms": "mcg", "g": "g", "gm": "g", "gram": "g",
             "grams": "g", "iu": "IU", "international unit": "IU", "international units": "IU", "%": "%"}
DOSE_RX = re.compile(r"(?:(?P<half>\bhalf(?: an?)?\b)|(?P<frac>\b1\s*/\s*2\b)|(?P<n>%s))\s*(?P<u>tabs?|tablets?|caps?|capsules?|drops?|puffs?|units?|ml|millilit(?:er|re)s?|applications?)\b(?!\s*/)" % NUM, re.I)
DOSE_UNIT = {"tab": "tab", "tabs": "tab", "tablet": "tab", "tablets": "tab", "cap": "cap", "caps": "cap", "capsule": "cap", "capsules": "cap", "drop": "drop", "drops": "drop",
             "puff": "puff", "puffs": "puff", "unit": "unit", "units": "unit", "ml": "ml", "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml",
             "application": "application", "applications": "application"}
DASH_RX = re.compile(r"(?<![\d.])(?P<a>[0-3])\s*[-–]\s*(?P<b>[0-3])\s*[-–]\s*(?P<c>[0-3])(?:\s*[-–]\s*(?P<d>[0-3]))?(?![\d.])")
ABBR_FREQ_RX = re.compile(r"\b(?P<k>OD|QD|BD|BID|TDS|TID|QDS|QID|HS|NOCTE|MANE|SOS|PRN|STAT)\b", re.I)
TIMES_RX = re.compile(r"\b(?:(?P<once>once)|(?P<twice>twice)|(?P<n>%s)\s*times)\s*(?:a|per|each|every)?\s*(?:day|daily)?\b" % NUM, re.I)
DAILY_RX = re.compile(r"\b(?:daily|every day|once daily|each day)\b", re.I)
NIGHT_RX = re.compile(r"\b(?:at (?:bed ?time|night)|nightly|every night)\b", re.I)
MORNING_RX = re.compile(r"\b(?:in the morning|every morning|morning)\b", re.I)
HOURS_RX = re.compile(r"\b(?:every\s+(?P<n>%s)\s*hours?|q\s*(?P<q>\d+)\s*h)\b" % NUM, re.I)
UNSUPPORTED_FREQ_RX = re.compile(r"\b(?:weekly|once a week|every week|monthly|fortnightly|alternate days?|every other day|as directed|as advised|taper(?:ing)?|titrat\w+)\b", re.I)
DURATION_RX = re.compile(r"(?:\bfor\b|\bx|×|\bover\b|\bthe next\b|\bnext\b)\s*(?P<n>%s)\s*(?P<u>days?|d\b|weeks?|wks?|months?|mos?)\b" % NUM, re.I)
DURATION_BARE_RX = re.compile(r"(?P<n>%s)\s*(?P<u>days?|weeks?|months?)\b" % NUM, re.I)
ONGOING_RX = re.compile(r"\b(?:ongoing|long[- ]term|lifelong|indefinitely|until further notice)\b", re.I)
UNSUPPORTED_DURATION_RX = re.compile(r"\b(?:till|until)\s+(?:the\s+)?(?:follow[- ]?up|review|next visit|finished|scan)\b", re.I)
FOOD = [("after_food", re.compile(r"\bafter\s+(?:food|meals?|eating|breakfast|lunch|dinner)\b|\bA/F\b|\bp\.c\b", re.I)),
        ("before_food", re.compile(r"\bbefore\s+(?:food|meals?|eating|breakfast|lunch|dinner)\b|\bB/F\b|\ba\.c\b", re.I)),
        ("with_food", re.compile(r"\bwith\s+(?:food|meals?)\b|\bW/F\b", re.I)),
        ("empty_stomach", re.compile(r"\bempty\s+stomach\b|\bE/S\b", re.I))]
ROUTE = [("oral", re.compile(r"\b(?:PO|per os)\b|\b(?:orally|oral|by mouth)\b", re.I), True), ("iv", re.compile(r"\bIV\b|\bintravenous(?:ly)?\b", re.I), False),
         ("im", re.compile(r"\bIM\b|\bintramuscular(?:ly)?\b", re.I), False), ("sc", re.compile(r"\b(?:SC|SQ)\b|\bsubcut\w*\b", re.I), False),
         ("topical", re.compile(r"\btopical(?:ly)?\b|\bapply\b", re.I), False), ("inhaled", re.compile(r"\binhal\w+\b", re.I), False),
         ("ophthalmic", re.compile(r"\bophthalmic\b|\beyes?\b", re.I), False), ("otic", re.compile(r"\botic\b|\bear\b", re.I), False), ("nasal", re.compile(r"\bnasal(?:ly)?\b", re.I), False)]
ABBR_UPPER = {"PO", "IV", "IM", "SC", "SQ"}


@dataclass
class FieldValue:
    field: str
    raw: str
    start: int                 # character span in the unit text
    end: int
    value: object              # identity: the written name; strength: (tuple of numbers, unit); others: schema objects / strings
    locator: Locator | None
    confidence: float | None
    flags: list = field(default_factory=list)


@dataclass
class Unresolved:
    field: str | None
    reason: str
    raw: str | None
    start: int | None
    end: int | None
    locator: Locator | None
    candidates: list = field(default_factory=list)


@dataclass
class Statement:
    unit_id: str
    unit_index: int
    text: str                  # the statement window of the unit text
    start: int
    end: int
    fields: dict
    unresolved: list
    status_cue: Status | None
    flags: list
    hedged: bool = False
    negated: bool = False
    excluded_reason: str | None = None


@dataclass
class ExtractionConfig:
    clear_threshold: float = 0.85       # recognition confidence at or above this is CLEAR evidence
    low_threshold: float = 0.60         # below this a field is flagged low_confidence and counted as unresolved at event level
    min_unit_confidence: float = 0.0
    supported_languages: tuple = ("en",)
    min_language_probability: float = 0.6
    known_name: object = None           # optional callable(word) -> bool from a lexicon: a known medication name anchors a statement without a form word or strength


def _tokens(text):
    return [(m.group(), m.start(), m.end()) for m in WORD_RE.finditer(text)]


def _is_name(tok):
    w = tok.lower().strip("'’")
    return len(w) >= 3 and w[0].isalpha() and w not in NONNAME and not re.fullmatch(r"[a-z]+\d+", w) or (len(w) >= 3 and w not in NONNAME and w[0].isalpha())


def _quantity_before(text, toks, k):
    """Is token k (a form word) the unit of a quantity ("1 tab", "two tablets") rather than the start of a drug name?"""
    m = re.search(r"([A-Za-z0-9.]+)\s*$", text[:toks[k][1]])
    return bool(m) and (m.group(1).replace(".", "", 1).isdigit() or m.group(1).lower() in NUMWORDS)


def _boundary_between(text, a, b):
    """Is there sentence punctuation in text[a:b] (a dot after an abbreviation does not count)?"""
    for i in range(a, b):
        ch = text[i]
        if ch in ";!?":
            return True
        if ch == ".":
            before = re.search(r"([A-Za-z/]+)$", text[:i])
            if not before or before.group(1).lower() not in ABBREV:
                return True
    return False


def _heads(text, toks, known=None):
    """Indexes (into toks) of the first token of each medication name run, found without any lexicon."""
    heads = []
    for i, (w, s, e) in enumerate(toks):
        lw = w.lower()
        anchored = False
        if i > 0:
            pw = toks[i - 1][0].lower().strip(".")
            if pw in FORMS and not _boundary_between(text, toks[i - 1][2], s) and "," not in text[toks[i - 1][2]:s] and not _quantity_before(text, toks, i - 1) or (pw in {c for c in ("start", "stop", "continue", "hold", "resume", "restart", "increase", "decrease", "discontinue", "stopped", "started", "continued", "held", "new", "cont", "change", "changed", "switch", "withhold", "pause", "suspend", "begin", "cease", "reduce", "adjust")} and not _boundary_between(text, toks[i - 1][2], s)):
                anchored = True
        if not anchored and known is not None and _is_name(w) and known(w):
            anchored = True
        if not anchored and _is_name(w) and QTY_FORM_RX.match(text, e):         # "Zentora 1 tab OD": name, a count, a form word
            anchored = True
        if not anchored:
            j = e
            while j < len(text) and text[j] in " ,":
                j += 1
            if STRENGTH_RX.match(text, j):
                anchored = True
        if not anchored and i > 0 and toks[i - 1][0].lower() in TAKE_WORDS and not _boundary_between(text, toks[i - 1][2], s):
            back = [x[0].lower() for x in toks[max(0, i - 5):i - 1]]      # "do not take X", "not on X", "no longer taking X": a negated medication without strength or form
            if any(x in NEGATION or x == "longer" for x in back):
                anchored = True
        if anchored and _is_name(w) and (not heads or heads[-1][1] < i):
            end = i
            while end + 1 < len(toks) and end - i < 2 and _is_name(toks[end + 1][0]) and text[toks[end][2]:toks[end + 1][1]] == " " and not STRENGTH_RX.match(text, toks[end + 1][1]):
                end += 1
            heads.append((i, end))
    # merge overlapping
    out = []
    for h in heads:
        if out and h[0] <= out[-1][1]:
            continue
        out.append(h)
    return out


def _lead_start(text, toks, head_i, prev_end_char):
    """Start of the cue / form / negation words immediately before a head (at most 4 tokens, not crossing the previous window)."""
    k = head_i
    while k > 0 and head_i - k < 6:
        w, s, e = toks[k - 1]
        lw = w.lower().strip(".")
        if e <= prev_end_char or _boundary_between(text, e, toks[k][1]):
            break
        if lw in FORMS or lw in NEGATION or lw in ALLERGY or any(rx.fullmatch(lw) for _, rx in CUE_RX) or lw in LEAD_WORDS:
            k -= 1
        else:
            break
    return toks[k][1]


def _value(text):
    v, flags = value_of(text)
    return v, flags


def extract_statements(unit: TextUnit, cfg: ExtractionConfig | None = None) -> list:
    cfg = cfg or ExtractionConfig()
    text = unit.text
    toks = _tokens(text)
    heads = _heads(text, toks, cfg.known_name)
    if not heads:
        return []
    starts, prev_ends, prev_end = [], [], 0
    for hi, (a, b) in enumerate(heads):
        lead = _lead_start(text, toks, a, prev_end)
        starts.append(lead)
        prev_ends.append(prev_end)
        prev_end = toks[b][2]
    ends = starts[1:] + [len(text)]
    out = []
    for (a, b), ws, we, pe in zip(heads, starts, ends, prev_ends):
        out.append(_statement(unit, cfg, text, toks, a, b, ws, we, pe))
    return out


def _statement(unit, cfg, text, toks, a, b, ws, we, prev_end):
    win = text[ws:we]
    name_start, name_end = toks[a][1], toks[b][2]
    name = text[name_start:name_end]
    flags: list = []
    unresolved: list = []
    fields: dict = {}
    taken: list = []                       # spans explained by a field, cue, form or negation (for the residual check)

    def loc(s, e):
        return locate_span(unit, s, e)

    def add_field(f, raw, s, e, value, extra=()):
        locator, conf, lflag = loc(s, e)
        fl = list(extra) + ([lflag] if lflag else [])
        if conf is not None and conf < cfg.low_threshold:
            fl.append("low_confidence")
        fields[f] = FieldValue(f, raw, s, e, value, locator, conf, fl)
        taken.append((s, e))

    def add_unresolved(f, reason, raw, s, e, candidates=()):
        locator = loc(s, e)[0] if s is not None else None
        unresolved.append(Unresolved(f, reason, raw, s, e, locator, list(candidates)))
        if s is not None:
            taken.append((s, e))

    def matches(rx, group=None):
        return [(m, ws + m.start(), ws + m.end()) for m in rx.finditer(win)]

    # ---- identity
    add_field("identity", name, name_start, name_end, name)
    # ---- form
    forms = []
    for w, s, e in toks:
        if ws <= s < we and w.lower().strip(".") in FORMS and s < name_start + 1:
            forms.append((FORMS[w.lower().strip(".")], s, e))
        elif ws <= s < we and w.lower() in FORMS and w.lower() not in ("drop", "drops", "tab", "cap") and s >= name_end:
            forms.append((FORMS[w.lower()], s, e))
    for w, s, e in toks:
        if ws <= s < we and w.lower() in ("drops", "drop", "cream", "ointment", "oint", "inhaler", "syrup", "sachet", "gel", "lotion") and s >= name_end:
            forms.append((FORMS[w.lower()], s, e))
    kinds = sorted({k for k, _, _ in forms})
    if len(kinds) == 1:
        add_field("formulation", text[forms[0][1]:forms[0][2]], forms[0][1], forms[0][2], kinds[0])
    elif len(kinds) > 1:
        add_unresolved("formulation", "conflicting_values", None, forms[0][1], forms[-1][2], kinds)
    # ---- strength
    sm = []
    for m, s, e in matches(STRENGTH_RX):
        v1, f1 = _value(m.group("n1"))
        v2, f2 = _value(m.group("n2")) if m.group("n2") else (None, [])
        su = UNIT_NORM.get(re.sub(r"\s+", " ", m.group("u").lower()))
        conc = CONC_RX.match(win, m.end())
        if v1 is None or (m.group("n2") and v2 is None) or su is None:
            add_unresolved("strength", "unreadable_number", m.group(0), s, e)
            continue
        if conc:
            d = float(conc.group("d"))
            if su != "mg" or d not in (1.0, 5.0):
                add_unresolved("strength", "unsupported_concentration", win[m.start():conc.end()], s, ws + conc.end())
                continue
            su, e = "mg/ml" if d == 1.0 else "mg/5ml", ws + conc.end()
        nums = (v1,) if v2 is None else (v1, v2)
        sm.append((nums, su, s, e, f1 + f2, text[s:e]))
    distinct = {(n, u) for n, u, *_ in sm}
    if len(distinct) == 1:
        n, u, s, e, fl, raw = sm[0]
        add_field("strength", raw, s, e, (n, u), fl)
    elif len(distinct) > 1:
        add_unresolved("strength", "conflicting_values", None, sm[0][2], sm[-1][3], [r for *_, r in sm])
    # ---- dose quantity
    dq = []
    for m, s, e in matches(DOSE_RX):
        if m.group("half") or m.group("frac"):
            val = 0.5
        else:
            val, fl = _value(m.group("n"))
        u = DOSE_UNIT.get(m.group("u").lower())
        if val is None or u is None:
            add_unresolved("dose_quantity", "unreadable_number", m.group(0), s, e)
            continue
        if any(s < se and e > ss for ss, se in [(x[2], x[3]) for x in sm]):
            continue
        dq.append(((val, u), s, e, text[s:e]))
    if len({d[0] for d in dq}) == 1:
        (val, u), s, e, raw = dq[0]
        add_field("dose_quantity", raw, s, e, Quantity(val, u))
    elif len({d[0] for d in dq}) > 1:
        add_unresolved("dose_quantity", "conflicting_values", None, dq[0][1], dq[-1][2], [d[3] for d in dq])
    # ---- frequency
    fq = []   # (key, Frequency, span, raw)
    for m, s, e in matches(DASH_RX):
        digits = [int(m.group(g)) for g in "abcd" if m.group(g) is not None]
        names = ["morning", "afternoon", "night"] if len(digits) == 3 else ["morning", "afternoon", "evening", "night"]
        slots = [n for n, d in zip(names, digits) if d]
        raw = "-".join(str(d) for d in digits)
        fq.append((raw, Frequency(raw, slots=slots or None, times_per_day=sum(digits) or None), s, e, text[s:e]))
    for m, s, e in matches(ABBR_FREQ_RX):
        k = m.group("k").upper()
        if k in ("OD", "QD") and (any(f == "drops" for f in kinds) or re.search(r"\beyes?\b|\bophthalmic\b|\bocular\b", win, re.I)):
            add_unresolved("frequency", "ambiguous_abbreviation", m.group(0), s, e, ["once daily", "right eye (oculus dexter)"])
            flags.append("ambiguous_OD")
            continue
        table = {"OD": Frequency("OD", times_per_day=1), "QD": Frequency("OD", times_per_day=1), "BD": Frequency("BD", times_per_day=2), "BID": Frequency("BD", times_per_day=2),
                 "TDS": Frequency("TDS", times_per_day=3), "TID": Frequency("TDS", times_per_day=3), "QDS": Frequency("QID", times_per_day=4), "QID": Frequency("QID", times_per_day=4),
                 "HS": Frequency("HS", slots=["night"], times_per_day=1), "NOCTE": Frequency("HS", slots=["night"], times_per_day=1),
                 "MANE": Frequency("mane", slots=["morning"], times_per_day=1), "SOS": Frequency("PRN", prn=True), "PRN": Frequency("PRN", prn=True), "STAT": Frequency("STAT", stat=True)}
        fr = table[k]
        fq.append((fr.raw_notation, fr, s, e, text[s:e]))
    for m, s, e in matches(TIMES_RX):
        if m.group("once"):
            n = 1.0
        elif m.group("twice"):
            n = 2.0
        else:
            n, _ = _value(m.group("n"))
        if n is None or n < 1 or n != int(n):
            add_unresolved("frequency", "unreadable_number", m.group(0), s, e)
            continue
        names = {1: "OD", 2: "BD", 3: "TDS", 4: "QID"}
        n = int(n)
        raw = names.get(n, "%dx/day" % n)
        fq.append((raw, Frequency(raw, times_per_day=n), s, e, text[s:e]))
    if not any(x[1].times_per_day == 1 and x[0] == "OD" for x in fq):
        for m, s, e in matches(DAILY_RX):
            if not any(s < fe and e > fs for _, _, fs, fe, _ in fq):
                fq.append(("OD", Frequency("OD", times_per_day=1), s, e, text[s:e]))
    for m, s, e in matches(NIGHT_RX):
        fq.append(("HS", Frequency("HS", slots=["night"], times_per_day=1), s, e, text[s:e]))
    for m, s, e in matches(HOURS_RX):
        n, _ = _value(m.group("n") or m.group("q"))
        if n and n > 0:
            tpd = int(24 / n) if 24 % n == 0 else None
            fq.append(("q%dh" % n, Frequency("q%dh" % n, times_per_day=tpd, interval_hours=int(n)), s, e, text[s:e]))
    keyed = {}
    for raw, fr, s, e, rawtext in fq:
        keyed.setdefault((fr.raw_notation, fr.times_per_day, tuple(fr.slots or ()), fr.prn, fr.stat), []).append((fr, s, e, rawtext))
    unsupported_freq = list(matches(UNSUPPORTED_FREQ_RX))
    if keyed and unsupported_freq:       # "once weekly" must not be stated as once a day: an unsupported schedule word in the statement withdraws every frequency reading
        add_unresolved("frequency", "unsupported_frequency_with_other_reading", None, min(x[2] for x in fq), max(x[3] for x in fq), [x[4] for x in fq])
        keyed = {}
    if len(keyed) == 1:
        (fr, s, e, rawtext) = next(iter(keyed.values()))[0]
        s2, e2 = min(x[1] for x in next(iter(keyed.values()))), max(x[2] for x in next(iter(keyed.values())))
        add_field("frequency", rawtext, s, e, fr)
        for items in keyed.values():
            for _, s3, e3, _ in items:
                taken.append((s3, e3))
    elif len(keyed) > 1:
        add_unresolved("frequency", "conflicting_values", None, min(x[2] for x in fq), max(x[3] for x in fq), [x[4] for x in fq])
    for m, s, e in unsupported_freq:
        add_unresolved("frequency", "unsupported_frequency", m.group(0), s, e)
    # ---- duration
    dr = []
    for m, s, e in matches(DURATION_RX):
        n, _ = _value(m.group("n"))
        dr.append((n, m.group("u"), s, e))
    if not dr:
        for m, s, e in matches(DURATION_BARE_RX):
            if not any(s < fe and e > fs for _, _, fs, fe, _ in fq):
                n, _ = _value(m.group("n"))
                dr.append((n, m.group("u"), s, e))
    dvals = set()
    for n, u, s, e in dr:
        du = "day" if u.lower().startswith("d") else "week" if u.lower().startswith("w") else "month"
        dvals.add((n, du))
    if dr and None in {n for n, *_ in dr}:
        add_unresolved("duration", "unreadable_number", text[dr[0][2]:dr[0][3]], dr[0][2], dr[0][3])
    elif len(dvals) == 1:
        (n, du) = next(iter(dvals))
        add_field("duration", text[dr[0][2]:dr[0][3]], dr[0][2], dr[0][3], Duration(value=n, unit=du))
    elif len(dvals) > 1:
        add_unresolved("duration", "conflicting_values", None, dr[0][2], dr[-1][3], [text[s:e] for _, _, s, e in dr])
    for m, s, e in matches(ONGOING_RX):
        if "duration" in fields or dvals:
            add_unresolved("duration", "conflicting_values", m.group(0), s, e)
        else:
            add_field("duration", m.group(0), s, e, Duration(ongoing=True))
    for m, s, e in matches(UNSUPPORTED_DURATION_RX):
        add_unresolved("duration", "unsupported_duration", m.group(0), s, e)
    # ---- food timing
    fd = [(k, s, e) for k, rx in FOOD for m, s, e in matches(rx)]
    if len({k for k, _, _ in fd}) == 1:
        add_field("food_timing", text[fd[0][1]:fd[0][2]], fd[0][1], fd[0][2], fd[0][0])
        for _, s, e in fd:
            taken.append((s, e))
    elif len({k for k, _, _ in fd}) > 1:
        add_unresolved("food_timing", "conflicting_values", None, fd[0][1], fd[-1][2], sorted({k for k, _, _ in fd}))
    # ---- route
    rt = []
    for k, rx, upper in ROUTE:
        for m, s, e in matches(rx):
            if m.group(0).upper() in ABBR_UPPER and m.group(0) != m.group(0).upper():
                continue
            rt.append((k, s, e))
    if len({k for k, _, _ in rt}) == 1:
        add_field("route", text[rt[0][1]:rt[0][2]], rt[0][1], rt[0][2], rt[0][0])
        for _, s, e in rt:
            taken.append((s, e))
    elif len({k for k, _, _ in rt}) > 1:
        add_unresolved("route", "conflicting_values", None, rt[0][1], rt[-1][2], sorted({k for k, _, _ in rt}))
    # ---- status cue, negation, hedging
    cues = []
    cue_win = re.sub(r"\bno change\b", lambda m: "continue" if False else m.group(0), win, flags=re.I)
    for st, rx in CUE_RX:
        for m, s, e in matches(rx):
            cues.append((st, s, e, m.group(0)))
            taken.append((s, e))
    kinds_cue = {st for st, *_ in cues}
    status_cue = None
    lead_words = [w.lower() for w, s, e in toks if ws <= s < name_start]
    negated_cue = False
    for st, s, e, raw in cues:
        before = [w.lower() for w, s2, e2 in toks if ws <= s2 < s][-3:]
        if any(x in NEGATION for x in before):
            negated_cue = True
    if len(kinds_cue) == 1 and not negated_cue:
        status_cue = next(iter(kinds_cue))
    elif len(kinds_cue) > 1:
        flags.append("conflicting_cues")
        add_unresolved("status", "conflicting_cues", None, cues[0][1], cues[-1][2], sorted(k.value for k in kinds_cue))
    elif negated_cue:
        flags.append("negated_cue")
        add_unresolved("status", "negated_cue", cues[0][3], cues[0][1], cues[0][2])
    if status_cue is not None:
        cs = next(c for c in cues if c[0] == status_cue)
        locator, conf, lflag = loc(cs[1], cs[2])
        fields["status"] = FieldValue("status", cs[3], cs[1], cs[2], status_cue, locator, conf, ["low_confidence"] if conf is not None and conf < cfg.low_threshold else [])
    # negation / allergy / prohibition before the name
    pre = [(w.lower(), s, e) for w, s, e in toks if ws <= s < name_start]
    full_pre = [(w.lower(), s, e) for w, s, e in toks if prev_end <= s < name_start][-5:]
    neg = [(w, s, e) for w, s, e in full_pre if w in NEGATION and not _boundary_between(text, e, name_start)]
    allergy = [(w, s, e) for w, s, e in full_pre if w in ALLERGY and not _boundary_between(text, e, name_start)]
    excluded = None
    negated = False
    if allergy:
        excluded = "allergy_or_intolerance"
    elif neg and not negated_cue:
        words = {w for w, _, _ in neg}
        negated, excluded = True, "negated"
        if "longer" in [w for w, _, _ in full_pre]:
            flags.append("possible_discontinuation")
        seq = [w for w, _, _ in full_pre]
        if words & PROHIBITION or any(x in ("do", "does", "should", "must", "shall") and y == "not" for x, y in zip(seq, seq[1:])):
            flags.append("prohibition_or_stop_ambiguous")
    hedged = bool(HEDGE_RX.search(win))
    if hedged:
        flags.append("hedged")
    # residual words nobody explained
    residual = []
    cut = ws
    for w, s, e in toks:                       # words before the statement start count too, back to the last sentence boundary
        if prev_end <= s < ws and not _boundary_between(text, e, ws):
            cut = min(cut, s)
    for w, s, e in toks:
        if not (cut <= s < we):
            continue
        lw = w.lower().strip("'’")
        if lw in NONNAME or s >= name_start and e <= name_end or any(ts <= s and e <= te for ts, te in taken) or len(lw) < 3:
            continue
        residual.append(w)
    if residual:
        flags.append("unparsed_residual:" + ",".join(residual[:6]))
    lead = len(win) - len(win.lstrip())
    stripped = win.strip()
    return Statement(unit.unit_id, unit.index, stripped, ws + lead, ws + lead + len(stripped), fields, unresolved, status_cue, flags, hedged, negated or bool(allergy), excluded)


def extract_forced(unit: TextUnit, name_start: int, name_end: int, cfg: ExtractionConfig | None = None):
    """A statement for text whose medication name is already known by position (a history row's drug cell). The whole unit text is the window."""
    cfg = cfg or ExtractionConfig()
    text = unit.text
    toks = _tokens(text)
    idx = [i for i, (w, s, e) in enumerate(toks) if name_start <= s and e <= name_end and w.lower().strip(".") not in FORMS and _is_name(w)]
    if not idx:
        return None
    return _statement(unit, cfg, text, toks, idx[0], idx[-1], 0, len(text), 0)

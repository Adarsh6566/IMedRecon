"""Pure metric functions (no engines, no I/O). Each is small enough to verify by hand; tests/test_benchmark_metrics.py does exactly that."""
from __future__ import annotations

import re
from collections import Counter

from imedrecon.ingest.numbers import NUMBER_RX, value_of

# ------------------------------------------------------------------ edit distance, CER, WER


def edit_distance(a, b) -> int:
    """Levenshtein distance between two sequences (insert, delete, substitute; unit costs)."""
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def collapse(text: str) -> str:
    return " ".join(text.split())


def cer_counts(ref: str, hyp: str, casefold: bool = False):
    """(edits, reference length) over characters after whitespace collapsing (optionally case-insensitive)."""
    r, h = collapse(ref), collapse(hyp)
    if casefold:
        r, h = r.lower(), h.lower()
    return edit_distance(r, h), len(r)


def wer_counts(ref_tokens: list, hyp_tokens: list):
    return edit_distance(ref_tokens, hyp_tokens), len(ref_tokens)


def micro(counts: list):
    """Micro-average of (edits, length) pairs -> rate or None when there is no reference."""
    e = sum(c[0] for c in counts)
    n = sum(c[1] for c in counts)
    return None if n == 0 else e / n


def align(ref: list, hyp: list) -> list:
    """Word alignment by edit distance. Returns, for each hypothesis token, 'match', 'sub' or 'ins' (a hypothesis token matching nothing in the reference)."""
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
    out = [None] * m
    i, j = n, m
    while j > 0:
        if i > 0 and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            out[j - 1] = "match" if ref[i - 1] == hyp[j - 1] else "sub"
            i, j = i - 1, j - 1
        elif d[i][j] == d[i][j - 1] + 1:
            out[j - 1] = "ins"
            j -= 1
        else:
            i -= 1
    return out


# ------------------------------------------------------------------ digits, names, numbers with units

DIGITS_RX = re.compile(r"\d+(?:[.,]\d+)?")


def digit_sequences(text: str) -> list:
    return [m.group().replace(",", ".") for m in DIGITS_RX.finditer(text)]


def digit_match(gold_text: str, hyp_text: str):
    """(matched, total): gold digit sequences found, as whole sequences, in the hypothesis (multiset match, so each hypothesis sequence is used once)."""
    g, h = Counter(digit_sequences(gold_text)), Counter(digit_sequences(hyp_text))
    matched = sum(min(c, h[k]) for k, c in g.items())
    return matched, sum(g.values())


def name_outcome(surface: str | None, hyp_text: str) -> str | None:
    """'exact' if the medication name appears (case-insensitive, as a token), 'near' if a token is within one edit, else 'miss'; None if the gold name is unknown."""
    if not surface:
        return None
    s = surface.lower()
    toks = [t.lower() for t in re.findall(r"[A-Za-z][A-Za-z0-9'-]*", hyp_text)]
    if s in toks or re.search(r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(s), hyp_text.lower()):
        return "exact"
    if any(abs(len(t) - len(s)) <= 1 and edit_distance(t, s) <= 1 for t in toks):
        return "near"
    return "miss"


UNIT_WORDS = {"milligram": "mg", "milligrams": "mg", "mg": "mg", "microgram": "mcg", "micrograms": "mcg", "mcg": "mcg", "gram": "g", "grams": "g", "g": "g", "ml": "ml",
              "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml", "unit": "units", "units": "units", "iu": "iu"}
_NUM_PHRASE = re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % NUMBER_RX, re.I)


def normalize_spoken(text: str) -> list:
    """Tokens of a dictation line in a form that both a spoken reference ('five hundred milligram') and a written hypothesis ('500 mg') reach: lower case, punctuation removed,
    number-word runs replaced by digits (via the ingestion layer's own number reader), unit words unified."""
    t = text.lower().replace("%", " percent ")

    def num(m):
        v, _ = value_of(m.group())
        return " %g " % v if v is not None else m.group()
    t = _NUM_PHRASE.sub(num, t)
    t = re.sub(r"[^a-z0-9.\s/-]", " ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)
    return [UNIT_WORDS.get(w, w) for w in t.split()]


def number_unit_pairs(tokens: list) -> list:
    """(number, unit) pairs (adjacent tokens, unit from the unit list) - what a dose or strength says."""
    out = []
    for a, b in zip(tokens, tokens[1:]):
        if re.fullmatch(r"\d+(?:\.\d+)?", a) and b in set(UNIT_WORDS.values()):
            out.append((a, b))
    return out


def pair_match(gold_tokens: list, hyp_tokens: list):
    g, h = Counter(number_unit_pairs(gold_tokens)), Counter(number_unit_pairs(hyp_tokens))
    return sum(min(c, h[k]) for k, c in g.items()), sum(g.values())


# ------------------------------------------------------------------ calibration


def ece(confidences: list, correct: list, bins: int = 10):
    """Expected calibration error and the reliability table [(lo, hi, n, mean confidence, accuracy)]. None if there are no observations."""
    if not confidences:
        return None, []
    rows, total, err = [], len(confidences), 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, c in enumerate(confidences) if (lo <= c < hi) or (b == bins - 1 and c == 1.0)]
        if not idx:
            continue
        conf = sum(confidences[i] for i in idx) / len(idx)
        acc = sum(1 for i in idx if correct[i]) / len(idx)
        rows.append((lo, hi, len(idx), round(conf, 4), round(acc, 4)))
        err += len(idx) / total * abs(conf - acc)
    return err, rows


# ------------------------------------------------------------------ geometry and time


def iou(a: list, b: list) -> float:
    """Intersection over union of two [x, y, w, h] boxes."""
    ax1, ay1, ax2, ay2 = a[0], a[1], a[0] + a[2], a[1] + a[3]
    bx1, by1, bx2, by2 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0, min(ax2, bx2) - max(ax1, bx1)), max(0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def center(b: list):
    return b[0] + b[2] / 2.0, b[1] + b[3] / 2.0


def inside(pt, box: list, pad: float = 0.0) -> bool:
    return box[0] - pad <= pt[0] <= box[0] + box[2] + pad and box[1] - pad <= pt[1] <= box[1] + box[3] + pad


def median(xs: list):
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def rate(num: int, den: int):
    return None if den == 0 else num / den


def prf(tp: int, fp: int, fn: int) -> dict:
    p, r = rate(tp, tp + fp), rate(tp, tp + fn)
    f1 = rate(2 * tp, 2 * tp + fp + fn)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": f1}

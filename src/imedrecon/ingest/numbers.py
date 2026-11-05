"""Spoken and written number words -> numbers, for dictation. English only. Returns None instead of guessing."""
from __future__ import annotations

import re

ONES = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
WORDS = set(ONES) | set(TENS) | {"hundred", "thousand", "point", "and", "half", "a"}
# a number-word run must start with one of these (not "and", "point", "a")
START = (set(ONES) - {"oh"}) | set(TENS) | {"hundred", "thousand", "point", "half"}
NUMBER_RX = (r"(?:\d+(?:\.\d+)?|(?:(?:%s)\b(?:[ -]+(?:and[ -]+)?)?)+)" % "|".join(sorted((set(ONES) - {"oh"}) | set(TENS) | {"hundred", "thousand", "point"}, key=len, reverse=True)))


def value_of(text: str):
    """(value, flags) for a digit string or a run of number words; (None, flags) if it cannot be read unambiguously."""
    t = text.strip().lower().replace(",", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        return float(t), []
    words = [w for w in re.split(r"[ -]+", t) if w and w != "and"]
    if not words or any(w not in WORDS for w in words):
        return None, ["unreadable_number"]
    flags = []
    frac = []
    if "point" in words:
        i = words.index("point")
        words, frac = words[:i], words[i + 1:]
        if not frac or any(w not in ONES or ONES[w] > 9 for w in frac):
            return None, ["unreadable_number"]
    if words and words[0] in ONES and 1 <= ONES[words[0]] <= 9 and len(words) >= 2 and words[1] in TENS and "hundred" not in words:
        words = [words[0], "hundred"] + words[1:]            # "one twenty five" -> 125, "two fifty" -> 250
        flags.append("colloquial_number")
    total = cur = 0
    for w in words:
        if w in ONES:
            cur += ONES[w]
        elif w in TENS:
            cur += TENS[w]
        elif w == "hundred":
            cur = (cur or 1) * 100
        elif w == "thousand":
            total += (cur or 1) * 1000
            cur = 0
        else:
            return None, ["unreadable_number"]
    value = float(total + cur)
    if frac:
        value += float("0." + "".join(str(ONES[w]) for w in frac))
    elif "point" in text.lower() and not words:
        pass
    return value, flags

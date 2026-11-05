"""Adapter for structured historical medication records (CSV or JSON rows). Cells keep their column as evidence (`record_id`, `column`).

Dates are read conservatively: ISO and unambiguous formats only. A numeric day/month pair that could be read both ways (06/01/2025) is NOT resolved
(`ambiguous_day_month`); a two-digit year is accepted as 20yy up to 69 and flagged; anything else is reported unreadable and the date stays empty.
"""
from __future__ import annotations

import csv
import datetime
import json
import os
import re

from ..schema import Locator, LocatorKind, Status
from .contract import AdapterError, RecognizedSource, TextUnit, Token, file_sha256

DEFAULT_COLUMNS = ["start", "drug", "strength", "frequency", "duration", "status", "stop"]
SYNONYMS = {"start": ("start", "start_date", "date", "started", "from", "begin", "begin_date", "started_on"),
            "stop": ("stop", "stop_date", "end", "end_date", "stopped", "to", "discontinued_on", "stopped_on"),
            "drug": ("drug", "medication", "medicine", "name", "drug_name", "medication_name"),
            "strength": ("strength", "dose", "dosage"), "frequency": ("frequency", "freq", "schedule", "sig"),
            "duration": ("duration", "days"), "status": ("status", "state")}
STATUS_WORDS = {Status.ACTIVE: ("active", "current", "ongoing", "continuing", "continue", "cont", "cont."), Status.STOPPED: ("stopped", "discontinued", "disc", "disc.", "d/c", "ended", "completed", "stop"),
                Status.HELD: ("held", "hold", "on hold", "paused", "suspended")}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(text: str):
    """(iso date or None, flags)."""
    t = (text or "").strip()
    t = re.sub(r"^(?:stop|stopped|start|started)\s*:\s*", "", t, flags=re.I)
    if not t:
        return None, []
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)), [])
    m = re.fullmatch(r"(\d{1,2})[-/ .]([A-Za-z]{3,9})[-/ .,]*(\d{2}|\d{4})", t) or re.fullmatch(r"([A-Za-z]{3,9})[-/ .]+(\d{1,2})[-/ .,]+(\d{2}|\d{4})", t)
    if m:
        a, b, y = m.groups()
        day, mon = (a, b) if a.isdigit() else (b, a)
        mi = MONTHS.get(mon[:3].lower())
        if mi:
            return _iso(*_year(y, int(day), mi))
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a > 12 and b <= 12:
            return _iso(y, b, a, [])
        if b > 12 and a <= 12:
            return _iso(y, a, b, [])
        if a == b:
            return _iso(y, b, a, [])
        if a <= 12 and b <= 12:
            return None, ["ambiguous_day_month"]
    return None, ["unreadable_date"]


def _year(y, day, mon):
    fl = []
    yi = int(y)
    if len(y) == 2:
        yi, fl = (2000 + yi if yi <= 69 else 1900 + yi), ["two_digit_year"]
    return yi, mon, day, fl


def _iso(y, m, d, flags):
    try:
        return datetime.date(y, m, d).isoformat(), flags
    except ValueError:
        return None, ["unreadable_date"]


def parse_status(text: str):
    t = (text or "").strip().lower()
    if not t:
        return None
    for st, words in STATUS_WORDS.items():
        if t in words:
            return st
    return None


def _record_locator(record_id, column):
    return Locator(kind=LocatorKind.RECORD, record_id=record_id, column=column)


def rows_to_source(rows: list, source_id: str, path: str, sha256: str, columns: list | None = None, engine: str = "structured-record") -> RecognizedSource:
    """`rows`: list of dicts (column -> text) or list of lists (positional, with `columns`). Columns are normalised to start, stop, drug, strength,
    frequency, duration, status; unknown columns are kept in `extras["other"]`."""
    units, notes = [], []
    for i, row in enumerate(rows):
        if isinstance(row, dict):
            cells = {}
            for k, v in row.items():
                cells[_canon_column(k)] = "" if v is None else str(v)
        else:
            cols = columns or DEFAULT_COLUMNS
            cells = {_canon_column(c): ("" if v is None else str(v)) for c, v in zip(cols, row)}
        rid = "%s#%d" % (source_id, i + 1)
        order = [c for c in ("drug", "strength", "frequency", "duration", "status") if cells.get(c, "") != ""]   # dates are kept in extras, not in the parsed text
        text, tokens, spans = "", [], {}
        for c in order:
            if text:
                text += ", "
            spans[c] = (len(text), len(text) + len(cells[c]))
            tokens.append(Token(len(text), len(text) + len(cells[c]), _record_locator(rid, c), None))
            text += cells[c]
        if "drug" not in cells or not cells["drug"].strip():
            notes.append("row %d has no drug cell and is ignored" % (i + 1))
        start, sf = parse_date(cells.get("start", ""))
        stop, tf = parse_date(cells.get("stop", ""))
        units.append(TextUnit(rid, i, text, tokens, None, None, None,
                              {"exact": True, "cells": cells, "spans": spans, "record_id": rid, "start_date": start, "stop_date": stop, "start_flags": sf, "stop_flags": tf,
                               "row_status": parse_status(cells.get("status", "")), "status_text": cells.get("status", "")}))
    return RecognizedSource(source_id, "history", path, sha256, engine, None, units, True, {}, notes)


def _canon_column(name: str) -> str:
    n = str(name).strip().lower().replace(" ", "_")
    for canon, syn in SYNONYMS.items():
        if n == canon or n in syn:
            return canon
    return n


def read_history(path: str, source_id: str, columns: list | None = None, has_header: bool | None = None, encoding: str = "utf-8-sig") -> RecognizedSource:
    """Read a CSV (header row auto-detected unless `has_header` is given; `columns` names headerless columns in order) or a JSON list of objects."""
    if not os.path.exists(path):
        raise AdapterError("history file not found: %s" % path)
    digest = file_sha256(path)
    suffix = os.path.splitext(path)[1].lower()
    if suffix == ".json":
        with open(path, encoding=encoding) as fh:
            data = json.load(fh)
        rows = data.get("records", data) if isinstance(data, dict) else data
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise AdapterError("a JSON history file must hold a list of objects (or {\"records\": [...]})")
        return rows_to_source(rows, source_id, path, digest, engine="structured-json")
    with open(path, newline="", encoding=encoding) as fh:
        raw = [r for r in csv.reader(fh) if any(c.strip() for c in r)]
    if not raw:
        return rows_to_source([], source_id, path, digest, engine="structured-csv")
    header = raw[0]
    if has_header is None:
        has_header = columns is None and sum(_canon_column(c) in SYNONYMS for c in header) >= 2
    if has_header:
        names = [c for c in header]
        return rows_to_source([dict(zip(names, r)) for r in raw[1:]], source_id, path, digest, engine="structured-csv")
    return rows_to_source(raw, source_id, path, digest, columns=columns or DEFAULT_COLUMNS, engine="structured-csv")

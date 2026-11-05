"""Map extracted statements and history rows into the E1 typed schema (`Mention`, `Evidence`, `HistoryInfo`) without adding anything the text does not say.

Conventions for ingested input (README, "Ingestion"):
  * `rendered_text` = `observed_text` = the recognised text of the statement; `intended_text` is the normalised reading, not a claim of truth; no corruption mask.
  * a stated field has one `Evidence` (locator of the recognised tokens, character span in `rendered_text`); a field that is unreadable or conflicting is NOT stated
    and is returned as an unresolved item instead;
  * evidence state is the system's own assessment: exact digital text -> clear; a recognition confidence >= clear_threshold -> clear; an unknown or lower confidence, or
    a hedged statement -> degraded. The mapping never produces `destroyed` (unreadable text is not turned into a field at all).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..schema import (SCORED_FIELDS, UNMAPPED, Evidence, EvidenceState, HistoryInfo, Ingredient, Mention, MentionMeta, SourceType, Status, fmt_value, sha256_text)
from .contract import RecognizedSource, TextUnit, locate_span
from .parse import FORMS, ExtractionConfig, FieldValue, Statement, Unresolved, extract_forced, extract_statements

SOURCE_TYPE = {"document": SourceType.RX_PRINTED, "speech": SourceType.DICTATION, "history": SourceType.HISTORY_RECORD}


class Lexicon:
    """Optional user-supplied name -> generic ids table. Empty by default: without it every identity is UNMAPPED (the surface name is kept as the brand)."""

    def __init__(self, entries: dict | None = None):
        self.entries = {normalize_name(k): list(v) for k, v in (entries or {}).items()}

    @classmethod
    def from_json(cls, path: str) -> "Lexicon":
        with open(path, encoding="utf-8") as fh:
            return cls(json.load(fh))

    def resolve(self, name: str):
        return self.entries.get(normalize_name(name))


def normalize_name(name: str) -> str:
    words = [w for w in re.split(r"[\s.,;:]+", name.lower().strip()) if w and w not in FORMS]
    return " ".join(words)


def identity_key(name: str, lexicon: Lexicon | None) -> str:
    ids = lexicon.resolve(name) if lexicon else None
    return "+".join(sorted(ids)) if ids else "unmapped:" + normalize_name(name)


@dataclass
class MentionBundle:
    mention: Mention
    key: str
    unit_index: int
    source_id: str
    modality: str
    raw: dict
    confidence: dict
    field_flags: dict
    flags: list
    unresolved: list
    hedged: bool = False
    row_status: Status | None = None
    start_date: str | None = None
    stop_date: str | None = None
    date_flags: list = field(default_factory=list)
    low_confidence_fields: set = field(default_factory=set)


def evidence_state(confidence, exact: bool, hedged: bool, cfg: ExtractionConfig) -> EvidenceState:
    if hedged:
        return EvidenceState.DEGRADED
    if exact:
        return EvidenceState.CLEAR
    if confidence is not None and confidence >= cfg.clear_threshold:
        return EvidenceState.CLEAR
    return EvidenceState.DEGRADED


def _intended(fields: dict, status: Status | None) -> str:
    toks = []
    if status:
        toks.append("[%s]" % status.value)
    for f in ("identity", "formulation", "strength", "dose_quantity", "frequency", "food_timing", "route", "duration"):
        if f in fields:
            toks.append(fields[f])
    return " ".join(toks)


def _text_of(f, value):
    if f == "strength":
        nums, unit = value
        return "/".join("%g" % n for n in nums) + " " + unit
    if f == "identity":
        return value
    return fmt_value(f, value)


def build_mention(stmt: Statement, unit: TextUnit, src: RecognizedSource, patient_id: str, encounter_id: str, mention_id: str, source_type: SourceType,
                  cfg: ExtractionConfig, lexicon: Lexicon | None, surface: str, row: dict | None = None) -> MentionBundle:
    unresolved = list(stmt.unresolved)
    exact = bool(unit.extras.get("exact", src.text_exact))
    fields = dict(stmt.fields)
    name = fields["identity"].value
    ids = lexicon.resolve(name) if lexicon else None
    key = identity_key(name, lexicon)
    # ---- strength to ingredients
    strength = fields.get("strength")
    ingredients = [Ingredient(i, None, None) for i in ids] if ids else [Ingredient(UNMAPPED, None, None)]
    if strength is not None:
        nums, unit_s = strength.value
        if len(nums) == len(ingredients):
            ingredients = [Ingredient(ing.generic_id, float(n), unit_s) for ing, n in zip(ingredients, nums)]
        else:
            unresolved.append(Unresolved("strength", "strength_components_do_not_match_identity" if ids else "multi_component_strength_without_identity", strength.raw,
                                         strength.start, strength.end, strength.locator, []))
            del fields["strength"]
    base = stmt.start
    evidence, raw, conf, fflags, low = {}, {}, {}, {}, set()
    for f in SCORED_FIELDS:
        fv = fields.get(f)
        if fv is None:
            continue
        if fv.locator is None:
            unresolved.append(Unresolved(f, "no_locator", fv.raw, fv.start, fv.end, None, []))
            continue
        a, b = fv.start - base, fv.end - base
        if not (0 <= a < b <= len(stmt.text)):
            unresolved.append(Unresolved(f, "span_outside_statement", fv.raw, fv.start, fv.end, fv.locator, []))
            continue
        state = evidence_state(fv.confidence, exact, stmt.hedged, cfg)
        if "low_confidence" in fv.flags:
            low.add(f)
            state = EvidenceState.DEGRADED
        evidence[f] = Evidence(f, src.source_id, source_type, fv.locator, (a, b), state)
        raw[f], conf[f], fflags[f] = fv.raw, fv.confidence, list(fv.flags)
    if "identity" not in evidence:
        raise ValueError("an identity without evidence cannot become a mention")
    status = stmt.status_cue if "status" in evidence else None
    values = {f: _text_of(f, fields[f].value) for f in evidence if f in fields}
    stated_values = dict(values)
    written = normalize_name(name)            # case and form words do not make a different identity; the written form stays in rendered_text
    brand = None
    if not ids or (written != ids[0].lower() or len(ids) > 1):
        brand = written
    m = Mention(
        mention_id=mention_id, patient_id=patient_id, encounter_id=encounter_id, source_id=src.source_id, source_type=source_type, event_id="",
        intended_text=_intended({f: stated_values[f] for f in stated_values}, status), rendered_text=stmt.text, observed_text=stmt.text, media_clean_ref=sha256_text(stmt.text),
        media_observed_ref=sha256_text(stmt.text), corruption_mask=[], brand=brand, ingredients=ingredients if "strength" in evidence else [Ingredient(i.generic_id, None, None) for i in ingredients],
        formulation=fields["formulation"].value if "formulation" in evidence else None, route=fields["route"].value if "route" in evidence else None,
        dose_quantity=fields["dose_quantity"].value if "dose_quantity" in evidence else None, frequency=fields["frequency"].value if "frequency" in evidence else None,
        food_timing=fields["food_timing"].value if "food_timing" in evidence else None, duration=fields["duration"].value if "duration" in evidence else None,
        status=status, stated_date=None, field_state={f: ("stated" if f in evidence else "not_stated") for f in SCORED_FIELDS}, evidence=evidence,
        meta=MentionMeta(line_index=unit.index, language=unit.language or "en", surface=surface), history=None)
    return MentionBundle(m, key, unit.index, src.source_id, src.modality, raw, conf, fflags, list(stmt.flags), unresolved, stmt.hedged, low_confidence_fields=low)


def language_supported(unit: TextUnit, cfg: ExtractionConfig) -> bool:
    if unit.language is None:
        return True
    if unit.language.split("-")[0] not in cfg.supported_languages:
        return False
    return unit.language_probability is None or unit.language_probability >= cfg.min_language_probability


def statements_of(src: RecognizedSource, cfg: ExtractionConfig):
    """(statements per unit, ignored units). Speech and document units only; history rows are handled by `history_statements`."""
    per_unit, ignored = [], []
    for unit in src.units:
        if not language_supported(unit, cfg):
            ignored.append((unit, "unsupported_language:%s" % unit.language))
            continue
        if unit.confidence is not None and unit.confidence < cfg.min_unit_confidence:
            ignored.append((unit, "unit_confidence_below_minimum"))
            continue
        sts = extract_statements(unit, cfg)
        if not sts:
            ignored.append((unit, "no_medication_anchor"))
        per_unit.append((unit, sts))
    return per_unit, ignored


def history_statement(unit: TextUnit, cfg: ExtractionConfig):
    """Statement of one structured history row, or None if the row has no drug cell. The status cell is read through `parse_status`, dates through `parse_date`."""
    spans = unit.extras.get("spans", {})
    if "drug" not in spans:
        return None
    a, b = spans["drug"]
    stmt = extract_forced(unit, a, b, cfg)
    if stmt is None:
        return None
    extras = unit.extras
    status = extras.get("row_status")
    if status is not None and "status" in spans:
        s0, s1 = spans["status"]
        loc, conf, _ = locate_span(unit, s0, s1)
        stmt.fields["status"] = FieldValue("status", unit.text[s0:s1], s0, s1, status, loc, None, [])
        stmt.status_cue = status
    elif extras.get("status_text") and "status" in spans:
        s0, s1 = spans["status"]
        stmt.fields.pop("status", None)
        stmt.status_cue = None
        stmt.unresolved.append(Unresolved("status", "unrecognised_status", extras["status_text"], s0, s1, locate_span(unit, s0, s1)[0], []))
    for key, flags in (("start", extras.get("start_flags")), ("stop", extras.get("stop_flags"))):
        if flags:
            stmt.unresolved.append(Unresolved("date", ",".join(flags), extras["cells"].get(key), None, None, None, []))
    return stmt

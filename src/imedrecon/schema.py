"""Typed clinical event model for IMedRecon-Bench (specification v0.3.6 sections 1-6; evaluation protocol section 2).

Three layers:
  * source layer   - Source, Mention, Evidence, Locator (what a source says, and where, section 1.1, 1.3, 1.4)
  * gold layer     - Event, PairLabel, Encounter, PatientRecord, PilotDataset (the reconciled truth and its labels, sections 2, 5, 6)
  * system layer   - RunOutput, OutputEvent, FieldOutput, Conflict, PairOutput (the output format every evaluated system emits,
                     protocol section 2; defined and validated here, produced by nothing in E1)

Only the standard library is used. `to_jsonable` / `from_jsonable` give a lossless JSON round trip for every dataclass here.
This module contains no clinical knowledge and makes no clinical claim.
"""
from __future__ import annotations

import dataclasses
import enum
import hashlib
import json
import typing
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = "0.3.6-e1"

# ---------------------------------------------------------------- enums


class SourceType(str, enum.Enum):
    RX_HANDWRITTEN = "rx_handwritten"
    RX_PRINTED = "rx_printed"
    DICTATION = "dictation"
    HISTORY_RECORD = "history_record"


class Status(str, enum.Enum):  # specification 2
    STARTED = "started"
    ACTIVE = "active"
    CHANGED = "changed"
    STOPPED = "stopped"
    HELD = "held"
    HISTORICAL = "historical"
    UNKNOWN = "unknown"


class EvidenceState(str, enum.Enum):  # specification 4.1
    CLEAR = "clear"
    DEGRADED = "degraded"
    DESTROYED = "destroyed"
    ABSENT = "absent"


class Relation(str, enum.Enum):  # axis B, specification 5.1
    CONSISTENT = "consistent"
    DUPLICATE = "duplicate"
    TEMPORAL_CHANGE = "temporal_change"
    CONTRADICTION = "contradiction"
    UNRESOLVED = "unresolved"


class Cause(str, enum.Enum):  # construction cause, specification 5.2
    NONE = "none"
    INJECTED_CORRUPTION = "injected_corruption"
    SEEDED_CONTRADICTION = "seeded_contradiction"
    SEEDED_TEMPORAL_CHANGE = "seeded_temporal_change"
    SEEDED_DUPLICATE = "seeded_duplicate"
    SEEDED_AMBIGUITY = "seeded_ambiguity"
    VOLUNTEER_DEVIATION = "volunteer_deviation"  # defined by the specification; not produced by the text-level pilot


class GoldLabel(str, enum.Enum):  # gold scoring label, specification 5.4
    NO_DISCREPANCY = "no_discrepancy"
    RECOGNITION_ERROR = "recognition_error"
    CONTRADICTION = "contradiction"
    TEMPORAL_CHANGE = "temporal_change"
    DUPLICATE = "duplicate"
    UNRESOLVED = "unresolved"


class LocatorKind(str, enum.Enum):  # specification 1.3
    BOX = "box"
    SPAN = "span"
    RECORD = "record"


FORMULATIONS = ("tablet", "capsule", "syrup", "suspension", "injection", "drops", "ointment", "cream", "inhaler", "sachet", "other")
ROUTES = ("oral", "topical", "inhaled", "iv", "im", "sc", "ophthalmic", "otic", "nasal", "other")
FOOD_TIMINGS = ("before_food", "after_food", "with_food", "empty_stomach", "unspecified")
QUANTITY_UNITS = ("tab", "cap", "ml", "drop", "puff", "unit", "application")
DURATION_UNITS = ("day", "week", "month")
STRENGTH_UNITS = ("mg", "mcg", "g", "ml", "IU", "%", "mg/ml", "mg/5ml")
SCORED_FIELDS = ("identity", "strength", "formulation", "route", "dose_quantity", "frequency", "food_timing", "duration", "status")
SLOTS = ("morning", "afternoon", "evening", "night")
UNMAPPED = "UNMAPPED"
HISTORY = "HISTORY"

# ---------------------------------------------------------------- value types


@dataclass
class Locator:
    """Where a field is evidenced in a source (specification 1.3). Exactly the members of its kind are set."""
    kind: LocatorKind
    page: int | None = None
    bbox: list[int] | None = None  # [x, y, w, h] in pixels of the (virtual) stored page
    t_start: float | None = None  # seconds from the start of the (virtual) audio
    t_end: float | None = None
    record_id: str | None = None
    column: str | None = None


@dataclass
class Ingredient:
    generic_id: str  # a lexicon id, or "UNMAPPED"
    strength_value: float | None
    strength_unit: str | None


@dataclass
class Frequency:  # specification 1.2
    raw_notation: str
    slots: list[str] | None = None
    times_per_day: int | None = None
    interval_hours: int | None = None
    prn: bool = False
    stat: bool = False
    days_of_week: list[str] | None = None


@dataclass
class Quantity:
    value: float
    unit: str

    def __post_init__(self):
        self.value = float(self.value)  # one numeric type, so the JSON form round-trips exactly


@dataclass
class Duration:
    value: float | None = None
    unit: str | None = None
    ongoing: bool = False

    def __post_init__(self):
        if self.value is not None:
            self.value = float(self.value)


# ---------------------------------------------------------------- source layer


@dataclass
class Evidence:
    """Gold evidence of one field in one mention: the ground-truth locator and the state of the evidence (specification 1.3, 4.1)."""
    field: str
    source_id: str
    source_type: SourceType
    locator: Locator
    text_span: tuple[int, int]  # character span in the mention's rendered_text (the clean text)
    evidence_state: EvidenceState = EvidenceState.CLEAR


@dataclass
class CorruptionRecord:
    """One symbolic corruption of one field (specification 7.4). Spans are character spans of the mention's texts."""
    field: str
    operation: str
    parameters: dict[str, str]
    evidence_state: EvidenceState
    rendered_span: tuple[int, int]
    observed_span: tuple[int, int]
    original: str
    replacement: str


@dataclass
class MentionMeta:
    """Non-normative rendering metadata (specification 7.3, 9). Identifiers refer to a virtual layout, voice or writer."""
    line_index: int | None = None  # line of the page (prescription) or clause (dictation) within the source
    layout_id: int | None = None
    writer_id: int | None = None
    voice_id: int | None = None
    language: str = "en"  # en, hi-en, te-en for dictation
    code_switch_ratio: float = 0.0
    phrase_bank_verified: bool = False  # Hindi and Telugu phrases are placeholders until native speakers review them (specification 1.2, 6)
    surface: str = ""  # which template produced the text


@dataclass
class HistoryInfo:
    record_id: str
    represents_event_id: str | None  # the gold event, of an earlier encounter, that the row renders
    represents_encounter_id: str | None
    start_date: str | None
    stop_date: str | None
    dated: bool


@dataclass
class Source:
    """One document page, one dictation or one history record set (specification 1.1 `source_id`). Text only in E1."""
    source_id: str
    source_type: SourceType
    patient_id: str
    encounter_id: str
    lines: list[str]  # rendered_text of its mentions in reading order (prescription lines, dictation clauses, history rows)
    layout_id: int | None = None
    writer_id: int | None = None
    voice_id: int | None = None


@dataclass
class Mention:  # specification 1.1
    mention_id: str
    patient_id: str
    encounter_id: str  # for a history row: the encounter (run) whose history record it belongs to
    source_id: str
    source_type: SourceType
    event_id: str  # the gold event of this encounter (or of HISTORY) that the mention supports
    intended_text: str
    rendered_text: str
    observed_text: str
    media_clean_ref: str  # sha256 of rendered_text (text-level stand-in for the hash of the clean medium)
    media_observed_ref: str  # sha256 of observed_text
    corruption_mask: list[CorruptionRecord]
    brand: str | None
    ingredients: list[Ingredient]
    formulation: str | None
    route: str | None
    dose_quantity: Quantity | None
    frequency: Frequency | None
    food_timing: str | None
    duration: Duration | None
    status: Status | None  # the status the mention itself expresses; None when no cue is rendered
    stated_date: str | None
    field_state: dict[str, str]  # field -> "stated" | "not_stated"
    evidence: dict[str, Evidence]  # one per stated field
    meta: MentionMeta = field(default_factory=MentionMeta)
    history: HistoryInfo | None = None


# ---------------------------------------------------------------- gold layer


@dataclass
class Event:  # the reconciled medication event for a patient at an encounter (specification 1, 2; protocol 4.1)
    event_id: str
    patient_id: str
    encounter_ref: str  # an encounter id, or "HISTORY" for events that exist only in the history record
    lineage_id: str
    ingredients: list[Ingredient]
    brand: str | None
    formulation: str | None
    route: str | None
    dose_quantity: Quantity | None
    frequency: Frequency | None
    food_timing: str | None
    duration: Duration | None
    status: Status
    mention_ids: list[str]  # mentions of the encounter's own sources
    history_mention_ids: list[str]  # history-record rows of the same run that render this lineage
    stated_fields: list[str]  # fields stated in at least one mention: the field opportunities (protocol 5.1)
    evidence_state: dict[str, EvidenceState]  # best state over the mentions that state the field (specification 4.1)
    disputed_values: dict[str, list[str]] = field(default_factory=dict)  # field -> the conflicting intended values (protocol 4.1, 5.3)
    unresolved_fields: list[str] = field(default_factory=list)
    unmapped: bool = False
    unobservable: bool = False
    previous_event_id: str | None = None
    previous_values: dict[str, str] | None = None  # specification 2 rule 3
    substitution_of: str | None = None  # specification 2 rule 5
    canonical_order: int = 0  # reading order within (patient, encounter_ref); the generator's order for exact ties
    # the same-order duplicate (seeded_duplicate) is one gold event with two mentions of one source type (protocol 4.1)


@dataclass
class PairLabel:  # specification 5.1 - 5.4
    pair_id: str
    patient_id: str
    mention_a: str
    mention_b: str
    relation: Relation  # axis B, from the intended values
    cause: Cause  # construction cause, fixed at generation
    determinable: bool
    gold_label: GoldLabel  # `unresolved` if not determinable, else M(cause)
    evaluation_pair: bool  # both mentions are inputs of the same run (protocol 6.1)
    substitution: bool = False


@dataclass
class Encounter:
    encounter_id: str
    patient_id: str
    index: int
    date: str  # ISO 8601
    source_ids: list[str]


@dataclass
class PatientRecord:
    patient_id: str
    split: str  # train | validation | test, assigned per patient (specification 9)
    encounters: list[Encounter]
    sources: list[Source]
    mentions: list[Mention]
    events: list[Event]
    pairs: list[PairLabel]
    tags: list[str] = field(default_factory=list)  # hard-case tags the generator realised for this patient


@dataclass
class PilotDataset:
    schema_version: str
    seed: int
    generator: str
    patients: list[PatientRecord]
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- system layer (protocol section 2)


@dataclass
class FieldOutput:
    value: Any = None
    score: float = 0.0
    abstain: bool = False
    flag_review: bool = False
    evidence: list[Locator] = field(default_factory=list)


@dataclass
class Conflict:
    present: bool = False
    fields: list[str] = field(default_factory=list)


@dataclass
class OutputEvent:
    event_id: str
    encounter_ref: str
    ingredients: list[Ingredient]
    fields: dict[str, FieldOutput]
    brand: str | None = None
    conflict: Conflict = field(default_factory=Conflict)
    mention_ids: list[str] = field(default_factory=list)


@dataclass
class PairOutput:
    mention_a: str
    mention_b: str
    predicted_cause: str
    score: float = 0.0


@dataclass
class RunInfo:
    system_id: str
    system_version_hash: str
    encounter_id: str
    patient_id: str


@dataclass
class RunOutput:
    run: RunInfo
    events: list[OutputEvent]
    emits_pairs: bool = False
    provides_evidence: bool = False
    pairs: list[PairOutput] = field(default_factory=list)


# ---------------------------------------------------------------- JSON codec


def to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, enum.Enum):
        return obj.value
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k.value if isinstance(k, enum.Enum) else k): to_jsonable(v) for k, v in obj.items()}
    return obj


_HINTS: dict[type, dict[str, Any]] = {}


def _hints(cls):
    if cls not in _HINTS:
        _HINTS[cls] = typing.get_type_hints(cls)
    return _HINTS[cls]


def from_jsonable(tp: Any, value: Any) -> Any:
    if value is None:
        return None
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if tp is Any:
        return value
    if origin in (typing.Union, getattr(__import__("types"), "UnionType", None)):
        non_none = [a for a in args if a is not type(None)]
        return from_jsonable(non_none[0], value)
    if origin is list:
        return [from_jsonable(args[0], v) for v in value]
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(from_jsonable(args[0], v) for v in value)
        return tuple(from_jsonable(a, v) for a, v in zip(args, value))
    if origin is dict:
        kt, vt = args
        return {(kt(k) if isinstance(kt, type) and issubclass(kt, enum.Enum) else k): from_jsonable(vt, v) for k, v in value.items()}
    if isinstance(tp, type) and issubclass(tp, enum.Enum):
        return tp(value)
    if isinstance(tp, type) and dataclasses.is_dataclass(tp):
        hints = _hints(tp)
        kwargs = {f.name: from_jsonable(hints[f.name], value[f.name]) for f in dataclasses.fields(tp) if f.name in value}
        return tp(**kwargs)
    if tp is float and isinstance(value, int):
        return float(value)
    return value


def dataset_to_json(ds: PilotDataset) -> str:
    """Canonical JSON: sorted keys, fixed separators, UTF-8, trailing newline. Hash this string for reproducibility checks."""
    return json.dumps(to_jsonable(ds), sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"


def dataset_from_json(text: str) -> PilotDataset:
    return from_jsonable(PilotDataset, json.loads(text))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- value helpers


def fmt_strength(ingredients: list[Ingredient]) -> str:
    parts = []
    for i in ingredients:
        if i.strength_value is None:
            parts.append("?")
        else:
            v = i.strength_value
            parts.append(("%g" % v) + (i.strength_unit or ""))
    return "+".join(parts)


def fmt_value(name: str, obj: Any) -> str:
    """Canonical string of a field value, used for previous_values, disputed_values and comparisons in tests."""
    if obj is None:
        return ""
    if name == "frequency":
        return obj.raw_notation
    if name == "dose_quantity":
        return "%g %s" % (obj.value, obj.unit)
    if name == "duration":
        return "ongoing" if obj.ongoing else "%g %s" % (obj.value, obj.unit)
    if name == "strength":
        return fmt_strength(obj)
    if isinstance(obj, enum.Enum):
        return obj.value
    return str(obj)


# ---------------------------------------------------------------- validation


def _locator_problems(loc: Locator, where: str) -> list[str]:
    p = []
    if loc.kind == LocatorKind.BOX:
        if loc.page is None or loc.page < 1:
            p.append(where + ": box locator needs page >= 1")
        if not loc.bbox or len(loc.bbox) != 4 or loc.bbox[2] <= 0 or loc.bbox[3] <= 0 or loc.bbox[0] < 0 or loc.bbox[1] < 0:
            p.append(where + ": box locator needs [x, y, w, h] with x, y >= 0 and w, h > 0")
        if loc.t_start is not None or loc.record_id is not None:
            p.append(where + ": box locator has foreign members")
    elif loc.kind == LocatorKind.SPAN:
        if loc.t_start is None or loc.t_end is None or loc.t_start < 0 or loc.t_end <= loc.t_start:
            p.append(where + ": span locator needs 0 <= t_start < t_end")
        if loc.bbox is not None or loc.record_id is not None:
            p.append(where + ": span locator has foreign members")
    elif loc.kind == LocatorKind.RECORD:
        if not loc.record_id or not loc.column:
            p.append(where + ": record locator needs record_id and column")
        if loc.bbox is not None or loc.t_start is not None:
            p.append(where + ": record locator has foreign members")
    return p


_LOCATOR_FOR_SOURCE = {SourceType.RX_HANDWRITTEN: LocatorKind.BOX, SourceType.RX_PRINTED: LocatorKind.BOX,
                       SourceType.DICTATION: LocatorKind.SPAN, SourceType.HISTORY_RECORD: LocatorKind.RECORD}
_STATE_ORDER = {EvidenceState.CLEAR: 0, EvidenceState.DEGRADED: 1, EvidenceState.DESTROYED: 2}


def best_state(states: list[EvidenceState]) -> EvidenceState:
    """Best (least corrupted) state among those of the mentions that state a field; ABSENT if none does (specification 4.1)."""
    if not states:
        return EvidenceState.ABSENT
    return min(states, key=lambda s: _STATE_ORDER[s])


def validate_mention(m: Mention) -> list[str]:
    p = []
    w = m.mention_id
    if sha256_text(m.rendered_text) != m.media_clean_ref:
        p.append(w + ": media_clean_ref is not the hash of rendered_text")
    if sha256_text(m.observed_text) != m.media_observed_ref:
        p.append(w + ": media_observed_ref is not the hash of observed_text")
    if not m.corruption_mask and m.observed_text != m.rendered_text:
        p.append(w + ": observed_text differs from rendered_text without a corruption record")
    if set(m.field_state) - set(SCORED_FIELDS):
        p.append(w + ": unknown field in field_state")
    for f, s in m.field_state.items():
        if s not in ("stated", "not_stated"):
            p.append(w + ": field_state value %r" % s)
    stated = {f for f, s in m.field_state.items() if s == "stated"}
    if set(m.evidence) != stated:
        p.append(w + ": evidence fields %s differ from stated fields %s" % (sorted(m.evidence), sorted(stated)))
    if "identity" not in stated:
        p.append(w + ": identity must be stated")
    for f, ev in m.evidence.items():
        a, b = ev.text_span
        if not (0 <= a < b <= len(m.rendered_text)):
            p.append("%s/%s: text_span %s outside rendered_text" % (w, f, ev.text_span))
        if ev.field != f or ev.source_id != m.source_id or ev.source_type != m.source_type:
            p.append("%s/%s: evidence header disagrees with its mention" % (w, f))
        if ev.locator.kind != _LOCATOR_FOR_SOURCE[m.source_type]:
            p.append("%s/%s: locator kind %s does not suit %s" % (w, f, ev.locator.kind.value, m.source_type.value))
        p.extend(_locator_problems(ev.locator, "%s/%s" % (w, f)))
        if ev.evidence_state == EvidenceState.ABSENT:
            p.append("%s/%s: a stated field cannot have evidence state absent" % (w, f))
    # corruption records agree with the texts and with the evidence states
    worst: dict[str, EvidenceState] = {}
    for c in m.corruption_mask:
        ra, rb = c.rendered_span
        oa, ob = c.observed_span
        if m.rendered_text[ra:rb] != c.original:
            p.append("%s: corruption of %s: rendered span does not hold the original" % (w, c.field))
        if m.observed_text[oa:ob] != c.replacement:
            p.append("%s: corruption of %s: observed span does not hold the replacement" % (w, c.field))
        if c.field not in stated:
            p.append("%s: corruption of an unstated field %s" % (w, c.field))
        prev = worst.get(c.field, EvidenceState.CLEAR)
        worst[c.field] = c.evidence_state if _STATE_ORDER[c.evidence_state] > _STATE_ORDER[prev] else prev
    for f, ev in m.evidence.items():
        if ev.evidence_state != worst.get(f, EvidenceState.CLEAR):
            p.append("%s/%s: evidence_state %s differs from the corruption mask (%s)" % (w, f, ev.evidence_state.value, worst.get(f, EvidenceState.CLEAR).value))
    if m.source_type == SourceType.HISTORY_RECORD and m.history is None:
        p.append(w + ": history row without HistoryInfo")
    if m.source_type != SourceType.HISTORY_RECORD and m.history is not None:
        p.append(w + ": HistoryInfo on a non-history mention")
    return p


def validate_event(e: Event, mentions: dict[str, Mention]) -> list[str]:
    p = []
    w = e.event_id
    own = [mentions[i] for i in e.mention_ids if i in mentions]
    hist = [mentions[i] for i in e.history_mention_ids if i in mentions]
    if len(own) != len(e.mention_ids) or len(hist) != len(e.history_mention_ids):
        p.append(w + ": refers to a missing mention")
    for m in own + hist:
        if m.event_id != e.event_id:
            p.append("%s: mention %s points to event %s" % (w, m.mention_id, m.event_id))
    if e.encounter_ref != HISTORY and any(m.encounter_id != e.encounter_ref for m in own):
        p.append(w + ": own mention from another encounter")
    if e.encounter_ref == HISTORY and any(m.source_type != SourceType.HISTORY_RECORD for m in own):
        p.append(w + ": a HISTORY event may be supported by history rows only")
    stated = sorted({f for m in own for f, s in m.field_state.items() if s == "stated"}, key=SCORED_FIELDS.index)
    if stated != sorted(e.stated_fields, key=SCORED_FIELDS.index):
        p.append("%s: stated_fields %s differ from the mentions (%s)" % (w, e.stated_fields, stated))
    for f in SCORED_FIELDS:
        states = [m.evidence[f].evidence_state for m in own if f in m.evidence]
        if best_state(states) != e.evidence_state.get(f, EvidenceState.ABSENT):
            p.append("%s: evidence_state[%s] is not the best state over its mentions" % (w, f))
    for f, vals in e.disputed_values.items():
        if f not in SCORED_FIELDS or len(set(vals)) < 2:
            p.append("%s: disputed_values[%s] needs at least two distinct values" % (w, f))
    for f in e.unresolved_fields:
        if f not in SCORED_FIELDS:
            p.append("%s: unknown unresolved field %s" % (w, f))
    if e.unmapped and not any(i.generic_id == UNMAPPED for i in e.ingredients):
        p.append(w + ": unmapped event without an UNMAPPED ingredient")
    if any(i.generic_id == UNMAPPED for i in e.ingredients) != e.unmapped:
        p.append(w + ": unmapped flag disagrees with ingredients")
    if e.status == Status.CHANGED and not e.previous_values:
        p.append(w + ": status changed without previous_values")
    return p


def validate_dataset(ds: PilotDataset) -> list[str]:
    """Structural validation. Returns a list of problems (empty if valid). Semantic label checks live in the tests."""
    p = []
    seen = set()

    def uniq(kind, ident):
        if (kind, ident) in seen:
            p.append("duplicate %s id %s" % (kind, ident))
        seen.add((kind, ident))

    for pat in ds.patients:
        uniq("patient", pat.patient_id)
        enc_ids = {e.encounter_id for e in pat.encounters}
        src = {s.source_id: s for s in pat.sources}
        for e in pat.encounters:
            uniq("encounter", e.encounter_id)
            for sid in e.source_ids:
                if sid not in src:
                    p.append("%s: unknown source %s" % (e.encounter_id, sid))
        for s in pat.sources:
            uniq("source", s.source_id)
            if s.encounter_id not in enc_ids:
                p.append("%s: unknown encounter" % s.source_id)
        mentions = {}
        for m in pat.mentions:
            uniq("mention", m.mention_id)
            mentions[m.mention_id] = m
            if m.patient_id != pat.patient_id:
                p.append("%s: wrong patient" % m.mention_id)
            if m.source_id not in src:
                p.append("%s: unknown source" % m.mention_id)
            elif m.rendered_text not in src[m.source_id].lines:
                p.append("%s: rendered_text is not a line of its source" % m.mention_id)
            if m.encounter_id not in enc_ids:
                p.append("%s: unknown encounter" % m.mention_id)
            p.extend(validate_mention(m))
        ev_ids = set()
        for e in pat.events:
            uniq("event", e.event_id)
            ev_ids.add(e.event_id)
            if e.patient_id != pat.patient_id:
                p.append("%s: wrong patient" % e.event_id)
            if e.encounter_ref != HISTORY and e.encounter_ref not in enc_ids:
                p.append("%s: unknown encounter_ref" % e.event_id)
            p.extend(validate_event(e, mentions))
        for m in pat.mentions:
            if m.event_id not in ev_ids:
                p.append("%s: unknown event %s" % (m.mention_id, m.event_id))
        for e in pat.events:
            if e.previous_event_id is not None and e.previous_event_id not in ev_ids:
                p.append("%s: unknown previous_event_id" % e.event_id)
            if e.substitution_of is not None and e.substitution_of not in ev_ids:
                p.append("%s: unknown substitution_of" % e.event_id)
        for pr in pat.pairs:
            uniq("pair", pr.pair_id)
            ma, mb = mentions.get(pr.mention_a), mentions.get(pr.mention_b)
            if ma is None or mb is None:
                p.append("%s: unknown mention" % pr.pair_id)
                continue
            share = {i.generic_id for i in ma.ingredients} & {i.generic_id for i in mb.ingredients}
            if not share and not pr.substitution:
                p.append("%s: pair shares no ingredient and is not a substitution" % pr.pair_id)
            if pr.mention_a == pr.mention_b:
                p.append("%s: a mention paired with itself" % pr.pair_id)
            if pr.determinable is False and pr.gold_label != GoldLabel.UNRESOLVED:
                p.append("%s: not determinable but gold label %s" % (pr.pair_id, pr.gold_label.value))
    return p


# protocol 2: output-format validation (no producer in E1)
_OUTPUT_FIELDS = SCORED_FIELDS


def validate_run_output(r: RunOutput) -> list[str]:
    p = []
    ids = set()
    for e in r.events:
        if e.event_id in ids:
            p.append("duplicate output event id " + e.event_id)
        ids.add(e.event_id)
        if e.encounter_ref != HISTORY and not e.encounter_ref:
            p.append("%s: empty encounter_ref" % e.event_id)
        for f, o in e.fields.items():
            where = "%s/%s" % (e.event_id, f)
            if f not in _OUTPUT_FIELDS:
                p.append(where + ": not a scored field")
            if not (0.0 <= o.score <= 1.0):
                p.append(where + ": score outside [0, 1]")
            # abstain together with a value, and conflict fields listed while present is false, are NOT checked: the protocol is silent (audit TR-18)
            if o.evidence and not r.provides_evidence:
                p.append(where + ": evidence given although provides_evidence is false")
            for loc in o.evidence:
                p.extend(_locator_problems(loc, where))
        if e.conflict.present and not e.conflict.fields:
            p.append(e.event_id + ": conflict.present without fields (an adapter must list all fields of the event)")
        if set(e.conflict.fields) - set(_OUTPUT_FIELDS):
            p.append(e.event_id + ": conflict names an unknown field")
    if r.pairs and not r.emits_pairs:
        p.append("pairs given although emits_pairs is false")
    return p

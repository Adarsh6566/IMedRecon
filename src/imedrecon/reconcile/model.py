"""Typed result of cross-modal medication reconciliation. Pure data (see engine.py). Every compared value keeps its source, locator and evidence state."""
from __future__ import annotations

import enum
from dataclasses import dataclass, field

RECONCILE_VERSION = "rec-2"

POSSIBLE_RECOGNITION_ERROR = "possible_recognition_error"


class Outcome(str, enum.Enum):
    AGREEMENT = "agreement"                          # two or more distinct sources state an agreeing value
    SINGLE_SOURCE = "single_source"                  # one source states it: nothing to compare against
    CONTRADICTION = "contradiction"                  # sources of the same encounter state different values; no value is chosen
    MISSING = "missing"                              # no source states the field
    TEMPORAL_CHANGE = "temporal_change"              # an earlier record differs and a later prescription line / change cue evidences the change
    UNEVIDENCED_DIFFERENCE = "unevidenced_difference"  # an earlier record differs and nothing evidences a change: not resolved either way
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"  # the stating evidence is destroyed, or extraction left the field unresolved


@dataclass
class ValueRef:
    """One compared value with its provenance: the mention, the source, where it sits in the source, and how readable the evidence is."""
    value: str
    mention_id: str
    source_id: str
    source_type: str
    text: str                          # the recognised text of the evidence span
    char_span: list
    locator: dict
    evidence_state: str
    role: str = "current"              # "current" (the encounter's own sources) | "history" (a history row)


@dataclass
class FieldFinding:
    field: str
    outcome: Outcome
    values: list[ValueRef]
    missing_from: list[str] = field(default_factory=list)      # sources of the same medication that do not state the field
    weak: bool = False                 # every supporting evidence is degraded
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)          # e.g. possible_recognition_error: a flag on the disagreement, which itself stays as reported
    warning_detail: list[str] = field(default_factory=list)


@dataclass
class MedicationFinding:
    event_id: str
    encounter_id: str
    lineage_id: str
    origin: str                        # "own_sources" | "history_only"
    identity: str                      # resolved generic ids, or "UNMAPPED:<written name>"
    identity_resolved: bool
    status: str                        # the event's status as the ingestion layer assigned it
    sources: list[str]
    fields: dict[str, FieldFinding]
    flags: list[str] = field(default_factory=list)


@dataclass
class FieldChange:
    field: str
    outcome: str                       # unchanged | temporal_change | unevidenced_difference | undetermined | not_comparable
    earlier: list[ValueRef]
    later: list[ValueRef]
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    warning_detail: list[str] = field(default_factory=list)


@dataclass
class LineageStep:
    """Earlier event -> later event of one lineage (one E2 transition), with the per-field comparison across the two encounters."""
    lineage_id: str
    earlier_event_id: str
    later_event_id: str
    earlier_encounter: str
    later_encounter: str
    transition_kind: str               # copied from E2
    transition_supported: bool
    status_outcome: str                # temporal_change | unchanged | unresolved
    changes: list[FieldChange]


@dataclass
class PairFinding:
    """Relation of two mentions of the same medication in one encounter (same axis as the E1 pair labels, computed from system data only)."""
    mention_a: str
    mention_b: str
    encounter_id: str
    kind: str                          # "within" (two current sources) | "history" (history row against a current mention) | "identity_link" (names near-identical, identity not established)
    relation: str                      # consistent | duplicate | contradiction | temporal_change | unresolved
    differing_fields: list[str]
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    warning_detail: list[str] = field(default_factory=list)


@dataclass
class Case:
    """Anything the engine refuses to settle, or a conflict it reports without choosing."""
    category: str                      # contradiction | unresolved | temporal_change | missing
    kind: str
    subject_id: str                    # event id or lineage id
    encounter_id: str | None
    detail: str
    routine: bool = False              # a routine omission (a source does not state formulation, food timing ...): kept in the JSON, left out of the default summary
    warnings: list[str] = field(default_factory=list)


@dataclass
class Reconciliation:
    version: str
    patient_id: str
    medications: list[MedicationFinding]
    steps: list[LineageStep]
    pairs: list[PairFinding]
    cases: list[Case]
    summary: dict = field(default_factory=dict)

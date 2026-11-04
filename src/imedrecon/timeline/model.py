"""Typed model of a patient's medication timeline (E2). Pure data; see build.py for how it is filled and README for the limits.

A timeline is a re-organisation of the E1 gold events and mentions of one patient: nothing is added that the input does not state, no value is
chosen between conflicting mentions, and no status is carried from one encounter to the next.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field

from ..schema import Evidence, EvidenceState, Status

TIMELINE_VERSION = "e2-1"


class Standing(str, enum.Enum):
    """What an encounter's own sources say about a medication; one value per recorded status, never carried forward."""
    CURRENT = "current"        # started, active or changed
    HELD = "held"
    STOPPED = "stopped"
    HISTORICAL = "historical"  # reported as taken in the past
    UNKNOWN = "unknown"        # the sources do not allow a status (for example a silent omission)


STANDING = {Status.STARTED: Standing.CURRENT, Status.ACTIVE: Standing.CURRENT, Status.CHANGED: Standing.CURRENT, Status.HELD: Standing.HELD,
            Status.STOPPED: Standing.STOPPED, Status.HISTORICAL: Standing.HISTORICAL, Status.UNKNOWN: Standing.UNKNOWN}


class Origin(str, enum.Enum):
    OWN_SOURCES = "own_sources"    # the encounter's own prescription / dictation
    HISTORY_ONLY = "history_only"  # known to the run only through its history record


class TransitionKind(str, enum.Enum):
    STATUS_TRANSITION = "status_transition"          # a listed transition, evidenced (specification 6 rule 7)
    UNEVIDENCED_TRANSITION = "unevidenced_transition"  # a listed transition without a status cue or own prescription line: not supported
    VALUE_CHANGE = "value_change"                    # status `changed`; the event's previous_values are preserved
    CONTINUATION = "continuation"                    # same phase, nothing changed in status
    UNSUPPORTED = "unsupported"                      # phases differ and no listed transition matches: preserved, not interpreted
    OMISSION = "omission"                            # on the earlier list, not restated, status unknown: NOT a stop
    HISTORY_RESTATEMENT = "history_restatement"      # a stopped medication restated as historical by a later history record
    UNDETERMINED = "undetermined"                    # the statuses do not allow a decision


@dataclass
class EvidenceRef:
    """Provenance of one stated field in one mention: where it is and how readable it is (copied from the E1 Evidence)."""
    mention_id: str
    evidence: Evidence


@dataclass
class Candidate:
    value: str
    mention_ids: list[str]


@dataclass
class FieldView:
    """One stated field of an entry. `value` is set only if every stating mention agrees and the evidence is not destroyed."""
    field: str
    resolution: str                      # "agreed" | "disputed" | "withheld"
    value: str | None
    candidates: list[Candidate]          # the distinct intended values, in mention order (always filled)
    evidence_state: EvidenceState        # best state over the stating mentions (specification 4.1)
    evidence: list[EvidenceRef]
    reason: str | None = None            # why `value` is None


@dataclass
class HistoryComparison:
    """A value of a history row against a value of a current mention of the same event (specification 6 rule 8)."""
    history_mention_id: str
    mention_id: str
    differing_fields: list[str]
    outcome: str                         # "evidenced_change" | "unevidenced"


@dataclass
class HistoryRowView:
    mention_id: str
    record_id: str
    source_id: str
    dated: bool
    start_date: str | None
    stop_date: str | None
    represents_event_id: str | None
    row_status: Status | None
    comparisons: list[HistoryComparison] = field(default_factory=list)


@dataclass
class TimelineEntry:
    event_id: str
    patient_id: str
    encounter_id: str                    # the run the entry belongs to
    lineage_id: str
    origin: Origin
    status: Status
    standing: Standing
    position: int                        # rank inside the encounter
    fields: dict[str, FieldView]
    mention_ids: list[str]
    history_rows: list[HistoryRowView]
    previous_event_id: str | None = None
    previous_values: dict[str, str] | None = None
    substitution_of: str | None = None
    substituted_by: list[str] = field(default_factory=list)
    undated_candidate_for: str | None = None   # lineage this undated, conflicting history row may concern (E1 lineage naming convention, not drug names)
    unmapped: bool = False
    unobservable: bool = False
    underdetermined: bool = False
    notes: list[str] = field(default_factory=list)


@dataclass
class TimelinePoint:
    encounter_id: str
    index: int
    date: str | None                     # as given and valid (ISO 8601), else None
    position: int                        # chronological rank
    entries: list[TimelineEntry]
    current: list[str] = field(default_factory=list)      # event ids by standing
    held: list[str] = field(default_factory=list)
    stopped: list[str] = field(default_factory=list)
    historical: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)


@dataclass
class Transition:
    kind: TransitionKind
    supported: bool
    earlier_event_id: str
    later_event_id: str
    earlier_status: Status
    later_status: Status
    via: str                             # "previous_event_id" | "history_row"
    previous_values: dict[str, str] | None = None
    undetermined_fields: list[str] = field(default_factory=list)   # fields disputed in either entry: a change of value cannot be read off


@dataclass
class LineageTrack:
    lineage_id: str
    event_ids: list[str]                 # chronological
    transitions: list[Transition]
    silent_encounters: list[str]         # later encounters with no evidence at all about a medication still current or held
    unresolved_candidates: list[str] = field(default_factory=list)   # event ids of undated rows that may concern this lineage
    substitution_from: str | None = None  # lineage this one replaces
    substitution_to: list[str] = field(default_factory=list)


@dataclass
class SubstitutionLink:
    stopped_event_id: str
    started_event_id: str
    stopped_lineage_id: str
    started_lineage_id: str
    encounter_id: str | None
    supported: bool                      # stopped + started in the same encounter, as specification 2 rule 5 describes


@dataclass
class TimelineIssue:
    code: str
    subject_id: str
    detail: str = ""


@dataclass
class PatientTimeline:
    timeline_version: str
    patient_id: str
    order_basis: str                     # "date" | "index"
    points: list[TimelinePoint]
    lineages: list[LineageTrack]
    substitutions: list[SubstitutionLink]
    issues: list[TimelineIssue]
    unplaced: list[TimelineEntry] = field(default_factory=list)   # entries whose encounter is unknown

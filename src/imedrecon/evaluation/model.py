"""Result types of the E3 timeline evaluator. Plain dataclasses; JSON through `schema.to_jsonable`."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..schema import Evidence, Status

EVALUATION_VERSION = "e3-1"


@dataclass
class MentionFacts:
    """What the evaluator may know about an input mention: where it is and which fields it states with which evidence. No event, lineage or pair."""
    mention_id: str
    source_id: str
    source_type: str
    status: Status | None
    evidence: dict[str, Evidence]


@dataclass
class MentionRegistry:
    patient_id: str
    mentions: dict[str, MentionFacts]


@dataclass
class PRF:
    tp: int
    fp: int
    fn: int
    precision: float | None
    recall: float | None
    f1: float | None            # 2 tp / (2 tp + fp + fn); None when there is nothing to score


@dataclass
class BCubed:
    precision: float | None
    recall: float | None
    f1: float | None


@dataclass
class ConfusionCell:
    reference: str
    system: str
    count: int


@dataclass
class PatientEvaluation:
    patient_id: str
    prf: dict[str, PRF]
    bcubed: dict[str, BCubed]
    counts: dict[str, int]
    confusion: dict[str, list[ConfusionCell]]     # "relationship_kind", "status"
    status_macro_f1: float | None = None
    issues: list[str] = field(default_factory=list)


@dataclass
class AggregatePRF:
    micro: PRF                  # counts summed over patients
    macro_precision: float | None
    macro_recall: float | None
    macro_f1: float | None      # mean over the patients for which the value is defined
    n_patients: int             # patients for which f1 is defined


@dataclass
class DatasetEvaluation:
    evaluation_version: str
    min_jaccard: float
    n_patients: int
    prf: dict[str, AggregatePRF]
    bcubed_macro: dict[str, BCubed]
    counts: dict[str, int]
    rates: dict[str, float | None]
    status_macro_f1_macro: float | None
    patients: list[PatientEvaluation]

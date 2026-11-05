"""Ingestion pipeline: files (or already recognised sources) -> E1 `PatientRecord` + an explicit report of everything unresolved, excluded or ignored.

    reader/transcriber (replaceable adapters)  ->  RecognizedSource  ->  statements  ->  Mention + Evidence  ->  Events (assemble.py)  ->  PatientRecord
                                                                     \\->  report: sources, per-field provenance, unresolved, excluded, ignored, validation

The record is exactly what `imedrecon.timeline.build_timeline` (E2) consumes and what E3 compares; nothing here reads gold events, lineages or pair labels.
"""
from __future__ import annotations

import dataclasses
import json
import os
from dataclasses import dataclass, field

from ..schema import (SCHEMA_VERSION, Encounter, HistoryInfo, PatientRecord, PilotDataset, Source, SourceType, to_jsonable, validate_dataset)
from .adapters.dispatch import default_document_reader
from .adapters.whisper_asr import WhisperTranscriber
from .assemble import EncounterBundle, assemble
from .contract import CONTRACT_VERSION, AdapterError, DocumentReader, RecognizedSource, SpeechTranscriber
from .history import read_history
from .parse import ExtractionConfig
from .to_schema import SOURCE_TYPE, Lexicon, MentionBundle, build_mention, history_statement, statements_of

INGEST_VERSION = "ingest-1"
KIND = {"document": "RX", "speech": "DI", "history": "HI"}


@dataclass
class EncounterInput:
    encounter_id: str
    date: str | None = None
    documents: list = field(default_factory=list)
    dictations: list = field(default_factory=list)
    history: list = field(default_factory=list)


@dataclass
class RecognizedEncounter:
    encounter_id: str
    date: str | None
    sources: list


@dataclass
class SourceInfo:
    source_id: str
    modality: str
    path: str
    sha256: str
    engine: str
    engine_version: str | None
    n_units: int
    n_mentions: int
    notes: list


@dataclass
class MentionInfo:
    mention_id: str
    source_id: str
    unit_index: int
    raw: dict
    confidence: dict
    field_flags: dict
    flags: list
    evidence_state: dict
    resolution: dict | None = None


@dataclass
class UnresolvedItem:
    source_id: str
    unit_index: int
    mention_id: str | None
    field: str | None
    reason: str
    raw: str | None
    candidates: list
    locator: object = None


@dataclass
class ExcludedItem:
    source_id: str
    unit_index: int
    text: str
    reason: str
    flags: list


@dataclass
class IgnoredUnit:
    source_id: str
    unit_index: int
    text: str
    reason: str


@dataclass
class EventInfo:
    event_id: str
    status_basis: str
    unresolved_fields: list
    flags: list


@dataclass
class IngestReport:
    ingest_version: str
    contract_version: str
    config: dict
    sources: list
    mentions: list
    unresolved: list
    excluded: list
    ignored: list
    events: list
    validation_problems: list


@dataclass
class IngestResult:
    record: PatientRecord
    report: IngestReport

    def timeline(self):
        from ..timeline import build_timeline
        return build_timeline(self.record)

    def to_json(self) -> str:
        return json.dumps({"record": to_jsonable(self.record), "report": to_jsonable(self.report)}, sort_keys=True, ensure_ascii=False, indent=1) + "\n"


class IngestPipeline:
    def __init__(self, document_reader: DocumentReader | None = None, transcriber: SpeechTranscriber | None = None, history_columns: list | None = None,
                 lexicon: Lexicon | None = None, config: ExtractionConfig | None = None):
        self.document_reader, self.transcriber = document_reader, transcriber
        self.history_columns, self.lexicon, self.cfg = history_columns, lexicon, config or ExtractionConfig()
        if hasattr(lexicon, "knows") and self.cfg.known_name is None:       # a curated lexicon lets a known name anchor a statement ("Aspira, three times a day")
            self.cfg = dataclasses.replace(self.cfg, known_name=lexicon.knows)

    # ---- files in
    def ingest(self, patient_id: str, encounters: list) -> IngestResult:
        recognized = []
        for k, enc in enumerate(encounters, 1):
            srcs = []
            if enc.documents:
                reader = self.document_reader or default_document_reader()
                self.document_reader = reader
                for j, path in enumerate(enc.documents, 1):
                    srcs.append(reader.read(path, self._source_id(patient_id, k, "document", j)))
            if enc.dictations:
                asr = self.transcriber or WhisperTranscriber()
                self.transcriber = asr
                for j, path in enumerate(enc.dictations, 1):
                    srcs.append(asr.transcribe(path, self._source_id(patient_id, k, "speech", j)))
            for j, path in enumerate(enc.history, 1):
                srcs.append(read_history(path, self._source_id(patient_id, k, "history", j), columns=self.history_columns))
            recognized.append(RecognizedEncounter(enc.encounter_id, enc.date, srcs))
        return self.ingest_recognized(patient_id, recognized)

    @staticmethod
    def _source_id(patient_id, k, modality, j):
        return "S-SYS-%s-%d-%s%d" % (patient_id, k, KIND[modality], j)

    # ---- recognised sources in (also the entry point for replayed or externally produced recognition output)
    def ingest_recognized(self, patient_id: str, encounters: list) -> IngestResult:
        cfg = self.cfg
        bundles_by_enc, sources_all, mentions_all = [], [], []
        infos, minfos, unresolved, excluded, ignored = [], [], [], [], []
        for k, enc in enumerate(encounters, 1):
            own, hist, enc_sources = [], [], []
            for src in enc.sources:
                stype = SOURCE_TYPE[src.modality]
                n = 0
                lines = []
                if src.modality == "history":
                    for unit in src.units:
                        stmt = history_statement(unit, cfg)
                        if stmt is None:
                            ignored.append(IgnoredUnit(src.source_id, unit.index, unit.text, "no_drug_cell"))
                            continue
                        n += 1
                        b = self._bundle(stmt, unit, src, patient_id, enc.encounter_id, n, stype, "history_row", unresolved)
                        if b is None:
                            n -= 1
                            continue
                        ex = unit.extras
                        dated = bool(ex.get("start_date") or ex.get("stop_date"))
                        b.start_date, b.stop_date, b.row_status = ex.get("start_date"), ex.get("stop_date"), ex.get("row_status")
                        b.mention.stated_date = ex.get("start_date")
                        b.mention.history = HistoryInfo(ex["record_id"], None, None, ex.get("start_date"), ex.get("stop_date"), dated)
                        hist.append(b)
                        lines.append(b.mention.rendered_text)
                        minfos.append(self._minfo(b))
                else:
                    per_unit, ign = statements_of(src, cfg)
                    ignored += [IgnoredUnit(src.source_id, u.index, u.text, r) for u, r in ign]
                    for unit, stmts in per_unit:
                        for stmt in stmts:
                            if stmt.excluded_reason:
                                excluded.append(ExcludedItem(src.source_id, unit.index, stmt.text, stmt.excluded_reason, list(stmt.flags)))
                                continue
                            n += 1
                            b = self._bundle(stmt, unit, src, patient_id, enc.encounter_id, n, stype, "ocr" if src.modality == "document" else "asr", unresolved)
                            if b is None:
                                n -= 1
                                continue
                            own.append(b)
                            lines.append(b.mention.rendered_text)
                            minfos.append(self._minfo(b))
                enc_sources.append(Source(src.source_id, stype, patient_id, enc.encounter_id, lines))
                infos.append(SourceInfo(src.source_id, src.modality, src.path, src.sha256, src.engine, src.engine_version, len(src.units), n, list(src.notes)))
            bundles_by_enc.append(EncounterBundle(enc.encounter_id, enc.date, k - 1, enc_sources, own, hist))
        events, notes = assemble(patient_id, bundles_by_enc)
        encs = [Encounter(b.encounter_id, patient_id, b.index, b.date or "", [s.source_id for s in b.sources]) for b in bundles_by_enc]
        for b in bundles_by_enc:
            sources_all += b.sources
            mentions_all += [x.mention for x in b.own + b.history]
        record = PatientRecord(patient_id, "system", encs, sources_all, mentions_all, events, [], [])
        all_problems = validate_dataset(PilotDataset(SCHEMA_VERSION, 0, "imedrecon.ingest", [record]))
        # E1 ties evidence_state to a corruption mask; ingested evidence carries the recognition-quality assessment instead (to_schema.evidence_state), so that one
        # check is counted, not reported as a defect. Every other validator finding is a real problem.
        benign = [p for p in all_problems if "differs from the corruption mask" in p]
        problems = [p for p in all_problems if p not in benign]
        cfgd = {"clear_threshold": cfg.clear_threshold, "low_threshold": cfg.low_threshold, "supported_languages": list(cfg.supported_languages),
                "min_language_probability": cfg.min_language_probability, "lexicon_entries": len(self.lexicon.entries) if self.lexicon else 0, "lexicon": getattr(self.lexicon, "label", None),
                "evidence_state_assessed_by_recognition": len(benign)}
        report = IngestReport(INGEST_VERSION, CONTRACT_VERSION, cfgd, infos, minfos, unresolved, excluded, ignored,
                              [EventInfo(n.event_id, n.status_basis, n.unresolved_fields, n.flags) for n in notes], problems)
        return IngestResult(record, report)

    def _bundle(self, stmt, unit, src, patient_id, enc_id, n, stype, surface, unresolved: list):
        mid = "M-SYS-%s-%d" % (src.source_id, n)
        try:
            b = build_mention(stmt, unit, src, patient_id, enc_id, mid, stype, self.cfg, self.lexicon, surface)
        except ValueError:
            unresolved.append(UnresolvedItem(src.source_id, unit.index, None, "identity", "identity_without_evidence", stmt.text, []))
            return None
        for u in b.unresolved:
            unresolved.append(UnresolvedItem(src.source_id, unit.index, mid, u.field, u.reason, u.raw, list(u.candidates), u.locator))
        return b

    @staticmethod
    def _minfo(b: MentionBundle) -> MentionInfo:
        m = b.mention
        return MentionInfo(m.mention_id, b.source_id, b.unit_index, b.raw, b.confidence, b.field_flags, b.flags, {f: e.evidence_state.value for f, e in m.evidence.items()},
                           b.resolution.to_json() if b.resolution is not None else None)

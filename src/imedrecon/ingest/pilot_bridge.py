"""Evaluation harness: run the ingestion layer on the E1 pilot's *recognised text* and score the result with E3. No OCR or ASR runs here.

What the system is given: for every pilot source, the text of each of its lines as the (symbolically corrupted) reference stream shows it (`observed_text`), its source id and
source type, the encounter dates, and the history rows as cells. What it is NOT given and never reads: gold events, lineage ids, event ids, pair labels, intended values.
The only link back to the gold side is evaluation-side: system mentions are re-keyed to the gold mention that sits at the same (source id, line index), so that E3 can relate the two
timelines through the mentions both cite. A mention with no unique counterpart keeps its own id (it counts as spurious, and the gold mention as unassigned).
"""
from __future__ import annotations

import dataclasses

from ..compare import agree
from ..evaluation import evaluate_dataset, registry_from_patient
from ..pilot import catalog
from ..pilot.generate import generate_pilot
from ..schema import UNMAPPED, PatientRecord, SourceType
from ..timeline import build_timeline, build_timelines
from .adapters.static import text_unit_with_geometry
from .contract import RecognizedSource
from .druglex import DrugLex
from .history import DEFAULT_COLUMNS, rows_to_source
from .pipeline import IngestPipeline, RecognizedEncounter
from .to_schema import Lexicon


def pilot_inputs(patient: PatientRecord) -> list:
    """Recognised sources of every encounter, built from mention texts only (`observed_text`), never from events or labels."""
    by_source: dict = {}
    for m in patient.mentions:
        by_source.setdefault(m.source_id, []).append(m)
    out = []
    for enc in sorted(patient.encounters, key=lambda e: e.index):
        srcs = []
        for s in [x for x in patient.sources if x.encounter_id == enc.encounter_id]:
            ms = sorted(by_source.get(s.source_id, []), key=lambda m: m.meta.line_index)
            if s.source_type == SourceType.HISTORY_RECORD:
                rows = []
                for m in ms:
                    cells = [c.strip() for c in m.observed_text.split(",")]
                    rows.append(cells)
                srcs.append(rows_to_source(rows, s.source_id, s.source_id, "pilot-text", columns=DEFAULT_COLUMNS, engine="pilot-history-cells"))
                continue
            modality = "speech" if s.source_type == SourceType.DICTATION else "document"
            units, words = [], 0
            for m in ms:
                units.append(text_unit_with_geometry(s.source_id, m.meta.line_index, m.observed_text, modality, t0=1.0, word_offset=words, language="en"))
                words += len(m.observed_text.split())
            srcs.append(RecognizedSource(s.source_id, modality, s.source_id, "pilot-text", "pilot-observed-text", None, units, False, {1: "virtual"} if modality == "document" else {}))
        out.append(RecognizedEncounter(enc.encounter_id, enc.date, srcs))
    return out


def align_mentions(system: PatientRecord, gold: PatientRecord) -> dict:
    """system mention id -> gold mention id, only where exactly one mention of each sits at the same (source id, line index)."""
    gold_at: dict = {}
    for m in gold.mentions:
        gold_at.setdefault((m.source_id, m.meta.line_index), []).append(m.mention_id)
    sys_at: dict = {}
    for m in system.mentions:
        sys_at.setdefault((m.source_id.replace("S-SYS-", "S-") if False else m.source_id, m.meta.line_index), []).append(m.mention_id)
    return {s[0]: gold_at[k][0] for k, s in sys_at.items() if len(s) == 1 and len(gold_at.get(k, [])) == 1}


def rekey(record: PatientRecord, mapping: dict) -> PatientRecord:
    """A copy of the record with mention ids replaced (events keep their own ids)."""
    r = dataclasses.replace(record)
    r.mentions = [dataclasses.replace(m, mention_id=mapping.get(m.mention_id, m.mention_id)) for m in record.mentions]
    r.events = [dataclasses.replace(e, mention_ids=[mapping.get(i, i) for i in e.mention_ids], history_mention_ids=[mapping.get(i, i) for i in e.history_mention_ids])
                for e in record.events]
    return r


FIELD_VALUE = {
    "strength": lambda m: sorted((i.strength_value, i.strength_unit) for i in m.ingredients) if "strength" in m.evidence else None,
    "frequency": lambda m: m.frequency, "dose_quantity": lambda m: (m.dose_quantity.value, m.dose_quantity.unit) if m.dose_quantity else None,
    "duration": lambda m: (m.duration.value, m.duration.unit) if m.duration else None, "formulation": lambda m: m.formulation, "food_timing": lambda m: m.food_timing,
    "route": lambda m: m.route, "status": lambda m: m.status}


def field_scores(gold: PatientRecord, system: PatientRecord, mapping: dict) -> dict:
    """Per field over aligned mentions: gold stated -> correct / wrong (a different value) / missed (nothing or unresolved), and system values with no gold value (extra).
    Gold values are the intended ones; the system read the observed (possibly corrupted) text, so `wrong` includes injected corruption it could not see through."""
    g = {m.mention_id: m for m in gold.mentions}
    out = {f: {"gold": 0, "correct": 0, "wrong": 0, "missed": 0, "extra": 0} for f in FIELD_VALUE}
    for sm in system.mentions:
        gm = g.get(mapping.get(sm.mention_id, ""))
        if gm is None:
            continue
        for f, get in FIELD_VALUE.items():
            gv, sv = (get(gm) if f in gm.evidence else None), (get(sm) if f in sm.evidence else None)
            if gv is None and sv is None:
                continue
            o = out[f]
            if gv is None:
                o["extra"] += 1
                continue
            o["gold"] += 1
            if sv is None:
                o["missed"] += 1
            elif (agree("frequency", gv, sv) if f == "frequency" else gv == sv):
                o["correct"] += 1
            else:
                o["wrong"] += 1
    return out





def identity_scores(gold: PatientRecord, system: PatientRecord, mapping: dict) -> dict:
    """Evaluation side only: the system's resolved identity against the gold identity over aligned mentions. `wrong` is a false merge or a false resolution."""
    g = {m.mention_id: m for m in gold.mentions}
    out = {"resolved_correct": 0, "wrong": 0, "left_unresolved": 0, "unmapped_correct": 0}
    for sm in system.mentions:
        gm = g.get(mapping.get(sm.mention_id, ""))
        if gm is None:
            continue
        gi, si = sorted(i.generic_id for i in gm.ingredients), sorted(i.generic_id for i in sm.ingredients)
        s_un, g_un = UNMAPPED in si, UNMAPPED in gi
        if s_un and g_un:
            out["unmapped_correct"] += 1
        elif s_un:
            out["left_unresolved"] += 1
        elif si == gi:
            out["resolved_correct"] += 1
        else:
            out["wrong"] += 1
    return out


def catalog_lexicon() -> Lexicon:
    """The pilot's placeholder catalogue as a user-supplied lexicon: generic names and brands -> generic ids. Held-out brands are left out (specification 3.3), so they stay UNMAPPED."""
    entries = {}
    for p in catalog.PRODUCTS:
        entries["+".join(p.generics)] = list(p.generics)
        for g in p.generics:
            entries.setdefault(g, [g] if len(p.generics) == 1 else None)
        for b in p.brands:
            if b not in catalog.HELD_OUT_BRANDS:
                entries[b] = list(p.generics)
    return Lexicon({k: v for k, v in entries.items() if v})


def run_pilot(dataset, pipeline: IngestPipeline | None = None):
    """(DatasetEvaluation, stats) for the ingestion of every patient of a pilot dataset."""
    pipeline = pipeline or IngestPipeline()
    refs, systems, regs = build_timelines(dataset), {}, {}
    stats = {"gold_mentions": 0, "system_mentions": 0, "aligned": 0, "unresolved": 0, "excluded": 0, "ignored_units": 0, "validation_problems": 0, "fields": {}}
    for p in dataset.patients:
        res = pipeline.ingest_recognized(p.patient_id, pilot_inputs(p))
        mapping = align_mentions(res.record, p)
        rec = rekey(res.record, mapping)
        systems[p.patient_id] = build_timeline(rec)
        regs[p.patient_id] = registry_from_patient(rec)
        stats["gold_mentions"] += len(p.mentions)
        stats["system_mentions"] += len(rec.mentions)
        stats["aligned"] += len(mapping)
        stats["unresolved"] += len(res.report.unresolved)
        stats["excluded"] += len(res.report.excluded)
        stats["ignored_units"] += len(res.report.ignored)
        stats["validation_problems"] += len(res.report.validation_problems)
        for k, v in identity_scores(p, res.record, mapping).items():
            stats.setdefault("identity", {}).setdefault(k, 0)
            stats["identity"][k] += v
        for f, d in field_scores(p, res.record, mapping).items():
            agg = stats["fields"].setdefault(f, {k: 0 for k in d})
            for k, v in d.items():
                agg[k] += v
    return evaluate_dataset(refs, systems, regs), stats


def _format(ev, st, title):
    f = lambda x: "-" if x is None else "%.3f" % x
    lines = [title,
             "  mentions: gold %d, system %d, aligned by source line %d; unresolved items %d, excluded statements %d, ignored units %d, schema problems %d" % (
                 st["gold_mentions"], st["system_mentions"], st["aligned"], st["unresolved"], st["excluded"], st["ignored_units"], st["validation_problems"]),
             "  field extraction over aligned mentions (gold stated -> correct / wrong / missed; system extra):"]
    for fld, d in st["fields"].items():
        lines.append("    %-14s gold %4d  correct %4d  wrong %3d  missed %4d  extra %3d" % (fld, d["gold"], d["correct"], d["wrong"], d["missed"], d["extra"]))
    if "identity" in st:
        lines.append("  identity over aligned mentions: " + ", ".join("%s %d" % kv for kv in st["identity"].items()))
    lines.append("  E3 (micro P / R / F1):")
    for k in ("event_pairs", "lineage_pairs", "relationships", "relationship:status_transition", "relationship:value_change", "relationship:continuation",
              "relationship:history_restatement", "relationship:omission", "substitution_links"):
        a = ev.prf[k].micro
        lines.append("    %-34s P=%s R=%s F1=%s (tp %d fp %d fn %d)" % (k, f(a.precision), f(a.recall), f(a.f1), a.tp, a.fp, a.fn))
    r = ev.rates
    lines.append("    B-cubed event F1=%s lineage F1=%s | standing agreement=%s | provenance valid=%s | invented status=%s | value choice=%s" % (
        f(ev.bcubed_macro["event"].f1), f(ev.bcubed_macro["lineage"].f1), f(r["standing_agreement"]), f(r["provenance_valid_rate"]), f(r["invented_status_rate"]), f(r["value_choice_rate"])))
    return chr(10).join(lines)


def pilot_report(seed: int = 0, n_patients: int = 20) -> str:
    ds = generate_pilot(seed, n_patients)
    head = ("Ingestion of the E1 pilot's recognised text (seed %d, %d patients), scored with E3. Synthetic text, no OCR / ASR: the numbers describe this rule-based parser on "
            "this synthetic data only (English parsing of code-switched dictation is expected to fail), not any clinical accuracy." % (seed, n_patients))
    a = _format(*run_pilot(ds), "A. no lexicon (every identity UNMAPPED; brand and generic spellings are different identities):")
    b = _format(*run_pilot(ds, IngestPipeline(lexicon=catalog_lexicon())), "B. with the pilot catalogue as a user lexicon (held-out brands stay UNMAPPED):")
    c = _format(*run_pilot(ds, IngestPipeline(lexicon=DrugLex.load())), "C. with IMR-DrugLex (curated, versioned alias table; the pilot's held-out brands are not in it):")
    return chr(10).join([head, a, b, c])

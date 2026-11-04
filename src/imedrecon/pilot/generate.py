"""Deterministic pilot generator: `generate_pilot(seed, n_patients)` -> PilotDataset. Text only; no media is produced."""
from __future__ import annotations

import hashlib
import json
import os

from ..rng import DetRng
from ..schema import (HISTORY, SCHEMA_VERSION, Cause, Encounter, EvidenceState, PatientRecord, PilotDataset, Status, dataset_to_json, sha256_text,
                      validate_dataset)
from ..compare import is_unsupported_transition
from . import build as B
from .labels import label_patient
from .plan import plan_patient

GENERATOR = "imedrecon.pilot.generate/1"
NOTES = [
    "Synthetic, text-level pilot data. No image, audio, OCR or speech model is involved; evidence locators are computed from character spans (render.py).",
    "The drug catalogue is a placeholder (invented brands, not IMR-DrugLex); strengths and frequencies are not clinical guidance; no clinical validity is claimed.",
    "Hindi and Telugu phrases are unreviewed placeholders (phrase_bank_verified = false on every mention).",
    "Nothing here is frozen. Open owner decisions (E17, TR-P2, TR-P3 and others) are not resolved by this data.",
]


def split_assignment(seed: int, n: int) -> list[str]:
    n_train, n_val = n * 60 // 100, n * 15 // 100
    names = ["train"] * n_train + ["validation"] * n_val + ["test"] * (n - n_train - n_val)
    order = DetRng(seed, "split").shuffled(list(range(n)))
    out = [""] * n
    for slot, idx in enumerate(order):
        out[idx] = names[slot]
    return out


def realised_tags(events, mentions, pairs) -> list[str]:
    tags = set()
    for p in pairs:
        if p.cause != Cause.NONE:
            tags.add(p.cause.value)
        if not p.determinable:
            tags.add("undeterminable_pair")
        if p.substitution:
            tags.add("substitution")
    for e in events:
        tags.add("status:" + e.status.value)
        if e.unmapped:
            tags.add("unmapped_brand")
        if len(e.ingredients) > 1:
            tags.add("combination")
        if e.unobservable:
            tags.add("unobservable")
        if e.encounter_ref == HISTORY and e.status == Status.UNKNOWN and not e.lineage_id.endswith("-X"):
            tags.add("silent_omission")
        if any(s == EvidenceState.DESTROYED for s in e.evidence_state.values()):
            tags.add("destroyed_evidence")
    for m in mentions:
        for c in m.corruption_mask:
            tags.add("op:" + c.operation)
        if m.meta.language != "en":
            tags.add("lang:" + m.meta.language)
    return sorted(tags)


class GeneratorInvariantError(RuntimeError):
    """The generated timeline violates a rule the generator promises to keep."""


def check_status_transitions(events, mentions):
    """A14: the planner must never produce a status transition outside the approved set (held -> stopped, a change after stopped, ...).
    Checked on the built events, for the event chain and for every history row against the event it renders."""
    ev = {e.event_id: e for e in events}
    men = {m.mention_id: m for m in mentions}
    for e in events:
        if e.previous_event_id is not None and is_unsupported_transition(ev[e.previous_event_id].status, e.status):
            raise GeneratorInvariantError("%s: unsupported status transition %s -> %s" % (e.event_id, ev[e.previous_event_id].status.value, e.status.value))
        for hid in e.history_mention_ids:
            rep = men[hid].history.represents_event_id
            if rep is not None and is_unsupported_transition(ev[rep].status, e.status):
                raise GeneratorInvariantError("%s: unsupported status transition %s -> %s (history row %s)" % (e.event_id, ev[rep].status.value, e.status.value, hid))


def generate_patient(seed: int, idx: int, split: str) -> PatientRecord:
    plan = plan_patient(seed, idx)
    pid = "P%03d" % (idx + 1)
    rng = DetRng(seed, "build", idx)
    counter = [0]
    hist_counter = [0]
    prev_events: dict = {}
    events_by_enc: list = []
    dates = [e.date for e in plan.encounters]
    sources, mentions, events, encounters = [], [], [], []
    for k, ep in enumerate(plan.encounters):
        enc_id = "E%s-%d" % (pid[1:], k + 1)
        srcs, ms, evs = B.build_encounter_items(pid, k, enc_id, ep, plan, rng.child("enc", k), counter, prev_events)
        by_lineage = {e.lineage_id: e for e in evs}
        for item in ep.items:
            if item.substitution_of is not None:
                by_lineage[item.lineage].substitution_of = by_lineage[item.substitution_of].event_id
        mentions.extend(ms)
        events.extend(evs)
        sources.extend(srcs)
        events_by_enc.append(evs)
        if k >= 1:
            hs = B.build_history_run(pid, k, enc_id, ep, plan, events_by_enc, dates, evs, rng.child("hist", k), hist_counter, mentions, events)
            if hs is not None:
                sources.append(hs)
        for e in evs:
            prev_events[e.lineage_id] = e
        encounters.append(Encounter(encounter_id=enc_id, patient_id=pid, index=k, date=ep.date, source_ids=[s.source_id for s in sources if s.encounter_id == enc_id]))
    check_status_transitions(events, mentions)
    pairs = label_patient(pid, events, mentions)
    return PatientRecord(patient_id=pid, split=split, encounters=encounters, sources=sources, mentions=mentions, events=events, pairs=pairs,
                         tags=realised_tags(events, mentions, pairs))


def generate_pilot(seed: int = 0, n_patients: int = 20) -> PilotDataset:
    splits = split_assignment(seed, n_patients)
    patients = [generate_patient(seed, i, splits[i]) for i in range(n_patients)]
    return PilotDataset(schema_version=SCHEMA_VERSION, seed=seed, generator=GENERATOR, patients=patients, notes=list(NOTES))


def dataset_hash(ds: PilotDataset) -> str:
    return sha256_text(dataset_to_json(ds))


def summary(ds: PilotDataset) -> dict:
    out = {"patients": len(ds.patients), "encounters": 0, "sources": 0, "mentions": 0, "events": 0, "pairs": 0, "by_cause": {}, "by_relation": {},
           "by_gold": {}, "by_status": {}, "by_split": {}, "undeterminable_pairs": 0, "evaluation_pairs": 0}

    def bump(d, k):
        d[k] = d.get(k, 0) + 1
    for p in ds.patients:
        out["encounters"] += len(p.encounters)
        out["sources"] += len(p.sources)
        out["mentions"] += len(p.mentions)
        out["events"] += len(p.events)
        out["pairs"] += len(p.pairs)
        bump(out["by_split"], p.split)
        for e in p.events:
            bump(out["by_status"], e.status.value)
        for q in p.pairs:
            bump(out["by_cause"], q.cause.value)
            bump(out["by_relation"], q.relation.value)
            bump(out["by_gold"], q.gold_label.value)
            out["undeterminable_pairs"] += (not q.determinable)
            out["evaluation_pairs"] += q.evaluation_pair
    return {k: (dict(sorted(v.items())) if isinstance(v, dict) else v) for k, v in out.items()}


def write_outputs(ds: PilotDataset, out_dir: str) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    text = dataset_to_json(ds)
    path = os.path.join(out_dir, "pilot_dataset.json")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    manifest = {"schema_version": ds.schema_version, "seed": ds.seed, "generator": ds.generator, "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "validation_problems": validate_dataset(ds), "summary": summary(ds)}
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest

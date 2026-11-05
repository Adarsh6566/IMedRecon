"""Evidence that gold labels are not reachable from prediction code.

Three independent checks, each reproducible from the command `python -m imrbench isolation`:
  1. STATIC   the prediction functions (`system_view`, `build_inputs`, `predict`, ...) reference none of the label-bearing attribute names (AST inspection of their source);
  2. DYNAMIC  `system_view` is run on a recording proxy of the gold patient; the exact set of attributes it touches is reported and must be a subset of the allowed ones;
  3. POISON   every label of the gold dataset (intended text, fields, event ids, evidence, events, pairs ...) is overwritten with garbage; predictions (the full ingestion result,
              record and report) must be byte-identical to those made from the real dataset.
The only gold fields the prediction layer reads are source ids, source types, encounter ids and dates, line indexes and the text of a line (which is the INPUT, not a label).
"""
from __future__ import annotations

import ast
import copy
import dataclasses
import hashlib
import inspect
import textwrap

from imedrecon.ingest.druglex import DrugLex
from imedrecon.ingest.pipeline import IngestPipeline
from imedrecon.pilot.generate import generate_pilot

from . import evaluate as E

ALLOWED_ATTRIBUTES = {"patient_id", "encounters", "encounter_id", "date", "index", "sources", "source_id", "source_type", "mentions", "meta", "line_index", "rendered_text", "observed_text"}


def static_scan() -> dict:
    """AST scan of the prediction functions: attribute names and string literals that equal a label-bearing name."""
    found, scanned = {}, {}
    for name in E.PREDICTION_FUNCTIONS:
        src = textwrap.dedent(inspect.getsource(getattr(E, name)))
        tree = ast.parse(src)
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        strs = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        bad = sorted((attrs | strs) & set(E.FORBIDDEN_IN_PREDICTION))
        scanned[name] = sorted(a for a in attrs if a in ALLOWED_ATTRIBUTES)
        if bad:
            found[name] = bad
    return {"functions": list(E.PREDICTION_FUNCTIONS), "forbidden_names": list(E.FORBIDDEN_IN_PREDICTION), "violations": found, "allowed_attributes_used": scanned}


class _Recorder:
    """Proxy that records every attribute read of the wrapped gold objects."""

    def __init__(self, obj, log):
        object.__setattr__(self, "_o", obj)
        object.__setattr__(self, "_log", log)

    def __getattr__(self, name):
        self._log.add(name)
        return _wrap(getattr(self._o, name), self._log)


def _wrap(v, log):
    if isinstance(v, (list, tuple)):
        return [_wrap(x, log) for x in v]
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return _Recorder(v, log)
    return v


def dynamic_scan(patient, attr: str) -> dict:
    log = set()
    E.system_view(_Recorder(patient, log), attr)
    return {"attributes_read": sorted(log), "outside_allowed": sorted(log - ALLOWED_ATTRIBUTES)}


def poison(dataset):
    """A copy of the dataset with every label destroyed. Texts, ids of sources, line indexes, dates and source types are left (they are the input)."""
    ds = copy.deepcopy(dataset)
    for p in ds.patients:
        p.events, p.pairs = [], []
        for m in p.mentions:
            m.event_id, m.intended_text, m.brand, m.ingredients = "POISON", "POISON", "POISON", []
            m.formulation = m.route = m.food_timing = "POISON"
            m.dose_quantity = m.frequency = m.duration = m.status = m.stated_date = m.history = None
            m.field_state, m.evidence, m.corruption_mask = {}, {}, []
            m.media_clean_ref = m.media_observed_ref = "POISON"
            m.mention_id = "POISON-%s-%d" % (m.source_id, m.meta.line_index)
    return ds


def prediction_hash(dataset, attr: str, n: int) -> str:
    pipe = IngestPipeline(lexicon=DrugLex.load())
    h = hashlib.sha256()
    for p in dataset.patients[:n]:
        h.update(E.predict(E.system_view(p, attr), attr, {}, pipe).to_json().encode("utf-8"))
    return h.hexdigest()


def poison_test(seed: int = 0, n_patients: int = 10) -> dict:
    ds = generate_pilot(seed, n_patients)
    bad = poison(ds)
    out = {}
    for attr in ("rendered_text", "observed_text"):
        a, b = prediction_hash(ds, attr, n_patients), prediction_hash(bad, attr, n_patients)
        out[attr] = {"clean_dataset": a, "poisoned_dataset": b, "identical": a == b}
    return out


def evidence(seed: int = 0, n_patients: int = 10) -> dict:
    ds = generate_pilot(seed, n_patients)
    return {"static": static_scan(), "dynamic": dynamic_scan(ds.patients[0], "rendered_text"), "poison": poison_test(seed, n_patients),
            "statement": "Prediction functions receive only the system view; gold objects are read by the scoring layer after predictions exist."}

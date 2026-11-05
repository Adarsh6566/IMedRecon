"""Gold isolation (prediction code never sees labels) and the reproducibility tooling of imrbench."""
import ast
import copy
import dataclasses
import inspect
import json
import os
import sys
import tempfile
import textwrap
import unittest

import e1_common as C

if C.ROOT not in sys.path:
    sys.path.insert(0, C.ROOT)

from imedrecon.pilot.generate import generate_pilot  # noqa: E402
from imrbench import evaluate as E, isolation as ISO, reproduce as R  # noqa: E402


class GoldIsolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = generate_pilot(0, 6)

    def test_prediction_functions_name_no_label_attribute(self):
        scan = ISO.static_scan()
        self.assertEqual(scan["violations"], {})
        for fn in E.PREDICTION_FUNCTIONS:
            tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(E, fn))))
            names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
            self.assertFalse(names & set(E.FORBIDDEN_IN_PREDICTION), (fn, names & set(E.FORBIDDEN_IN_PREDICTION)))

    def test_the_forbidden_list_covers_every_label_bearing_mention_field(self):
        m = self.ds.patients[0].mentions[0]
        inputs = {"mention_id", "patient_id", "encounter_id", "source_id", "source_type", "rendered_text", "observed_text", "meta"}
        label_like = {f.name for f in dataclasses.fields(m)} - inputs
        self.assertTrue(label_like <= set(E.FORBIDDEN_IN_PREDICTION) | {"corruption_mask"}, label_like - set(E.FORBIDDEN_IN_PREDICTION))

    def test_system_view_reads_only_allowed_attributes(self):
        rec = ISO.dynamic_scan(self.ds.patients[1], "rendered_text")
        self.assertEqual(rec["outside_allowed"], [])
        self.assertIn("rendered_text", rec["attributes_read"])
        self.assertNotIn("intended_text", rec["attributes_read"])
        self.assertNotIn("events", rec["attributes_read"])
        self.assertNotIn("pairs", rec["attributes_read"])

    def test_a_label_read_is_detected_by_the_recorder(self):
        log = set()
        proxy = ISO._wrap(self.ds.patients[0], log)
        _ = proxy.mentions[0].intended_text                       # what a leaking implementation would do
        self.assertIn("intended_text", log)
        self.assertTrue(log - ISO.ALLOWED_ATTRIBUTES)

    def test_poisoning_every_label_does_not_change_any_prediction(self):
        bad = ISO.poison(self.ds)
        p0, b0 = self.ds.patients[0].mentions[0], bad.patients[0].mentions[0]
        self.assertNotEqual(p0.intended_text, b0.intended_text)   # the poison really replaced the labels
        self.assertEqual((bad.patients[0].events, bad.patients[0].pairs), ([], []))
        for attr in ("rendered_text", "observed_text"):
            self.assertEqual(ISO.prediction_hash(self.ds, attr, 6), ISO.prediction_hash(bad, attr, 6))

    def test_predict_takes_only_the_view(self):
        params = list(inspect.signature(E.predict).parameters)
        self.assertEqual(params, ["view", "attr", "overrides", "pipeline"])
        view = E.system_view(self.ds.patients[0], "rendered_text")
        blob = json.dumps(view, default=str)
        p = self.ds.patients[0]
        for ev in p.events:
            self.assertNotIn(ev.event_id, blob)
            self.assertNotIn(ev.lineage_id, blob)
        for m in p.mentions:
            self.assertNotIn(m.mention_id, blob)
            self.assertNotIn(m.intended_text, blob.replace(m.rendered_text, "") if m.intended_text != m.rendered_text else "\0")

    def test_engine_adapters_and_ingestion_do_not_import_gold_or_evaluation_code(self):
        root = os.path.join(C.SRC, "imedrecon", "ingest")
        banned = ("imedrecon.pilot", "imedrecon.evaluation", "imedrecon.reconcile.pilot", "imrbench")
        skip = {"pilot_bridge.py", "demo.py", "__main__.py"}      # evaluation-side helpers and the CLI wrapper, not part of the prediction path
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py") and f not in skip:
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        tree = ast.parse(fh.read())
                    mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
                    rel = {m for m in mods if any(m.startswith(b) for b in banned) or m.lstrip(".").startswith(("pilot", "evaluation"))}
                    self.assertFalse(rel, (f, rel))
        with open(os.path.join(C.SRC, "imedrecon", "reconcile", "engine.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse({m for m in mods if "pilot" in m or "evaluation" in m})


class ReproducibilityTools(unittest.TestCase):
    def test_diff_reports_paths_and_ignores_volatile_fields(self):
        a = {"x": {"y": [1, 2, {"z": 3}]}, "wall_seconds": 1.0, "same": "s"}
        b = {"x": {"y": [1, 2, {"z": 4}]}, "wall_seconds": 99.0, "same": "s"}
        d = R.diff(a, b)
        self.assertEqual(d, ["/x/y[2]/z: 3 vs 4"])
        self.assertEqual(R.diff(a, copy.deepcopy(a)), [])
        self.assertEqual(R.diff({"a": 1}, {"b": 1}), ["/a: present in only one run", "/b: present in only one run"])
        self.assertEqual(R.diff([1], [1, 2]), [": length 1 vs 2"])

    def test_dump_and_load_round_trip_a_recognised_source(self):
        from imedrecon.ingest.adapters.static import StaticDocumentReader, StaticTranscriber
        for rs in (StaticDocumentReader({"a.png": [["Tab Metformin 500 mg BD", "x"]]}, confidence=0.9).read("a.png", "S1"),
                   StaticTranscriber({"a.wav": [("Start metformin 500 milligram twice a day.", 0.8)]}).transcribe("a.wav", "S2")):
            d = E.dump(rs)
            back = E.load_recognized(json.loads(json.dumps(d)))
            self.assertEqual(E.dump(back), d)
            self.assertEqual([(t[0], t[2]) for t in E.tokens_of(back)], [(t[0], t[2]) for t in E.tokens_of(rs)])

    def test_reanalysis_from_stored_dumps_reproduces_the_pipeline_result(self):
        from imedrecon.ingest.adapters.static import StaticDocumentReader
        from imedrecon.ingest.druglex import DrugLex
        from imedrecon.ingest.pipeline import IngestPipeline
        ds = generate_pilot(0, 3)
        p = ds.patients[1]
        src = next(s for s in p.sources if s.source_type.value == "rx_printed")
        lines = [m.rendered_text for m in sorted(p.mentions, key=lambda m: m.meta.line_index) if m.source_id == src.source_id]
        rs = StaticDocumentReader({"x.png": [lines]}).read("x.png", src.source_id)
        rs_back = E.load_recognized(json.loads(json.dumps(E.dump(rs))))
        pipe = IngestPipeline(lexicon=DrugLex.load())
        a = E.predict(E.system_view(p, "rendered_text"), "rendered_text", {src.source_id: rs}, pipe).to_json()
        b = E.predict(E.system_view(p, "rendered_text"), "rendered_text", {src.source_id: rs_back}, pipe).to_json()
        self.assertEqual(a, b)


class ScoringDefinitions(unittest.TestCase):
    def test_field_prf_definition(self):
        c = {"correct": 8, "wrong": 1, "extra": 1, "missed_flagged": 1, "missed_silent": 1, "no_statement": 0}
        r = E.field_prf(c)
        self.assertEqual((r["tp"], r["fp"], r["fn"]), (8, 2, 3))              # wrong counts as FP and FN; extra as FP; every miss as FN
        self.assertAlmostEqual(r["precision"], 0.8)
        self.assertAlmostEqual(r["recall"], 8 / 11)

    def test_identity_prf_definition(self):
        r = E.identity_prf({"resolved_correct": 9, "wrong": 1, "left_unresolved": 2, "unmapped_correct": 5})
        self.assertEqual((r["tp"], r["fp"], r["fn"]), (9, 1, 3))

    def test_propagation_counts_only_fields_the_clean_baseline_got_right(self):
        base = {"outcomes": {"m1|strength": "C", "m1|frequency": "W", "m2|strength": "C", "m3|strength": "C"}}
        cond = {"engine_mentions": ["m1", "m2"], "outcomes": {"m1|strength": "W", "m1|frequency": "C", "m2|strength": "NS", "m3|strength": "MS"}}
        p = E.propagation(base, cond)
        self.assertEqual(p["base_correct_fields"], 2)                          # m1|strength and m2|strength; m3 is not an engine-read line; m1|frequency was wrong in the baseline
        self.assertEqual(p["outcomes"]["misread (wrong value stated)"], 1)
        self.assertEqual(p["outcomes"]["whole line produced no statement"], 1)
        self.assertEqual(p["outcomes"]["preserved"], 0)


if __name__ == "__main__":
    unittest.main()

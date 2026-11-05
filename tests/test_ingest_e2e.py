"""End-to-end ingestion: a synthetic three-encounter example (text level, deterministic), the real adapters on synthetic files, independence from the gold side, and the E3 harness."""
import ast
import copy
import json
import os
import sys
import tempfile
import unittest

import e1_common as C
import ingest_helpers as H
from imedrecon import schema as S
from imedrecon.evaluation import evaluation_hash, evaluation_to_json
from imedrecon.ingest import demo, pilot_bridge
from imedrecon.ingest.adapters.ghostscript_pdf import ghostscript_available
from imedrecon.ingest.adapters.whisper_asr import whisper_available
from imedrecon.ingest.adapters.windows_ocr import windows_ocr_available
from imedrecon.ingest.pipeline import IngestPipeline
from imedrecon.timeline import Origin, Standing, TransitionKind, timeline_to_json

St = S.Status
INGEST_DIR = os.path.join(C.SRC, "imedrecon", "ingest")


def three_encounters():
    return [
        H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg 1 tab BD after food x 30 days", "Tab. Amlodipine 5 mg OD", "Cap. Omeprazole 20 mg OD before food"],
                    speech=["Start tablet metformin 500 milligram twice a day after food for thirty days. Start amlodipine 5 milligram once daily."]),
        H.encounter("E2", "2025-04-07", rx=["Tab. Metformin 1000 mg 1 tab BD after food", "STOP Tab. Amlodipine 5 mg", "Cap. Omeprazole 20 mg OD before food"],
                    speech=["Increase metformin to one thousand milligram twice a day. Stop amlodipine. Continue omeprazole twenty milligram once daily."],
                    history=[["2025-01-06", "Metformin", "500 mg", "BD", "30 days", "Active", ""], ["2025-01-06", "Amlodipine", "5 mg", "OD", "", "Active", ""],
                             ["2025-01-06", "Omeprazole", "20 mg", "OD", "", "Active", ""]]),
        H.encounter("E3", "2025-07-14", rx=["Cap. Omeprazole 40 mg OD before food", "Tab. Paracetamol 500 mg TDS x 5 days"],
                    speech=["Do not take amlodipine. Omeprazole twenty milligram once daily. Start paracetamol five hundred milligram three times a day."],
                    history=[["2025-01-06", "Metformin", "1000 mg", "BD", "", "Active", ""], ["2025-01-06", "Amlodipine", "5 mg", "OD", "", "Stopped", "2025-04-07"],
                             ["2025-01-06", "Omeprazole", "20 mg", "OD", "", "Active", ""]]),
    ]


class SyntheticEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = H.ingest(three_encounters(), patient="DEMO")
        cls.tl = cls.res.timeline()

    def status(self, name, enc):
        return H.event_of(self.res, name, enc).status

    def test_valid_record_and_a_clean_timeline(self):
        self.assertEqual(self.res.report.validation_problems, [])
        self.assertEqual([i.code for i in self.tl.issues], ["undetermined_transition"])   # omeprazole: unknown (no earlier record) -> active cannot be read as a transition
        self.assertEqual(self.tl.order_basis, "date")
        self.assertEqual([p.encounter_id for p in self.tl.points], ["E1", "E2", "E3"])

    def test_statuses_across_modalities(self):
        self.assertEqual([self.status(n, "E1") for n in ("metformin", "amlodipine", "omeprazole")], [St.STARTED, St.STARTED, St.UNKNOWN])
        self.assertEqual([self.status(n, "E2") for n in ("metformin", "amlodipine", "omeprazole")], [St.CHANGED, St.STOPPED, St.ACTIVE])
        self.assertEqual(H.event_of(self.res, "metformin", "E2").previous_values, {"strength": "500mg"})
        self.assertEqual(self.status("paracetamol", "E3"), St.STARTED)

    def test_modalities_of_one_event_are_joined_with_all_evidence(self):
        e = H.event_of(self.res, "metformin", "E1")
        types = {m.source_type for m in self.res.record.mentions if m.mention_id in e.mention_ids}
        self.assertEqual(types, {S.SourceType.RX_PRINTED, S.SourceType.DICTATION})
        self.assertEqual(sorted(e.stated_fields), sorted(["identity", "strength", "formulation", "dose_quantity", "frequency", "food_timing", "duration", "status"]))

    def test_the_conflict_is_kept_and_the_negated_drug_is_not_prescribed(self):
        e = H.event_of(self.res, "omeprazole", "E3")
        self.assertEqual(e.disputed_values["strength"], ["20mg", "40mg"])
        entry = next(en for pt in self.tl.points for en in pt.entries if en.event_id == e.event_id)
        self.assertEqual((entry.fields["strength"].resolution, entry.fields["strength"].value), ("disputed", None))
        self.assertEqual([x.reason for x in self.res.report.excluded], ["negated"])
        self.assertEqual([p.lineage_id for p in self.res.record.events if p.encounter_ref == "E3" and "amlodipine" in p.lineage_id], [])

    def test_silent_omission_and_stopped_drugs_in_the_history_record(self):
        e3 = self.tl.points[2]
        by = {en.lineage_id: en for en in e3.entries if en.origin == Origin.HISTORY_ONLY}
        self.assertEqual(by["L-SYS-unmapped_metformin"].standing, Standing.UNKNOWN)       # on the record, absent from E3, no cue: not read as stopped
        self.assertEqual(by["L-SYS-unmapped_amlodipine"].standing, Standing.HISTORICAL)   # stopped on 2025-04-07
        kinds = {t.kind for tr in self.tl.lineages for t in tr.transitions}
        self.assertTrue({TransitionKind.OMISSION, TransitionKind.HISTORY_RESTATEMENT, TransitionKind.VALUE_CHANGE, TransitionKind.STATUS_TRANSITION} <= kinds)

    def test_every_value_in_the_timeline_cites_evidence_that_exists(self):
        regs = {m.mention_id: m for m in self.res.record.mentions}
        n = 0
        for pt in self.tl.points:
            for en in pt.entries:
                for f, fv in en.fields.items():
                    self.assertTrue(fv.evidence, (en.event_id, f))
                    for ref in fv.evidence:
                        self.assertEqual(ref.evidence, regs[ref.mention_id].evidence[f])
                        n += 1
        self.assertGreater(n, 60)

    def test_identical_input_gives_identical_json(self):
        again = H.ingest(three_encounters(), patient="DEMO")
        self.assertEqual(again.to_json(), self.res.to_json())
        self.assertEqual(timeline_to_json(again.timeline()), timeline_to_json(self.tl))


def _real_components():
    if not (windows_ocr_available() and ghostscript_available() and whisper_available("small")):
        return False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            demo.synthesize_speech(os.path.join(tmp, "t.wav"), "test")
        return True
    except Exception:
        return False


@unittest.skipUnless(_real_components(), "Windows OCR, Ghostscript, a cached faster-whisper 'small' model and Windows speech synthesis are needed")
class RealAdaptersOnSyntheticFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.manifest = demo.make_demo_inputs(cls.tmp.name)
        cls.out = demo.run_manifest(cls.manifest, cls.tmp.name)
        cls.res, cls.tl = cls.out["result"], cls.out["timeline"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_each_input_kind_was_read_by_its_engine(self):
        engines = {s.source_id.split("-")[-1][:2] + os.path.splitext(s.path)[1]: s.engine for s in self.res.report.sources}
        self.assertEqual(engines["RX.png"], "windows-media-ocr")
        self.assertEqual(engines["RX.pdf"], "ghostscript-pdf")
        self.assertEqual(engines["DI.wav"], "faster-whisper")
        self.assertEqual(engines["HI.csv"], "structured-csv")
        self.assertTrue(all(len(s.sha256) == 64 for s in self.res.report.sources))
        notes = " ".join(n for s in self.res.report.sources for n in s.notes)
        self.assertIn("no text layer", notes)                         # the image-only PDF was rasterised and read by OCR

    def test_the_main_results_survive_real_recognition(self):
        ev = lambda name, enc: H.event_of(self.res, name, enc)
        self.assertEqual((ev("metformin", "E1").status, ev("metformin", "E2").status), (St.STARTED, St.CHANGED))
        self.assertEqual(ev("amlodipine", "E2").status, St.STOPPED)
        self.assertEqual(ev("paracetamol", "E3").status, St.STARTED)
        om = ev("omeprazole", "E3")
        self.assertEqual(om.disputed_values.get("strength"), ["20mg", "40mg"])
        self.assertEqual(self.res.report.validation_problems, [])

    def test_provenance_from_every_modality(self):
        by_type = {}
        for m in self.res.record.mentions:
            by_type.setdefault(m.source_type, []).append(m)
            for f, ev in m.evidence.items():
                self.assertTrue(m.rendered_text[ev.text_span[0]:ev.text_span[1]].strip())
        box = next(m for m in by_type[S.SourceType.RX_PRINTED] if "strength" in m.evidence).evidence["strength"].locator
        span = next(m for m in by_type[S.SourceType.DICTATION] if "strength" in m.evidence).evidence["strength"].locator
        rec = next(m for m in by_type[S.SourceType.HISTORY_RECORD] if "strength" in m.evidence).evidence["strength"].locator
        self.assertEqual((box.kind, span.kind, rec.kind), (S.LocatorKind.BOX, S.LocatorKind.SPAN, S.LocatorKind.RECORD))
        self.assertLess(span.t_start, span.t_end)
        self.assertEqual(rec.column, "strength")

    def test_asr_confidence_is_kept(self):
        speech = [i for i in self.res.report.mentions if "DI" in i.source_id]
        confs = [c for i in speech for c in i.confidence.values() if c is not None]
        self.assertTrue(confs and all(0.0 <= c <= 1.0 for c in confs))

    def test_files_are_written(self):
        for n in ("patient_record.json", "ingest_report.json", "timeline.json"):
            self.assertTrue(os.path.getsize(os.path.join(self.tmp.name, n)) > 100)
        with open(os.path.join(self.tmp.name, "patient_record.json"), encoding="utf-8") as fh:
            ds = S.dataset_from_json(fh.read())
        problems = S.validate_dataset(ds)
        self.assertEqual([p for p in problems if "differs from the corruption mask" not in p], [])    # the one E1 check that does not apply to recognised evidence


class Independence(unittest.TestCase):
    def modules(self):
        return [f for f in os.listdir(INGEST_DIR) if f.endswith(".py")] + ["adapters/" + f for f in os.listdir(os.path.join(INGEST_DIR, "adapters")) if f.endswith(".py")]

    def test_the_ingestion_layer_does_not_import_the_generator_or_the_gold_labeller(self):
        for f in self.modules():
            if f == "pilot_bridge.py":
                continue           # the evaluation harness; it is checked separately below
            with open(os.path.join(INGEST_DIR, f), encoding="utf-8") as fh:
                text = fh.read()
            for node in ast.parse(text).body:
                mods = [a.name for a in node.names] if isinstance(node, ast.Import) else ([node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                for m in mods:
                    self.assertNotIn("pilot", m, f)
                    self.assertNotIn("labels", m, f)
                    if isinstance(node, ast.ImportFrom) and node.level == 0 and m:
                        self.assertIn(m.split(".")[0], sys.stdlib_module_names, f)
                    if isinstance(node, ast.Import):
                        self.assertTrue(all(a.name.split(".")[0] in sys.stdlib_module_names for a in node.names), f)
            for banned in ("generate_pilot", "label_patient", "PairLabel"):
                self.assertNotIn(banned, text, f)

    def test_heavy_components_are_imported_lazily(self):
        for f, mod in (("adapters/whisper_asr.py", "faster_whisper"), ("demo.py", "PIL")):
            with open(os.path.join(INGEST_DIR, f), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
            names = [a.name for n in top for a in n.names] + [n.module or "" for n in top if isinstance(n, ast.ImportFrom)]
            self.assertFalse(any(x.split(".")[0] == mod for x in names), f)

    def test_the_harness_reads_no_gold_events_pairs_or_lineage_when_building_system_input(self):
        with open(os.path.join(INGEST_DIR, "pilot_bridge.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        banned = {"events", "pairs", "event_id", "lineage_id", "previous_event_id", "substitution_of", "disputed_values", "gold_label", "relation", "cause"}
        for fn in tree.body:
            if isinstance(fn, ast.FunctionDef) and fn.name in ("pilot_inputs", "align_mentions", "field_scores"):
                used = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
                self.assertFalse(used & banned, (fn.name, used & banned))

    def test_ingestion_gives_the_same_record_when_the_gold_events_and_pairs_are_deleted(self):
        ds = copy.deepcopy(C.dataset(0))
        full = {p.patient_id: IngestPipeline().ingest_recognized(p.patient_id, pilot_bridge.pilot_inputs(p)).to_json() for p in ds.patients[:6]}
        for p in ds.patients:
            p.events, p.pairs = [], []
            for m in p.mentions:
                m.event_id = ""
        stripped = {p.patient_id: IngestPipeline().ingest_recognized(p.patient_id, pilot_bridge.pilot_inputs(p)).to_json() for p in ds.patients[:6]}
        self.assertEqual(full, stripped)


class PilotHarness(unittest.TestCase):
    def test_runs_scores_and_is_deterministic(self):
        ds = C.dataset(0)
        small = S.PilotDataset(ds.schema_version, ds.seed, ds.generator, ds.patients[:5], ds.notes)
        ev1, st1 = pilot_bridge.run_pilot(small)
        ev2, st2 = pilot_bridge.run_pilot(small)
        self.assertEqual(evaluation_to_json(ev1), evaluation_to_json(ev2))
        self.assertEqual(st1, st2)
        self.assertEqual(ev1.rates["provenance_valid_rate"], 1.0)           # every relationship the system proposes cites existing evidence
        self.assertEqual(st1["validation_problems"], 0)
        self.assertGreater(st1["aligned"], 0.7 * st1["gold_mentions"])
        self.assertEqual(ev1.rates["invented_status_rate"], 0.0)
        for f in ("strength", "frequency", "status"):
            d = st1["fields"][f]
            self.assertEqual(d["gold"], d["correct"] + d["wrong"] + d["missed"])

    def test_a_lexicon_only_helps_linking_it_never_changes_what_was_read(self):
        ds = S.PilotDataset("x", 0, "x", C.dataset(0).patients[:8], [])
        _, plain = pilot_bridge.run_pilot(ds)
        _, lex = pilot_bridge.run_pilot(ds, IngestPipeline(lexicon=pilot_bridge.catalog_lexicon()))
        self.assertEqual({f: d["gold"] for f, d in plain["fields"].items()}, {f: d["gold"] for f, d in lex["fields"].items()})
        for f in ("frequency", "dose_quantity", "duration", "food_timing", "status"):
            self.assertEqual(plain["fields"][f], lex["fields"][f], f)

    def test_the_catalogue_lexicon_leaves_held_out_brands_unmapped(self):
        lex = pilot_bridge.catalog_lexicon()
        self.assertIsNone(lex.resolve("Metforix"))
        self.assertEqual(lex.resolve("Glucora-G"), ["metformin", "glimepiride"])
        self.assertEqual(lex.resolve("TAB. glimepiride"), ["glimepiride"])

    def test_the_report_is_text_and_names_its_limits(self):
        text = pilot_bridge.pilot_report(0, 4)
        self.assertIn("not any clinical accuracy", text)
        self.assertIn("no lexicon", text)
        self.assertIn("E3 (micro P / R / F1)", text)


if __name__ == "__main__":
    unittest.main()

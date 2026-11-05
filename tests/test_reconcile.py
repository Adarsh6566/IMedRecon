"""Cross-modal reconciliation: agreement, conflicting strengths, status disagreement, temporal change, unresolved identities, missing and insufficient evidence,
provenance of every compared value, E2/E3 integration and independence from the gold side."""
import ast
import copy
import dataclasses
import json
import os
import unittest

import e1_common as C
import ingest_helpers as H
from imedrecon import schema as S
from imedrecon.evaluation import evaluation_to_json
from imedrecon.ingest import pilot_bridge
from imedrecon.ingest.druglex import DrugLex
from imedrecon.ingest.pipeline import IngestPipeline
from imedrecon.pilot.generate import generate_pilot
from imedrecon.reconcile import Outcome, reconcile
from imedrecon.reconcile import pilot as RP
from imedrecon.timeline import build_timeline

LEX = DrugLex.load()


def run(encs):
    res = H.ingest(encs, IngestPipeline(lexicon=LEX))
    return res, reconcile(res.record, res.timeline())


def med(rec, ident, enc, origin="own_sources"):
    hits = [m for m in rec.medications if m.identity == ident and m.encounter_id == enc and m.origin == origin]
    assert len(hits) == 1, [(m.identity, m.encounter_id, m.origin) for m in rec.medications]
    return hits[0]


def kinds(rec, category=None):
    return [c.kind for c in rec.cases if category is None or c.category == category]


class WithinEncounter(unittest.TestCase):
    def test_agreement_across_document_and_dictation_keeps_both_sources(self):
        res, rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD after food"], speech=["Start metformin 500 milligram twice a day."])])
        m = med(rec, "metformin", "E1")
        for f in ("strength", "frequency"):
            ff = m.fields[f]
            self.assertEqual(ff.outcome, Outcome.AGREEMENT, f)
            self.assertEqual({v.source_type for v in ff.values}, {"rx_printed", "dictation"})
        self.assertEqual(m.fields["food_timing"].outcome, Outcome.SINGLE_SOURCE)
        self.assertEqual(m.fields["food_timing"].missing_from, ["S-E1-DI"])                 # one source states it, the other lacks it: reported, not an error
        self.assertIn("field_missing_in_source", kinds(rec, "missing"))
        self.assertEqual(rec.summary["pairs"].get("contradiction", 0), 0)

    def test_coarser_frequency_agrees_with_a_finer_one(self):
        _, rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg 1-0-1"], speech=["Start metformin 500 milligram twice a day."])])
        self.assertEqual(med(rec, "metformin", "E1").fields["frequency"].outcome, Outcome.AGREEMENT)

    def test_conflicting_strengths_are_kept_not_chosen(self):
        res, rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Omeprazole 40 mg OD"], speech=["Start omeprazole 20 milligram once a day."])])
        m = med(rec, "omeprazole", "E1")
        ff = m.fields["strength"]
        self.assertEqual(ff.outcome, Outcome.CONTRADICTION)
        self.assertEqual(sorted(v.value for v in ff.values), ["20mg", "40mg"])
        self.assertEqual({v.source_type for v in ff.values}, {"rx_printed", "dictation"})
        self.assertIn("field_contradiction", kinds(rec, "contradiction"))
        self.assertEqual(m.fields["frequency"].outcome, Outcome.AGREEMENT)                    # other fields are compared independently
        pair = next(p for p in rec.pairs if p.kind == "within")
        self.assertEqual((pair.relation, pair.differing_fields), ("contradiction", ["strength"]))
        ev = res.record.events[0]
        self.assertEqual(ev.disputed_values["strength"], sorted(ev.disputed_values["strength"]))     # the event itself also holds both candidates

    def test_status_disagreement_between_sources(self):
        _, rec = run([H.encounter("E1", "2025-01-06", rx=["Cont. Tab. Amlodipine 5 mg OD"], speech=["Stop amlodipine."])])
        m = med(rec, "amlodipine", "E1")
        self.assertEqual(m.fields["status"].outcome, Outcome.CONTRADICTION)
        self.assertEqual(m.status, "unknown")                                                  # the event does not pick a side either
        self.assertTrue(any("status" in c.detail for c in rec.cases if c.category == "contradiction"))

    def test_status_agreement(self):
        _, rec = run([H.encounter("E1", "2025-01-06", rx=["STOP Tab. Amlodipine 5 mg"], speech=["Stop amlodipine."])])
        self.assertEqual(med(rec, "amlodipine", "E1").fields["status"].outcome, Outcome.AGREEMENT)

    def test_duplicate_line_in_one_source_is_not_a_second_source(self):
        _, rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD", "Tab. Metformin 500 mg BD"])])
        m = med(rec, "metformin", "E1")
        self.assertEqual(m.fields["strength"].outcome, Outcome.SINGLE_SOURCE)
        self.assertEqual([p.relation for p in rec.pairs], ["duplicate"])


class History(unittest.TestCase):
    def enc(self, rx, speech=None, hist=None):
        return [H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD"]),
                H.encounter("E2", "2025-04-07", rx=rx, speech=speech, history=hist or [["2025-01-06", "Metformin", "500 mg", "BD", "", "Active", ""]])]

    def test_history_difference_with_prescribed_change_is_a_temporal_change(self):
        _, rec = run(self.enc(["Tab. Metformin 1000 mg BD"], ["Increase metformin to one thousand milligram twice a day."]))
        m = med(rec, "metformin", "E2")
        ff = m.fields["strength"]
        self.assertEqual(ff.outcome, Outcome.TEMPORAL_CHANGE)
        self.assertEqual({(v.role, v.value) for v in ff.values}, {("current", "1000mg"), ("history", "500mg")})
        hist = next(v for v in ff.values if v.role == "history")
        self.assertEqual((hist.source_type, hist.locator["kind"], hist.locator["column"]), ("history_record", "record", "strength"))
        self.assertEqual(m.fields["frequency"].outcome, Outcome.AGREEMENT)                     # unchanged fields still agree with the history row
        self.assertIn("history_change", kinds(rec, "temporal_change"))
        self.assertIn("temporal_change", [p.relation for p in rec.pairs if p.kind == "history"])

    def test_history_difference_with_no_evidence_stays_unresolved(self):
        _, rec = run(self.enc([], ["Metformin 1000 milligram twice a day."], [["2025-01-06", "Metformin", "500 mg", "BD", "", "Active", ""]]))
        m = med(rec, "metformin", "E2")
        self.assertEqual(m.fields["strength"].outcome, Outcome.UNEVIDENCED_DIFFERENCE)
        self.assertIn("unevidenced_difference", kinds(rec, "unresolved"))
        self.assertEqual([p.relation for p in rec.pairs if p.kind == "history"], ["unresolved"])

    def test_history_only_medication_is_reported_not_promoted(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD"], history=[["2024-11-01", "Amlodipine", "5 mg", "OD", "", "Stopped", "2024-12-01"]])]
        _, rec = run(encs)
        m = med(rec, "amlodipine", "E1", "history_only")
        self.assertEqual((m.status, m.flags), ("historical", ["history_only"]))
        self.assertIn("no_current_evidence", kinds(rec, "unresolved"))

    def test_undated_conflicting_history_row_is_paired_unresolved(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD"], history=[["", "Metformin", "850 mg", "BD", "", "Active", ""]])]
        _, rec = run(encs)
        self.assertIn("undated_conflicting_row", kinds(rec, "unresolved"))
        self.assertIn("unresolved", [p.relation for p in rec.pairs])


class AcrossEncounters(unittest.TestCase):
    def test_evidenced_change_and_status_transition(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Start Tab. Metformin 500 mg BD", "Start Tab. Amlodipine 5 mg OD"]),
                H.encounter("E2", "2025-04-07", rx=["Increase Tab. Metformin 1000 mg BD", "STOP Tab. Amlodipine 5 mg"])]
        res, rec = run(encs)
        steps = {s.lineage_id.split("-")[-1]: s for s in rec.steps}
        met, aml = steps["metformin"], steps["amlodipine"]
        self.assertEqual((met.status_outcome, {c.field: c.outcome for c in met.changes}["strength"]), ("temporal_change", "temporal_change"))
        self.assertEqual({c.field: c.outcome for c in met.changes}["frequency"], "unchanged")
        self.assertEqual(aml.status_outcome, "temporal_change")
        self.assertEqual(aml.transition_kind, "status_transition")
        for c in met.changes:
            for v in c.earlier + c.later:
                self.assertTrue(v.source_id and v.locator and v.mention_id)

    def test_value_difference_under_an_unchanged_status_is_not_called_a_change(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Start Tab. Metformin 500 mg BD"]), H.encounter("E2", "2025-04-07", rx=["Cont. Tab. Metformin 1000 mg BD"])]
        _, rec = run(encs)
        st = rec.steps[0]
        self.assertEqual({c.field: c.outcome for c in st.changes}["strength"], "unevidenced_difference")
        self.assertIn("unevidenced_difference", kinds(rec, "unresolved"))

    def test_disputed_value_is_undetermined_across_encounters(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Start Tab. Omeprazole 20 mg OD"]),
                H.encounter("E2", "2025-04-07", rx=["Cont. Tab. Omeprazole 40 mg OD"], speech=["Continue omeprazole 20 milligram once a day."])]
        _, rec = run(encs)
        self.assertEqual({c.field: c.outcome for c in rec.steps[0].changes}["strength"], "undetermined")

    def test_silent_omission_is_not_a_stop(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Start Tab. Metformin 500 mg BD", "Start Tab. Amlodipine 5 mg OD"]), H.encounter("E2", "2025-04-07", rx=["Cont. Tab. Metformin 500 mg BD"],
                history=[["2025-01-06", "Metformin", "500 mg", "BD", "", "Active", ""]])]
        _, rec = run(encs)
        self.assertEqual([c.encounter_id for c in rec.cases if c.kind == "silent_encounter" and c.subject_id.endswith("amlodipine")], ["E2"])
        self.assertEqual([s for s in rec.steps if s.lineage_id.endswith("amlodipine")], [])           # no stop is invented
        self.assertFalse(any(c.kind == "status_transition" for c in rec.cases))


class Unresolved(unittest.TestCase):
    def test_unresolved_identities_are_reported_and_never_matched(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Tab. Zentora 10 mg OD", "Tab. Glim 1 mg OD"], speech=["Start zentora 10 milligram once a day."])]
        _, rec = run(encs)
        ids = sorted(m.identity for m in rec.medications)
        self.assertEqual(ids, ["UNMAPPED:glim", "UNMAPPED:zentora"])
        self.assertTrue(all(not m.identity_resolved and "identity_unresolved" in m.flags for m in rec.medications))
        self.assertEqual(kinds(rec).count("identity_unresolved"), 2)
        zen = next(m for m in rec.medications if m.identity.endswith("zentora"))
        self.assertEqual(zen.fields["strength"].outcome, Outcome.AGREEMENT)                    # the same WRITTEN name is compared; nothing else is merged into it

    def test_look_alike_names_are_not_reconciled_with_each_other(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Tab. Glimera 1 mg OD"], speech=["Start glumera one milligram once a day."])]
        _, rec = run(encs)
        self.assertEqual(sorted(m.identity for m in rec.medications), ["glimepiride", "glipizide"])
        self.assertEqual(rec.pairs, [])

    def test_missing_field_in_every_source_is_not_invented(self):
        _, rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg"])])
        ff = med(rec, "metformin", "E1").fields["frequency"]
        self.assertEqual((ff.outcome, ff.values), (Outcome.MISSING, []))

    def test_insufficient_evidence_is_not_compared(self):
        res, _ = run([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD"], speech=["Start metformin 1000 milligram twice a day."])])
        rec_ = copy.deepcopy(res.record)
        for m in rec_.mentions:
            if m.source_type == S.SourceType.DICTATION and "strength" in m.evidence:
                m.evidence["strength"].evidence_state = S.EvidenceState.DESTROYED
        out = reconcile(rec_)
        ff = med(out, "metformin", "E1").fields["strength"]
        self.assertNotEqual(ff.outcome, Outcome.CONTRADICTION)
        self.assertEqual(ff.outcome, Outcome.SINGLE_SOURCE)
        # when the only stating evidence is destroyed, nothing is claimed
        for m in rec_.mentions:
            if m.source_type == S.SourceType.RX_PRINTED and "strength" in m.evidence:
                m.evidence["strength"].evidence_state = S.EvidenceState.DESTROYED
        self.assertEqual(med(reconcile(rec_), "metformin", "E1").fields["strength"].outcome, Outcome.INSUFFICIENT_EVIDENCE)
        self.assertIn("unresolved", [p.relation for p in reconcile(rec_).pairs])

    def test_unreadable_statement_field_is_insufficient_evidence(self):
        res, rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg once weekly"])])
        self.assertEqual(med(rec, "metformin", "E1").fields["frequency"].outcome, Outcome.INSUFFICIENT_EVIDENCE)

    def test_low_confidence_evidence_is_weak(self):
        _, rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD"], rx_conf=0.5, speech=["Start metformin 500 milligram twice a day."], speech_conf=0.5)])
        ff = med(rec, "metformin", "E1").fields["strength"]
        self.assertEqual((ff.outcome, ff.weak), (Outcome.AGREEMENT, True))


class Provenance(unittest.TestCase):
    def build(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Start Tab. Metformin 500 mg BD after food", "Tab. Zentora 10 mg OD"], speech=["Start metformin 500 milligram twice a day."]),
                H.encounter("E2", "2025-04-07", rx=["Increase Tab. Metformin 1000 mg BD"], speech=["Increase metformin to one thousand milligram twice a day."],
                            history=[["2025-01-06", "Metformin", "500 mg", "BD", "", "Active", ""]])]
        return run(encs)

    def test_every_compared_value_points_at_real_evidence(self):
        res, rec = self.build()
        men = {m.mention_id: m for m in res.record.mentions}
        n = 0
        def check(v):
            nonlocal n
            m = men[v.mention_id]
            self.assertEqual(m.rendered_text[v.char_span[0]:v.char_span[1]], v.text)
            self.assertEqual(v.source_id, m.source_id)
            self.assertTrue(v.locator["kind"] in ("box", "span", "record"))
            n += 1
        for med_ in rec.medications:
            for ff in med_.fields.values():
                for v in ff.values:
                    check(v)
        for st in rec.steps:
            for c in st.changes:
                for v in c.earlier + c.later:
                    check(v)
        self.assertGreater(n, 20)

    def test_output_is_json_and_deterministic(self):
        _, a = self.build()
        _, b = self.build()
        ja, jb = (json.dumps(S.to_jsonable(x), sort_keys=True) for x in (a, b))
        self.assertEqual(ja, jb)
        self.assertIn("rx_printed", ja)

    def test_reconciliation_does_not_change_the_record_or_the_timeline(self):
        res, _ = self.build()
        before = json.dumps(S.to_jsonable(res.record), sort_keys=True)
        tl_before = evaluation_hash_of(res)
        reconcile(res.record)
        self.assertEqual(json.dumps(S.to_jsonable(res.record), sort_keys=True), before)
        self.assertEqual(evaluation_hash_of(res), tl_before)


def evaluation_hash_of(res):
    from imedrecon.timeline import timeline_to_json
    return timeline_to_json(build_timeline(res.record))


class GoldIndependence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = generate_pilot(0, 10)

    def test_reconciliation_ignores_gold_events_pairs_and_ids(self):
        p = self.ds.patients[1]
        pipe = IngestPipeline(lexicon=LEX)
        a = pipe.ingest_recognized(p.patient_id, pilot_bridge.pilot_inputs(p))
        q = copy.deepcopy(p)
        q.events, q.pairs = [], []
        b = pipe.ingest_recognized(q.patient_id, pilot_bridge.pilot_inputs(q))
        self.assertEqual(json.dumps(S.to_jsonable(reconcile(a.record)), sort_keys=True), json.dumps(S.to_jsonable(reconcile(b.record)), sort_keys=True))

    def test_engine_imports_no_gold_side_module(self):
        base = os.path.join(C.SRC, "imedrecon", "reconcile")
        for name in ("engine.py", "model.py"):
            with open(os.path.join(base, name), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            for bad in ("pilot", "labels", "generate", "evaluation", "catalog"):
                self.assertFalse(any(bad in m for m in mods), (name, bad, mods))

    def test_pair_scoring_against_gold_runs_and_is_deterministic(self):
        sc, systems = RP.run(self.ds, LEX)
        sc2, _ = RP.run(self.ds, LEX)
        self.assertEqual(sc["confusion"], sc2["confusion"])
        self.assertGreater(sc["matched"], 100)
        # same-encounter relations that the system reports agree with the gold relation far more often than chance
        diag = sum(sc["confusion"][r][r] for r in RP.RELATIONS)
        self.assertGreater(diag / sc["matched"], 0.6)

    def test_e3_still_scores_the_same_system_records(self):
        ev, st = pilot_bridge.run_pilot(self.ds, IngestPipeline(lexicon=LEX))
        self.assertEqual(st["validation_problems"], 0)
        self.assertEqual(ev.rates["provenance_valid_rate"], 1.0)
        self.assertEqual(ev.rates["invented_status_rate"], 0.0)
        ev2, _ = pilot_bridge.run_pilot(self.ds, IngestPipeline(lexicon=LEX))
        self.assertEqual(evaluation_to_json(ev), evaluation_to_json(ev2))


if __name__ == "__main__":
    unittest.main()

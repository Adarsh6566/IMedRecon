"""Regression tests for the reconciliation refinements: possible_recognition_error flag, routine-missing summary, conservative duplicates, identity links, and the
parser fixes behind the pair-coverage gap (spurious statements, known-name anchors)."""
import json
import unittest

import e1_common as C  # noqa: F401
import ingest_helpers as H
from imedrecon import schema as S
from imedrecon.ingest import pilot_bridge
from imedrecon.ingest.adapters.static import text_unit_with_geometry
from imedrecon.ingest.druglex import DrugLex
from imedrecon.ingest.parse import ExtractionConfig, extract_statements
from imedrecon.ingest.pipeline import IngestPipeline
from imedrecon.pilot.generate import generate_pilot
from imedrecon.reconcile import Outcome, reconcile
from imedrecon.reconcile import pilot as RP
from imedrecon.reconcile.__main__ import format_reconciliation

LEX = DrugLex.load()


def run(encs):
    res = H.ingest(encs, IngestPipeline(lexicon=LEX))
    return res, reconcile(res.record, res.timeline())


def med(rec, ident, enc="E1"):
    return next(m for m in rec.medications if m.identity == ident and m.encounter_id == enc and m.origin == "own_sources")


def two_source(rx, speech, rx_conf=None, speech_conf=None):
    return run([H.encounter("E1", "2025-01-06", rx=[rx], speech=[speech], rx_conf=rx_conf, speech_conf=speech_conf)])


class RecognitionErrorFlag(unittest.TestCase):
    def test_single_character_difference_in_degraded_evidence_is_flagged_and_still_a_contradiction(self):
        res, rec = two_source("Tab. Metformin 500 mg BD", "Start metformin fifty milligram twice a day.")
        ff = med(rec, "metformin").fields["strength"]
        self.assertEqual(ff.outcome, Outcome.CONTRADICTION)                                       # the contradiction is intact
        self.assertEqual(sorted(v.value for v in ff.values), ["500mg", "50mg"])                    # both values kept, none chosen
        self.assertEqual(ff.warnings, ["possible_recognition_error"])
        self.assertIn("single_character_difference", ff.warning_detail[0])
        case = next(c for c in rec.cases if c.kind == "field_contradiction")
        self.assertEqual((case.category, case.warnings), ("contradiction", ["possible_recognition_error"]))
        pair = next(p for p in rec.pairs if p.kind == "within")
        self.assertEqual((pair.relation, pair.warnings), ("contradiction", ["possible_recognition_error"]))
        self.assertEqual(res.record.events[0].disputed_values["strength"], sorted(res.record.events[0].disputed_values["strength"]))
        self.assertNotIn("strength", [f for f, s in zip(S.SCORED_FIELDS, [0] * 9) if False])

    def test_decimal_point_shift_is_flagged(self):
        _, rec = two_source("Tab. Amlodipine 2.5 mg OD", "Start amlodipine twenty five milligram once a day.")
        ff = med(rec, "amlodipine").fields["strength"]
        self.assertEqual((ff.outcome, ff.warnings), (Outcome.CONTRADICTION, ["possible_recognition_error"]))
        self.assertIn("decimal_point_shift", ff.warning_detail[0])

    def test_notation_slip_in_frequency_is_flagged(self):
        _, rec = two_source("Tab. Metformin 500 mg 1-0-1", "Start metformin 500 milligram 1-0-0")
        ff = med(rec, "metformin").fields["frequency"]
        self.assertEqual((ff.outcome, ff.warnings), (Outcome.CONTRADICTION, ["possible_recognition_error"]))

    def test_a_genuine_looking_difference_is_not_flagged(self):
        _, rec = two_source("Tab. Metformin 500 mg BD", "Start metformin 1000 milligram twice a day.")
        ff = med(rec, "metformin").fields["strength"]
        self.assertEqual((ff.outcome, ff.warnings), (Outcome.CONTRADICTION, []))

    def test_exact_clear_evidence_is_not_flagged(self):
        _, rec = two_source("Tab. Metformin 500 mg BD", "Start metformin fifty milligram twice a day.", rx_conf=0.99, speech_conf=0.99)
        ff = med(rec, "metformin").fields["strength"]
        self.assertEqual((ff.outcome, ff.warnings), (Outcome.CONTRADICTION, []))

    def test_status_and_formulation_disagreements_are_never_flagged(self):
        _, rec = two_source("Cont. Tab. Amlodipine 5 mg OD", "Stop amlodipine.")
        ff = med(rec, "amlodipine").fields["status"]
        self.assertEqual((ff.outcome, ff.warnings), (Outcome.CONTRADICTION, []))

    def test_history_versus_current_unevidenced_difference_can_be_flagged(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD"]),
                H.encounter("E2", "2025-04-07", speech=["Metformin fifty milligram twice a day."], history=[["2025-01-06", "Metformin", "500 mg", "BD", "", "Active", ""]])]
        _, rec = run(encs)
        ff = med(rec, "metformin", "E2").fields["strength"]
        self.assertEqual((ff.outcome, ff.warnings), (Outcome.UNEVIDENCED_DIFFERENCE, ["possible_recognition_error"]))
        self.assertEqual(rec.summary["recognition_error_warnings"], len([c for c in rec.cases if "possible_recognition_error" in c.warnings]))

    def test_a_temporal_change_is_not_a_recognition_error(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg BD"]),
                H.encounter("E2", "2025-04-07", rx=["Increase Tab. Metformin 5000 mg BD"], history=[["2025-01-06", "Metformin", "500 mg", "BD", "", "Active", ""]])]
        _, rec = run(encs)
        ff = med(rec, "metformin", "E2").fields["strength"]
        self.assertEqual((ff.outcome, ff.warnings), (Outcome.TEMPORAL_CHANGE, []))


class RoutineMissing(unittest.TestCase):
    def build(self):
        return two_source("Tab. Metformin 500 mg BD after food", "Start metformin twice a day.")[1]

    def test_routine_omissions_are_flagged_routine_and_kept_in_the_json(self):
        rec = self.build()
        miss = {c.detail.split()[0]: c.routine for c in rec.cases if c.kind == "field_missing_in_source"}
        self.assertTrue(miss["formulation"] and miss["food_timing"])
        self.assertFalse(miss["strength"])                                                         # a source omitting strength is consequential
        js = json.dumps(S.to_jsonable(rec))
        self.assertIn("food_timing not stated by", js)
        self.assertGreaterEqual(rec.summary["routine_cases"], 2)

    def test_default_summary_hides_routine_missing_and_detail_shows_it(self):
        rec = self.build()
        default, detail = format_reconciliation(rec), format_reconciliation(rec, detail=True)
        self.assertNotIn("food_timing not stated", default)
        self.assertIn("routine 'missing' cases hidden", default)
        self.assertIn("strength not stated by", default)
        self.assertIn("food_timing not stated", detail)

    def test_consequential_discrepancies_always_stay_in_the_summary(self):
        rec = two_source("Tab. Omeprazole 40 mg OD", "Start omeprazole 20 milligram once a day.")[1]
        self.assertIn("field_contradiction", format_reconciliation(rec))
        self.assertTrue(all(not c.routine for c in rec.cases if c.category in ("contradiction", "unresolved", "temporal_change")))


class Duplicates(unittest.TestCase):
    def pair(self, rx_lines, **kw):
        rec = run([H.encounter("E1", "2025-01-06", rx=rx_lines, **kw)])[1]
        return [(p.relation, p.reason) for p in rec.pairs]

    def test_brand_line_followed_by_generic_restatement_is_a_duplicate(self):
        r = self.pair(["Tab - ATORVIA - 10 mg - 1-0-1 - x 5 days", "Atorvastatin 10 mg 1-0-1"])
        self.assertEqual(r[0][0], "duplicate")

    def test_the_restatement_must_not_contradict(self):
        self.assertEqual(self.pair(["Tab - ATORVIA - 10 mg - 1-0-1", "Atorvastatin 20 mg 1-0-1"])[0][0], "contradiction")

    def test_non_adjacent_lines_are_not_duplicates(self):
        r = self.pair(["Tab. Atorvia 10 mg 1-0-1", "Tab. Metformin 500 mg BD", "Atorvastatin 10 mg 1-0-1"])
        self.assertEqual([x[0] for x in r], ["consistent"])

    def test_a_restatement_needs_strength_and_one_more_field(self):
        self.assertEqual(self.pair(["Tab. Atorvia 10 mg 1-0-1", "Atorvastatin 10 mg"])[0][0], "consistent")

    def test_lines_with_extra_values_on_both_sides_are_not_duplicates(self):
        self.assertEqual(self.pair(["Tab. Atorvia 10 mg BD after food", "Atorvastatin 10 mg BD x 30 days"])[0][0], "consistent")

    def test_two_sources_are_never_duplicates(self):
        rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Atorvia 10 mg BD"], speech=["Start atorvastatin 10 milligram twice a day."])])[1]
        self.assertEqual({p.relation for p in rec.pairs}, {"consistent"})

    def test_exact_repeat_still_a_duplicate(self):
        self.assertEqual(self.pair(["Tab. Metformin 500 mg BD", "Tab. Metformin 500 mg BD"])[0][0], "duplicate")


class IdentityLinks(unittest.TestCase):
    def test_near_identical_unresolved_name_is_flagged_but_never_merged(self):
        res, rec = two_source("Tab. Amldoipine 5 mg OD", "Start amlodipine 5 milligram once a day.")
        self.assertEqual(len(res.record.events), 2)                                              # two different medications as far as the record goes
        link = [c for c in rec.cases if c.kind == "possible_identity_link"]
        self.assertEqual(len(link), 1)
        self.assertIn("not merged", link[0].detail)
        pairs = [p for p in rec.pairs if p.kind == "identity_link"]
        self.assertEqual([(p.relation, p.warnings) for p in pairs], [("unresolved", ["possible_identity_link"])])
        self.assertTrue(all(m.identity_resolved is False or m.identity == "amlodipine" for m in rec.medications))

    def test_look_alike_resolved_brands_are_not_linked(self):
        _, rec = two_source("Tab. Glimera 1 mg OD", "Start glumera one milligram once a day.")
        self.assertEqual([c for c in rec.cases if c.kind == "possible_identity_link"], [])
        self.assertEqual(rec.pairs, [])

    def test_different_unresolved_names_are_not_linked(self):
        _, rec = two_source("Tab. Zentora 10 mg OD", "Start vitrix 10 milligram once a day.")
        self.assertEqual([c for c in rec.cases if c.kind == "possible_identity_link"], [])

    def test_short_names_are_not_linked(self):
        _, rec = run([H.encounter("E1", "2025-01-06", rx=["Tab. Abcd 10 mg OD", "Tab. Abdc 10 mg OD"])])
        self.assertEqual([c for c in rec.cases if c.kind == "possible_identity_link"], [])


class ParserCoverageFixes(unittest.TestCase):
    def stm(self, text, known=None):
        return extract_statements(text_unit_with_geometry("S", 0, text, "document"), ExtractionConfig(known_name=known))

    def test_a_quantity_before_a_form_word_does_not_start_a_new_medication(self):
        for t in ("tablet Glimepiride one milligram, one tablet, din mein ek baar, khane ke baad, two hafte.", "Glimepiride 2 mg 1 tab 1-0-0 B/F for 90 days",
                  "tablet Aspira, one tablet, din mein do baar, thirty din."):
            self.assertEqual(len(self.stm(t)), 1, t)

    def test_spoken_slash_and_food_abbreviations_are_not_names(self):
        t = "tablet Telmisartan+Hydrochlorothiazide forty slash twelve point five milligram, one tablet, morning and night, after food."
        self.assertEqual(len(self.stm(t)), 1)
        self.assertEqual(len(self.stm("Start Telmira 80 mg 1 tab 1-0-0 B/F for 5 days")), 1)

    def test_name_count_form_pattern_anchors_a_statement(self):
        s = self.stm("Zentora 1 tab OD B/F for 1 month")
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0].fields["identity"].value, "Zentora")
        self.assertEqual(s[0].fields["frequency"].raw, "OD")

    def test_known_name_anchors_only_with_a_lexicon(self):
        self.assertEqual(self.stm("Aspira, three times a day."), [])
        s = self.stm("Aspira, three times a day.", known=LEX.knows)
        self.assertEqual([x.fields["identity"].value for x in s], ["Aspira"])
        self.assertEqual(self.stm("Come back in three days", known=LEX.knows), [])

    def test_pipeline_wires_the_lexicon_into_the_parser(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", speech=["Aspira, three times a day."])], IngestPipeline(lexicon=LEX))
        self.assertEqual([i.generic_id for i in res.record.mentions[0].ingredients], ["aspirin"])
        res = H.ingest([H.encounter("E1", "2025-01-06", speech=["Aspira, three times a day."])], IngestPipeline())
        self.assertEqual(res.record.mentions, [])

    def test_once_weekly_is_not_once_daily(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin 500 mg once weekly"])], IngestPipeline(lexicon=LEX))
        self.assertIsNone(res.record.mentions[0].frequency)
        self.assertIn("frequency", res.record.events[0].unresolved_fields)


class PairCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = generate_pilot(0, 12)

    def test_each_gold_line_has_at_most_one_system_statement_except_real_splits(self):
        pipe = IngestPipeline(lexicon=LEX)
        multi = 0
        for p in self.ds.patients:
            res = pipe.ingest_recognized(p.patient_id, pilot_bridge.pilot_inputs(p))
            at = {}
            for m in res.record.mentions:
                at[(m.source_id, m.meta.line_index)] = at.get((m.source_id, m.meta.line_index), 0) + 1
            multi += sum(1 for v in at.values() if v > 1)
        self.assertEqual(multi, 0)                                   # the pilot has one medication per line: no spurious extra statements

    def test_coverage_of_same_encounter_pairs(self):
        sc, _ = RP.run(self.ds, LEX)
        link = sum(sc["confusion"][g]["identity_link"] for g in RP.RELATIONS)
        definite = sc["matched"] - link
        self.assertGreater(definite / sc["gold_eval_pairs"], 0.7)
        self.assertGreater(sc["matched"] / sc["gold_eval_pairs"], 0.85)
        self.assertEqual(sc["system_pairs_unaligned"], 0)

    def test_duplicates_are_found_without_false_duplicates(self):
        sc, _ = RP.run(self.ds, LEX)
        self.assertEqual(sc["per_relation"]["duplicate"].fp, 0)
        self.assertGreater(sc["per_relation"]["duplicate"].tp, 3)

    def test_recognition_error_warning_covers_the_injected_digit_slips_but_the_relation_is_unchanged(self):
        sc, _ = RP.run(self.ds, LEX)
        total, flagged = sc["contradiction_warnings"]["consistent"]       # gold: consistent (a recognition error); system: contradiction
        self.assertGreater(total, 5)
        self.assertEqual(flagged, total)
        self.assertEqual(sc["confusion"]["consistent"]["contradiction"], total)


if __name__ == "__main__":
    unittest.main()

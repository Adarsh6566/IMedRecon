"""History adapter, schema mapping with provenance, and event assembly (status rules, conflicts, history rows)."""
import copy
import json
import os
import tempfile
import unittest

import ingest_helpers as H
from imedrecon import schema as S
from imedrecon.evaluation import registry_from_patient, evaluate_patient
from imedrecon.ingest.adapters.static import StaticDocumentReader
from imedrecon.ingest.contract import AdapterError, locate_span
from imedrecon.ingest.history import parse_date, parse_status, read_history, rows_to_source
from imedrecon.ingest.parse import ExtractionConfig
from imedrecon.ingest.pipeline import IngestPipeline
from imedrecon.ingest.to_schema import Lexicon
from imedrecon.timeline import Origin, TransitionKind, build_timeline, timeline_from_json, timeline_to_json

St = S.Status


class HistoryAdapter(unittest.TestCase):
    def test_dates(self):
        for text, expect in (("2025-01-06", ("2025-01-06", [])), ("06-Jan-25", ("2025-01-06", ["two_digit_year"])), ("6 January 2025", ("2025-01-06", [])),
                             ("25/12/2025", ("2025-12-25", [])), ("12/25/2025", ("2025-12-25", [])), ("stop:2025-04-07", ("2025-04-07", [])), ("", (None, []))):
            self.assertEqual(parse_date(text), expect, text)

    def test_ambiguous_and_unreadable_dates_are_not_resolved(self):
        self.assertEqual(parse_date("06/01/2025"), (None, ["ambiguous_day_month"]))
        self.assertEqual(parse_date("2025-13-45"), (None, ["unreadable_date"]))
        self.assertEqual(parse_date("last spring"), (None, ["unreadable_date"]))

    def test_status_words(self):
        self.assertEqual([parse_status(x) for x in ("Active", "Stopped", "on hold", "disc.", "maybe", "")], [St.ACTIVE, St.STOPPED, St.HELD, St.STOPPED, None, None])

    def test_csv_with_header_synonyms_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "h.csv")
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write("Start Date,Medication,Dose,Freq,Status,Stopped\n2025-01-06,Tab. Metformin,500 mg,BD,Active,\n2025-01-06,Amlodipine,5 mg,OD,Stopped,2025-04-07\n")
            src = read_history(p, "S1")
            self.assertEqual(len(src.units), 2)
            u = src.units[1]
            self.assertEqual((u.extras["start_date"], u.extras["stop_date"], u.extras["row_status"]), ("2025-01-06", "2025-04-07", St.STOPPED))
            self.assertEqual(u.text, "Amlodipine, 5 mg, OD, Stopped")
            self.assertEqual(src.units[0].tokens[0].locator.kind, S.LocatorKind.RECORD)
            self.assertEqual((src.units[0].tokens[0].locator.record_id, src.units[0].tokens[0].locator.column), ("S1#1", "drug"))
            j = os.path.join(tmp, "h.json")
            with open(j, "w", encoding="utf-8") as fh:
                json.dump({"records": [{"date": "2025-01-06", "drug": "Ramipril", "strength": "5 mg", "status": "Active"}]}, fh)
            self.assertEqual(read_history(j, "S2").units[0].text, "Ramipril, 5 mg, Active")
            with self.assertRaises(AdapterError):
                read_history(os.path.join(tmp, "missing.csv"), "S3")

    def test_headerless_rows_use_the_named_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "h.csv")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("2025-01-06,Metformin,500 mg,BD,30 days,Active\n")
            u = read_history(p, "S1", columns=["start", "drug", "strength", "frequency", "duration", "status"]).units[0]
            self.assertEqual(u.text, "Metformin, 500 mg, BD, 30 days, Active")


class SchemaMappingAndProvenance(unittest.TestCase):
    def setUp(self):
        self.res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab. Metformin 500 mg 1 tab BD after food x 14 days", "Cap. Amoxicillin 250 mg TDS"],
                                         speech=["Start tablet ramipril five milligram once daily."]),
                             H.encounter("E2", "2025-02-06", rx=["STOP Tab. Metformin 500 mg"], history=[["2025-01-06", "Metformin", "500 mg", "BD", "14 days", "Active", ""]])])

    def test_the_record_is_valid_e1_data_and_e2_input(self):
        self.assertEqual(self.res.report.validation_problems, [])
        tl = self.res.timeline()
        self.assertEqual(tl.issues, [])
        self.assertEqual(timeline_from_json(timeline_to_json(tl)), tl)
        self.assertEqual(S.dataset_from_json(S.dataset_to_json(S.PilotDataset(S.SCHEMA_VERSION, 0, "t", [self.res.record]))).patients[0], self.res.record)

    def test_every_stated_field_is_traceable_to_its_source_text(self):
        n = 0
        src = {s.source_id: s for s in self.res.record.sources}
        for m in self.res.record.mentions:
            self.assertIn(m.rendered_text, src[m.source_id].lines)
            for f, ev in m.evidence.items():
                a, b = ev.text_span
                self.assertEqual(ev.source_id, m.source_id)
                self.assertTrue(m.rendered_text[a:b].strip())
                self.assertEqual(ev.source_type, m.source_type)
                info = next(i for i in self.res.report.mentions if i.mention_id == m.mention_id)
                self.assertEqual(info.raw[f], m.rendered_text[a:b])               # the report keeps the raw text the value came from
                n += 1
        self.assertGreater(n, 20)

    def test_locators_match_the_source_type(self):
        for m in self.res.record.mentions:
            kinds = {ev.locator.kind for ev in m.evidence.values()}
            want = {S.SourceType.RX_PRINTED: {S.LocatorKind.BOX}, S.SourceType.DICTATION: {S.LocatorKind.SPAN}, S.SourceType.HISTORY_RECORD: {S.LocatorKind.RECORD}}[m.source_type]
            self.assertEqual(kinds, want, m.mention_id)

    def test_unmapped_identities_keep_the_written_name_as_brand(self):
        m = next(m for m in self.res.record.mentions if "Metformin" in m.rendered_text)
        self.assertEqual([i.generic_id for i in m.ingredients], [S.UNMAPPED])
        self.assertEqual(m.brand, "metformin")
        self.assertEqual((m.ingredients[0].strength_value, m.ingredients[0].strength_unit), (500.0, "mg"))

    def test_a_lexicon_maps_names_to_generic_ids_and_combinations_split_strengths(self):
        lex = Lexicon({"Glucora": ["metformin"], "Glucora-G": ["metformin", "glimepiride"]})
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab Glucora 500 mg BD", "Tab Glucora-G 500/1 mg BD", "Tab Zentora 5 mg OD", "Tab Zentora2 5/10 mg OD"])], IngestPipeline(lexicon=lex))
        ing = [[(i.generic_id, i.strength_value) for i in m.ingredients] for m in res.record.mentions]
        self.assertEqual(ing[0], [("metformin", 500.0)])
        self.assertEqual(ing[1], [("metformin", 500.0), ("glimepiride", 1.0)])
        self.assertEqual(ing[2], [(S.UNMAPPED, 5.0)])
        self.assertEqual(ing[3], [(S.UNMAPPED, None)])           # two numbers, no identity to assign them to: not guessed
        self.assertIn("multi_component_strength_without_identity", [u.reason for u in res.report.unresolved])

    def test_evidence_states_follow_confidence_and_exactness(self):
        cfg = ExtractionConfig()
        for conf, exact, expect in ((0.95, False, S.EvidenceState.CLEAR), (0.7, False, S.EvidenceState.DEGRADED), (None, False, S.EvidenceState.DEGRADED), (None, True, S.EvidenceState.CLEAR)):
            res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab Ramipril 5 mg OD"], rx_conf=conf, exact=exact)])
            self.assertEqual({e.evidence_state for e in res.record.mentions[0].evidence.values()}, {expect}, (conf, exact))

    def test_low_confidence_words_become_unresolved_at_event_level(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", speech=["Start tablet ramipral five milligram once daily."], speech_conf=0.4)])
        ev = res.record.events[0]
        self.assertIn("strength", ev.unresolved_fields)
        self.assertEqual(res.record.mentions[0].evidence["strength"].evidence_state, S.EvidenceState.DEGRADED)
        info = res.report.mentions[0]
        self.assertEqual(info.confidence["strength"], 0.4)
        self.assertIn("low_confidence", info.field_flags["strength"])

    def test_unreadable_fields_are_unresolved_and_not_stated(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab Metformin 500 mg or 850 mg BD x 5 days"])])
        m = res.record.mentions[0]
        self.assertEqual(m.field_state["strength"], "not_stated")
        self.assertNotIn("strength", m.evidence)
        (u,) = [u for u in res.report.unresolved if u.field == "strength"]
        self.assertEqual((u.reason, u.candidates), ("conflicting_values", ["500 mg", "850 mg"]))
        self.assertIsNotNone(u.locator)                           # even an unresolved item points at the text it came from

    def test_missing_or_invalid_evidence_is_detected(self):
        rec = copy.deepcopy(self.res.record)
        m = rec.mentions[0]
        del m.evidence["identity"]
        m.field_state["identity"] = "not_stated"
        problems = S.validate_dataset(S.PilotDataset(S.SCHEMA_VERSION, 0, "t", [rec]))
        self.assertTrue(any("identity must be stated" in p for p in problems))
        rec = copy.deepcopy(self.res.record)
        rec.mentions[0].evidence["strength"].text_span = (0, 10 ** 6)
        self.assertTrue(any("outside rendered_text" in p for p in S.validate_dataset(S.PilotDataset(S.SCHEMA_VERSION, 0, "t", [rec]))))
        # a forged reference is caught by E3's provenance check against the ingested mentions
        reg = registry_from_patient(self.res.record)
        tl = build_timeline(self.res.record)
        forged = copy.deepcopy(tl)
        en = next(e for pt in forged.points for e in pt.entries if e.fields["identity"].evidence)
        en.fields["identity"].evidence[0].evidence.text_span = (0, 1)
        e = evaluate_patient(tl, forged, reg)
        self.assertGreater(e.counts["prov_refs_invalid"], 0)
        self.assertEqual(evaluate_patient(tl, tl, reg).counts["prov_refs_invalid"], 0)

    def test_deterministic_output(self):
        again = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab. Metformin 500 mg 1 tab BD after food x 14 days", "Cap. Amoxicillin 250 mg TDS"],
                                      speech=["Start tablet ramipril five milligram once daily."]),
                          H.encounter("E2", "2025-02-06", rx=["STOP Tab. Metformin 500 mg"], history=[["2025-01-06", "Metformin", "500 mg", "BD", "14 days", "Active", ""]])])
        self.assertEqual(again.to_json(), self.res.to_json())


class StatusRules(unittest.TestCase):
    def test_explicit_cues(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab Ramipril 5 mg OD", "Hold Tab Atenolol 5 mg OD", "STOP Tab Losartan 5 mg OD", "was taking Tab Aspirin 5 mg"])])
        self.assertEqual([e.status for e in res.record.events], [St.STARTED, St.HELD, St.STOPPED, St.HISTORICAL])
        self.assertTrue(all(H.basis(res, e) == "explicit_cue" for e in res.record.events))

    def test_no_cue_and_no_earlier_record_is_unknown_not_started(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab Ramipril 5 mg OD"])])
        (e,) = res.record.events
        self.assertEqual((e.status, H.basis(res, e)), (St.UNKNOWN, "no_earlier_record"))
        self.assertIn("status", e.unresolved_fields)

    def test_a_dictation_alone_without_a_cue_does_not_imply_a_status(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab Ramipril 5 mg OD"]), H.encounter("E2", "2025-02-06", speech=["Ramipril five milligram once daily."])])
        e = H.event_of(res, "ramipril", "E2")
        self.assertEqual((e.status, H.basis(res, e)), (St.UNKNOWN, "no_prescription_line"))
        self.assertIn("status", e.unresolved_fields)
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab Ramipril 5 mg OD"]), H.encounter("E2", "2025-02-06", rx=["Tab Ramipril 5 mg OD"], speech=["Ramipril five milligram once daily."])])
        self.assertEqual(H.event_of(res, "ramipril", "E2").status, St.ACTIVE)             # with a prescription line the status is implied as before

    def test_implied_status_from_the_previous_encounter(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab Ramipril 5 mg OD", "Start Tab Metformin 500 mg BD"]),
                        H.encounter("E2", "2025-02-06", rx=["Tab Ramipril 5 mg OD", "Tab Metformin 1000 mg BD", "Tab Aspirin 75 mg OD"])])
        r, m, a = (H.event_of(res, n, "E2") for n in ("ramipril", "metformin", "aspirin"))
        self.assertEqual((r.status, H.basis(res, r)), (St.ACTIVE, "implied_active"))
        self.assertEqual((m.status, m.previous_values), (St.CHANGED, {"strength": "500mg"}))
        self.assertEqual((a.status, H.basis(res, a)), (St.STARTED, "not_on_earlier_list"))
        self.assertEqual((r.previous_event_id, a.previous_event_id), (H.event_of(res, "ramipril", "E1").event_id, None))

    def test_a_changed_formulation_or_frequency_counts_as_changed(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab Ramipril 5 mg OD"]), H.encounter("E2", "2025-02-06", rx=["Cap Ramipril 5 mg BD"])])
        e = H.event_of(res, "ramipril", "E2")
        self.assertEqual((e.status, e.previous_values), (St.CHANGED, {"frequency": "OD", "formulation": "tablet"}))

    def test_present_again_after_a_hold_is_active_and_after_a_stop_is_unknown(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab Ramipril 5 mg OD", "Start Tab Metformin 500 mg BD"]),
                        H.encounter("E2", "2025-02-06", rx=["Hold Tab Ramipril 5 mg OD", "STOP Tab Metformin 500 mg BD"]),
                        H.encounter("E3", "2025-03-06", rx=["Tab Ramipril 5 mg OD", "Tab Metformin 500 mg BD"])])
        r, m = H.event_of(res, "ramipril", "E3"), H.event_of(res, "metformin", "E3")
        self.assertEqual((r.status, H.basis(res, r)), (St.ACTIVE, "implied_resume_after_hold"))
        self.assertEqual((m.status, H.basis(res, m)), (St.UNKNOWN, "reappears_after_stop"))
        self.assertIn("status", m.unresolved_fields)
        tl = build_timeline(res.record)
        kinds = [t.kind for tr in tl.lineages for t in tr.transitions]
        self.assertIn(TransitionKind.STATUS_TRANSITION, kinds)                 # held -> active, evidenced by the prescription line
        self.assertNotIn(TransitionKind.UNSUPPORTED, kinds)                    # the ingestion layer never builds an unsupported transition

    def test_conflicting_cues_across_sources_are_kept_not_resolved(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["STOP Tab Ramipril 5 mg"], speech=["Continue ramipril five milligram."])])
        (e,) = res.record.events
        self.assertEqual(e.status, St.UNKNOWN)
        self.assertEqual(e.disputed_values["status"], ["active", "stopped"])
        self.assertIn("status", e.unresolved_fields)
        self.assertEqual(H.basis(res, e), "conflicting_cues")

    def test_continue_next_to_a_different_regimen_is_a_conflict_not_active(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab Metformin 500 mg BD"]), H.encounter("E2", "2025-02-06", rx=["Cont. Tab Metformin 1000 mg BD"])])
        e = H.event_of(res, "metformin", "E2")
        self.assertEqual((e.status, e.disputed_values["status"], H.basis(res, e)), (St.UNKNOWN, ["active", "changed"], "cue_conflicts_with_regimen"))

    def test_an_unrecognised_word_blocks_implied_status(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Start Tab Ramipril 5 mg OD"]), H.encounter("E2", "2025-02-06", speech=["band karo tablet Ramipril five milligram once daily."])])
        e = H.event_of(res, "ramipril", "E2")
        self.assertEqual((e.status, H.basis(res, e)), (St.UNKNOWN, "unparsed_residual"))

    def test_an_explicit_change_without_a_known_previous_value_says_so(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", speech=["Increase metformin to one thousand milligram twice a day."])])
        (e,) = res.record.events
        self.assertEqual((e.status, e.previous_values), (St.CHANGED, {"regimen": "?"}))
        self.assertEqual(res.report.validation_problems, [])


class ConflictsAndNegation(unittest.TestCase):
    def test_modalities_that_disagree_give_a_disputed_field_not_a_chosen_value(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab Omeprazole 40 mg OD"], speech=["Omeprazole twenty milligram once daily."])])
        (e,) = res.record.events
        self.assertEqual(e.disputed_values["strength"], ["20mg", "40mg"])
        self.assertTrue(all(i.strength_value is None for i in e.ingredients))
        tl = build_timeline(res.record)
        fv = tl.points[0].entries[0].fields["strength"]
        self.assertEqual((fv.resolution, fv.value, [c.value for c in fv.candidates]), ("disputed", None, ["40mg", "20mg"]))

    def test_case_and_form_words_do_not_split_an_identity(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["TAB. METFORMIN 500 MG BD"], speech=["Start tablet metformin 500 milligram twice a day."])])
        self.assertEqual(len(res.record.events), 1)
        self.assertEqual(res.record.events[0].disputed_values, {})

    def test_a_negated_statement_creates_no_event_but_is_reported(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", speech=["Do not take metformin 500 mg. Start tablet ramipril five milligram once daily."])])
        self.assertEqual([e.lineage_id for e in res.record.events], ["L-SYS-unmapped_ramipril"])
        (x,) = res.report.excluded
        self.assertEqual((x.reason, "metformin" in x.text.lower()), ("negated", True))
        self.assertIn("prohibition_or_stop_ambiguous", x.flags)

    def test_hedged_values_are_degraded_and_unresolved_at_event_level(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", speech=["Start tablet ramipril maybe five milligram once daily."])])
        (e,) = res.record.events
        self.assertTrue(set(e.unresolved_fields) >= {"strength", "frequency"})
        self.assertEqual({v.evidence_state for v in res.record.mentions[0].evidence.values()}, {S.EvidenceState.DEGRADED})

    def test_unsupported_language_units_are_ignored_with_a_reason(self):
        from imedrecon.ingest.adapters.static import StaticTranscriber
        asr = StaticTranscriber({"x.wav": ["shuru karo tablet Glimepiride two milligram"]}, language="hi")
        res = IngestPipeline().ingest_recognized("PT", [H.RecognizedEncounter("E1", "2025-01-06", [asr.transcribe("x.wav", "S-1-DI")])])
        self.assertEqual(res.record.events, [])
        self.assertEqual([i.reason for i in res.report.ignored], ["unsupported_language:hi"])

    def test_text_with_no_medication_is_ignored_not_guessed(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["City Clinic, Dr A Sharma", "Follow up in two weeks"])])
        self.assertEqual((res.record.mentions, res.record.events), ([], []))
        self.assertEqual([i.reason for i in res.report.ignored], ["no_medication_anchor"] * 2)


class HistoryRowsInEvents(unittest.TestCase):
    ENC1 = H.encounter("E1", "2025-01-06", rx=["Start Tab Metformin 500 mg BD", "Start Tab Amlodipine 5 mg OD"])

    def test_dated_rows_join_the_event_and_carry_history_info(self):
        res = H.ingest([self.ENC1, H.encounter("E2", "2025-02-06", rx=["Cont. Tab Metformin 500 mg BD"],
                                               history=[["2025-01-06", "Metformin", "500 mg", "BD", "", "Active", ""], ["2025-01-06", "Amlodipine", "5 mg", "OD", "", "Active", ""]])])
        e = H.event_of(res, "metformin", "E2")
        self.assertEqual(len(e.history_mention_ids), 1)
        row = next(m for m in res.record.mentions if m.mention_id == e.history_mention_ids[0])
        self.assertEqual((row.history.start_date, row.history.dated, row.history.represents_event_id), ("2025-01-06", True, H.event_of(res, "metformin", "E1").event_id))
        self.assertEqual(row.status, St.ACTIVE)
        h = [x for x in res.record.events if x.encounter_ref == S.HISTORY]
        self.assertEqual(len(h), 1)                                          # amlodipine: not in E2, only in the record
        self.assertEqual((h[0].lineage_id, h[0].status), ("L-SYS-unmapped_amlodipine", St.UNKNOWN))      # silent omission is unknown, never a stop
        tl = build_timeline(res.record)
        self.assertIn(TransitionKind.OMISSION, [t.kind for tr in tl.lineages for t in tr.transitions])

    def test_a_row_stopped_before_the_encounter_is_historical(self):
        res = H.ingest([self.ENC1, H.encounter("E2", "2025-05-06", rx=["Cont. Tab Metformin 500 mg BD"],
                                               history=[["2025-01-06", "Amlodipine", "5 mg", "OD", "", "", "2025-04-07"]])])
        (h,) = [x for x in res.record.events if x.encounter_ref == S.HISTORY]
        self.assertEqual(h.status, St.HISTORICAL)

    def test_an_undated_row_that_disagrees_becomes_an_undated_conflicting_event(self):
        res = H.ingest([self.ENC1, H.encounter("E2", "2025-02-06", rx=["Cont. Tab Metformin 500 mg BD"], history=[["", "Metformin", "850 mg", "BD", "", "Active", ""]])])
        (h,) = [x for x in res.record.events if x.encounter_ref == S.HISTORY]
        self.assertEqual((h.lineage_id, h.status), ("L-SYS-unmapped_metformin-X", St.UNKNOWN))
        self.assertEqual(H.event_of(res, "metformin", "E2").history_mention_ids, [])
        tl = res.timeline()
        entry = next(e for pt in tl.points for e in pt.entries if e.event_id == h.event_id)
        self.assertEqual((entry.undated_candidate_for, entry.underdetermined), ("L-SYS-unmapped_metformin", True))

    def test_an_ambiguous_history_date_stays_empty_and_is_reported(self):
        res = H.ingest([self.ENC1, H.encounter("E2", "2025-02-06", rx=["Cont. Tab Metformin 500 mg BD"], history=[["06/01/2025", "Metformin", "500 mg", "BD", "", "Active", ""]])])
        row = next(m for m in res.record.mentions if m.source_type == S.SourceType.HISTORY_RECORD)
        self.assertEqual((row.history.start_date, row.history.dated), (None, False))
        self.assertIn(("date", "ambiguous_day_month"), [(u.field, u.reason) for u in res.report.unresolved])


if __name__ == "__main__":
    unittest.main()

"""Statement extraction (rule based, English): fields and provenance, spoken numbers, negation, hedging, conflicts, ambiguity, unknown words."""
import unittest

import e1_common as C  # noqa: F401  (puts src on the path)
from imedrecon.ingest.adapters.static import text_unit_with_geometry
from imedrecon.ingest.contract import box
from imedrecon.ingest.numbers import value_of
from imedrecon.ingest.parse import ExtractionConfig, extract_statements
from imedrecon.schema import LocatorKind, Status


def parse(text, modality="document", **kw):
    return extract_statements(text_unit_with_geometry("S", 0, text, modality, **kw))


def one(text, modality="document", **kw):
    sts = parse(text, modality, **kw)
    assert len(sts) == 1, [s.text for s in sts]
    return sts[0]


def reasons(st, field):
    return [u.reason for u in st.unresolved if u.field == field]


class Numbers(unittest.TestCase):
    def test_digits_and_words(self):
        for text, expect in (("500", 500.0), ("2.5", 2.5), ("five hundred", 500.0), ("one thousand", 1000.0), ("twenty five", 25.0), ("two point five", 2.5),
                             ("point five", 0.5), ("seventy five", 75.0), ("twelve point five", 12.5), ("five", 5.0)):
            self.assertEqual(value_of(text)[0], expect, text)

    def test_colloquial_hundreds_are_flagged(self):
        self.assertEqual(value_of("two fifty"), (250.0, ["colloquial_number"]))
        self.assertEqual(value_of("one twenty five")[0], 125.0)

    def test_unreadable_is_none_not_a_guess(self):
        self.assertIsNone(value_of("banana")[0])
        self.assertIsNone(value_of("point")[0])


class FieldsAndProvenance(unittest.TestCase):
    def test_a_full_prescription_line(self):
        st = one("Tab. Metformin 500 mg 1 tab BD after food x 14 days")
        f = st.fields
        self.assertEqual(f["identity"].value, "Metformin")
        self.assertEqual(f["formulation"].value, "tablet")
        self.assertEqual(f["strength"].value, ((500.0,), "mg"))
        self.assertEqual((f["dose_quantity"].value.value, f["dose_quantity"].value.unit), (1.0, "tab"))
        self.assertEqual((f["frequency"].value.raw_notation, f["frequency"].value.times_per_day), ("BD", 2))
        self.assertEqual(f["food_timing"].value, "after_food")
        self.assertEqual((f["duration"].value.value, f["duration"].value.unit), (14.0, "day"))
        self.assertNotIn("status", f)
        self.assertEqual((st.unresolved, st.flags, st.negated), ([], [], False))

    def test_every_field_points_at_the_text_it_was_read_from(self):
        text = "Cap. Amoxicillin 250 mg TDS x 5 days"
        st = one(text)
        for name, fv in st.fields.items():
            self.assertEqual(text[fv.start:fv.end], fv.raw, name)
            self.assertIsNotNone(fv.locator, name)
            self.assertEqual(fv.locator.kind, LocatorKind.BOX)

    def test_the_locator_covers_exactly_the_words_of_the_field(self):
        text = "Tab Ramipril 5 mg OD"
        st = one(text)
        words = {m: (text.index(m), text.index(m) + len(m)) for m in ("Tab", "Ramipril", "5", "mg", "OD")}
        unit = text_unit_with_geometry("S", 0, text, "document")
        tok = {text[t.start:t.end]: t.locator for t in unit.tokens}
        expect = box(1, tok["5"].bbox[0], tok["5"].bbox[1], tok["mg"].bbox[0] + tok["mg"].bbox[2] - tok["5"].bbox[0], tok["5"].bbox[3])
        self.assertEqual(st.fields["strength"].locator.bbox, expect.bbox)
        self.assertEqual(st.fields["frequency"].locator.bbox, tok["OD"].bbox)

    def test_speech_fields_carry_time_spans(self):
        st = one("Start tablet metformin 500 milligram twice a day.", "speech")
        loc = st.fields["strength"].locator
        self.assertEqual(loc.kind, LocatorKind.SPAN)
        self.assertLess(loc.t_start, loc.t_end)
        self.assertEqual(st.fields["strength"].value, ((500.0,), "mg"))
        self.assertEqual(st.fields["frequency"].value.raw_notation, "BD")
        self.assertEqual(st.status_cue, Status.STARTED)

    def test_spoken_numbers(self):
        st = one("Continue ramipril five milligram once daily.", "speech")
        self.assertEqual(st.fields["strength"].value, ((5.0,), "mg"))
        st = one("Increase metformin to one thousand milligram twice a day for two weeks", "speech")
        self.assertEqual(st.fields["strength"].value, ((1000.0,), "mg"))
        self.assertEqual((st.fields["duration"].value.value, st.fields["duration"].value.unit), (2.0, "week"))
        self.assertEqual(st.status_cue, Status.CHANGED)

    def test_dash_notation_gives_slots(self):
        f = one("Tab - GLIMEPIRIDE - 2 mg - 1 tab - 1-0-1 - after food").fields["frequency"].value
        self.assertEqual((f.raw_notation, f.slots, f.times_per_day), ("1-0-1", ["morning", "night"], 2))

    def test_status_cues(self):
        for text, status in (("STOP Tab Glimepiride 2 mg", Status.STOPPED), ("Hold tablet ramipril 5 mg", Status.HELD), ("Cont. Tab Telmisartan 40 mg OD", Status.ACTIVE),
                             ("Start Tab Losartan 50 mg OD", Status.STARTED), ("Discontinue amlodipine 5 mg", Status.STOPPED), ("was taking Tab Atorvastatin 10 mg", Status.HISTORICAL)):
            self.assertEqual(one(text).status_cue, status, text)

    def test_several_medications_in_one_unit(self):
        sts = parse("Stop amlodipine. Continue ramipril five milligram once daily.", "speech")
        self.assertEqual([s.fields["identity"].value for s in sts], ["amlodipine", "ramipril"])
        self.assertEqual([s.status_cue for s in sts], [Status.STOPPED, Status.ACTIVE])
        self.assertNotIn("strength", sts[0].fields)
        self.assertIn("strength", sts[1].fields)

    def test_no_default_is_ever_invented(self):
        st = one("Tab Atenolol 50 mg")
        self.assertEqual(set(st.fields), {"identity", "formulation", "strength"})      # no frequency, no route, no status, no duration
        self.assertEqual(st.unresolved, [])

    def test_units_other_than_mass(self):
        st = one("Syp. Cetirizine 5 ml OD")
        self.assertEqual(st.fields["dose_quantity"].value.unit, "ml")
        self.assertNotIn("strength", st.fields)
        st = one("Syp. Paracetamol 250 mg/5 ml 5 ml TDS")
        self.assertEqual(st.fields["strength"].value, ((250.0,), "mg/5ml"))

    def test_text_without_a_medication_gives_nothing(self):
        for t in ("Header: City Clinic, Dr A Sharma", "Follow up in two weeks", "Blood pressure 120/80"):
            self.assertEqual(parse(t), [], t)

    def test_deterministic(self):
        t = "Start tablet metformin 500 milligram twice a day after food for two weeks. Stop amlodipine."
        a, b = parse(t, "speech"), parse(t, "speech")
        self.assertEqual([(s.text, sorted(s.fields), s.flags) for s in a], [(s.text, sorted(s.fields), s.flags) for s in b])


class NegationAmbiguityAndConflict(unittest.TestCase):
    def test_negated_statements_are_excluded_not_prescribed(self):
        for text in ("Do not take Metformin 500 mg.", "Patient is not on amlodipine 5 mg.", "No longer taking Atenolol 50 mg", "Do not take amlodipine."):
            st = one(text, "speech")
            self.assertTrue(st.negated, text)
            self.assertEqual(st.excluded_reason, "negated")
        self.assertIn("prohibition_or_stop_ambiguous", one("Do not take Metformin 500 mg.", "speech").flags)
        self.assertIn("possible_discontinuation", one("No longer taking Atenolol 50 mg", "speech").flags)

    def test_a_negation_does_not_leak_into_the_next_statement(self):
        sts = parse("Patient is not on amlodipine 5 mg. Tab Atenolol 50 mg OD.", "speech")
        self.assertEqual([s.negated for s in sts], [True, False])
        self.assertFalse(parse("No fever. Tab Metformin 500 mg BD")[0].negated)

    def test_allergy_is_not_a_medication(self):
        st = one("allergic to Cap Amoxicillin 250 mg", "speech")
        self.assertEqual(st.excluded_reason, "allergy_or_intolerance")

    def test_a_negated_cue_is_unresolved_not_obeyed(self):
        st = one("Do not stop metformin 500 mg", "speech")
        self.assertFalse(st.negated)
        self.assertIsNone(st.status_cue)
        self.assertEqual(reasons(st, "status"), ["negated_cue"])

    def test_conflicting_values_are_listed_not_chosen(self):
        st = one("Metformin 500 mg or 850 mg twice a day", "speech")
        self.assertNotIn("strength", st.fields)
        (u,) = [u for u in st.unresolved if u.field == "strength"]
        self.assertEqual((u.reason, u.candidates), ("conflicting_values", ["500 mg", "850 mg"]))
        st = one("Tab Metformin 500 mg BD, TDS")
        self.assertNotIn("frequency", st.fields)
        self.assertEqual(reasons(st, "frequency"), ["conflicting_values"])

    def test_conflicting_status_cues(self):
        st = one("Continue and stop Tab Ramipril 5 mg")
        self.assertIsNone(st.status_cue)
        self.assertEqual(reasons(st, "status"), ["conflicting_cues"])
        self.assertIn("conflicting_cues", st.flags)

    def test_the_abbreviation_od_is_ambiguous_for_eye_preparations(self):
        st = one("Tab Timolol drops OD")
        self.assertNotIn("frequency", st.fields)
        self.assertIn("ambiguous_abbreviation", reasons(st, "frequency"))
        st = one("Eye drops Timolol 0.5 % OD")
        self.assertNotIn("frequency", st.fields)
        self.assertEqual(one("Tab Ramipril 5 mg OD").fields["frequency"].value.raw_notation, "OD")

    def test_unsupported_frequency_and_duration_are_unresolved(self):
        st = one("Tab Methotrexate 7.5 mg weekly")
        self.assertNotIn("frequency", st.fields)
        self.assertEqual(reasons(st, "frequency"), ["unsupported_frequency"])
        st = one("Tab Prednisolone 10 mg OD till follow up")
        self.assertEqual(reasons(st, "duration"), ["unsupported_duration"])

    def test_hedged_statements_are_marked(self):
        st = one("Increase metformin to one thousand milligram twice a day, maybe for 3 months", "speech")
        self.assertTrue(st.hedged)
        self.assertIn("hedged", st.flags)

    def test_unrecognised_words_are_reported_because_they_may_be_cues(self):
        st = one("shuru karo tablet Glimepiride two milligram, din mein ek baar.", "speech")
        self.assertEqual(st.fields["strength"].value, ((2.0,), "mg"))
        self.assertNotIn("frequency", st.fields)
        (flag,) = [f for f in st.flags if f.startswith("unparsed_residual")]
        for w in ("shuru", "karo", "din", "baar"):
            self.assertIn(w, flag)
        self.assertIsNone(st.status_cue)

    def test_low_recognition_confidence_is_flagged(self):
        st = one("Continue ramipral 5 mg once daily", "speech", word_confidence=0.4)
        self.assertIn("low_confidence", st.fields["identity"].flags)
        self.assertEqual(st.fields["identity"].confidence, 0.4)
        st = one("Continue ramipril 5 mg once daily", "speech", word_confidence=0.95, confidence=0.9)
        self.assertNotIn("low_confidence", st.fields["identity"].flags)

    def test_an_overlong_number_run_or_unreadable_dose_is_unresolved(self):
        st = one("Tab Metformin banana mg BD")
        self.assertNotIn("strength", st.fields)


if __name__ == "__main__":
    unittest.main()

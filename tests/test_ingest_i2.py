"""I-2 regression tests: the 16 parser information-loss cases (I-1 extraction audit) and their variations.

Each case is either stated with the right value or reported as an unresolved item that carries the original text and its span. Nothing is dropped silently and nothing is invented.
Synthetic text only."""
import os
import sys
import unittest

import e1_common as C

if C.ROOT not in sys.path:
    sys.path.insert(0, C.ROOT)

from imedrecon.ingest.adapters.static import text_unit_with_geometry  # noqa: E402
from imedrecon.ingest.druglex import DrugLex  # noqa: E402
from imedrecon.ingest.parse import ExtractionConfig, extract_statements, quantity_value  # noqa: E402

CFG = ExtractionConfig(known_name=DrugLex.load().knows)


def parse(text, modality="document"):
    return extract_statements(text_unit_with_geometry("S", 0, text, modality), CFG)


def live(text):
    return [s for s in parse(text) if not s.excluded_reason]


def one(text):
    sts = live(text)
    assert len(sts) == 1, [s.text for s in sts]
    return sts[0]


def unres(st, field):
    return [u for u in st.unresolved if u.field == field]


def reasons(st, field):
    return [u.reason for u in unres(st, field)]


def freq(st):
    f = st.fields["frequency"].value
    return f.raw_notation, f.times_per_day, f.slots


class Case:
    """Helper: every stated or unresolved span must reproduce the original text exactly."""

    def assertSpansFaithful(self, text, st):
        for fv in st.fields.values():
            self.assertEqual(text[fv.start:fv.end], fv.raw, fv.field)
        for u in st.unresolved:
            if u.start is not None and u.raw is not None:
                self.assertEqual(text[u.start:u.end], u.raw, u.reason)


class SixteenCases(unittest.TestCase, Case):
    # 1-2: fractional quantities
    def test_01_half_a_tablet(self):
        t = "Take half a tablet of metformin 500 mg twice daily"
        st = one(t)
        self.assertEqual((st.fields["dose_quantity"].value.value, st.fields["dose_quantity"].value.unit), (0.5, "tab"))
        self.assertEqual(st.fields["dose_quantity"].raw, "half a tablet")
        self.assertEqual(st.fields["strength"].value, ((500.0,), "mg"))
        self.assertEqual(freq(st)[1], 2)
        self.assertSpansFaithful(t, st)

    def test_02_one_and_a_half_tablets(self):
        t = "Take one and a half tablets of aspirin 75 mg once a day"
        st = one(t)
        self.assertEqual(st.fields["dose_quantity"].value.value, 1.5)
        self.assertEqual(st.fields["dose_quantity"].raw, "one and a half tablets")
        self.assertSpansFaithful(t, st)

    # 3-4: meal lists
    def test_03_after_breakfast_and_dinner(self):
        t = "Tab Metformin 500mg 1-0-1 after breakfast and dinner"
        st = one(t)
        self.assertEqual(st.fields["food_timing"].value, "after_food")
        self.assertEqual(st.fields["food_timing"].raw, "after breakfast and dinner")      # the whole phrase is evidence, "and dinner" is not lost

    def test_04_before_lunch_and_dinner(self):
        st = one("Tab Glimepiride 2 mg OD before lunch and dinner")
        self.assertEqual(st.fields["food_timing"].value, "before_food")
        self.assertEqual(st.fields["food_timing"].raw, "before lunch and dinner")

    # 5-6: unitless strengths
    def test_05_unitless_strengths_are_reported_not_dropped(self):
        t = "metformin 500 BD and amlodipine 5 OD"
        sts = live(t)
        self.assertEqual([s.fields["identity"].value for s in sts], ["metformin", "amlodipine"])
        for st, raw, rate in zip(sts, ("500", "5"), (2, 1)):
            self.assertNotIn("strength", st.fields)                      # never read as a strength
            self.assertEqual([(u.reason, u.raw) for u in unres(st, "strength")], [("unitless_strength", raw)])
            self.assertEqual(freq(st)[1], rate)                         # the frequency is still read
            self.assertSpansFaithful(t, st)

    def test_06_unitless_strength_single(self):
        st = one("Tab Losartan 50 OD")
        self.assertNotIn("strength", st.fields)
        self.assertEqual(reasons(st, "strength"), ["unitless_strength"])
        self.assertEqual(freq(st)[0], "OD")

    # 7-9: duration shorthand
    def test_07_three_twelfths_is_three_months(self):
        t = "Rx metformin 500mg twice daily for 3/12"
        st = one(t)
        d = st.fields["duration"]
        self.assertEqual((d.value.value, d.value.unit), (3.0, "month"))
        self.assertEqual(d.raw, "for 3/12")
        self.assertIn("duration_shorthand", d.flags)                    # the reading is marked as shorthand

    def test_08_one_fifty_second_is_one_week(self):
        st = one("Tab Metformin 500 mg 1 BD x 1/52")
        self.assertEqual((st.fields["duration"].value.value, st.fields["duration"].value.unit), (1.0, "week"))

    def test_09_seven_sevenths_is_seven_days(self):
        st = one("Tab Amoxicillin 500 mg TDS x 7/7")
        self.assertEqual((st.fields["duration"].value.value, st.fields["duration"].value.unit), (7.0, "day"))

    # 10-12: relative time references are not durations
    def test_10_two_weeks_ago(self):
        t = "Stopped metformin two weeks ago"
        st = one(t)
        self.assertNotIn("duration", st.fields)
        self.assertEqual([(u.reason, u.raw) for u in unres(st, "duration")], [("past_time_reference", "two weeks ago")])
        self.assertEqual(st.status_cue.value, "stopped")
        self.assertSpansFaithful(t, st)

    def test_11_three_months_ago(self):
        st = one("Patient stopped aspirin 3 months ago")
        self.assertNotIn("duration", st.fields)
        self.assertEqual(reasons(st, "duration"), ["past_time_reference"])

    def test_12_review_in_two_weeks(self):
        t = "Metformin 500 mg BD, review in 2 weeks"
        st = one(t)
        self.assertNotIn("duration", st.fields)
        self.assertEqual([(u.reason, u.raw) for u in unres(st, "duration")], [("future_time_reference", "review in 2 weeks")])
        self.assertEqual(freq(st)[0], "BD")

    # 13-14: combinations
    def test_13_combination_amlodipine_telmisartan(self):
        t = "Tab Amlodipine 5mg + Telmisartan 40mg OD"
        a, b = live(t)
        self.assertIn("combination_with:Telmisartan", a.flags)
        self.assertIn("combination_with:Amlodipine", b.flags)
        self.assertNotIn("frequency", a.fields)                         # not copied to a component that did not state it
        self.assertEqual(freq(b)[0], "OD")
        (u,) = unres(a, "frequency")
        self.assertEqual((u.reason, u.raw), ("combination_shared_schedule", "OD"))
        self.assertEqual(t[u.start:u.end], "OD")                       # points at the original text
        self.assertEqual((a.fields["strength"].value, b.fields["strength"].value), (((5.0,), "mg"), ((40.0,), "mg")))

    def test_14_combination_telmisartan_hctz(self):
        a, b = live("Tab Telmisartan 40 mg + Hydrochlorothiazide 12.5 mg OD")
        self.assertEqual(reasons(a, "frequency"), ["combination_shared_schedule"])
        self.assertEqual(freq(b)[0], "OD")
        self.assertEqual(b.fields["strength"].value, ((12.5,), "mg"))

    # 15-16: allergy clause and two cues
    def test_15_allergy_clause_makes_no_second_medication(self):
        sts = parse("No history of aspirin allergy; continue aspirin 75 mg OD")
        self.assertEqual([s.excluded_reason for s in sts], ["allergy_or_intolerance", None])
        (st,) = [s for s in sts if not s.excluded_reason]
        self.assertEqual(st.fields["strength"].value, ((75.0,), "mg"))
        self.assertEqual(st.status_cue.value, "active")

    def test_16_two_cues_stay_with_their_own_medication(self):
        a, b = live("Stop atorvastatin but continue amlodipine 5 mg OD")
        self.assertEqual((a.fields["identity"].value, a.status_cue.value), ("atorvastatin", "stopped"))
        self.assertEqual((b.fields["identity"].value, b.status_cue.value), ("amlodipine", "active"))
        self.assertEqual(b.fields["strength"].value, ((5.0,), "mg"))


class Variations(unittest.TestCase, Case):
    def test_fraction_forms(self):
        for text, expect in (("Tab Amlodipine 5 mg 1/2 tab OD", 0.5), ("Tab Amlodipine 5 mg ½ tab OD", 0.5), ("Tab Metformin 500 mg 1 1/2 tabs BD", 1.5),
                             ("Tab Aspirin 75 mg a quarter tablet OD", 0.25), ("Tab Metformin 500 mg 1½ tabs BD", 1.5), ("Take two and a half tablets of metformin 500 mg BD", 2.5)):
            self.assertEqual(one(text).fields["dose_quantity"].value.value, expect, text)

    def test_quantity_before_the_form_belongs_to_the_statement(self):
        st = one("Take 2 tablets of aspirin 75 mg OD")
        self.assertEqual(st.fields["dose_quantity"].value.value, 2.0)
        self.assertTrue(st.text.startswith("2 tablets"))

    def test_unsupported_fraction_is_reported_not_guessed(self):
        st = one("Tab Aspirin 75 mg 2/3 tab OD")
        self.assertNotIn("dose_quantity", st.fields)
        self.assertEqual(reasons(st, "dose_quantity"), ["unsupported_fraction"])
        self.assertEqual(quantity_value("2/3"), (None, ["unsupported_fraction"]))
        self.assertEqual(quantity_value("one and a half")[0], 1.5)
        self.assertEqual(quantity_value("1 3/4")[0], 1.75)

    def test_strength_with_slash_is_not_a_fraction_or_duration(self):
        st = one("Tab Telmira-H 40/12.5 mg 1 tab OD")
        self.assertEqual(st.fields["strength"].value, ((40.0, 12.5), "mg"))
        self.assertNotIn("duration", st.fields)
        self.assertEqual(st.fields["dose_quantity"].value.value, 1.0)

    def test_unitless_number_variants(self):
        self.assertEqual(reasons(one("Tab Losartan 50, OD"), "strength"), ["unitless_strength"])
        self.assertEqual(reasons(one("Tab Metformin 1 BD"), "strength"), ["unitless_strength"])      # a bare number is ambiguous: flagged, not a strength or a dose
        for text in ("Tab Metformin 1-0-1", "Zentora 1 tab OD", "Tab Metformin 500 mg BD"):
            self.assertNotIn("unitless_strength", reasons(one(text), "strength"), text)

    def test_shorthand_needs_an_introducer_otherwise_ambiguous(self):
        st = one("Metformin 500 mg BD 3/12")
        self.assertNotIn("duration", st.fields)
        (u,) = unres(st, "duration")
        self.assertEqual((u.reason, u.raw, u.candidates), ("ambiguous_duration_shorthand", "3/12", ["3 month"]))
        st = one("Tab Metformin 500 mg BD seen 12/12/2020")                 # a date is not a duration
        self.assertNotIn("duration", st.fields)
        self.assertEqual(unres(st, "duration"), [])

    def test_ordinary_durations_are_unchanged(self):
        for text, expect in (("Tab Metformin 500 mg BD for 2 weeks", (2.0, "week")), ("Tab Metformin 500 mg BD x 30 days", (30.0, "day")), ("Tab Metformin 500 mg BD for three months", (3.0, "month"))):
            d = one(text).fields["duration"].value
            self.assertEqual((d.value, d.unit), expect, text)

    def test_time_reference_variants(self):
        self.assertEqual(reasons(one("Tab Metformin 500 mg a week ago"), "duration"), ["past_time_reference"])
        self.assertEqual(reasons(one("Tab Metformin 500 mg BD since 2019"), "duration"), ["start_time_reference"])
        self.assertEqual(reasons(one("Patient reports taking amlodipine 5 mg since last year"), "duration"), ["start_time_reference"])
        self.assertEqual(reasons(one("Tab Metformin 500 mg BD, review after 2 weeks"), "duration"), ["future_time_reference"])
        self.assertEqual(reasons(one("Tab Metformin 500 mg BD follow up in 3 months"), "duration"), ["future_time_reference"])
        d = one("Tab Metformin 500 mg BD for 2 weeks, review in 4 weeks")           # both: the treatment duration is still read
        self.assertEqual((d.fields["duration"].value.value, d.fields["duration"].value.unit), (2.0, "week"))
        self.assertEqual(reasons(d, "duration"), ["future_time_reference"])

    def test_ranges_are_reported_not_collapsed(self):
        st = one("Tab Paracetamol 500 mg 1-2 tabs TDS")
        self.assertNotIn("dose_quantity", st.fields)
        self.assertEqual([(u.reason, u.raw) for u in unres(st, "dose_quantity")], [("dose_range", "1-2 tabs")])
        self.assertEqual(reasons(one("Tab Paracetamol 500 mg 2 to 3 times a day"), "frequency"), ["frequency_range"])
        self.assertNotIn("frequency", one("Tab Paracetamol 500 mg 2 to 3 times a day").fields)
        self.assertEqual(reasons(one("Tab Metformin 500 mg every 4-6 hours"), "frequency"), ["frequency_range"])
        st = one("Tab Metformin 500 mg BD for 2-3 days")
        self.assertNotIn("duration", st.fields)
        self.assertEqual(reasons(st, "duration"), ["duration_range"])

    def test_meal_lists(self):
        self.assertEqual(one("Tab Metformin 500 mg BD with breakfast, lunch and dinner").fields["food_timing"].raw, "with breakfast, lunch and dinner")
        self.assertEqual(one("Tab Metformin 500 mg BD after food").fields["food_timing"].raw, "after food")
        st = one("Tab Metformin 500 mg BD before breakfast and after dinner")
        self.assertNotIn("food_timing", st.fields)
        self.assertEqual(reasons(st, "food_timing"), ["conflicting_values"])

    def test_time_of_day_frequencies(self):
        self.assertEqual(freq(one("Levothyroxine 25 mcg in the morning")), ("1-0-0", 1, ["morning"]))
        self.assertEqual(freq(one("Tab Metformin 500 mg morning and night")), ("1-0-1", 2, ["morning", "night"]))
        self.assertEqual(freq(one("Tab Metformin 500 mg morning afternoon and night")), ("1-1-1", 3, ["morning", "afternoon", "night"]))
        self.assertEqual(freq(one("Tab Metformin 500 mg morning and evening")), ("1-0-1-0", 2, ["morning", "evening"]))
        self.assertEqual(freq(one("Tab Metformin 500 mg OD in the morning")), ("OD", 1, ["morning"]))           # a time of day refines a compatible reading
        self.assertNotIn("frequency", one("Tab Metformin 500 mg BD in the morning").fields)                      # incompatible readings are reported
        self.assertEqual(reasons(one("Tab Metformin 500 mg BD in the morning"), "frequency"), ["conflicting_values"])
        self.assertEqual(freq(one("Tab Metformin 500 mg at night"))[0], "HS")                                    # unchanged

    def test_allergy_and_negation_variants(self):
        sts = parse("Aspirin allergy: aspirin 75 mg")
        self.assertTrue(sts and all(s.excluded_reason == "allergy_or_intolerance" for s in sts))
        st = one("Tab Metformin 500 mg, allergy to penicillin")             # an allergy mentioned later does not exclude the medication
        self.assertIsNone(st.excluded_reason)
        st = one("Do not stop metformin 500 mg BD")                          # never read as stopped; the whole negated phrase is the unresolved text
        self.assertIsNone(st.status_cue)
        (u,) = unres(st, "status")
        self.assertEqual((u.reason, u.raw), ("negated_cue", "Do not stop"))
        self.assertTrue(all(s.excluded_reason for s in parse("Do not take metformin")))

    def test_combination_variants(self):
        a, b = live("Tab Metformin 500 mg + Glimepiride 1 mg BD")
        self.assertEqual(reasons(a, "frequency"), ["combination_shared_schedule"])
        a, b = live("Tab Metformin 500 mg OD + Glimepiride 1 mg BD")         # each states its own: nothing shared
        self.assertEqual((freq(a)[0], freq(b)[0]), ("OD", "BD"))
        self.assertEqual(unres(a, "frequency"), [])
        a, b = live("Tab Metformin 500 mg and Glimepiride 1 mg BD")          # "and" is not a combination marker
        self.assertNotIn("combination_with:Glimepiride", a.flags)
        self.assertEqual(unres(a, "frequency"), [])


class AuditCorpusAfterI2(unittest.TestCase):
    """The I-1 extraction audit (same corpus, same scorer) after the parser changes."""

    @classmethod
    def setUpClass(cls):
        from imrbench import audit
        cls.out = audit.run()

    def test_no_wrong_values_partial_drops_or_statement_errors(self):
        s = self.out["summary"]
        self.assertEqual((s["probes"], s["attributes"]), (66, 160))
        self.assertEqual(s["outcomes"].get("wrong_value", 0), 0)
        self.assertEqual(s["outcomes"].get("correct_partial_drop", 0), 0)
        self.assertEqual(s["statements"], {"missing": 0, "spurious": 0})

    def test_the_only_silent_drop_is_the_known_scorer_locator_artefact(self):
        drops = [(r["id"], a["surface"], a["unaccounted_words"]) for r in self.out["results"] for a in r["attributes"] if a["outcome"] in ("silent_drop", "correct_partial_drop")]
        # B008 "metformin 500 BD and amlodipine 5 OD": the scorer locates the surface "5" with str.find, i.e. inside "500". The parser does report the second "5" (see test_05).
        self.assertLessEqual(len(drops), 1)
        self.assertTrue(all(d[0] == "B008" and d[1] == "5" for d in drops), drops)

    def test_parser_reports_every_unitless_number_of_the_artefact_probe(self):
        t = "metformin 500 BD and amlodipine 5 OD"
        sts = live(t)
        self.assertEqual([[(u.raw, t[u.start:u.end]) for u in unres(s, "strength")] for s in sts], [[("500", "500")], [("5", "5")]])


if __name__ == "__main__":
    unittest.main()

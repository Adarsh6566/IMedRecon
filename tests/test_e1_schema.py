import copy
import dataclasses
import unittest

import e1_common as C
from imedrecon import schema as S


class SchemaValidity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = C.dataset()

    def test_dataset_is_structurally_valid(self):
        self.assertEqual(S.validate_dataset(self.ds), [])

    def test_twenty_patients_with_a_60_15_25_split(self):
        self.assertEqual(len(self.ds.patients), 20)
        counts = {s: sum(1 for p in self.ds.patients if p.split == s) for s in ("train", "validation", "test")}
        self.assertEqual(counts, {"train": 12, "validation": 3, "test": 5})
        self.assertEqual(self.ds.schema_version, S.SCHEMA_VERSION)

    def test_json_round_trip_is_lossless(self):
        text = S.dataset_to_json(self.ds)
        back = S.dataset_from_json(text)
        self.assertEqual(back, self.ds)
        self.assertEqual(S.dataset_to_json(back), text)

    def test_every_enum_value_that_the_pilot_can_produce_occurs(self):
        self.assertEqual({e.status for e in C.all_events(self.ds)}, set(S.Status))
        self.assertEqual({q.relation for q in C.all_pairs(self.ds)}, set(S.Relation))
        self.assertEqual({q.cause for q in C.all_pairs(self.ds)}, set(S.Cause) - {S.Cause.VOLUNTEER_DEVIATION})
        self.assertEqual({m.source_type for m in C.all_mentions(self.ds)}, set(S.SourceType))
        states = {s for e in C.all_events(self.ds) for s in e.evidence_state.values()}
        self.assertEqual(states, set(S.EvidenceState))

    def test_mention_has_the_specification_1_1_members(self):
        names = {f.name for f in dataclasses.fields(S.Mention)}
        for required in ("mention_id", "patient_id", "encounter_id", "source_id", "source_type", "intended_text", "rendered_text", "observed_text",
                         "corruption_mask", "ingredients", "formulation", "route", "dose_quantity", "frequency", "food_timing", "duration", "status",
                         "field_state", "evidence"):
            self.assertIn(required, names)

    def test_ids_are_unique_and_prefixed_by_patient(self):
        for p in self.ds.patients:
            for m in p.mentions:
                self.assertTrue(m.mention_id.startswith("M-" + p.patient_id) or m.mention_id.startswith("M-" + p.patient_id[:]))
            self.assertEqual(len({m.mention_id for m in p.mentions}), len(p.mentions))
            self.assertEqual(len({e.event_id for e in p.events}), len(p.events))


class ValidatorsRejectBrokenData(unittest.TestCase):
    """Negative tests: each validator rule fires on a deliberately broken copy."""

    def setUp(self):
        self.ds = copy.deepcopy(C.dataset())
        self.p = self.ds.patients[0]

    def _problems(self):
        return S.validate_dataset(self.ds)

    def test_wrong_media_hash(self):
        self.p.mentions[0].media_clean_ref = "0" * 64
        self.assertTrue(any("media_clean_ref" in x for x in self._problems()))

    def test_observed_differs_without_record(self):
        m = next(m for m in self.p.mentions if not m.corruption_mask)
        m.observed_text = m.observed_text + "x"
        m.media_observed_ref = S.sha256_text(m.observed_text)
        self.assertTrue(any("without a corruption record" in x for x in self._problems()))

    def test_stated_field_without_evidence(self):
        del self.p.mentions[0].evidence["identity"]
        self.assertTrue(any("evidence fields" in x for x in self._problems()))

    def test_wrong_locator_kind_for_source(self):
        m = next(m for m in C.dataset().patients[0].mentions if m.source_type == S.SourceType.DICTATION)
        mm = next(x for x in self.p.mentions if x.mention_id == m.mention_id)
        mm.evidence["identity"].locator = S.Locator(kind=S.LocatorKind.BOX, page=1, bbox=[1, 1, 1, 1])
        self.assertTrue(any("does not suit" in x for x in self._problems()))

    def test_text_span_outside_text(self):
        self.p.mentions[0].evidence["identity"].text_span = (0, 10 ** 6)
        self.assertTrue(any("outside rendered_text" in x for x in self._problems()))

    def test_event_state_not_best_of_mentions(self):
        e = next(e for e in self.p.events if e.mention_ids)
        e.evidence_state["identity"] = S.EvidenceState.DESTROYED if e.evidence_state["identity"] != S.EvidenceState.DESTROYED else S.EvidenceState.CLEAR
        self.assertTrue(any("not the best state" in x for x in self._problems()))

    def test_unmapped_flag_must_match_ingredients(self):
        self.p.events[0].unmapped = not self.p.events[0].unmapped
        self.assertTrue(any("unmapped" in x for x in self._problems()))

    def test_changed_event_needs_previous_values(self):
        e = next(e for p in self.ds.patients for e in p.events if e.status == S.Status.CHANGED)
        e.previous_values = None
        self.assertTrue(any("previous_values" in x for x in self._problems()))

    def test_undeterminable_pair_must_be_unresolved(self):
        q = self.p.pairs[0]
        q.determinable, q.gold_label = False, S.GoldLabel.CONTRADICTION
        self.assertTrue(any("not determinable" in x for x in self._problems()))

    def test_pair_must_share_an_ingredient_or_be_a_substitution(self):
        for owner in self.ds.patients:
            men = {m.mention_id: m for m in owner.mentions}
            for q in owner.pairs:
                if q.substitution:
                    continue
                ids_a = {i.generic_id for i in men[q.mention_a].ingredients}
                other = next((m for m in owner.mentions if not ({i.generic_id for i in m.ingredients} & ids_a)), None)
                if other is not None:
                    q.mention_b = other.mention_id
                    self.assertTrue(any("shares no ingredient" in x for x in self._problems()))
                    return
        self.fail("no patient with two different ingredients")


class SystemLayerOutputFormat(unittest.TestCase):
    """Protocol section 2 output types are defined and validated (nothing produces them in E1)."""

    def _ok(self):
        f = S.FieldOutput(value="500mg", score=0.9)
        e = S.OutputEvent(event_id="x1", encounter_ref="E1", ingredients=[S.Ingredient("metformin", 500.0, "mg")], fields={"strength": f})
        return S.RunOutput(run=S.RunInfo("sys", "h", "E1", "P1"), events=[e])

    def test_valid_output(self):
        self.assertEqual(S.validate_run_output(self._ok()), [])

    def test_score_range(self):
        r = self._ok()
        r.events[0].fields["strength"].score = 1.5
        self.assertTrue(S.validate_run_output(r))

    def test_evidence_requires_declaration(self):
        r = self._ok()
        r.events[0].fields["strength"].evidence = [S.Locator(kind=S.LocatorKind.RECORD, record_id="r", column="c")]
        self.assertTrue(any("provides_evidence" in x for x in S.validate_run_output(r)))
        r.provides_evidence = True
        self.assertEqual(S.validate_run_output(r), [])

    def test_conflict_must_list_fields_and_pairs_need_declaration(self):
        r = self._ok()
        r.events[0].conflict = S.Conflict(present=True, fields=[])
        self.assertTrue(S.validate_run_output(r))
        r = self._ok()
        r.pairs = [S.PairOutput("a", "b", "contradiction")]
        self.assertTrue(any("emits_pairs" in x for x in S.validate_run_output(r)))

    def test_unknown_field_name(self):
        r = self._ok()
        r.events[0].fields["colour"] = S.FieldOutput()
        self.assertTrue(S.validate_run_output(r))

    def test_output_types_round_trip(self):
        r = self._ok()
        self.assertEqual(S.from_jsonable(S.RunOutput, S.to_jsonable(r)), r)


if __name__ == "__main__":
    unittest.main()

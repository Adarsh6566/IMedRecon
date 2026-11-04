import re
import unittest

import e1_common as C
from imedrecon import schema as S
from imedrecon.pilot import corrupt as X
from imedrecon.pilot import catalog as K
from imedrecon.rng import DetRng

RNG = DetRng(7, "t")


def first_number(text):
    return re.search(r"\d+(?:\.\d+)?", text).group()


EXPECTED_STATE = {"drop_digit": S.EvidenceState.DEGRADED, "decimal_shift": S.EvidenceState.DEGRADED, "x10": S.EvidenceState.DEGRADED,
                  "lookalike_brand": S.EvidenceState.DEGRADED, "phonetic_neighbour": S.EvidenceState.DEGRADED, "char_noise": S.EvidenceState.DEGRADED,
                  "mask": S.EvidenceState.DESTROYED}


class OperationUnits(unittest.TestCase):
    def test_drop_digit(self):
        self.assertEqual(X.applicable("drop_digit", "500 mg", {}, RNG), "50 mg")
        self.assertIsNone(X.applicable("drop_digit", "5 mg", {}, RNG))
        self.assertIsNone(X.applicable("drop_digit", "2.5 mg", {}, RNG))

    def test_decimal_shift(self):
        self.assertEqual(X.applicable("decimal_shift", "2.5 mg", {}, RNG), "25 mg")
        self.assertEqual(X.applicable("decimal_shift", "500 mg", {}, RNG), "50.0 mg")

    def test_x10(self):
        self.assertEqual(X.applicable("x10", "500 mg", {}, RNG), "5000 mg")
        self.assertIsNone(X.applicable("x10", "2.5 mg", {}, RNG))

    def test_lookalike_brand_uses_the_pair_table(self):
        self.assertEqual(X.applicable("lookalike_brand", "Glimera", {"brand": "Glimera"}, RNG), "Glumera")
        self.assertIsNone(X.applicable("lookalike_brand", "Pyrexin", {"brand": "Pyrexin"}, RNG))
        self.assertIsNone(X.applicable("lookalike_brand", "Glimera", {}, RNG))

    def test_phonetic_neighbour(self):
        self.assertEqual(X.applicable("phonetic_neighbour", "glimepiride", {}, RNG), "glipizide")
        self.assertEqual(X.applicable("phonetic_neighbour", "Glimepiride", {}, RNG), "Glipizide")

    def test_char_noise_keeps_length_and_letters(self):
        out = X.applicable("char_noise", "Glimepiride", {}, RNG)
        self.assertNotEqual(out, "Glimepiride")
        self.assertEqual(sorted(out), sorted("Glimepiride"))
        self.assertIsNone(X.applicable("char_noise", "Tab", {}, RNG))

    def test_mask_blanks_the_whole_token(self):
        self.assertEqual(X.applicable("mask", "500 mg", {}, RNG), X.MASK_CHAR * 6)

    def test_every_catalogue_pair_in_the_neighbour_tables_is_symmetric_and_known(self):
        for a, b in K.LOOKALIKE_BRANDS.items():
            self.assertEqual(K.LOOKALIKE_BRANDS[b], a)
            self.assertIn(a, K.BRAND_TO_PRODUCT)

    def test_evidence_state_table_is_the_documented_one(self):
        self.assertEqual(X.OP_EVIDENCE_STATE, EXPECTED_STATE)

    def test_corrupt_leaves_input_unchanged_and_records_spans(self):
        text = "Tab - Glimera - 500 mg - BD"
        spans = {"identity": (6, 13), "strength": (16, 22)}
        before = (text, dict(spans))
        observed, recs, states = X.corrupt(text, spans, [("strength", "x10"), ("identity", "lookalike_brand")], {"brand": "Glimera"}, RNG)
        self.assertEqual((text, spans), before)
        self.assertEqual(observed, "Tab - Glumera - 5000 mg - BD")
        for r in recs:
            self.assertEqual(text[slice(*r.rendered_span)], r.original)
            self.assertEqual(observed[slice(*r.observed_span)], r.replacement)
        self.assertEqual(states, {"identity": S.EvidenceState.DEGRADED, "strength": S.EvidenceState.DEGRADED})

    def test_corrupt_rejects_an_inapplicable_operation(self):
        with self.assertRaises(ValueError):
            X.corrupt("Tab - Pyrexin - 5 mg", {"strength": (15, 19)}, [("strength", "drop_digit")], {}, RNG)

    def test_no_op_means_identical_text(self):
        observed, recs, states = X.corrupt("abc", {"identity": (0, 3)}, [], {}, RNG)
        self.assertEqual((observed, recs, states), ("abc", [], {}))


class CorruptionInTheDataset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = C.dataset()
        cls.corrupted = [m for m in C.all_mentions(cls.ds) if m.corruption_mask]

    def test_corruption_is_present_and_varied(self):
        ops = {c.operation for m in self.corrupted for c in m.corruption_mask}
        self.assertTrue({"x10", "lookalike_brand", "mask", "char_noise"} <= ops, ops)
        self.assertGreaterEqual(len(ops & set(X.SUBSTITUTION_OPS)), 3)
        self.assertGreater(len(self.corrupted), 20)

    def test_clean_mentions_are_untouched(self):
        for m in C.all_mentions(self.ds):
            if not m.corruption_mask:
                self.assertEqual(m.observed_text, m.rendered_text)
                self.assertEqual(m.media_observed_ref, m.media_clean_ref)

    def test_rendered_text_is_recoverable_from_observed_text_and_records(self):
        for m in self.corrupted:
            self.assertNotEqual(m.observed_text, m.rendered_text)
            rebuilt = m.observed_text
            for c in sorted(m.corruption_mask, key=lambda c: -c.observed_span[0]):
                a, b = c.observed_span
                self.assertEqual(rebuilt[a:b], c.replacement)
                rebuilt = rebuilt[:a] + c.original + rebuilt[b:]
            self.assertEqual(rebuilt, m.rendered_text, m.mention_id)

    def test_evidence_states_follow_the_operation_table(self):
        rank = {S.EvidenceState.CLEAR: 0, S.EvidenceState.DEGRADED: 1, S.EvidenceState.DESTROYED: 2}
        for m in self.corrupted:
            worst = {}
            for c in m.corruption_mask:
                self.assertEqual(c.evidence_state, EXPECTED_STATE[c.operation])
                if rank[c.evidence_state] >= rank[worst.get(c.field, S.EvidenceState.CLEAR)]:
                    worst[c.field] = c.evidence_state
            for f, ev in m.evidence.items():
                self.assertEqual(ev.evidence_state, worst.get(f, S.EvidenceState.CLEAR), (m.mention_id, f))

    def test_substitutions_make_a_plausible_wrong_value_and_masks_destroy_the_token(self):
        for m in self.corrupted:
            for c in m.corruption_mask:
                self.assertNotEqual(c.original, c.replacement)
                if c.operation == "mask":
                    self.assertEqual(set(c.replacement), {X.MASK_CHAR})
                    self.assertEqual(len(c.replacement), len(c.original))
                if c.operation == "x10":
                    self.assertEqual(float(first_number(c.replacement)), 10 * float(first_number(c.original)))
                if c.operation == "drop_digit":
                    self.assertEqual(first_number(c.replacement), first_number(c.original)[:-1])
                if c.operation == "lookalike_brand":
                    self.assertEqual(K.LOOKALIKE_BRANDS[c.original.title() if c.original.isupper() else c.original].lower(), c.replacement.lower())

    def test_corruption_changes_evidence_only_never_the_intended_values(self):
        """A corrupted strength still has the intended strength in the mention fields, and the clean text still shows it."""
        n = 0
        for m in self.corrupted:
            for c in m.corruption_mask:
                if c.field == "strength" and c.operation in X.SUBSTITUTION_OPS:
                    expected = "/".join("%g" % i.strength_value for i in m.ingredients)
                    self.assertTrue(c.original.startswith(expected), (m.mention_id, c.original, expected))
                    self.assertNotEqual(c.replacement, c.original)
                    n += 1
        self.assertGreater(n, 3)

    def test_injected_corruption_pairs_have_a_corrupted_mention_and_label_recognition_error(self):
        n = 0
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            for q in p.pairs:
                a, b = men[q.mention_a], men[q.mention_b]
                fields = ("identity", "strength", "frequency", "duration", "status") if (a.history or b.history) else S.SCORED_FIELDS
                relevant = {"identity"} | {f for f in fields if f in a.evidence and f in b.evidence}
                if q.cause == S.Cause.INJECTED_CORRUPTION:
                    self.assertTrue(any(c.field in relevant for m in (a, b) for c in m.corruption_mask))
                    self.assertEqual(q.relation, S.Relation.CONSISTENT)
                    self.assertEqual(q.gold_label, S.GoldLabel.RECOGNITION_ERROR if q.determinable else S.GoldLabel.UNRESOLVED)
                    n += 1
                if q.cause == S.Cause.NONE:
                    self.assertFalse(any(c.field in relevant for m in (a, b) for c in m.corruption_mask))
        self.assertGreater(n, 20)

    def test_masked_fields_make_pairs_undeterminable_but_keep_the_cause(self):
        found = 0
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            for q in p.pairs:
                if not q.determinable:
                    a, b = men[q.mention_a], men[q.mention_b]
                    self.assertTrue(any(ev.evidence_state == S.EvidenceState.DESTROYED for m in (a, b) for ev in m.evidence.values()))
                    self.assertEqual(q.gold_label, S.GoldLabel.UNRESOLVED)
                    found += 1
        self.assertGreater(found, 0)

    def test_substitution_corruption_does_not_destroy_the_event(self):
        """A degraded (substituted) field in one mention is recoverable from the other mention of the same event: event state is the best state."""
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            for e in p.events:
                if e.encounter_ref == S.HISTORY or len(e.mention_ids) < 2:
                    continue
                for f in e.stated_fields:
                    states = [men[i].evidence[f].evidence_state for i in e.mention_ids if f in men[i].evidence]
                    if S.EvidenceState.CLEAR in states:
                        self.assertEqual(e.evidence_state[f], S.EvidenceState.CLEAR)

    def test_mask_character_never_occurs_in_clean_text(self):
        for m in C.all_mentions(self.ds):
            self.assertNotIn(X.MASK_CHAR, m.rendered_text)
            self.assertNotIn(X.MASK_CHAR, m.intended_text)

    def test_symbolic_only_no_media_or_model_artefacts(self):
        for p in self.ds.patients:
            for s in p.sources:
                self.assertTrue(all(isinstance(x, str) for x in s.lines))


if __name__ == "__main__":
    unittest.main()

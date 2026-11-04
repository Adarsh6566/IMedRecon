"""Approved E1 policy clarifications A5 (substitution), A6 (status transitions) and A10 (corruption attribution): rule-level tests."""
import copy
import os
import unittest

import e1_common as C
from imedrecon import compare as K
from imedrecon import schema as S
from imedrecon.pilot.generate import dataset_hash, generate_pilot
from imedrecon.pilot.labels import label_patient

SEEDS = range(5)


def find(pairs, a, b):
    return next(q for q in pairs if {q.mention_a, q.mention_b} == {a, b})


class CompareModule(unittest.TestCase):
    """A6 table and the status comparison that labels (and a later B2) share."""

    def test_listed_transitions_only(self):
        St = S.Status
        for earlier, later in ((St.STARTED, St.STOPPED), (St.ACTIVE, St.STOPPED), (St.CHANGED, St.STOPPED), (St.ACTIVE, St.HELD),
                               (St.STARTED, St.HELD), (St.HELD, St.ACTIVE), (St.HELD, St.CHANGED)):
            self.assertTrue(K.is_transition(earlier, later), (earlier, later))
        for earlier, later in ((St.ACTIVE, St.ACTIVE), (St.STARTED, St.ACTIVE), (St.ACTIVE, St.CHANGED), (St.HELD, St.STOPPED), (St.HELD, St.HELD),
                               (St.STOPPED, St.ACTIVE), (St.UNKNOWN, St.STOPPED), (St.ACTIVE, St.UNKNOWN), (St.HISTORICAL, St.ACTIVE),
                               (St.ACTIVE, St.HISTORICAL)):
            self.assertFalse(K.is_transition(earlier, later), (earlier, later))

    def test_status_agreement_is_by_phase_across_time_and_exact_within_a_time_point(self):
        St = S.Status
        self.assertTrue(K.agree("status", St.STARTED, St.ACTIVE, cross_time=True))
        self.assertTrue(K.agree("status", St.ACTIVE, St.CHANGED, cross_time=True))
        self.assertFalse(K.agree("status", St.ACTIVE, St.STOPPED, cross_time=True))
        self.assertFalse(K.agree("status", St.HELD, St.ACTIVE, cross_time=True))
        self.assertFalse(K.agree("status", St.UNKNOWN, St.UNKNOWN, cross_time=True))
        self.assertFalse(K.agree("status", St.ACTIVE, St.CHANGED))
        self.assertTrue(K.agree("status", St.ACTIVE, St.ACTIVE))

    def test_labels_use_the_shared_comparison(self):
        from imedrecon.pilot import labels
        self.assertIs(labels.disagreements, K.disagreements)
        self.assertIs(labels.is_transition, K.is_transition)


class SubstitutionA5(unittest.TestCase):
    def test_only_the_explicit_link_makes_a_substitution_pair(self):
        ds = C.dataset()
        p = next(p for p in ds.patients if any(q.substitution for q in p.pairs))
        self.assertTrue(any(e.substitution_of for e in p.events))
        q0 = copy.deepcopy(p)
        for e in q0.events:
            e.substitution_of = None
        relabelled = label_patient(q0.patient_id, q0.events, q0.mentions)
        self.assertFalse(any(q.substitution for q in relabelled))
        ids = {e.lineage_id: {i.generic_id for i in e.ingredients} for e in p.events}
        link = next((e.lineage_id, next(x.lineage_id for x in p.events if x.event_id == e.substitution_of)) for e in p.events if e.substitution_of)
        new_l, old_l = link
        men = {m.mention_id: m for m in q0.mentions}
        ev = {e.event_id: e for e in q0.events}
        for q in relabelled:  # no pair joins the two lineages once the explicit link is removed
            lin = {ev[men[q.mention_a].event_id].lineage_id, ev[men[q.mention_b].event_id].lineage_id}
            self.assertNotEqual(lin, {new_l, old_l})
        self.assertNotEqual(ids[new_l], ids[old_l])

    def test_labels_module_does_not_read_the_catalogue(self):
        path = os.path.join(C.SRC, "imedrecon", "pilot", "labels.py")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn("catalog", text.replace("the catalogue", ""))
        self.assertNotIn("SUBSTITUTES", text)

    def test_same_encounter_and_history_row_forms_occur_across_seeds(self):
        forms = set()
        for seed in SEEDS:
            ds = C.dataset(seed)
            for p in ds.patients:
                men = {m.mention_id: m for m in p.mentions}
                ev = {e.event_id: e for e in p.events}
                for q in p.pairs:
                    if not q.substitution:
                        continue
                    a, b = men[q.mention_a], men[q.mention_b]
                    self.assertEqual(q.relation, S.Relation.TEMPORAL_CHANGE)
                    self.assertEqual(q.cause, S.Cause.SEEDED_TEMPORAL_CHANGE)
                    self.assertTrue(q.evaluation_pair)
                    if not (a.history or b.history):
                        forms.add("same_encounter")
                    else:
                        h = a if a.history else b
                        forms.add("history_row_same_run" if ev[h.event_id].encounter_ref != S.HISTORY else "history_row_later_run")
        self.assertEqual(forms, {"same_encounter", "history_row_same_run", "history_row_later_run"})


class CorruptionAttributionA10(unittest.TestCase):
    """Mutate a copy of a real patient: add a corruption record to a chosen field and relabel."""

    @staticmethod
    def record(field):
        return S.CorruptionRecord(field=field, operation="char_noise", parameters={}, evidence_state=S.EvidenceState.DEGRADED, rendered_span=(0, 1),
                                  observed_span=(0, 1), original="x", replacement="x")

    def pick(self):
        for p in C.dataset().patients:
            men = {m.mention_id: m for m in p.mentions}
            for e in p.events:
                if e.encounter_ref == S.HISTORY or len(e.mention_ids) != 2 or e.disputed_values:
                    continue
                a, b = (men[i] for i in e.mention_ids)
                if a.corruption_mask or b.corruption_mask or {a.meta.surface, b.meta.surface} != {"rx", "dict"}:
                    continue
                only = (set(a.evidence) - set(b.evidence)) - {"identity"}
                joint = (set(a.evidence) & set(b.evidence)) - {"identity"}
                if only and joint:
                    return p, a.mention_id, b.mention_id, sorted(only)[0], sorted(joint)[0]
        self.fail("no suitable pair in the pilot")

    def relabel(self, p, a_id, b_id, field):
        q = copy.deepcopy(p)
        a = next(m for m in q.mentions if m.mention_id == a_id)
        if field:
            a.corruption_mask.append(self.record(field))
        return find(label_patient(q.patient_id, q.events, q.mentions), a_id, b_id)

    def test_unrelated_corruption_leaves_the_cause_none(self):
        p, a, b, only, joint = self.pick()
        self.assertEqual(self.relabel(p, a, b, None).cause, S.Cause.NONE)
        self.assertEqual(self.relabel(p, a, b, only).cause, S.Cause.NONE)

    def test_corruption_of_a_jointly_stated_field_or_identity_is_injected(self):
        p, a, b, only, joint = self.pick()
        for f in (joint, "identity"):
            q = self.relabel(p, a, b, f)
            self.assertEqual(q.cause, S.Cause.INJECTED_CORRUPTION, f)
            self.assertEqual(q.gold_label, S.GoldLabel.RECOGNITION_ERROR)
            self.assertEqual(q.relation, S.Relation.CONSISTENT)

    def test_a_semantic_cause_outranks_corruption(self):
        for p in C.dataset().patients:
            men = {m.mention_id: m for m in p.mentions}
            for q in p.pairs:
                if q.cause in (S.Cause.SEEDED_CONTRADICTION, S.Cause.SEEDED_TEMPORAL_CHANGE, S.Cause.SEEDED_DUPLICATE):
                    self.assertNotEqual(q.relation, S.Relation.CONSISTENT)


class StatusTransitionsA6(unittest.TestCase):
    def test_stop_with_unchanged_regimen_is_temporal_not_consistent(self):
        n = 0
        for p in C.dataset().patients:
            men = {m.mention_id: m for m in p.mentions}
            evs = {e.event_id: e for e in p.events}
            for e in p.events:
                if e.status == S.Status.STOPPED and e.history_mention_ids and not e.disputed_values:
                    for hid in e.history_mention_ids:
                        for mid in e.mention_ids:
                            q = find(p.pairs, hid, mid)
                            self.assertEqual((q.relation, q.cause), (S.Relation.TEMPORAL_CHANGE, S.Cause.SEEDED_TEMPORAL_CHANGE))
                            self.assertEqual(evs[men[hid].history.represents_event_id].status in (S.Status.STARTED, S.Status.ACTIVE, S.Status.CHANGED), True)
                            n += 1
        self.assertGreater(n, 5)

    def test_within_an_encounter_a_stop_in_two_sources_is_not_a_change(self):
        for p in C.dataset().patients:
            men = {m.mention_id: m for m in p.mentions}
            for q in p.pairs:
                a, b = men[q.mention_a], men[q.mention_b]
                if not (a.history or b.history) and a.encounter_id == b.encounter_id and a.event_id == b.event_id:
                    self.assertNotEqual(q.relation, S.Relation.TEMPORAL_CHANGE)


class AcrossSeeds(unittest.TestCase):
    def test_deterministic_valid_and_covering_for_several_seeds(self):
        for seed in SEEDS:
            first = generate_pilot(seed, 20)
            self.assertEqual(S.validate_dataset(first), [], seed)
            self.assertEqual(dataset_hash(first), dataset_hash(generate_pilot(seed, 20)), seed)
            pairs = [q for p in first.patients for q in p.pairs]
            for needed in (S.Relation.TEMPORAL_CHANGE, S.Relation.CONSISTENT, S.Relation.CONTRADICTION, S.Relation.DUPLICATE, S.Relation.UNRESOLVED):
                self.assertTrue(any(q.relation == needed for q in pairs), (seed, needed))
            self.assertTrue(any(q.substitution for q in pairs), seed)
            for p in first.patients:
                for q in p.pairs:
                    self.assertEqual(q.gold_label.value == "unresolved", (not q.determinable) or q.cause == S.Cause.SEEDED_AMBIGUITY)
        self.assertEqual(len({dataset_hash(C.dataset(s)) for s in SEEDS}), len(SEEDS))


if __name__ == "__main__":
    unittest.main()

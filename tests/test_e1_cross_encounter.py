"""A14 (unsupported transitions), A7 (cross-encounter differences) and D1-D3: labelling-level tests on mutated copies of real patients."""
import copy
import unittest

import e1_common as C
from imedrecon import compare as K
from imedrecon import schema as S
from imedrecon.pilot import generate as G
from imedrecon.pilot.labels import label_patient

St, Rel = S.Status, S.Relation


def last_in_lineage(p, e):
    return e.event_id not in {x.previous_event_id for x in p.events if x.previous_event_id}


def labelled(p):
    men = {m.mention_id: m for m in p.mentions}
    return men, label_patient(p.patient_id, p.events, p.mentions)


def pairs_of_event(men, pairs, event_id, history=None):
    out = []
    for q in pairs:
        if q.substitution:
            continue
        a, b = men[q.mention_a], men[q.mention_b]
        if event_id in (a.event_id, b.event_id) and (history is None or bool(a.history or b.history) == history):
            out.append(q)
    return out


def find_event(status_prev, status_now, need_history=True):
    """A (patient copy, event) in the seed-0 pilot whose chain is prev -> now, last of its lineage, with a history row."""
    for seed in range(3):
      for p in C.dataset(seed).patients:
        ev = {e.event_id: e for e in p.events}
        for e in p.events:
            if (e.encounter_ref != S.HISTORY and e.previous_event_id and ev[e.previous_event_id].status == status_prev and e.status == status_now
                    and last_in_lineage(p, e) and (e.history_mention_ids or not need_history) and not e.disputed_values
                    and not e.substitution_of and not any(x.substitution_of == e.event_id for x in p.events)):
                q = copy.deepcopy(p)
                return q, next(x for x in q.events if x.event_id == e.event_id)
    raise AssertionError("no case %s -> %s" % (status_prev, status_now))


def set_status(q, e, status, cue):
    e.status = status
    for m in q.mentions:
        if m.mention_id in e.mention_ids:
            m.status = status if cue else None
            if cue:
                if "status" not in m.evidence:
                    m.evidence["status"] = copy.deepcopy(m.evidence["identity"])
                    m.evidence["status"].field = "status"
                m.field_state["status"] = "stated"
            else:
                m.evidence.pop("status", None)
                m.field_state["status"] = "not_stated"


class UnsupportedTransitionsA14(unittest.TestCase):
    def check_unresolved(self, q, e, expect_t):
        men, pairs = labelled(q)                         # must not raise
        h_pairs = pairs_of_event(men, pairs, e.event_id, history=True)
        self.assertTrue(h_pairs)
        for x in h_pairs:
            self.assertEqual((x.relation, x.cause, x.gold_label), (Rel.UNRESOLVED, S.Cause.SEEDED_AMBIGUITY, S.GoldLabel.UNRESOLVED), x.pair_id)
            self.assertTrue(x.evaluation_pair)
        t_pairs = [x for x in pairs if not x.evaluation_pair and e.event_id in (men[x.mention_a].event_id, men[x.mention_b].event_id)]
        self.assertEqual(len(t_pairs), 1 if expect_t else 0)
        for x in t_pairs:
            self.assertEqual((x.relation, x.cause), (Rel.UNRESOLVED, S.Cause.SEEDED_AMBIGUITY))

    def test_held_to_stopped_with_and_without_a_cue_is_unresolved(self):
        for cue in (True, False):
            q, e = find_event(St.HELD, St.ACTIVE)
            set_status(q, e, St.STOPPED, cue)
            self.check_unresolved(q, e, expect_t=True)

    def test_a_change_after_stopped_is_unresolved(self):
        q, e = find_event(St.ACTIVE, St.ACTIVE)
        prev = next(x for x in q.events if x.event_id == e.previous_event_id)
        prev.status = St.STOPPED
        self.check_unresolved(q, e, expect_t=True)

    def test_a_changed_value_after_held_stopped_is_still_unresolved(self):
        q, e = find_event(St.HELD, St.ACTIVE)
        e.status = St.CHANGED
        prev = next(x for x in q.events if x.event_id == e.previous_event_id)
        prev.status = St.STOPPED          # stopped -> changed: unsupported, outranks the changed-value rule
        men, pairs = labelled(q)
        for x in pairs_of_event(men, pairs, e.event_id, history=True):
            self.assertEqual(x.relation, Rel.UNRESOLVED)

    def test_same_phase_pairs_are_not_unsupported(self):
        q, e = find_event(St.HELD, St.ACTIVE)
        set_status(q, e, St.HELD, True)     # held -> held: no change of phase, not a transition, not unsupported
        men, pairs = labelled(q)
        for x in pairs_of_event(men, pairs, e.event_id, history=True):
            self.assertEqual(x.relation, Rel.CONSISTENT)

    def test_listed_transitions_are_untouched(self):
        for prev, now in ((St.HELD, St.ACTIVE), (St.ACTIVE, St.STOPPED), (St.ACTIVE, St.HELD), (St.CHANGED, St.STOPPED)):
            q, e = find_event(prev, now)
            men, pairs = labelled(q)
            rels = {x.relation for x in pairs_of_event(men, pairs, e.event_id, history=True)}
            self.assertEqual(rels, {Rel.TEMPORAL_CHANGE}, (prev, now))

    def test_table_helpers(self):
        self.assertTrue(K.is_unsupported_transition(St.HELD, St.STOPPED))
        self.assertTrue(K.is_unsupported_transition(St.STOPPED, St.ACTIVE))
        self.assertTrue(K.is_unsupported_transition(St.STOPPED, St.HELD))
        for a, b in ((St.ACTIVE, St.STOPPED), (St.HELD, St.ACTIVE), (St.HELD, St.HELD), (St.ACTIVE, St.CHANGED), (St.UNKNOWN, St.STOPPED),
                     (St.HISTORICAL, St.ACTIVE), (St.ACTIVE, St.UNKNOWN)):
            self.assertFalse(K.is_unsupported_transition(a, b), (a, b))

    def test_generator_assertion_rejects_unsupported_transitions(self):
        for p in C.dataset().patients:
            G.check_status_transitions(p.events, p.mentions)          # the real data passes
        q, e = find_event(St.HELD, St.ACTIVE)
        e.status = St.STOPPED
        with self.assertRaises(G.GeneratorInvariantError):
            G.check_status_transitions(q.events, q.mentions)
        q, e = find_event(St.ACTIVE, St.ACTIVE)
        next(x for x in q.events if x.event_id == e.previous_event_id).status = St.STOPPED
        with self.assertRaises(G.GeneratorInvariantError):
            G.check_status_transitions(q.events, q.mentions)

    def test_the_generator_never_produces_one_across_seeds(self):
        for seed in range(10):
            for p in C.dataset(seed).patients:
                G.check_status_transitions(p.events, p.mentions)


class CrossEncounterDifferencesA7(unittest.TestCase):
    """The three cases of the conservative rule, each on a real event."""

    def test_same_encounter_conflict_is_contradiction(self):
        n = 0
        for p in (p for seed in range(5) for p in C.dataset(seed).patients):
            men = {m.mention_id: m for m in p.mentions}
            for e in p.events:
                if e.disputed_values and e.encounter_ref != S.HISTORY:
                    own = [i for i in e.mention_ids]
                    q = next(x for x in p.pairs if {x.mention_a, x.mention_b} == set(own[:2]))
                    self.assertEqual((q.relation, q.cause), (Rel.CONTRADICTION, S.Cause.SEEDED_CONTRADICTION))
                    n += 1
        self.assertGreater(n, 3)

    def test_difference_carried_by_the_prescription_across_encounters_is_temporal_change(self):
        n = 0
        for p in C.dataset().patients:
            men = {m.mention_id: m for m in p.mentions}
            for e in p.events:
                if e.status == St.CHANGED and e.history_mention_ids:
                    for hid in e.history_mention_ids:
                        for mid in e.mention_ids:
                            q = next(x for x in p.pairs if {x.mention_a, x.mention_b} == {hid, mid})
                            if men[mid].source_type.value.startswith("rx"):
                                self.assertEqual((q.relation, q.cause), (Rel.TEMPORAL_CHANGE, S.Cause.SEEDED_TEMPORAL_CHANGE))
                                n += 1
        self.assertGreater(n, 10)

    def test_difference_carried_by_an_explicit_change_cue_alone_is_temporal_change(self):
        """Drop the prescription mention of a changed event, keep a dictation that states the new value with a `changed` cue."""
        for p in C.dataset().patients:
            for e in p.events:
                if e.status != St.CHANGED or not e.history_mention_ids or not last_in_lineage(p, e):
                    continue
                men = {m.mention_id: m for m in p.mentions}
                dicts = [men[i] for i in e.mention_ids if men[i].source_type == S.SourceType.DICTATION and men[i].status == St.CHANGED]
                rxs = [men[i] for i in e.mention_ids if men[i].source_type.value.startswith("rx")]
                if not dicts or not rxs:
                    continue
                q = copy.deepcopy(p)
                qe = next(x for x in q.events if x.event_id == e.event_id)
                qe.mention_ids = [dicts[0].mention_id]
                q.mentions = [m for m in q.mentions if m.mention_id not in {r.mention_id for r in rxs}]
                m2, pairs = labelled(q)
                got = [x for x in pairs if {x.mention_a, x.mention_b} & {dicts[0].mention_id} and any(m2[i].history for i in (x.mention_a, x.mention_b))]
                self.assertTrue(got)
                differing_pairs = [x for x in got if disagreements_exist(m2, x)]
                self.assertTrue(differing_pairs)          # the dictation really states a different value from the history row
                for x in differing_pairs:
                    self.assertEqual((x.relation, x.cause), (Rel.TEMPORAL_CHANGE, S.Cause.SEEDED_TEMPORAL_CHANGE))
                return
        self.fail("no changed event with a dictation `changed` cue and a prescription")

    def test_difference_without_evidence_is_unresolved_not_contradiction(self):
        n = 0
        for p in (p for seed in range(5) for p in C.dataset(seed).patients):
            men = {m.mention_id: m for m in p.mentions}
            for e in p.events:
                if e.disputed_values and e.encounter_ref != S.HISTORY and e.history_mention_ids:
                    own = [men[i] for i in e.mention_ids]
                    for hid in e.history_mention_ids:
                        for m in own:
                            q = next(x for x in p.pairs if {x.mention_a, x.mention_b} == {hid, m.mention_id})
                            if disagreements_exist(men, q):
                                self.assertEqual((q.relation, q.cause, q.gold_label), (Rel.UNRESOLVED, S.Cause.SEEDED_AMBIGUITY, S.GoldLabel.UNRESOLVED))
                                self.assertTrue(q.evaluation_pair)
                                n += 1
        self.assertGreater(n, 3)

    def test_unevidenced_difference_outranks_a_listed_transition(self):
        """D1: a resume whose dictation also disagrees with the record without evidence of change is unresolved for that mention only."""
        n = 0
        for seed in range(10):
            for p in C.dataset(seed).patients:
                men = {m.mention_id: m for m in p.mentions}
                evs = {e.event_id: e for e in p.events}
                for e in p.events:
                    if e.encounter_ref == S.HISTORY or not e.disputed_values or not e.history_mention_ids:
                        continue
                    rep = evs[men[e.history_mention_ids[0]].history.represents_event_id]
                    if K.is_transition(rep.status, e.status):
                        by_mention = {}
                        for hid in e.history_mention_ids:
                            for mid in e.mention_ids:
                                q = next(x for x in p.pairs if {x.mention_a, x.mention_b} == {hid, mid})
                                by_mention[mid] = q.relation
                        self.assertIn(Rel.UNRESOLVED, by_mention.values())
                        self.assertIn(Rel.TEMPORAL_CHANGE, by_mention.values())      # the prescription line still evidences the resume
                        n += 1
        self.assertGreater(n, 3)

    def test_contradiction_is_never_assigned_across_encounters(self):
        for seed in range(10):
            for p in C.dataset(seed).patients:
                men = {m.mention_id: m for m in p.mentions}
                for q in p.pairs:
                    if q.relation == Rel.CONTRADICTION:
                        self.assertEqual(men[q.mention_a].encounter_id, men[q.mention_b].encounter_id)
                        self.assertIsNone(men[q.mention_a].history)
                        self.assertIsNone(men[q.mention_b].history)


def disagreements_exist(men, q):
    a, b = men[q.mention_a], men[q.mention_b]
    return bool(K.disagreements(a, b, ("identity", "strength", "frequency", "duration"), cross_time=True))


class ResumeEvidenceD2(unittest.TestCase):
    def test_a_resume_with_prescription_or_cue_is_temporal_change(self):
        q, e = find_event(St.HELD, St.ACTIVE)
        men, pairs = labelled(q)
        self.assertEqual({x.relation for x in pairs_of_event(men, pairs, e.event_id, history=True)}, {Rel.TEMPORAL_CHANGE})

    def test_dictation_without_cue_is_not_evidence_of_a_resume(self):
        q, e = find_event(St.HELD, St.ACTIVE)
        keep = next(m for m in q.mentions if m.mention_id in e.mention_ids and m.source_type == S.SourceType.DICTATION)
        drop = {i for i in e.mention_ids if i != keep.mention_id}
        e.mention_ids = [keep.mention_id]
        q.mentions = [m for m in q.mentions if m.mention_id not in drop]
        keep.status = None
        keep.evidence.pop("status", None)
        keep.field_state["status"] = "not_stated"
        men, pairs = labelled(q)
        got = pairs_of_event(men, pairs, e.event_id, history=True)
        self.assertTrue(got)
        for x in got:
            self.assertEqual((x.relation, x.cause), (Rel.UNRESOLVED, S.Cause.SEEDED_AMBIGUITY))

    def test_dictation_with_a_status_cue_is_evidence(self):
        q, e = find_event(St.HELD, St.ACTIVE)
        keep = next(m for m in q.mentions if m.mention_id in e.mention_ids and m.source_type == S.SourceType.DICTATION)
        drop = {i for i in e.mention_ids if i != keep.mention_id}
        e.mention_ids = [keep.mention_id]
        q.mentions = [m for m in q.mentions if m.mention_id not in drop]
        set_status(q, e, St.ACTIVE, True)
        men, pairs = labelled(q)
        for x in pairs_of_event(men, pairs, e.event_id, history=True):
            self.assertEqual(x.relation, Rel.TEMPORAL_CHANGE)


if __name__ == "__main__":
    unittest.main()

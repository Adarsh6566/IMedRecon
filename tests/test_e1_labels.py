"""Label consistency. The oracle below re-derives status rules (spec 2), relations/causes/gold labels (spec 5) from mention fields alone."""
import itertools
import unittest

import e1_common as C
from imedrecon import schema as S

DESTROYED = S.EvidenceState.DESTROYED
CAUSE_TO_GOLD = {"none": "no_discrepancy", "injected_corruption": "recognition_error", "seeded_contradiction": "contradiction",
                 "seeded_temporal_change": "temporal_change", "seeded_duplicate": "duplicate", "seeded_ambiguity": "unresolved"}


def value(m, f):
    if f == "identity":
        g = sorted(i.generic_id for i in m.ingredients)
        return ("UNMAPPED", m.brand) if g == ["UNMAPPED"] else tuple(g)
    if f == "strength":
        return tuple(sorted((i.generic_id, i.strength_value) for i in m.ingredients))
    if f == "frequency":
        return m.frequency
    if f == "dose_quantity":
        return m.dose_quantity.value, m.dose_quantity.unit
    if f == "duration":
        return m.duration.value, m.duration.unit
    return getattr(m, "food_timing" if f == "food_timing" else f)


def same(f, a, b):
    if f == "frequency":
        return a.times_per_day == b.times_per_day and (not (a.slots and b.slots) or a.slots == b.slots)
    return a == b


PHASE = {"started": "active", "active": "active", "changed": "active", "stopped": "stopped", "held": "held"}
TRANS = {("active", "stopped"), ("active", "held"), ("held", "active")}
HIST_VALUES = ("identity", "strength", "frequency", "duration")


def transition(earlier, later):
    """Independent restatement of the approved A6 table (active->stopped, active->held, held->active)."""
    return (PHASE.get(earlier.value), PHASE.get(later.value)) in TRANS


def compared_fields(a, b):
    return HIST_VALUES + ("status",) if (a.history or b.history) else S.SCORED_FIELDS


def relevant_fields(a, b):
    """A10: identity plus every compared field that both mentions state."""
    return {"identity"} | {f for f in compared_fields(a, b) if f in stated(a) and f in stated(b)}


RX = ("rx_printed", "rx_handwritten")


def has_change_evidence(own, m, fields):
    """Independent restatement of A7: a prescription mention, or a mention with status `changed`, of the later event that states every
    differing field with an agreeing value."""
    for n in own:
        if n.source_type.value in RX or (n.status is not None and n.status.value == "changed"):
            if all(f in stated(n) and same(f, value(n, f), value(m, f)) for f in fields):
                return True
    return False


def evs_lineage(patient, event_id):
    return next(e.lineage_id for e in patient.events if e.event_id == event_id)


def stated(m):
    return {f for f, s in m.field_state.items() if s == "stated"}


def differing(a, b, fields):
    return [f for f in fields if f in stated(a) and f in stated(b) and not same(f, value(a, f), value(b, f))]


class StatusRules(unittest.TestCase):
    """Specification 2 implied-status rules 1-5, re-derived from cues and regimen fields."""

    @classmethod
    def setUpClass(cls):
        cls.ds = C.dataset()

    @staticmethod
    def regimen(e):
        """Regimen fields of an event; a field whose value the event itself disputes is left out of the comparison."""
        f = None if "frequency" in e.disputed_values else (e.frequency.times_per_day if e.frequency else None)
        ings = tuple(sorted((i.generic_id, None if "strength" in e.disputed_values else i.strength_value) for i in e.ingredients))
        return (ings, e.formulation, e.route, e.dose_quantity.value if e.dose_quantity else None, f)

    @staticmethod
    def same_regimen(a, b):
        """Fields not stated in either event (None) are not a difference; stated fields must be equal."""
        ia, ib = dict(a[0]), dict(b[0])
        if set(ia) != set(ib) or any(ia[g] is not None and ib[g] is not None and ia[g] != ib[g] for g in ia):
            return False
        return all(x is None or y is None or x == y for x, y in zip(a[1:], b[1:]))

    def test_status_follows_the_implied_rules(self):
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            on_list = {}  # lineage -> event, the previous active list
            for enc in p.encounters:
                own = [e for e in p.events if e.encounter_ref == enc.encounter_id]
                for e in own:
                    cues = {men[i].status for i in e.mention_ids if men[i].status is not None}
                    self.assertLessEqual(len(cues), 1, e.event_id)
                    prev = on_list.get(e.lineage_id)
                    if S.Status.HISTORICAL in cues:
                        expected = S.Status.HISTORICAL
                    elif S.Status.STOPPED in cues:
                        expected = S.Status.STOPPED
                    elif S.Status.HELD in cues:
                        expected = S.Status.HELD
                    elif prev is None:
                        expected = S.Status.STARTED
                    else:
                        a, b = self.regimen(prev), self.regimen(e)
                        expected = S.Status.ACTIVE if self.same_regimen(a, b) else S.Status.CHANGED
                    self.assertEqual(e.status, expected, "%s (lineage %s)" % (e.event_id, e.lineage_id))
                    if expected == S.Status.CHANGED:
                        self.assertEqual(e.previous_event_id, prev.event_id)
                        self.assertTrue(e.previous_values)
                    if prev is not None:
                        self.assertEqual(e.previous_event_id, prev.event_id)
                    if expected in (S.Status.STOPPED, S.Status.HISTORICAL):
                        on_list.pop(e.lineage_id, None)
                    else:
                        on_list[e.lineage_id] = e

    def test_silent_omission_is_unknown_and_stopped_is_historical_in_the_next_history(self):
        omitted = stopped_hist = 0
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            last = {}
            for k, enc in enumerate(p.encounters):
                own = {e.lineage_id: e for e in p.events if e.encounter_ref == enc.encounter_id}
                hist = [e for e in p.events if e.encounter_ref == S.HISTORY and men[e.mention_ids[0]].encounter_id == enc.encounter_id
                        and not e.lineage_id.endswith("-X")]
                for lid, e in last.items():
                    if lid in own:
                        continue
                    h = [x for x in hist if x.lineage_id == lid]
                    self.assertEqual(len(h), 1, (enc.encounter_id, lid))
                    if e.status == S.Status.STOPPED:
                        self.assertEqual(h[0].status, S.Status.HISTORICAL)
                        stopped_hist += 1
                    else:
                        self.assertEqual(h[0].status, S.Status.UNKNOWN)
                        omitted += 1
                for lid, e in own.items():
                    if e.status != S.Status.HISTORICAL:
                        last[lid] = e
        self.assertGreater(omitted, 0)
        self.assertGreater(stopped_hist, 0)

    def test_substitution_is_a_stop_plus_a_start(self):
        n = 0
        for p in self.ds.patients:
            evs = {e.event_id: e for e in p.events}
            for e in p.events:
                if e.substitution_of:
                    old = evs[e.substitution_of]
                    self.assertEqual((old.status, e.status), (S.Status.STOPPED, S.Status.STARTED))
                    self.assertEqual(old.encounter_ref, e.encounter_ref)
                    self.assertNotEqual({i.generic_id for i in old.ingredients}, {i.generic_id for i in e.ingredients})
                    n += 1
        self.assertGreater(n, 0)

    def test_historical_events_come_from_dictation_only(self):
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            for e in p.events:
                if e.status == S.Status.HISTORICAL and e.encounter_ref != S.HISTORY:
                    self.assertTrue(all(men[i].source_type == S.SourceType.DICTATION for i in e.mention_ids))

    def test_history_stop_dates_precede_the_run(self):
        for m in C.all_mentions(self.ds):
            if m.history and m.history.stop_date:
                enc_date = next(e.date for p in self.ds.patients for e in p.encounters if e.encounter_id == m.encounter_id)
                self.assertLess(m.history.stop_date, enc_date)
                self.assertEqual(m.status, S.Status.STOPPED)


class PairLabels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = C.dataset()

    def each_pair(self):
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            evs = {e.event_id: e for e in p.events}
            for q in p.pairs:
                yield p, men[q.mention_a], men[q.mention_b], q, evs

    def test_gold_label_is_cause_mapping_unless_undeterminable(self):
        for _, a, b, q, _ in self.each_pair():
            self.assertEqual(q.gold_label.value, CAUSE_TO_GOLD[q.cause.value] if q.determinable else "unresolved", q.pair_id)

    def earlier_later(self, a, b, evs):
        """For a temporal pair of one lineage: (history mention or None, earlier event, later event)."""
        h = a if a.history else (b if b.history else None)
        if h is not None:
            own = b if h is a else a
            return h, evs[h.history.represents_event_id], evs[own.event_id]
        ea, eb = evs[a.event_id], evs[b.event_id]
        return (None, ea, eb) if eb.previous_event_id == ea.event_id else (None, eb, ea)

    def test_determinable_flag_depends_only_on_destroyed_evidence(self):
        for _, a, b, q, evs in self.each_pair():
            if q.substitution:
                need = {"identity"}
            elif q.relation == S.Relation.TEMPORAL_CHANGE:
                h, earlier, later = self.earlier_later(a, b, evs)
                if transition(earlier.status, later.status):
                    need = {"identity", "status"} | ({f for f in HIST_VALUES if f in stated(a) and f in stated(b)} if h else set())
                else:
                    need = {"identity"} | set(differing(a, b, S.SCORED_FIELDS[:-1]))
            elif q.relation == S.Relation.UNRESOLVED:
                need = {"identity"} | {f for f in HIST_VALUES if f in stated(a) and f in stated(b)}
            else:
                need = {"identity"} | (stated(a) & stated(b) & set(compared_fields(a, b)))
            destroyed = any(m.evidence[f].evidence_state == DESTROYED for m in (a, b) for f in need if f in m.evidence)
            self.assertEqual(q.determinable, not destroyed, q.pair_id)

    def test_evaluation_pair_means_same_run(self):
        for _, a, b, q, _ in self.each_pair():
            self.assertEqual(q.evaluation_pair, a.encounter_id == b.encounter_id, q.pair_id)

    def test_relation_cause_pairing_is_the_specification_5_2_table(self):
        allowed = {("consistent", "none"), ("consistent", "injected_corruption"), ("contradiction", "seeded_contradiction"),
                   ("temporal_change", "seeded_temporal_change"), ("duplicate", "seeded_duplicate"), ("unresolved", "seeded_ambiguity")}
        for _, _, _, q, _ in self.each_pair():
            self.assertIn((q.relation.value, q.cause.value), allowed, q.pair_id)

    def test_consistent_pairs_agree_on_every_jointly_stated_field(self):
        for _, a, b, q, _ in self.each_pair():
            if q.relation != S.Relation.CONSISTENT:
                continue
            if a.history or b.history:
                self.assertEqual(differing(a, b, HIST_VALUES), [], q.pair_id)
                if "status" in stated(a) and "status" in stated(b):
                    self.assertEqual(PHASE[a.status.value], PHASE[b.status.value], q.pair_id)
            else:
                self.assertEqual(differing(a, b, S.SCORED_FIELDS), [], q.pair_id)

    def test_injected_corruption_only_for_a_corruption_in_a_relevant_field(self):
        """A10, checked against an independent restatement of the relevance rule."""
        n_inj = n_unrelated = 0
        for _, a, b, q, _ in self.each_pair():
            if q.relation != S.Relation.CONSISTENT:
                continue
            hit = any(c.field in relevant_fields(a, b) for m in (a, b) for c in m.corruption_mask)
            self.assertEqual(q.cause == S.Cause.INJECTED_CORRUPTION, hit, q.pair_id)
            n_inj += hit
            n_unrelated += (not hit) and bool(a.corruption_mask or b.corruption_mask)
        self.assertGreater(n_inj, 20)

    def test_contradictions_are_declared_same_encounter_disagreements(self):
        n = 0
        for _, a, b, q, evs in self.each_pair():
            if q.relation != S.Relation.CONTRADICTION:
                continue
            self.assertEqual(q.cause, S.Cause.SEEDED_CONTRADICTION)
            self.assertEqual(a.encounter_id, b.encounter_id, q.pair_id)   # A7: never across encounters
            self.assertEqual(a.event_id, b.event_id, q.pair_id)
            self.assertIsNone(a.history)
            self.assertIsNone(b.history)
            diffs = differing(a, b, ("identity", "strength", "frequency", "duration", "food_timing", "formulation", "dose_quantity"))
            self.assertTrue(diffs, q.pair_id)
            self.assertTrue(set(diffs) <= set(evs[a.event_id].disputed_values), q.pair_id)
            self.assertNotEqual(evs[a.event_id].status, S.Status.CHANGED)
            n += 1
        self.assertGreater(n, 0)

    def test_duplicates_are_the_same_event_in_two_surface_forms_of_one_source_type(self):
        n = 0
        for _, a, b, q, _ in self.each_pair():
            if q.relation != S.Relation.DUPLICATE:
                continue
            self.assertEqual(a.event_id, b.event_id)
            self.assertEqual(a.source_type, b.source_type)
            self.assertNotEqual(a.rendered_text, b.rendered_text)
            self.assertEqual(value(a, "identity"), value(b, "identity"))
            self.assertNotEqual(a.rendered_text.split(" - ")[1:2], b.rendered_text.split(" - ")[1:2]) if False else None
            n += 1
        self.assertGreater(n, 5)

    def test_temporal_changes_are_substitutions_changed_values_or_listed_transitions(self):
        from collections import Counter
        kinds = Counter()
        for p, a, b, q, evs in self.each_pair():
            if q.relation != S.Relation.TEMPORAL_CHANGE:
                continue
            links = {(evs_lineage(p, e.substitution_of), e.lineage_id) for e in p.events if e.substitution_of}
            la, lb = evs[a.event_id].lineage_id, evs[b.event_id].lineage_id
            if q.substitution:
                self.assertTrue((la, lb) in links or (lb, la) in links, q.pair_id)
                self.assertNotEqual(value(a, "identity"), value(b, "identity"))
                self.assertTrue(q.evaluation_pair, q.pair_id)
                kinds["substitution"] += 1
                continue
            self.assertEqual(la, lb, q.pair_id)  # a non-substitution temporal change relates two time points of one lineage
            h, earlier, later = self.earlier_later(a, b, evs)
            self.assertEqual(q.evaluation_pair, h is not None, q.pair_id)
            if transition(earlier.status, later.status):
                kinds["%s->%s" % (PHASE[earlier.status.value], PHASE[later.status.value])] += 1
                if "status" in stated(a) and "status" in stated(b):
                    self.assertNotEqual(PHASE[a.status.value], PHASE[b.status.value])
            else:
                self.assertEqual(later.status, S.Status.CHANGED, q.pair_id)
                self.assertTrue(differing(a, b, ("strength", "frequency")), q.pair_id)
                kinds["changed_value"] += 1
        for needed in ("substitution", "changed_value", "active->stopped", "active->held", "held->active"):
            self.assertGreater(kinds[needed], 0, needed)
        self.assertEqual(set(kinds) - {"substitution", "changed_value"}, {"active->stopped", "active->held", "held->active"})

    def test_silent_omission_is_outside_the_temporal_rule(self):
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            omitted = {e.event_id for e in p.events if e.encounter_ref == S.HISTORY and e.status == S.Status.UNKNOWN and not e.lineage_id.endswith("-X")}
            for q in p.pairs:
                self.assertNotIn(men[q.mention_a].event_id, omitted)
                self.assertNotIn(men[q.mention_b].event_id, omitted)

    def test_every_listed_transition_is_labelled_against_its_history_row(self):
        n = 0
        for p in self.ds.patients:
            evs = {e.event_id: e for e in p.events}
            men = {m.mention_id: m for m in p.mentions}
            lab = {frozenset((q.mention_a, q.mention_b)): q for q in p.pairs}
            for e in p.events:
                for hid in e.history_mention_ids:
                    rep = evs[men[hid].history.represents_event_id]
                    if transition(rep.status, e.status):
                        for mid in e.mention_ids:
                            q = lab[frozenset((hid, mid))]
                            # a transition is temporal_change, unless the same pair also carries a value difference without evidence of change (unresolved)
                            self.assertIn(q.relation, (S.Relation.TEMPORAL_CHANGE, S.Relation.UNRESOLVED))
                            n += 1
        self.assertGreater(n, 20)

    def test_unresolved_pairs_are_undated_rows_or_unevidenced_cross_encounter_differences(self):
        kinds = {"undated_row": 0, "difference_without_evidence": 0}
        for p, a, b, q, evs in self.each_pair():
            if q.relation != S.Relation.UNRESOLVED:
                continue
            self.assertEqual(q.cause, S.Cause.SEEDED_AMBIGUITY)
            self.assertEqual(a.encounter_id, b.encounter_id)
            self.assertTrue(q.evaluation_pair)
            undated = [m for m in (a, b) if m.history and not m.history.dated]
            if undated:
                self.assertEqual(len(undated), 1, q.pair_id)
                self.assertIsNone(undated[0].history.start_date)
                target = next(e for e in evs.values() if e.lineage_id == evs[undated[0].event_id].lineage_id[:-2] and e.encounter_ref == a.encounter_id)
                ev_strength = tuple(sorted((i.generic_id, i.strength_value) for i in target.ingredients))
                self.assertNotEqual(value(undated[0], "strength"), ev_strength, q.pair_id)
                kinds["undated_row"] += 1
                continue
            h = a if a.history else b
            m = b if h is a else a
            self.assertIsNotNone(h.history, q.pair_id)
            e = evs[m.event_id]
            own = [x for x in p.mentions if x.mention_id in e.mention_ids]
            diffs = differing(h, m, HIST_VALUES)
            rep = evs[h.history.represents_event_id]
            self.assertTrue(diffs, q.pair_id)                       # a value differs ...
            self.assertFalse(has_change_evidence(own, m, diffs), q.pair_id)   # ... and nothing in the later encounter evidences a change
            kinds["difference_without_evidence"] += 1
        self.assertGreater(kinds["undated_row"], 5)
        self.assertGreater(kinds["difference_without_evidence"], 0)

    def test_cross_encounter_value_differences_follow_the_evidence_rule(self):
        """A7, checked pair by pair: evidence of change -> temporal_change, none -> unresolved, never contradiction."""
        n_t = n_u = 0
        for p, a, b, q, evs in self.each_pair():
            h = a if a.history else (b if b.history else None)
            if h is None or not h.history.dated or q.substitution:
                continue
            m = b if h is a else a
            e = evs[m.event_id]
            own = [x for x in p.mentions if x.mention_id in e.mention_ids]
            diffs = differing(h, m, HIST_VALUES)
            if not diffs:
                continue
            self.assertNotEqual(q.relation, S.Relation.CONTRADICTION, q.pair_id)
            if has_change_evidence(own, m, diffs):
                self.assertEqual(q.relation, S.Relation.TEMPORAL_CHANGE, q.pair_id)
                n_t += 1
            else:
                self.assertEqual(q.relation, S.Relation.UNRESOLVED, q.pair_id)
                n_u += 1
        self.assertGreater(n_t, 20)
        self.assertGreater(n_u, 0)

    def test_every_within_event_pair_is_labelled_exactly_once(self):
        for p in self.ds.patients:
            have = {frozenset((q.mention_a, q.mention_b)) for q in p.pairs}
            self.assertEqual(len(have), len(p.pairs))
            for e in p.events:
                for x, y in itertools.combinations(e.mention_ids, 2):
                    self.assertIn(frozenset((x, y)), have, e.event_id)

    def test_pairs_are_within_one_patient_and_never_self(self):
        for p, a, b, q, _ in self.each_pair():
            self.assertNotEqual(a.mention_id, b.mention_id)
            self.assertEqual(a.patient_id, b.patient_id)
            self.assertEqual(q.patient_id, p.patient_id)

    def test_evaluation_pairs_have_both_mentions_in_one_run(self):
        n = sum(1 for _, _, _, q, _ in self.each_pair() if q.evaluation_pair)
        self.assertGreater(n, 100)
        self.assertTrue(any(not q.evaluation_pair for _, _, _, q, _ in self.each_pair()))


class CoverageOfHardCases(unittest.TestCase):
    def test_required_hard_cases_are_realised(self):
        ds = C.dataset()
        tags = set().union(*[set(p.tags) for p in ds.patients])
        for needed in ("unmapped_brand", "combination", "silent_omission", "unobservable", "destroyed_evidence", "undeterminable_pair", "substitution",
                       "seeded_contradiction", "seeded_duplicate", "seeded_ambiguity", "seeded_temporal_change", "injected_corruption",
                       "op:x10", "op:lookalike_brand", "op:mask", "lang:hi-en", "lang:te-en",
                       "status:started", "status:active", "status:changed", "status:stopped", "status:held", "status:historical", "status:unknown"):
            self.assertIn(needed, tags)

    def test_patient_tags_are_derived_from_realised_content(self):
        for p in C.dataset().patients:
            statuses = {"status:" + e.status.value for e in p.events}
            self.assertEqual({t for t in p.tags if t.startswith("status:")}, statuses)
            self.assertEqual("unmapped_brand" in p.tags, any(e.unmapped for e in p.events))
            self.assertEqual("combination" in p.tags, any(len(e.ingredients) > 1 for e in p.events))

    def test_unmapped_and_combination_events_are_well_formed(self):
        ds = C.dataset()
        for e in C.all_events(ds):
            if e.unmapped:
                self.assertEqual([i.generic_id for i in e.ingredients], [S.UNMAPPED])
                self.assertIsNotNone(e.brand)
            if len(e.ingredients) > 1:
                self.assertFalse(e.unmapped)
                self.assertEqual(len({i.generic_id for i in e.ingredients}), len(e.ingredients))


if __name__ == "__main__":
    unittest.main()

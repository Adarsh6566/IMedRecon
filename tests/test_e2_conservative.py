"""E2 conservative behaviour, tested on mutated copies of real E1 patients: dates, chains, transitions, history gaps, conflicts, substitution."""
import copy
import os
import unittest

import e1_common as C
from imedrecon import schema as S
from imedrecon.timeline import Origin, Standing, TransitionKind, build_timeline, standing_at
from test_e1_cross_encounter import find_event, set_status

St = S.Status


def patient_with(min_encounters=3):
    for p in C.dataset().patients:
        if len(p.encounters) >= min_encounters:
            return copy.deepcopy(p)
    raise AssertionError("no patient")


def codes(tl):
    return [i.code for i in tl.issues]


def transitions_of(tl, event_id):
    return [t for tr in tl.lineages for t in tr.transitions if t.later_event_id == event_id]


def entry(tl, event_id):
    return next(en for pt in tl.points for en in pt.entries if en.event_id == event_id)


class Dates(unittest.TestCase):
    def test_a_missing_date_falls_back_to_the_declared_index_for_every_encounter(self):
        for bad in ("", None, "2025-13-45", "06/01/2025"):
            q = patient_with()
            q.encounters[1].date = bad
            q.encounters[0].date, q.encounters[2].date = q.encounters[2].date, q.encounters[0].date   # dates would reorder 0 and 2
            tl = build_timeline(q)
            self.assertEqual(tl.order_basis, "index")
            self.assertEqual([pt.encounter_id for pt in tl.points], [e.encounter_id for e in sorted(q.encounters, key=lambda e: e.index)])
            self.assertIn("missing_date" if not bad else "invalid_date", codes(tl))
            self.assertIsNone(tl.points[1].date)                    # a date is never guessed
            self.assertEqual(sum(len(pt.entries) for pt in tl.points), len(q.events))

    def test_dates_that_disagree_with_the_declared_index_are_followed_and_flagged(self):
        q = patient_with()
        q.encounters[0].date, q.encounters[1].date = q.encounters[1].date, q.encounters[0].date
        tl = build_timeline(q)
        self.assertEqual(tl.order_basis, "date")
        self.assertEqual([pt.encounter_id for pt in tl.points][:2], [q.encounters[1].encounter_id, q.encounters[0].encounter_id])
        self.assertIn("date_index_disagree", codes(tl))

    def test_tied_dates_are_flagged_and_broken_by_index(self):
        q = patient_with()
        q.encounters[1].date = q.encounters[0].date
        tl = build_timeline(q)
        self.assertIn("tied_dates", codes(tl))
        self.assertEqual([pt.encounter_id for pt in tl.points][:2], [q.encounters[0].encounter_id, q.encounters[1].encounter_id])

    def test_history_dates_are_reported_verbatim(self):
        for seed in range(3):
            for p in C.dataset(seed).patients:
                tl = build_timeline(p)
                men = {m.mention_id: m for m in p.mentions}
                for pt in tl.points:
                    for en in pt.entries:
                        for row in en.history_rows:
                            h = men[row.mention_id].history
                            self.assertEqual((row.start_date, row.stop_date, row.dated), (h.start_date, h.stop_date, h.dated))


class Chains(unittest.TestCase):
    def test_a_dangling_previous_event_is_flagged_and_gives_no_transition(self):
        q, e = find_event(St.ACTIVE, St.ACTIVE)
        e.previous_event_id = "EV-missing"
        tl = build_timeline(q)
        self.assertIn("broken_chain", codes(tl))
        self.assertEqual(transitions_of(tl, e.event_id), [])

    def test_a_previous_event_in_a_later_encounter_is_rejected(self):
        q, e = find_event(St.ACTIVE, St.ACTIVE)
        ev = {x.event_id: x for x in q.events}
        later = next(x for x in q.events if x.encounter_ref != S.HISTORY and x.encounter_ref != e.encounter_ref and x.lineage_id != e.lineage_id)
        e.previous_event_id = later.event_id
        tl = build_timeline(q)
        self.assertIn("broken_chain", codes(tl))
        self.assertEqual(transitions_of(tl, e.event_id), [])

    def test_a_missing_link_between_own_events_of_one_lineage_is_flagged_not_repaired(self):
        q, e = find_event(St.ACTIVE, St.ACTIVE)
        e.previous_event_id = None
        tl = build_timeline(q)
        self.assertIn("missing_previous_event", codes(tl))
        self.assertEqual(transitions_of(tl, e.event_id), [])


class UnsupportedAndUnevidencedTransitions(unittest.TestCase):
    def test_held_to_stopped_is_preserved_as_unsupported_without_rewriting_statuses(self):
        for cue in (True, False):
            q, e = find_event(St.HELD, St.ACTIVE)
            set_status(q, e, St.STOPPED, cue)
            tl = build_timeline(q)
            (t,) = transitions_of(tl, e.event_id)
            self.assertEqual((t.kind, t.supported), (TransitionKind.UNSUPPORTED, False))
            self.assertEqual((t.earlier_status, t.later_status), (St.HELD, St.STOPPED))
            self.assertEqual(entry(tl, e.event_id).standing, Standing.STOPPED)
            self.assertEqual(entry(tl, e.previous_event_id).standing, Standing.HELD)
            self.assertIn("unsupported_transition", codes(tl))

    def test_a_status_after_stopped_is_unsupported_even_for_a_changed_value(self):
        q, e = find_event(St.ACTIVE, St.ACTIVE)
        next(x for x in q.events if x.event_id == e.previous_event_id).status = St.STOPPED
        e.status = St.CHANGED
        e.previous_values = {"strength": "1mg"}
        tl = build_timeline(q)
        (t,) = transitions_of(tl, e.event_id)
        self.assertEqual((t.kind, t.supported), (TransitionKind.UNSUPPORTED, False))

    def test_a_resume_with_only_a_cueless_dictation_is_not_a_supported_transition(self):
        q, e = find_event(St.HELD, St.ACTIVE)
        keep = next(m for m in q.mentions if m.mention_id in e.mention_ids and m.source_type == S.SourceType.DICTATION)
        drop = {i for i in e.mention_ids if i != keep.mention_id}
        e.mention_ids = [keep.mention_id]
        q.mentions = [m for m in q.mentions if m.mention_id not in drop]
        set_status(q, e, St.ACTIVE, False)
        tl = build_timeline(q)
        (t,) = transitions_of(tl, e.event_id)
        self.assertEqual((t.kind, t.supported), (TransitionKind.UNEVIDENCED_TRANSITION, False))
        self.assertIn("unevidenced_transition", codes(tl))
        self.assertEqual(entry(tl, e.event_id).standing, Standing.CURRENT)    # recorded as stated; the transition is what is not supported

    def test_a_cue_alone_supports_the_resume(self):
        q, e = find_event(St.HELD, St.ACTIVE)
        keep = next(m for m in q.mentions if m.mention_id in e.mention_ids and m.source_type == S.SourceType.DICTATION)
        drop = {i for i in e.mention_ids if i != keep.mention_id}
        e.mention_ids = [keep.mention_id]
        q.mentions = [m for m in q.mentions if m.mention_id not in drop]
        set_status(q, e, St.ACTIVE, True)
        (t,) = transitions_of(build_timeline(q), e.event_id)
        self.assertEqual((t.kind, t.supported), (TransitionKind.STATUS_TRANSITION, True))


def drop_history(q, encounter_id):
    """Remove the history record of one run: its source, its rows and the history-only events built from them."""
    rows = {m.mention_id for m in q.mentions if m.source_type == S.SourceType.HISTORY_RECORD and m.encounter_id == encounter_id}
    q.sources = [s for s in q.sources if not (s.source_type == S.SourceType.HISTORY_RECORD and s.encounter_id == encounter_id)]
    q.mentions = [m for m in q.mentions if m.mention_id not in rows]
    q.events = [e for e in q.events if not (e.encounter_ref == S.HISTORY and set(e.mention_ids) <= rows)]
    for e in q.events:
        e.history_mention_ids = [h for h in e.history_mention_ids if h not in rows]
    return rows


class IncompleteHistory(unittest.TestCase):
    def test_a_missing_history_record_leaves_silence_not_a_status(self):
        found = False
        for p in C.dataset().patients:
            for k, enc in enumerate(p.encounters):
                if k == 0:
                    continue
                q = copy.deepcopy(p)
                before = build_timeline(q)
                prior = {en.lineage_id for pt in before.points[:k] for en in pt.entries if en.standing in (Standing.CURRENT, Standing.HELD)}
                own_here = {en.lineage_id for en in before.points[k].entries if en.origin == Origin.OWN_SOURCES}
                if not (prior - own_here):
                    continue
                drop_history(q, enc.encounter_id)
                tl = build_timeline(q)
                self.assertIn("history_record_missing", codes(tl))
                silent = {t.lineage_id for t in tl.lineages if enc.encounter_id in t.silent_encounters}
                self.assertTrue(silent)
                for lid in silent:
                    self.assertIsNone(standing_at(tl, lid, enc.encounter_id))     # no current, held or stopped status is invented
                self.assertTrue(silent <= prior - own_here)
                found = True
                break
            if found:
                break
        self.assertTrue(found)

    def test_a_stopped_lineage_is_not_reported_silent(self):
        for p in C.dataset().patients:
            tl = build_timeline(p)
            for tr in tl.lineages:
                if tr.event_ids and entry(tl, tr.event_ids[-1]).standing in (Standing.STOPPED, Standing.HISTORICAL):
                    self.assertEqual(tr.silent_encounters, [])


class ConflictsAreNeverResolved(unittest.TestCase):
    def two_mention_event(self):
        for p in C.dataset().patients:
            for e in p.events:
                if e.encounter_ref != S.HISTORY and len(e.mention_ids) == 2 and not e.disputed_values and "strength" in e.stated_fields and not e.unmapped:
                    men = {m.mention_id: m for m in p.mentions}
                    if all("strength" in men[i].evidence for i in e.mention_ids):
                        q = copy.deepcopy(p)
                        return q, next(x for x in q.events if x.event_id == e.event_id)
        raise AssertionError("no event")

    def test_two_mentions_that_disagree_give_no_value(self):
        q, e = self.two_mention_event()
        m = next(x for x in q.mentions if x.mention_id == e.mention_ids[1])
        m.ingredients[0].strength_value = m.ingredients[0].strength_value * 2
        fv = entry(build_timeline(q), e.event_id).fields["strength"]
        self.assertEqual((fv.resolution, fv.value), ("disputed", None))
        self.assertEqual([c.mention_ids for c in fv.candidates], [[e.mention_ids[0]], [e.mention_ids[1]]])
        self.assertEqual(len(fv.evidence), 2)
        self.assertTrue(entry(build_timeline(q), e.event_id).underdetermined)

    def test_best_of_evidence_keeps_the_value_but_all_destroyed_withholds_it(self):
        q, e = self.two_mention_event()
        mm = [next(x for x in q.mentions if x.mention_id == i) for i in e.mention_ids]
        mm[0].evidence["strength"].evidence_state = S.EvidenceState.DESTROYED
        fv = entry(build_timeline(q), e.event_id).fields["strength"]
        self.assertEqual(fv.resolution, "agreed")                 # the other mention is readable
        self.assertIsNotNone(fv.value)
        mm[1].evidence["strength"].evidence_state = S.EvidenceState.DESTROYED
        fv = entry(build_timeline(q), e.event_id).fields["strength"]
        self.assertEqual((fv.resolution, fv.value, fv.evidence_state), ("withheld", None, S.EvidenceState.DESTROYED))
        self.assertEqual(len(fv.evidence), 2)

    def test_a_coarser_frequency_is_not_a_conflict(self):
        for p in C.dataset().patients:
            tl = build_timeline(p)
            men = {m.mention_id: m for m in p.mentions}
            for pt in tl.points:
                for en in pt.entries:
                    fv = en.fields.get("frequency")
                    if fv and len({c.value for c in fv.candidates}) == 2 and fv.resolution == "agreed":
                        notations = {men[c.mention_ids[0]].frequency.raw_notation: men[c.mention_ids[0]].frequency for c in fv.candidates}
                        coarse = [f for f in notations.values() if not f.slots]
                        self.assertTrue(coarse)
                        self.assertEqual(fv.value, next(f.raw_notation for f in notations.values() if f.slots))   # the finest notation, nothing invented
                        return
        self.fail("no coarse/fine frequency pair in the pilot")

    def test_an_unevidenced_difference_against_a_history_row_stays_visible(self):
        n = 0
        for seed in range(5):
            for p in C.dataset(seed).patients:
                tl = build_timeline(p)
                for pt in tl.points:
                    for en in pt.entries:
                        if any(c.outcome == "unevidenced" for r in en.history_rows for c in r.comparisons):
                            self.assertTrue(en.underdetermined)
                            n += 1
        self.assertGreater(n, 0)


class SubstitutionIsExplicit(unittest.TestCase):
    def patient(self):
        for p in C.dataset().patients:
            if any(e.substitution_of for e in p.events):
                return copy.deepcopy(p)
        raise AssertionError("no substitution in the pilot")

    def test_without_the_reference_there_is_no_link_even_for_a_stop_plus_start(self):
        q = self.patient()
        for e in q.events:
            e.substitution_of = None
        tl = build_timeline(q)
        self.assertEqual(tl.substitutions, [])
        for tr in tl.lineages:
            self.assertIsNone(tr.substitution_from)
            self.assertEqual(tr.substitution_to, [])
        for pt in tl.points:
            for en in pt.entries:
                self.assertIsNone(en.substitution_of)
                self.assertEqual(en.substituted_by, [])

    def test_a_dangling_reference_is_flagged_and_creates_no_link(self):
        q = self.patient()
        e = next(x for x in q.events if x.substitution_of)
        e.substitution_of = "EV-missing"
        tl = build_timeline(q)
        self.assertEqual(tl.substitutions, [])
        self.assertIn("unresolved_substitution_reference", codes(tl))

    def test_a_link_that_is_not_stop_plus_start_in_one_encounter_is_kept_but_unsupported(self):
        q = self.patient()
        e = next(x for x in q.events if x.substitution_of)
        old = next(x for x in q.events if x.event_id == e.substitution_of)
        old.status = St.ACTIVE
        tl = build_timeline(q)
        (link,) = tl.substitutions
        self.assertFalse(link.supported)
        self.assertIn("unsupported_substitution", codes(tl))

    def test_the_timeline_package_never_reads_the_drug_catalogue(self):
        root = os.path.join(C.SRC, "imedrecon", "timeline")
        for f in os.listdir(root):
            if f.endswith(".py"):
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    text = fh.read()
                for banned in ("catalog", "SUBSTITUTES", "NEIGHBOUR", "LOOKALIKE"):
                    self.assertNotIn(banned, text, f)


class MalformedInput(unittest.TestCase):
    def test_an_orphan_undated_row_is_preserved_and_flagged(self):
        for p in C.dataset().patients:
            e = next((x for x in p.events if x.encounter_ref == S.HISTORY and x.lineage_id.endswith("-X")), None)
            if e:
                q = copy.deepcopy(p)
                ee = next(x for x in q.events if x.event_id == e.event_id)
                ee.lineage_id = "L-none-X"
                tl = build_timeline(q)
                self.assertIn("orphan_undated_row", codes(tl))
                self.assertIsNone(entry(tl, ee.event_id).undated_candidate_for)
                return
        self.fail("no undated row")

    def test_an_event_of_an_unknown_encounter_is_unplaced_not_dropped(self):
        q = patient_with(2)
        e = next(x for x in q.events if x.encounter_ref != S.HISTORY)
        e.encounter_ref = "E-none"
        tl = build_timeline(q)
        self.assertEqual([en.event_id for en in tl.unplaced], [e.event_id])
        self.assertIn("unknown_encounter", codes(tl))
        self.assertEqual(sum(len(pt.entries) for pt in tl.points), len(q.events) - 1)

    def test_a_dangling_mention_reference_is_flagged_and_the_rest_still_built(self):
        q = patient_with(2)
        e = next(x for x in q.events if x.encounter_ref != S.HISTORY)
        e.mention_ids.append("M-none")
        tl = build_timeline(q)
        self.assertIn("missing_mention", codes(tl))
        self.assertNotIn("M-none", entry(tl, e.event_id).mention_ids)

    def test_duplicate_ids_are_flagged_and_ignored(self):
        q = patient_with(2)
        q.events.append(copy.deepcopy(q.events[0]))
        q.mentions.append(copy.deepcopy(q.mentions[0]))
        q.encounters.append(copy.deepcopy(q.encounters[0]))
        tl = build_timeline(q)
        for code in ("duplicate_event_id", "duplicate_mention_id", "duplicate_encounter_id"):
            self.assertIn(code, codes(tl))
        self.assertEqual(sum(len(pt.entries) for pt in tl.points), len(q.events) - 1)

    def test_an_empty_patient_gives_an_empty_timeline(self):
        tl = build_timeline(S.PatientRecord("P-empty", "train", [], [], [], [], []))
        self.assertEqual((tl.points, tl.lineages, tl.substitutions, tl.issues, tl.unplaced), ([], [], [], [], []))

    def test_an_event_without_stated_fields_is_still_placed(self):
        q = patient_with(2)
        e = next(x for x in q.events if x.encounter_ref != S.HISTORY)
        e.stated_fields = []
        self.assertEqual(entry(build_timeline(q), e.event_id).fields, {})


if __name__ == "__main__":
    unittest.main()

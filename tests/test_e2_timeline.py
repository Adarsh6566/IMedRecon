"""E2 timeline builder on real E1 pilot data: structure, provenance, transitions, determinism."""
import copy
import hashlib
import os
import random
import subprocess
import sys
import unittest

import e1_common as C
from imedrecon import schema as S
from imedrecon.timeline import (Origin, Standing, TransitionKind, build_timeline, build_timelines, standing_at, timeline_from_json, timeline_hash,
                                timeline_to_json)

GOLDEN = os.path.join(C.ROOT, "tests", "golden", "timeline_seed0_n20.sha256")
SEEDS = range(5)
PHASE = {"started": "active", "active": "active", "changed": "active", "stopped": "stopped", "held": "held"}
TRANS = {("active", "stopped"), ("active", "held"), ("held", "active")}
STANDING = {"started": "current", "active": "current", "changed": "current", "held": "held", "stopped": "stopped", "historical": "historical",
            "unknown": "unknown"}
RX = ("rx_printed", "rx_handwritten")


def timelines(seed):
    ds = C.dataset(seed)
    return ds, [(p, build_timeline(p)) for p in ds.patients]


def all_pairs_of_data():
    for seed in SEEDS:
        ds, tls = timelines(seed)
        for p, tl in tls:
            yield seed, p, tl


class Structure(unittest.TestCase):
    def test_every_event_is_placed_once_and_nothing_is_flagged_on_clean_data(self):
        for seed, p, tl in all_pairs_of_data():
            ids = [en.event_id for pt in tl.points for en in pt.entries]
            self.assertEqual(sorted(ids), sorted(e.event_id for e in p.events), (seed, p.patient_id))
            self.assertEqual(len(ids), len(set(ids)))
            self.assertEqual(tl.unplaced, [])
            self.assertEqual(tl.issues, [], (seed, p.patient_id, tl.issues[:2]))

    def test_points_are_chronological_and_complete(self):
        for seed, p, tl in all_pairs_of_data():
            self.assertEqual(tl.order_basis, "date")
            dates = [pt.date for pt in tl.points]
            self.assertEqual(dates, sorted(dates))
            self.assertEqual([pt.position for pt in tl.points], list(range(len(tl.points))))
            self.assertEqual({pt.encounter_id for pt in tl.points}, {e.encounter_id for e in p.encounters})
            enc_date = {e.encounter_id: e.date for e in p.encounters}
            for pt in tl.points:
                self.assertEqual(pt.date, enc_date[pt.encounter_id])
                self.assertTrue(all(en.encounter_id == pt.encounter_id for en in pt.entries))
                self.assertEqual([en.position for en in pt.entries], list(range(len(pt.entries))))

    def test_own_entries_precede_history_only_entries_inside_an_encounter(self):
        for seed, p, tl in all_pairs_of_data():
            for pt in tl.points:
                origins = [en.origin for en in pt.entries]
                self.assertEqual(origins, sorted(origins, key=lambda o: 0 if o == Origin.OWN_SOURCES else 1))

    def test_identity_status_and_references_are_preserved(self):
        for seed, p, tl in all_pairs_of_data():
            ev = {e.event_id: e for e in p.events}
            for pt in tl.points:
                for en in pt.entries:
                    e = ev[en.event_id]
                    self.assertEqual((en.lineage_id, en.status, en.previous_event_id, en.substitution_of, en.unmapped, en.unobservable),
                                     (e.lineage_id, e.status, e.previous_event_id, e.substitution_of, e.unmapped, e.unobservable))
                    self.assertEqual(en.mention_ids, e.mention_ids)
                    self.assertEqual(en.previous_values, e.previous_values)
                    self.assertEqual(en.standing.value, STANDING[e.status.value])
                    self.assertEqual(en.origin == Origin.HISTORY_ONLY, e.encounter_ref == S.HISTORY)
                    self.assertEqual([r.mention_id for r in en.history_rows if en.origin == Origin.OWN_SOURCES], e.history_mention_ids
                                     if en.origin == Origin.OWN_SOURCES else [])

    def test_standing_lists_partition_the_entries(self):
        for seed, p, tl in all_pairs_of_data():
            for pt in tl.points:
                listed = pt.current + pt.held + pt.stopped + pt.historical + pt.unknown
                self.assertEqual(sorted(listed), sorted(en.event_id for en in pt.entries))
                for name in ("current", "held", "stopped", "historical", "unknown"):
                    for eid in getattr(pt, name):
                        self.assertEqual(next(en for en in pt.entries if en.event_id == eid).standing.value, name)

    def test_all_standings_occur(self):
        seen = set()
        for seed, p, tl in all_pairs_of_data():
            for pt in tl.points:
                seen |= {en.standing for en in pt.entries}
        self.assertEqual(seen, set(Standing))


class ProvenanceAndConflicts(unittest.TestCase):
    def test_evidence_references_are_the_source_evidence(self):
        n = 0
        for seed, p, tl in all_pairs_of_data():
            men = {m.mention_id: m for m in p.mentions}
            for pt in tl.points:
                for en in pt.entries:
                    for f, fv in en.fields.items():
                        for ref in fv.evidence:
                            self.assertIn(ref.mention_id, en.mention_ids)
                            self.assertEqual(ref.evidence, men[ref.mention_id].evidence[f])
                            self.assertEqual(ref.evidence.source_id, men[ref.mention_id].source_id)
                            n += 1
                        self.assertEqual(sorted(c for cand in fv.candidates for c in cand.mention_ids), sorted(r.mention_id for r in fv.evidence))
        self.assertGreater(n, 1000)

    def test_fields_are_the_stated_fields_in_schema_order(self):
        for seed, p, tl in all_pairs_of_data():
            ev = {e.event_id: e for e in p.events}
            for pt in tl.points:
                for en in pt.entries:
                    self.assertEqual(list(en.fields), [f for f in S.SCORED_FIELDS if f in ev[en.event_id].stated_fields])

    def test_agreed_values_match_the_gold_event(self):
        n = 0
        for seed, p, tl in all_pairs_of_data():
            ev = {e.event_id: e for e in p.events}
            for pt in tl.points:
                for en in pt.entries:
                    e = ev[en.event_id]
                    if "frequency" in en.fields and en.fields["frequency"].resolution == "agreed":
                        self.assertEqual(en.fields["frequency"].value, e.frequency.raw_notation)
                        n += 1
                    if "status" in en.fields and en.fields["status"].resolution == "agreed":
                        self.assertEqual(en.fields["status"].value, e.status.value)
                    if en.fields["identity"].resolution == "agreed" and not e.unmapped:
                        self.assertEqual(en.fields["identity"].value, "+".join(sorted(i.generic_id for i in e.ingredients)))
        self.assertGreater(n, 300)

    def test_disputed_fields_have_no_value_and_keep_every_candidate(self):
        n = 0
        for seed, p, tl in all_pairs_of_data():
            ev = {e.event_id: e for e in p.events}
            for pt in tl.points:
                for en in pt.entries:
                    e = ev[en.event_id]
                    for f in e.disputed_values:
                        fv = en.fields[f]
                        self.assertEqual((fv.resolution, fv.value), ("disputed", None))
                        self.assertGreaterEqual(len(fv.candidates), 2)
                        self.assertTrue(en.underdetermined)
                        n += 1
                    for f, fv in en.fields.items():
                        if fv.resolution == "disputed":
                            self.assertIsNone(fv.value)
                            self.assertIsNotNone(fv.reason)
        self.assertGreater(n, 3)

    def test_destroyed_evidence_withholds_the_value(self):
        n = 0
        for seed, p, tl in all_pairs_of_data():
            for pt in tl.points:
                for en in pt.entries:
                    for f, fv in en.fields.items():
                        if fv.evidence_state == S.EvidenceState.DESTROYED:
                            self.assertEqual((fv.resolution, fv.value, fv.reason), ("withheld", None, "evidence destroyed"))
                            self.assertTrue(en.underdetermined)
                            n += 1
        self.assertGreater(n, 0)

    def test_history_comparisons_agree_with_the_e1_gold_labels(self):
        """A history row against a current mention: evidenced change -> temporal_change, otherwise unresolved (specification 6 rule 8)."""
        counts = {"evidenced_change": 0, "unevidenced": 0}
        for seed, p, tl in all_pairs_of_data():
            lab = {frozenset((q.mention_a, q.mention_b)): q for q in p.pairs}
            for pt in tl.points:
                for en in pt.entries:
                    for row in en.history_rows:
                        for c in row.comparisons:
                            q = lab[frozenset((c.history_mention_id, c.mention_id))]
                            expected = S.Relation.TEMPORAL_CHANGE if c.outcome == "evidenced_change" else S.Relation.UNRESOLVED
                            self.assertEqual(q.relation, expected, q.pair_id)
                            counts[c.outcome] += 1
        self.assertGreater(counts["evidenced_change"], 20)
        self.assertGreater(counts["unevidenced"], 0)

    def test_undated_rows_are_kept_as_unresolved_candidates_of_an_existing_lineage(self):
        n = 0
        for seed, p, tl in all_pairs_of_data():
            tracks = {t.lineage_id: t for t in tl.lineages}
            for pt in tl.points:
                for en in pt.entries:
                    if "undated_history_row" in en.notes:
                        self.assertTrue(en.underdetermined)
                        self.assertIn(en.undated_candidate_for, tracks)
                        self.assertIn(en.event_id, tracks[en.undated_candidate_for].unresolved_candidates)
                        self.assertEqual(en.status, S.Status.UNKNOWN)
                        n += 1
        self.assertGreater(n, 3)


class TransitionsAndSubstitution(unittest.TestCase):
    @staticmethod
    def expected_kind(prev, later, own_mentions):
        pp, pl = PHASE.get(prev.status.value), PHASE.get(later.status.value)
        if pp != pl and (pp, pl) not in TRANS and pp is not None and pl is not None:
            return "unsupported"
        if later.status.value == "changed":
            return "value_change"
        if (pp, pl) in TRANS:
            evid = any(m.source_type.value in RX or m.status is not None for m in own_mentions)
            return "status_transition" if evid else "unevidenced_transition"
        return "continuation" if pp is not None and pp == pl else "undetermined"

    def test_own_event_chains_follow_the_approved_table(self):
        kinds = set()
        for seed, p, tl in all_pairs_of_data():
            men = {m.mention_id: m for m in p.mentions}
            ent = {en.event_id: en for pt in tl.points for en in pt.entries}
            for track in tl.lineages:
                for t in track.transitions:
                    if t.via != "previous_event_id":
                        continue
                    later = ent[t.later_event_id]
                    own = [men[i] for i in later.mention_ids]
                    self.assertEqual(t.kind.value, self.expected_kind(ent[t.earlier_event_id], later, own))
                    self.assertTrue(t.supported)
                    self.assertEqual(t.earlier_event_id, later.previous_event_id)
                    if t.kind == TransitionKind.VALUE_CHANGE:
                        self.assertEqual(t.previous_values, later.previous_values)
                        self.assertTrue(t.previous_values)
                    kinds.add(t.kind)
        self.assertEqual(kinds, {TransitionKind.STATUS_TRANSITION, TransitionKind.VALUE_CHANGE, TransitionKind.CONTINUATION})

    def test_listed_status_transitions_occur_for_each_of_the_three_pairs(self):
        seen = set()
        for seed, p, tl in all_pairs_of_data():
            for track in tl.lineages:
                for t in track.transitions:
                    if t.kind == TransitionKind.STATUS_TRANSITION:
                        seen.add((PHASE[t.earlier_status.value], PHASE[t.later_status.value]))
        self.assertEqual(seen, TRANS)

    def test_generated_data_has_no_unsupported_or_unevidenced_transition(self):
        for seed, p, tl in all_pairs_of_data():
            for track in tl.lineages:
                for t in track.transitions:
                    self.assertNotIn(t.kind, (TransitionKind.UNSUPPORTED, TransitionKind.UNEVIDENCED_TRANSITION, TransitionKind.UNDETERMINED))

    def test_silent_omission_is_unknown_and_never_a_stop(self):
        n = 0
        for seed, p, tl in all_pairs_of_data():
            ent = {en.event_id: en for pt in tl.points for en in pt.entries}
            for track in tl.lineages:
                oms = [t for t in track.transitions if t.kind == TransitionKind.OMISSION]
                for t in oms:
                    self.assertFalse(t.supported)
                    self.assertEqual(t.later_status, S.Status.UNKNOWN)
                    self.assertEqual(ent[t.later_event_id].standing, Standing.UNKNOWN)
                    self.assertIn("silent_omission_unknown", ent[t.later_event_id].notes)
                    self.assertNotEqual(t.earlier_status, S.Status.STOPPED)
                    n += 1
                if oms:
                    self.assertFalse(any(ent[e].standing == Standing.STOPPED and ent[e].origin == Origin.HISTORY_ONLY for e in track.event_ids))
        self.assertGreater(n, 5)

    def test_stopped_drugs_are_restated_as_historical_not_current(self):
        n = 0
        for seed, p, tl in all_pairs_of_data():
            ent = {en.event_id: en for pt in tl.points for en in pt.entries}
            for track in tl.lineages:
                for t in track.transitions:
                    if t.kind == TransitionKind.HISTORY_RESTATEMENT:
                        self.assertEqual((t.earlier_status, t.later_status), (S.Status.STOPPED, S.Status.HISTORICAL))
                        self.assertEqual(ent[t.later_event_id].standing, Standing.HISTORICAL)
                        n += 1
        self.assertGreater(n, 5)

    def test_no_status_is_carried_forward(self):
        for seed, p, tl in all_pairs_of_data():
            for track in tl.lineages:
                if track.lineage_id.endswith("-X"):
                    continue
                at = {en.encounter_id for pt in tl.points for en in pt.entries if en.lineage_id == track.lineage_id}
                for pt in tl.points:
                    got = standing_at(tl, track.lineage_id, pt.encounter_id)
                    self.assertEqual(got is not None, pt.encounter_id in at)
            self.assertIsNone(standing_at(tl, "no-such-lineage", tl.points[0].encounter_id))
            self.assertIsNone(standing_at(tl, tl.lineages[0].lineage_id, "no-such-encounter"))

    def test_complete_histories_leave_no_silent_encounters(self):
        for seed, p, tl in all_pairs_of_data():
            for track in tl.lineages:
                self.assertEqual(track.silent_encounters, [])

    def test_substitution_links_are_exactly_the_explicit_references(self):
        n = 0
        for seed, p, tl in all_pairs_of_data():
            explicit = {(e.substitution_of, e.event_id) for e in p.events if e.substitution_of}
            self.assertEqual({(l.stopped_event_id, l.started_event_id) for l in tl.substitutions}, explicit)
            ent = {en.event_id: en for pt in tl.points for en in pt.entries}
            tracks = {t.lineage_id: t for t in tl.lineages}
            for l in tl.substitutions:
                self.assertTrue(l.supported)
                self.assertEqual((ent[l.stopped_event_id].status, ent[l.started_event_id].status), (S.Status.STOPPED, S.Status.STARTED))
                self.assertIn(l.started_event_id, ent[l.stopped_event_id].substituted_by)
                self.assertEqual(tracks[l.started_lineage_id].substitution_from, l.stopped_lineage_id)
                self.assertIn(l.started_lineage_id, tracks[l.stopped_lineage_id].substitution_to)
                n += 1
        self.assertGreater(n, 3)


class Determinism(unittest.TestCase):
    def test_rebuilding_gives_identical_output_and_a_lossless_json_round_trip(self):
        for seed, p, tl in all_pairs_of_data():
            again = build_timeline(p)
            self.assertEqual(timeline_to_json(tl), timeline_to_json(again))
            self.assertEqual(timeline_from_json(timeline_to_json(tl)), tl)
            self.assertEqual(timeline_hash(tl), timeline_hash(again))

    def test_the_order_of_the_input_lists_does_not_matter(self):
        rnd = random.Random(12345)         # tests only; the library uses no randomness
        for seed, p, tl in all_pairs_of_data():
            q = copy.deepcopy(p)
            for lst in (q.encounters, q.sources, q.mentions, q.events, q.pairs):
                rnd.shuffle(lst)
            self.assertEqual(timeline_to_json(build_timeline(q)), timeline_to_json(tl), (seed, p.patient_id))

    def test_input_is_not_modified(self):
        for seed in range(2):
            ds = copy.deepcopy(C.dataset(seed))
            before = S.dataset_to_json(ds)
            build_timelines(ds)
            self.assertEqual(S.dataset_to_json(ds), before)

    def test_golden_hash(self):
        with open(GOLDEN, encoding="utf-8") as fh:
            expected = fh.read().strip()
        self.assertEqual(dataset_timeline_hash(C.dataset()), expected,
                         "timeline output changed; if intended, regenerate tests/golden/timeline_seed0_n20.sha256 (see README, Timeline)")

    def test_independent_of_pythonhashseed(self):
        code = ("import sys; sys.path.insert(0, %r); sys.dont_write_bytecode = True\n"
                "from imedrecon.pilot.generate import generate_pilot\nfrom imedrecon.timeline import build_timelines, timeline_to_json\n"
                "import hashlib\nds = generate_pilot(0, 20)\n"
                "print(hashlib.sha256(''.join(timeline_to_json(t) for t in build_timelines(ds)).encode()).hexdigest())\n") % C.SRC
        out = []
        for hs in ("1", "2"):
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(os.environ, PYTHONHASHSEED=hs), cwd=C.ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            out.append(r.stdout.strip())
        self.assertEqual(out[0], out[1])
        self.assertEqual(out[0], dataset_timeline_hash(C.dataset()))

    def test_ten_seeds_are_valid_and_deterministic(self):
        for seed in range(10):
            ds = C.dataset(seed)
            a = [timeline_to_json(t) for t in build_timelines(ds)]
            b = [timeline_to_json(t) for t in build_timelines(ds)]
            self.assertEqual(a, b)
            for t in build_timelines(ds):
                self.assertEqual(t.issues, [])

    def test_no_randomness_clock_or_third_party_imports_in_the_timeline_package(self):
        import ast
        root = os.path.join(C.SRC, "imedrecon", "timeline")
        for f in os.listdir(root):
            if not f.endswith(".py"):
                continue
            with open(os.path.join(root, f), encoding="utf-8") as fh:
                text = fh.read()
            for banned in ("import random", "from random", "import time", "datetime.now", "datetime.today", "uuid"):
                self.assertNotIn(banned, text, f)
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.Import):
                    mods = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    mods = [node.module.split(".")[0]]
                else:
                    continue
                for m in mods:
                    self.assertIn(m, sys.stdlib_module_names, f)


def dataset_timeline_hash(ds):
    return hashlib.sha256("".join(timeline_to_json(t) for t in build_timelines(ds)).encode("utf-8")).hexdigest()


if __name__ == "__main__":
    unittest.main()

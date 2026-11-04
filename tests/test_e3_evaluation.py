"""E3 evaluator: perfect self-evaluation, id independence, synthetic defects (merges, fragments, missing and false relationships, invalid evidence),
conservative handling, patient-level aggregation, determinism."""
import ast
import copy
import dataclasses
import hashlib
import os
import subprocess
import sys
import unittest

import e1_common as C
import e3_mutate as M
from imedrecon import schema as S
from imedrecon.evaluation import (EVALUATED_KINDS, MentionFacts, evaluate_dataset, evaluate_patient, evaluation_hash, evaluation_to_json, registries_from_dataset,
                                  registry_from_patient)
from imedrecon.timeline import Origin, Standing, TransitionKind, build_timeline, build_timelines
from test_e1_cross_encounter import find_event, set_status

TK = TransitionKind
GOLDEN = os.path.join(C.ROOT, "tests", "golden", "evaluation_seed0_n20.sha256")
SEEDS = range(5)


def find(pred, seeds=SEEDS):
    for seed in seeds:
        for p in C.dataset(seed).patients:
            tl = build_timeline(p)
            r = pred(p, tl)
            if r is not None and r is not False:
                return p, tl, registry_from_patient(p), r
    raise AssertionError("no suitable patient")


def ev(ref, sysm, reg, **kw):
    return evaluate_patient(ref, sysm, reg, **kw)


def f1s(e):
    return {k: v.f1 for k, v in e.prf.items()}


def lineages(tl):
    return [t.lineage_id for t in tl.lineages if not t.lineage_id.endswith("-X")]


class SelfEvaluation(unittest.TestCase):
    def test_a_timeline_scored_against_itself_is_perfect(self):
        for seed in SEEDS:
            ds = C.dataset(seed)
            refs = build_timelines(ds)
            e = evaluate_dataset(refs, refs, registries_from_dataset(ds))
            for k, a in e.prf.items():
                self.assertEqual((a.micro.fp, a.micro.fn), (0, 0), (seed, k))
                self.assertIn(a.micro.f1, (1.0, None))
                self.assertIn(a.macro_f1, (1.0, None))
            for k in ("event", "lineage"):
                self.assertEqual((e.bcubed_macro[k].precision, e.bcubed_macro[k].recall, e.bcubed_macro[k].f1), (1.0, 1.0, 1.0))
            self.assertEqual(e.rates["provenance_valid_rate"], 1.0)
            self.assertEqual(e.rates["evidence_ref_valid_rate"], 1.0)
            self.assertEqual(e.rates["standing_agreement"], 1.0)
            self.assertEqual(e.status_macro_f1_macro, 1.0)
            for r in ("value_choice_rate", "over_withheld_rate", "invented_status_rate", "unevidenced_overreach_rate", "over_deferral_rate"):
                self.assertEqual(e.rates[r], 0.0, r)
            self.assertEqual(e.rates["undated_preserved_rate"], 1.0)

    def test_a_changed_event_whose_changed_field_no_mention_states_is_still_valid(self):
        """E1 can change the strength of an unmapped drug although no mention states a strength; the change is carried by the prescription line."""
        found = 0
        for seed in range(3):
            ds = C.dataset(seed)
            refs = build_timelines(ds)
            regs = registries_from_dataset(ds)
            for r in refs:
                for t in M.transitions(r):
                    later = M.entry_of(r, t.later_event_id)
                    if t.kind == TK.VALUE_CHANGE and any(f not in later.fields for f in t.previous_values):
                        e = evaluate_patient(r, r, regs[r.patient_id])
                        self.assertEqual((e.prf["relationships"].fp, e.prf["relationships"].fn), (0, 0))
                        found += 1
        self.assertGreater(found, 0)

    def test_every_relationship_kind_and_the_substitution_link_are_exercised(self):
        ds = C.dataset(0)
        refs = build_timelines(ds)
        e = evaluate_dataset(refs, refs, registries_from_dataset(ds))
        for k in EVALUATED_KINDS:
            self.assertGreater(e.prf["relationship:" + k.value].micro.tp, 0, k)
        self.assertGreater(e.prf["substitution_links"].micro.tp, 0)


class IdIndependence(unittest.TestCase):
    """The system side is related to the reference only through the input mentions; its ids carry no information."""

    def test_renaming_every_system_id_changes_nothing(self):
        for seed in range(3):
            ds = C.dataset(seed)
            refs = build_timelines(ds)
            regs = registries_from_dataset(ds)
            base = evaluate_dataset(refs, refs, regs)
            renamed = evaluate_dataset(refs, [M.rename_ids(t) for t in refs], regs)
            self.assertEqual(evaluation_to_json(base), evaluation_to_json(renamed))

    def test_a_defective_system_scores_the_same_under_any_ids(self):
        p, ref, reg, (a, b) = find(lambda p, tl: (lambda ls: ls[:2] if len(ls) >= 2 else None)(lineages(tl)))
        bad = M.merge_lineages(ref, a, b)
        self.assertEqual(evaluation_to_json(ev(ref, bad, reg)), evaluation_to_json(ev(ref, M.rename_ids(bad, "#9"), reg)))

    def test_swapping_the_ids_of_two_lineages_is_not_a_defect(self):
        p, ref, reg, (a, b) = find(lambda p, tl: (lambda ls: ls[:2] if len(ls) >= 2 else None)(lineages(tl)))
        swapped = M.swap_lineage_ids(ref, a, b)
        e = ev(ref, swapped, reg)
        self.assertEqual(e.prf["lineage_pairs"].f1, 1.0)
        self.assertEqual(e.counts.get("lineage_fragmented_ref", 0) + e.counts.get("lineage_merged_sys", 0), 0)

    def test_reusing_gold_ids_for_a_wrong_grouping_earns_no_credit(self):
        """The merged system keeps the reference lineage id for every entry of the second lineage's mentions: id equality is never consulted."""
        p, ref, reg, (a, b) = find(lambda p, tl: (lambda ls: ls[:2] if len(ls) >= 2 else None)(lineages(tl)))
        bad = M.merge_lineages(ref, a, b)
        self.assertLess(ev(ref, bad, reg).prf["lineage_pairs"].precision, 1.0)

    def test_the_evaluator_cannot_see_or_use_gold_links(self):
        names = {f.name for f in dataclasses.fields(MentionFacts)}
        self.assertEqual(names, {"mention_id", "source_id", "source_type", "status", "evidence"})
        root = os.path.join(C.SRC, "imedrecon", "evaluation")
        for f in os.listdir(root):
            if not f.endswith(".py"):
                continue
            with open(os.path.join(root, f), encoding="utf-8") as fh:
                text = fh.read()
            for banned in ("previous_event_id", "substitution_of", "build_timeline", "generate_pilot", "label_patient", "PairLabel", "lineage_id =="):
                self.assertNotIn(banned, text, f)
            for node in ast.walk(ast.parse(text)):
                mods = []
                if isinstance(node, ast.ImportFrom):
                    mods = [(node.module or "")]
                elif isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                for m in mods:
                    self.assertNotIn("pilot", m, f)
                    self.assertNotIn("timeline.build", m, f)
                    if node.__class__ is ast.ImportFrom and node.level == 0 and m:
                        self.assertIn(m.split(".")[0], sys.stdlib_module_names)

    def test_no_randomness_clock_or_third_party_imports(self):
        root = os.path.join(C.SRC, "imedrecon", "evaluation")
        for f in os.listdir(root):
            if f.endswith(".py"):
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    text = fh.read()
                for banned in ("import random", "from random", "import time", "datetime.now", "uuid"):
                    self.assertNotIn(banned, text, f)


class LineageAndEventAssignment(unittest.TestCase):
    def test_incorrect_merge_of_two_lineages(self):
        p, ref, reg, (a, b) = find(lambda p, tl: (lambda ls: ls[:2] if len(ls) >= 2 else None)(lineages(tl)))
        e = ev(ref, M.merge_lineages(ref, a, b), reg)
        self.assertLess(e.prf["lineage_pairs"].precision, 1.0)
        self.assertEqual(e.prf["lineage_pairs"].recall, 1.0)
        self.assertEqual((e.counts["lineage_merged_sys"], e.counts["lineage_merge_excess"]), (1, 1))
        self.assertNotIn("lineage_fragmented_ref", e.counts)
        self.assertLess(e.bcubed["lineage"].precision, 1.0)
        self.assertEqual(e.bcubed["lineage"].recall, 1.0)
        self.assertLess(e.prf["lineage_exact"].f1, 1.0)
        self.assertEqual(e.prf["event_pairs"].f1, 1.0)              # events are untouched
        self.assertEqual(e.prf["relationships"].f1, 1.0)            # so are the relationships between them

    def test_fragmented_lineage(self):
        def long_lineage(p, tl):
            for tr in tl.lineages:
                if len(tr.event_ids) >= 3 and len(tr.transitions) >= 2 and not tr.lineage_id.endswith("-X"):
                    return tr.lineage_id
        p, ref, reg, lid = find(long_lineage)
        e = ev(ref, M.fragment_lineage(ref, lid, keep=1), reg)
        self.assertEqual(e.prf["lineage_pairs"].precision, 1.0)
        self.assertLess(e.prf["lineage_pairs"].recall, 1.0)
        self.assertEqual((e.counts["lineage_fragmented_ref"], e.counts["lineage_fragment_excess"]), (1, 1))
        self.assertNotIn("lineage_merged_sys", e.counts)
        self.assertEqual(e.bcubed["lineage"].precision, 1.0)
        self.assertLess(e.bcubed["lineage"].recall, 1.0)
        self.assertGreaterEqual(e.counts["rel_missing"], 1)         # the cut dropped the relationships that crossed it
        self.assertEqual(e.prf["relationships"].precision, 1.0)
        self.assertLess(e.prf["relationships"].recall, 1.0)

    def two_entries_in_one_encounter(self, p, tl):
        for pt in tl.points:
            own = [en for en in pt.entries if en.origin == Origin.OWN_SOURCES and len(en.mention_ids) >= 2 and not en.lineage_id.endswith("-X")]
            used = {t.earlier_event_id for t in M.transitions(tl)} | {t.later_event_id for t in M.transitions(tl)}
            for i, x in enumerate(own):
                for y in own[i + 1:]:
                    if x.lineage_id != y.lineage_id and (x.event_id in used or y.event_id in used):
                        return x.event_id, y.event_id

    def test_incorrect_merge_of_two_events(self):
        p, ref, reg, (a, b) = find(self.two_entries_in_one_encounter)
        e = ev(ref, M.merge_entries(ref, a, b), reg)
        self.assertGreaterEqual(e.counts["event_merged_sys"], 1)
        self.assertLess(e.prf["event_pairs"].precision, 1.0)
        self.assertEqual(e.prf["event_pairs"].recall, 1.0)
        self.assertLess(e.bcubed["event"].precision, 1.0)
        self.assertLess(e.prf["relationships"].recall, 1.0)         # the merged event corresponds to neither original: its relationships are lost
        self.assertLess(e.prf["lineage_pairs"].precision, 1.0)      # and b's mentions now sit in a's lineage

    def test_fragmented_event(self):
        p, ref, reg, eid = find(lambda p, tl: next((en.event_id for en in M.entries(tl) if en.origin == Origin.OWN_SOURCES and len(en.mention_ids) >= 2), None))
        e = ev(ref, M.split_entry(ref, eid), reg)
        self.assertGreaterEqual(e.counts["event_fragmented_ref"], 1)
        self.assertEqual(e.prf["event_pairs"].precision, 1.0)
        self.assertLess(e.prf["event_pairs"].recall, 1.0)
        self.assertEqual(e.prf["lineage_pairs"].f1, 1.0)            # both halves stay in the right lineage

    def test_missing_and_spurious_mentions(self):
        p, ref, reg, eid = find(lambda p, tl: next((en.event_id for en in M.entries(tl) if en.origin == Origin.OWN_SOURCES and len(en.mention_ids) >= 2), None))
        sysm = copy.deepcopy(ref)
        en = M.entry_of(sysm, eid)
        en.mention_ids = en.mention_ids[:1]
        e = ev(ref, sysm, reg)
        self.assertEqual(e.counts["mentions_unassigned"], 1)
        sysm = copy.deepcopy(ref)
        M.entry_of(sysm, eid).mention_ids.append("M-ghost")
        e = ev(ref, sysm, reg)
        self.assertEqual(e.counts["mentions_spurious"], 1)


class Relationships(unittest.TestCase):
    def test_missing_relationships_lower_recall_only(self):
        p, ref, reg, _ = find(lambda p, tl: any(t.kind == TK.STATUS_TRANSITION for t in M.transitions(tl)))
        n = sum(t.kind == TK.STATUS_TRANSITION for t in M.transitions(ref))
        e = ev(ref, M.drop_transitions(ref, TK.STATUS_TRANSITION), reg)
        k = e.prf["relationship:status_transition"]
        self.assertEqual((k.tp, k.fp, k.fn, k.recall, k.precision), (0, 0, n, 0.0, None))
        self.assertEqual(e.counts["rel_missing"], n)
        for other in ("value_change", "continuation", "history_restatement", "omission"):
            self.assertIn(e.prf["relationship:" + other].f1, (1.0, None))
        self.assertEqual(dict((c.reference, c.system) for c in e.confusion["relationship_kind"] if c.system == "none")["status_transition"], "none")

    def test_a_false_transition_between_corresponding_entries_lowers_precision(self):
        def pair(p, tl):
            ents = [en for en in M.entries(tl) if en.origin == Origin.OWN_SOURCES]
            linked = {(t.earlier_event_id, t.later_event_id) for t in M.transitions(tl)}
            for x in ents:
                for y in ents:
                    if x.lineage_id != y.lineage_id and (x.event_id, y.event_id) not in linked:
                        return x.event_id, y.event_id
        p, ref, reg, (x, y) = find(pair)
        e = ev(ref, M.add_transition(ref, TK.CONTINUATION, x, y), reg)
        self.assertEqual(e.counts["rel_false_transition"], 1)
        k = e.prf["relationship:continuation"]
        self.assertEqual((k.fp, k.fn), (1, 0))
        self.assertLess(k.precision, 1.0)
        self.assertEqual(k.recall, 1.0)

    def test_a_transition_between_unmatched_events_is_unanchored(self):
        p, ref, reg, eid = find(lambda p, tl: M.entries(tl)[0].event_id)
        sysm = copy.deepcopy(ref)
        t0 = M.transitions(sysm)[0]
        sysm.lineages[0].transitions.append(dataclasses.replace(t0, later_event_id="EV-ghost"))
        e = ev(ref, sysm, reg)
        self.assertEqual(e.counts["rel_unanchored"], 1)
        self.assertIn("prov_invalid:unknown_event", e.counts)

    def test_a_confused_kind_is_a_false_positive_and_a_false_negative(self):
        p, ref, reg, idx = find(lambda p, tl: next((i for i, t in enumerate(M.transitions(tl)) if t.kind == TK.STATUS_TRANSITION), None) if M.transitions(tl) else None)
        e = ev(ref, M.retarget_kind(ref, idx, TK.CONTINUATION), reg)
        self.assertEqual(e.counts["rel_kind_confusion"], 1)
        self.assertEqual((e.prf["relationship:status_transition"].fn, e.prf["relationship:continuation"].fp), (1, 1))
        self.assertIn(("status_transition", "continuation", 1), [(c.reference, c.system, c.count) for c in e.confusion["relationship_kind"]])

    def test_a_duplicated_transition_is_not_credited_twice(self):
        p, ref, reg, idx = find(lambda p, tl: 0 if M.transitions(tl) else None)
        e = ev(ref, M.duplicate_transition(ref, idx), reg)
        self.assertEqual(e.counts["rel_duplicate"], 1)
        self.assertEqual(e.prf["relationships"].fp, 1)
        self.assertEqual(e.prf["relationships"].recall, 1.0)

    def test_substitution_links(self):
        p, ref, reg, _ = find(lambda p, tl: bool(tl.substitutions))
        e = ev(ref, ref, reg)
        self.assertEqual(e.prf["substitution_links"].f1, 1.0)
        self.assertEqual(e.counts["links_supported_agree"], len(ref.substitutions))
        missing = copy.deepcopy(ref)
        missing.substitutions = []
        k = ev(ref, missing, reg).prf["substitution_links"]
        self.assertEqual((k.tp, k.fn, k.recall), (0, len(ref.substitutions), 0.0))
        # an invented link between two events of different lineages that the reference does not link
        ents = [en for en in M.entries(ref) if en.origin == Origin.OWN_SOURCES]
        old = ref.substitutions[0]
        extra = next((x, y) for x in ents for y in ents
                     if x.event_id != y.event_id and x.lineage_id != y.lineage_id and (x.event_id, y.event_id) != (old.stopped_event_id, old.started_event_id))
        false = copy.deepcopy(ref)
        false.substitutions.append(dataclasses.replace(old, stopped_event_id=extra[0].event_id, started_event_id=extra[1].event_id))
        k = ev(ref, false, reg)
        self.assertEqual(k.counts["link_false"], 1)
        self.assertLess(k.prf["substitution_links"].precision, 1.0)
        self.assertEqual(k.prf["substitution_links"].recall, 1.0)


class EvidenceProvenance(unittest.TestCase):
    def status_transition_case(self, p, tl):
        for t in M.transitions(tl):
            if t.kind == TK.STATUS_TRANSITION:
                return t

    def test_a_forged_evidence_reference_voids_the_relationship(self):
        p, ref, reg, t = find(self.status_transition_case)
        sysm = copy.deepcopy(ref)
        ref_ev = M.entry_of(sysm, t.later_event_id).fields["identity"].evidence[0].evidence
        ref_ev.text_span = (ref_ev.text_span[0], ref_ev.text_span[1] + 7)
        e = ev(ref, sysm, reg)
        self.assertGreaterEqual(e.counts["rel_invalid_evidence"], 1)
        self.assertIn("prov_invalid:endpoint:evidence_mismatch", e.counts)
        self.assertLess(e.prf["relationship:status_transition"].precision, 1.0)
        self.assertLess(e.prf["relationship:status_transition"].recall, 1.0)      # the structurally right relationship earns no credit
        self.assertGreater(e.counts["prov_refs_invalid"], 0)
        self.assertLess(e.counts["prov_valid"], e.counts["prov_relationships"])

    def test_evidence_that_points_at_an_unknown_mention_is_invalid(self):
        p, ref, reg, t = find(self.status_transition_case)
        sysm = copy.deepcopy(ref)
        M.entry_of(sysm, t.later_event_id).fields["identity"].evidence[0].mention_id = "M-ghost"
        e = ev(ref, sysm, reg)
        self.assertIn("prov_invalid:endpoint:unknown_mention", e.counts)
        self.assertLess(e.prf["relationship:status_transition"].recall, 1.0)

    def test_evidence_from_a_mention_outside_the_entry_is_invalid(self):
        p, ref, reg, t = find(self.status_transition_case)
        other = next(en for en in M.entries(ref) if en.event_id != t.later_event_id and en.mention_ids and en.origin == Origin.OWN_SOURCES)
        sysm = copy.deepcopy(ref)
        M.entry_of(sysm, t.later_event_id).fields["identity"].evidence[0].mention_id = other.mention_ids[0]
        e = ev(ref, sysm, reg)
        self.assertIn("prov_invalid:endpoint:evidence_mention_not_in_entry", e.counts)

    def test_a_value_change_without_its_previous_values_is_invalid(self):
        p, ref, reg, t = find(lambda p, tl: next((x for x in M.transitions(tl) if x.kind == TK.VALUE_CHANGE), None))
        sysm = copy.deepcopy(ref)
        for x in M.transitions(sysm):
            if x.kind == TK.VALUE_CHANGE and x.later_event_id == t.later_event_id:
                x.previous_values = None
        e = ev(ref, sysm, reg)
        self.assertIn("prov_invalid:no_previous_values", e.counts)
        self.assertLess(e.prf["relationship:value_change"].recall, 1.0)

    def test_support_is_checked_against_the_input_mentions_not_the_system_claim(self):
        p, ref, reg, t = find(self.status_transition_case)
        weak = copy.deepcopy(reg)
        for m in M.entry_of(ref, t.later_event_id).mention_ids:         # the later entry has no prescription line and no status cue
            weak.mentions[m].source_type, weak.mentions[m].status = "dictation", None
        e = ev(ref, ref, weak)
        self.assertIn("prov_invalid:no_status_evidence", e.counts)
        self.assertLess(e.prf["relationship:status_transition"].recall, 1.0)

    def test_history_relationships_need_history_rows(self):
        p, ref, reg, t = find(lambda p, tl: next((x for x in M.transitions(tl) if x.kind == TK.HISTORY_RESTATEMENT), None))
        weak = copy.deepcopy(reg)
        for m in M.entry_of(ref, t.later_event_id).mention_ids:
            weak.mentions[m].source_type = "dictation"
        e = ev(ref, ref, weak)
        self.assertIn("prov_invalid:not_a_history_row", e.counts)


class ConservativeHandling(unittest.TestCase):
    def unsupported_reference(self):
        q, e = find_event(S.Status.HELD, S.Status.ACTIVE)
        set_status(q, e, S.Status.STOPPED, True)
        ref = build_timeline(q)
        idx = next(i for i, t in enumerate(M.transitions(ref)) if t.kind == TK.UNSUPPORTED)
        return q, ref, registry_from_patient(q), idx

    def test_abstaining_on_an_unsupported_reference_relationship_is_correct(self):
        q, ref, reg, idx = self.unsupported_reference()
        e = ev(ref, ref, reg)
        self.assertGreaterEqual(e.counts["unsupported_ref"], 1)
        self.assertEqual(e.counts["unsupported_abstained"], e.counts["unsupported_ref"])
        self.assertNotIn("unsupported_overreach", e.counts)
        self.assertEqual(e.counts["unsupported_agreed"], e.counts["unsupported_ref"])
        gone = ev(ref, M.drop_transitions(ref, TK.UNSUPPORTED), reg)
        self.assertEqual(gone.counts["unsupported_abstained"], gone.counts["unsupported_ref"])

    def test_asserting_a_supported_transition_where_the_reference_is_unsupported_is_overreach(self):
        q, ref, reg, idx = self.unsupported_reference()
        e = ev(ref, M.retarget_kind(ref, idx, TK.STATUS_TRANSITION), reg)
        self.assertEqual(e.counts["unsupported_overreach"], 1)
        self.assertEqual(e.counts["rel_kind_confusion"], 1)
        self.assertGreater(e.counts["unsupported_overreach"] / e.counts["unsupported_ref"], 0)

    def test_deferring_a_supported_relationship_is_over_deferral_not_a_false_positive(self):
        p, ref, reg, idx = find(lambda p, tl: next((i for i, t in enumerate(M.transitions(tl)) if t.kind == TK.STATUS_TRANSITION), None) if M.transitions(tl) else None)
        e = ev(ref, M.retarget_kind(ref, idx, TK.UNSUPPORTED), reg)
        self.assertEqual(e.counts["over_deferral"], 1)
        self.assertEqual(e.prf["relationship:status_transition"].fp, 0)
        self.assertEqual(e.prf["relationship:status_transition"].fn, 1)

    def test_choosing_a_value_for_a_disputed_field_is_counted(self):
        def disputed(p, tl):
            for en in M.entries(tl):
                for f, fv in en.fields.items():
                    if fv.resolution == "disputed":
                        return en.event_id, f
        p, ref, reg, (eid, f) = find(disputed)
        sysm = copy.deepcopy(ref)
        M.entry_of(sysm, eid).fields[f].value = M.entry_of(sysm, eid).fields[f].candidates[0].value
        e = ev(ref, sysm, reg)
        self.assertEqual(e.counts["fields_ambiguous_value_chosen"], 1)
        self.assertNotIn("fields_ambiguous_value_chosen", ev(ref, ref, reg).counts)

    def test_withholding_an_agreed_field_is_counted_as_over_cautious(self):
        p, ref, reg, eid = find(lambda p, tl: M.entries(tl)[0].event_id)
        sysm = copy.deepcopy(ref)
        fv = next(iter(M.entry_of(sysm, eid).fields.values()))
        fv.resolution, fv.value = "withheld", None
        e = ev(ref, sysm, reg)
        self.assertEqual(e.counts["fields_agreed_over_withheld"], 1)

    def test_explaining_away_an_unevidenced_difference_is_overreach(self):
        def unevidenced(p, tl):
            for en in M.entries(tl):
                for row in en.history_rows:
                    for c in row.comparisons:
                        if c.outcome == "unevidenced":
                            return en.event_id
        p, ref, reg, eid = find(unevidenced)
        sysm = copy.deepcopy(ref)
        for row in M.entry_of(sysm, eid).history_rows:
            for c in row.comparisons:
                c.outcome = "evidenced_change"
        e = ev(ref, sysm, reg)
        self.assertGreaterEqual(e.counts["comparisons_unevidenced_overreach"], 1)
        self.assertNotIn("comparisons_unevidenced_overreach", ev(ref, ref, reg).counts)

    def test_declaring_a_status_for_an_unknown_one_is_an_invented_status(self):
        p, ref, reg, eid = find(lambda p, tl: next((en.event_id for en in M.entries(tl) if en.standing == Standing.UNKNOWN and "silent_omission_unknown" in en.notes), None))
        sysm = copy.deepcopy(ref)
        en = M.entry_of(sysm, eid)
        en.status, en.standing = S.Status.STOPPED, Standing.STOPPED
        e = ev(ref, sysm, reg)
        self.assertEqual(e.counts["invented_status"], 1)
        self.assertLess(e.counts["standing_agree"], e.counts["standing_compared"])
        self.assertLess(e.status_macro_f1, 1.0)

    def test_merging_an_undated_row_into_its_lineage_loses_the_ambiguity(self):
        p, ref, reg, eid = find(lambda p, tl: next((en.event_id for en in M.entries(tl) if en.undated_candidate_for), None))
        sysm = copy.deepcopy(ref)
        en = M.entry_of(sysm, eid)
        en.lineage_id = en.undated_candidate_for
        e = ev(ref, sysm, reg)
        self.assertLess(e.counts.get("undated_preserved", 0), e.counts["undated_ref"])
        self.assertEqual(ev(ref, ref, reg).counts["undated_preserved"], ev(ref, ref, reg).counts["undated_ref"])
        sysm2 = copy.deepcopy(ref)
        M.entry_of(sysm2, eid).underdetermined = False
        self.assertLess(ev(ref, sysm2, reg).counts.get("undated_preserved", 0), e.counts["undated_ref"])


class AggregationAndEdges(unittest.TestCase):
    def two(self):
        ds = C.dataset(0)
        refs = build_timelines(ds)
        regs = registries_from_dataset(ds)
        return ds, refs, regs

    def test_micro_pools_counts_and_macro_averages_patients(self):
        ds, refs, regs = self.two()
        a, b = refs[0], next(r for r in refs[1:] if M.transitions(r))
        systems = {a.patient_id: a, b.patient_id: M.drop_transitions(b)}
        e = evaluate_dataset([a, b], systems, regs)
        pa, pb = e.patients
        n = len(M.transitions(b))
        agg = e.prf["relationships"]
        self.assertEqual(agg.micro.tp, pa.prf["relationships"].tp + pb.prf["relationships"].tp)
        self.assertEqual(agg.micro.fn, pa.prf["relationships"].fn + pb.prf["relationships"].fn)
        self.assertGreater(pb.prf["relationships"].fn, 0)
        f1s_ = [p.prf["relationships"].f1 for p in (pa, pb) if p.prf["relationships"].f1 is not None]
        self.assertAlmostEqual(agg.macro_f1, sum(f1s_) / len(f1s_))
        self.assertLess(agg.macro_f1, 1.0)
        self.assertEqual(e.n_patients, 2)

    def test_a_patient_without_a_system_timeline_scores_zero_recall(self):
        ds, refs, regs = self.two()
        e = evaluate_dataset(refs[:2], {refs[0].patient_id: refs[0]}, regs)
        missing = e.patients[1]
        self.assertIn("no_system_timeline", missing.issues)
        self.assertEqual(missing.prf["event_pairs"].tp, 0)
        self.assertEqual(missing.prf["event_pairs"].recall, 0.0 if missing.prf["event_pairs"].fn else None)

    def test_a_system_for_an_unknown_patient_is_counted_and_ignored(self):
        ds, refs, regs = self.two()
        e = evaluate_dataset(refs[:1], {refs[0].patient_id: refs[0], "P-extra": refs[1]}, regs)
        self.assertEqual(e.counts["systems_without_reference"], 1)
        self.assertEqual(e.n_patients, 1)

    def test_empty_timelines_have_undefined_not_perfect_scores(self):
        empty = build_timeline(S.PatientRecord("P-empty", "train", [], [], [], [], []))
        e = evaluate_patient(empty, empty, registry_from_patient(S.PatientRecord("P-empty", "train", [], [], [], [], [])))
        for k, v in e.prf.items():
            self.assertEqual((v.precision, v.recall, v.f1), (None, None, None), k)
        self.assertEqual(e.bcubed["lineage"].f1, None)

    def test_a_system_that_outputs_nothing_has_no_precision_and_zero_recall(self):
        p, ref, reg, _ = find(lambda p, tl: M.transitions(tl) or None)
        nothing = copy.deepcopy(ref)
        nothing.points, nothing.lineages, nothing.substitutions = [], [], []
        e = ev(ref, nothing, reg)
        self.assertEqual((e.prf["relationships"].precision, e.prf["relationships"].recall, e.prf["relationships"].f1), (None, 0.0, 0.0))
        self.assertEqual(e.prf["lineage_pairs"].recall, 0.0)
        self.assertEqual(e.bcubed["event"].recall < 1.0, True)

    def test_a_stricter_overlap_threshold_changes_nothing_for_exact_matches(self):
        p, ref, reg, _ = find(lambda p, tl: M.transitions(tl) or None)
        self.assertEqual(ev(ref, ref, reg, min_jaccard=1.0).prf["relationships"].f1, 1.0)


def perturb(tl):
    """A fixed, deterministic defect set: merge the first two lineages, drop the first status transition, rename every id."""
    out = tl
    ls = [t.lineage_id for t in tl.lineages if not t.lineage_id.endswith("-X")]
    if len(ls) >= 2:
        out = M.merge_lineages(out, ls[0], ls[1])
    first = next((t for t in M.transitions(out) if t.kind == TK.STATUS_TRANSITION), None)
    if first is not None:
        out = M.drop_transitions(out, TK.STATUS_TRANSITION, only=[first])
    return M.rename_ids(out)


def perturbed_evaluation(seed):
    ds = C.dataset(seed)
    refs = build_timelines(ds)
    return evaluate_dataset(refs, [perturb(t) for t in refs], registries_from_dataset(ds))


class Determinism(unittest.TestCase):
    def test_same_input_same_output(self):
        a, b = perturbed_evaluation(0), perturbed_evaluation(0)
        self.assertEqual(evaluation_to_json(a), evaluation_to_json(b))
        self.assertEqual(evaluation_hash(a), evaluation_hash(b))

    def test_the_order_of_the_patients_does_not_matter(self):
        ds = C.dataset(1)
        refs = build_timelines(ds)
        regs = registries_from_dataset(ds)
        systems = {t.patient_id: perturb(t) for t in refs}
        self.assertEqual(evaluation_to_json(evaluate_dataset(refs, systems, regs)), evaluation_to_json(evaluate_dataset(list(reversed(refs)), systems, regs)))

    def test_golden_hash(self):
        with open(GOLDEN, encoding="utf-8") as fh:
            expected = fh.read().strip()
        self.assertEqual(evaluation_hash(perturbed_evaluation(0)), expected,
                         "evaluator output changed; if intended, regenerate tests/golden/evaluation_seed0_n20.sha256 (see README, Evaluation)")

    def test_independent_of_pythonhashseed(self):
        code = ("import sys; sys.path[:0] = [%r, %r]; sys.dont_write_bytecode = True\n"
                "import test_e3_evaluation as T\nprint(T.evaluation_hash(T.perturbed_evaluation(0)))\n") % (C.SRC, os.path.join(C.ROOT, "tests"))
        out = []
        for hs in ("1", "2"):
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(os.environ, PYTHONHASHSEED=hs), cwd=C.ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            out.append(r.stdout.strip())
        self.assertEqual(out[0], out[1])
        self.assertEqual(out[0], evaluation_hash(perturbed_evaluation(0)))

    def test_ten_seeds_are_deterministic_and_the_defects_are_visible(self):
        for seed in range(10):
            a, b = perturbed_evaluation(seed), perturbed_evaluation(seed)
            self.assertEqual(evaluation_to_json(a), evaluation_to_json(b))
            self.assertLess(a.prf["lineage_pairs"].micro.precision, 1.0)
            self.assertLess(a.prf["relationship:status_transition"].micro.recall, 1.0)
            self.assertEqual(a.prf["event_pairs"].micro.f1, 1.0)

    def test_the_input_timelines_are_not_modified(self):
        ds = C.dataset(0)
        refs = build_timelines(ds)
        before = [copy.deepcopy(r) for r in refs]
        systems = [perturb(t) for t in refs]
        sys_before = copy.deepcopy(systems)
        evaluate_dataset(refs, systems, registries_from_dataset(ds))
        self.assertEqual(refs, before)
        self.assertEqual(systems, sys_before)


if __name__ == "__main__":
    unittest.main()

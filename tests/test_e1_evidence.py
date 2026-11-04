"""Evidence references. The geometry constants below are written out again on purpose (not imported from render.py)."""
import unittest

import e1_common as C
from imedrecon import schema as S

LEFT, TOP, CHAR_W, LINE_H, LINES_PER_PAGE = 100, 250, 14, 48, 28
T0, WORD = 1.0, 0.4
HIST_COLUMN = {"identity": "drug", "strength": "strength", "frequency": "frequency", "duration": "duration", "status": "status"}
ORDER = S.SCORED_FIELDS


class EvidenceReferences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = C.dataset()

    def test_each_stated_field_has_exactly_one_evidence_with_a_valid_span(self):
        for m in C.all_mentions(self.ds):
            stated = {f for f, s in m.field_state.items() if s == "stated"}
            self.assertEqual(set(m.evidence), stated, m.mention_id)
            self.assertIn("identity", stated)
            for f, ev in m.evidence.items():
                a, b = ev.text_span
                self.assertTrue(0 <= a < b <= len(m.rendered_text))
                self.assertEqual(ev.field, f)
                self.assertEqual(ev.source_id, m.source_id)

    def test_prescription_boxes_follow_the_documented_geometry(self):
        n = 0
        for p in self.ds.patients:
            src = {s.source_id: s for s in p.sources}
            for m in p.mentions:
                if m.source_type not in (S.SourceType.RX_PRINTED, S.SourceType.RX_HANDWRITTEN):
                    continue
                line = m.meta.line_index
                self.assertEqual(src[m.source_id].lines[line], m.rendered_text)
                for f, ev in m.evidence.items():
                    a, b = ev.text_span
                    self.assertEqual(ev.locator.kind, S.LocatorKind.BOX)
                    self.assertEqual(ev.locator.page, 1 + line // LINES_PER_PAGE)
                    self.assertEqual(ev.locator.bbox, [LEFT + CHAR_W * a, TOP + LINE_H * (line % LINES_PER_PAGE), CHAR_W * (b - a), LINE_H])
                    n += 1
        self.assertGreater(n, 500)

    def test_dictation_spans_follow_the_documented_timing(self):
        n = 0
        for p in self.ds.patients:
            src = {s.source_id: s for s in p.sources}
            for m in p.mentions:
                if m.source_type != S.SourceType.DICTATION:
                    continue
                lines = src[m.source_id].lines
                self.assertEqual(lines[m.meta.line_index], m.rendered_text)
                offset = sum(len(x.split()) for x in lines[:m.meta.line_index])
                for f, ev in m.evidence.items():
                    a, b = ev.text_span
                    w0 = len(m.rendered_text[:a].split())
                    w1 = max(len(m.rendered_text[:b].split()), w0 + 1)
                    self.assertEqual(ev.locator.kind, S.LocatorKind.SPAN)
                    self.assertAlmostEqual(ev.locator.t_start, T0 + WORD * (offset + w0), places=6)
                    self.assertAlmostEqual(ev.locator.t_end, T0 + WORD * (offset + w1), places=6)
                    self.assertLess(ev.locator.t_start, ev.locator.t_end)
                    n += 1
        self.assertGreater(n, 300)

    def test_history_locators_name_the_record_and_cell(self):
        n = 0
        for m in C.all_mentions(self.ds):
            if m.source_type != S.SourceType.HISTORY_RECORD:
                continue
            self.assertIsNotNone(m.history)
            for f, ev in m.evidence.items():
                self.assertEqual(ev.locator.kind, S.LocatorKind.RECORD)
                self.assertEqual(ev.locator.record_id, m.history.record_id)
                self.assertEqual(ev.locator.column, HIST_COLUMN[f])
                n += 1
        self.assertGreater(n, 100)

    def test_evidence_text_is_the_stated_value(self):
        """The characters a locator points at carry the intended value (before corruption)."""
        checked = 0
        for m in C.all_mentions(self.ds):
            if m.source_type == S.SourceType.DICTATION:
                continue
            if "strength" in m.evidence:
                a, b = m.evidence["strength"].text_span
                expect = "/".join(("%g" % i.strength_value) for i in m.ingredients)
                self.assertTrue(m.rendered_text[a:b].replace("MG", " mg").startswith(expect), (m.mention_id, m.rendered_text[a:b], expect))
                checked += 1
            if "frequency" in m.evidence:
                a, b = m.evidence["frequency"].text_span
                self.assertEqual(m.rendered_text[a:b], m.frequency.raw_notation)
                checked += 1
        self.assertGreater(checked, 400)

    def test_fields_of_one_prescription_line_do_not_overlap(self):
        for m in C.all_mentions(self.ds):
            spans = sorted(ev.text_span for ev in m.evidence.values())
            for (a1, b1), (a2, b2) in zip(spans, spans[1:]):
                self.assertLessEqual(b1, a2, m.mention_id)

    def test_event_and_mention_references_resolve_both_ways(self):
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            evs = {e.event_id: e for e in p.events}
            for e in p.events:
                for mid in e.mention_ids + e.history_mention_ids:
                    self.assertEqual(men[mid].event_id, e.event_id)
                if e.previous_event_id:
                    self.assertIn(e.previous_event_id, evs)
            for m in p.mentions:
                e = evs[m.event_id]
                self.assertIn(m.mention_id, e.mention_ids + e.history_mention_ids)
                if m.history and m.history.represents_event_id:
                    self.assertIn(m.history.represents_event_id, evs)
                    earlier = evs[m.history.represents_event_id]
                    self.assertNotEqual(earlier.encounter_ref, m.encounter_id)
            for pr in p.pairs:
                self.assertIn(pr.mention_a, men)
                self.assertIn(pr.mention_b, men)

    def test_event_evidence_is_best_state_over_its_mentions(self):
        rank = {S.EvidenceState.CLEAR: 0, S.EvidenceState.DEGRADED: 1, S.EvidenceState.DESTROYED: 2}
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            for e in p.events:
                for f in ORDER:
                    states = [men[i].evidence[f].evidence_state for i in e.mention_ids if f in men[i].evidence]
                    expected = S.EvidenceState.ABSENT if not states else min(states, key=lambda s: rank[s])
                    self.assertEqual(e.evidence_state[f], expected, (e.event_id, f))
                self.assertEqual(sorted(e.stated_fields, key=ORDER.index), sorted({f for i in e.mention_ids for f in men[i].evidence}, key=ORDER.index))

    def test_history_events_exist_only_in_history_records(self):
        for p in self.ds.patients:
            men = {m.mention_id: m for m in p.mentions}
            for e in p.events:
                if e.encounter_ref == S.HISTORY:
                    self.assertTrue(e.mention_ids)
                    self.assertTrue(all(men[i].source_type == S.SourceType.HISTORY_RECORD for i in e.mention_ids))

    def test_history_row_content_matches_the_event_it_renders(self):
        for p in self.ds.patients:
            evs = {e.event_id: e for e in p.events}
            for m in p.mentions:
                if m.history and m.history.represents_event_id:
                    ids_row = sorted(i.generic_id for i in m.ingredients)
                    ids_ev = sorted(i.generic_id for i in evs[m.history.represents_event_id].ingredients)
                    self.assertEqual(ids_row, ids_ev, m.mention_id)


if __name__ == "__main__":
    unittest.main()

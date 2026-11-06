"""Stable semantic finding keys (P-0): which question a finding answers, independent of the machine's answer. Synthetic findings only."""
import copy
import unittest

import e1_common as C  # noqa: F401  (puts src on the path)
from imedrecon.review.fingerprint import fingerprint
from imedrecon.review.keys import assign_keys, semantic_key

PARTS = {"patient": "P1", "family": "field", "identity": "aspirin", "encounter": "E2", "field": "strength", "scope": ""}


def finding(parts=None, subject="EV-1", kind="field_contradiction", value="150 mg"):
    return {"kind": kind, "subject": subject, "key_parts": dict(parts or PARTS), "machine": {"outcome": "contradiction", "values": [{"value": value}]}, "evidence": [], "warnings": [],
            "candidates": [], "group": "contradictions", "field": "strength", "encounter": "E2"}


class SemanticKey(unittest.TestCase):
    def test_key_is_deterministic_and_short_hex(self):
        k = semantic_key(PARTS)
        self.assertRegex(k, r"^[0-9a-f]{16}$")
        self.assertEqual(k, semantic_key(dict(PARTS)))

    def test_every_structural_part_distinguishes_findings(self):
        base = semantic_key(PARTS)
        for part, other in (("patient", "P2"), ("family", "step"), ("identity", "ibuprofen"), ("encounter", "E3"), ("field", "frequency"), ("scope", "E1")):
            self.assertNotEqual(semantic_key(dict(PARTS, **{part: other})), base, part)

    def test_the_machine_result_is_not_part_of_the_key(self):
        a, b = finding(value="150 mg"), finding(value="75 mg", kind="field_agreement", subject="EV-9")
        assign_keys([a])
        assign_keys([b])
        self.assertEqual(a["id"], b["id"])                                       # other value, other outcome kind, other event id: same question
        self.assertNotEqual(fingerprint(a), fingerprint(b))                      # but another machine claim

    def test_only_case_and_whitespace_are_normalised_never_similarity(self):
        self.assertEqual(semantic_key(dict(PARTS, identity="  Aspirin ")), semantic_key(PARTS))
        self.assertNotEqual(semantic_key(dict(PARTS, identity="aspirn")), semantic_key(PARTS))       # a near name is a different finding
        self.assertNotEqual(semantic_key(dict(PARTS, identity="aspirin 75")), semantic_key(PARTS))


class AssignKeys(unittest.TestCase):
    def test_unrelated_findings_get_unrelated_keys_and_none_is_ambiguous(self):
        fs = [finding(), finding(dict(PARTS, identity="ibuprofen"), subject="EV-2"), finding(dict(PARTS, field="frequency"), subject="EV-3")]
        assign_keys(fs)
        self.assertEqual(len({f["id"] for f in fs}), 3)
        self.assertFalse(any(f["key_ambiguous"] for f in fs))

    def test_findings_with_identical_parts_are_separated_by_event_and_marked_ambiguous(self):
        fs = [finding(subject="EV-1"), finding(subject="EV-2")]
        assign_keys(fs)
        self.assertEqual(len({f["id"] for f in fs}), 2)
        self.assertTrue(all(f["key_ambiguous"] for f in fs))
        again = copy.deepcopy(fs)
        assign_keys(again)
        self.assertEqual([f["id"] for f in again], [f["id"] for f in fs])         # deterministic

    def test_identical_parts_and_event_are_separated_by_kind_then_never_merged_or_dropped(self):
        fs = [finding(kind="field_contradiction"), finding(kind="field_agreement"), finding(kind="field_agreement")]
        assign_keys(fs)
        self.assertEqual(len(fs), 3)
        self.assertEqual(len({f["id"] for f in fs}), 3)
        self.assertTrue(all(f["key_ambiguous"] for f in fs))

    def test_ambiguity_does_not_touch_other_findings(self):
        other = finding(dict(PARTS, identity="ibuprofen"), subject="EV-5")
        fs = [finding(subject="EV-1"), finding(subject="EV-2"), other]
        assign_keys(fs)
        self.assertFalse(other["key_ambiguous"])
        self.assertEqual(other["id"], semantic_key(other["key_parts"]))


if __name__ == "__main__":
    unittest.main()

"""The machine-result fingerprint that review decisions are bound to (P-0). Synthetic findings only."""
import copy
import re
import unittest

import e1_common as C  # noqa: F401  (puts src on the path)
from imedrecon.review.fingerprint import canonical_json, fingerprint, is_current, machine_claim

FINDING = {
    "id": "2c81bb038425", "kind": "field_agreement", "group": "agreements", "subject": "EV-1", "field": "frequency", "encounter": "E1",
    "title": "amlodipine - frequency (E1)", "summary": "agrees: OD",
    "machine": {"outcome": "agreement", "values": [{"value": "OD", "source": "rx.png", "role": "current", "evidence_state": "degraded"},
                                                   {"value": "OD", "source": "dictation.wav", "role": "current", "evidence_state": "degraded"}], "weak": True},
    "evidence": [{"mention_id": "M1", "source": {"source_id": "S1", "name": "rx.png", "has_file": False}, "value": "OD", "span": [21, 23], "evidence_state": "degraded",
                  "locator": {"kind": "box", "page": 1, "bbox": [394, 298, 28, 48]}, "location": "page 1, box x=394 y=298", "confidence": None, "flags": []}],
    "warnings": [], "routine": False, "candidates": [],
}


class Fingerprint(unittest.TestCase):
    def test_format_and_determinism(self):
        fp = fingerprint(FINDING)
        self.assertRegex(fp, r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(fp, fingerprint(copy.deepcopy(FINDING)))

    def test_key_order_does_not_matter(self):
        shuffled = {k: FINDING[k] for k in reversed(list(FINDING))}
        shuffled["machine"] = {k: FINDING["machine"][k] for k in reversed(list(FINDING["machine"]))}
        self.assertEqual(fingerprint(shuffled), fingerprint(FINDING))
        self.assertEqual(canonical_json({"b": 1, "a": [2, {"d": 1, "c": 2}]}), '{"a":[2,{"c":2,"d":1}],"b":1}')

    def test_every_part_of_the_machine_claim_changes_it(self):
        base = fingerprint(FINDING)
        edits = [lambda f: f["machine"].update(outcome="contradiction"),
                 lambda f: f["machine"]["values"][0].update(value="BD"),
                 lambda f: f["machine"]["values"][0].update(evidence_state="clear"),
                 lambda f: f["machine"]["values"].pop(),
                 lambda f: f["evidence"][0].update(span=[21, 24]),
                 lambda f: f["evidence"][0]["locator"].update(bbox=[394, 298, 28, 49]),
                 lambda f: f["evidence"][0].update(flags=["low_confidence"]),
                 lambda f: f["evidence"][0].update(confidence=0.5),
                 lambda f: f["evidence"].append({"mention_id": "M2"}),
                 lambda f: f["warnings"].append("possible recognition error"),
                 lambda f: f.update(candidates=["x"]),
                 lambda f: f.update(field="strength"),
                 lambda f: f.update(group="contradictions")]
        seen = {base}
        for i, edit in enumerate(edits):
            g = copy.deepcopy(FINDING)
            edit(g)
            fp = fingerprint(g)
            self.assertNotIn(fp, seen, "edit %d did not change the fingerprint" % i)
            seen.add(fp)

    def test_presentation_and_file_presence_do_not_change_it(self):
        base = fingerprint(FINDING)
        g = copy.deepcopy(FINDING)
        g["title"], g["summary"], g["id"], g["routine"] = "other words", "other words", "ffffffffffff", True
        g["evidence"][0]["source"]["has_file"] = True
        g["evidence"][0]["location"] = "page 1 (original file attached)"
        self.assertEqual(fingerprint(g), base)

    def test_claim_is_versioned_and_carries_no_presentation(self):
        c = machine_claim(FINDING)
        self.assertEqual(c["v"], "1")
        self.assertNotIn("title", c)
        self.assertNotIn("has_file", canonical_json(c))

    def test_a_decision_is_current_only_for_the_fingerprint_it_was_made_against(self):
        fp = fingerprint(FINDING)
        self.assertTrue(is_current(fp, FINDING))
        g = copy.deepcopy(FINDING)
        g["machine"]["values"][0]["value"] = "BD"
        self.assertFalse(is_current(fp, g))                # machine result changed: superseded
        self.assertFalse(is_current(None, FINDING))        # no fingerprint: never current
        self.assertFalse(is_current("", FINDING))


if __name__ == "__main__":
    unittest.main()

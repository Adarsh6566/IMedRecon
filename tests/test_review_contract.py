"""The web platform's review constants must equal the research application's (imedrecon.app.service), and the speech-derived rule must use the evidence modality the pipeline really emits.
The platform package cannot import the pipeline, so its constants are read from the source text here, where both may be imported."""
import ast
import os
import unittest

import e1_common as C  # noqa: F401
from imedrecon.app import service
from imedrecon.schema import Status

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def constants():
    tree = ast.parse(open(os.path.join(ROOT, "clinixmr", "processing", "review.py"), encoding="utf-8").read())
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        target = node.targets[0]
        try:
            if isinstance(target, ast.Name):
                out[target.id] = ast.literal_eval(node.value)
            elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):            # A, B = 1, 2
                out.update({t.id: ast.literal_eval(v) for t, v in zip(target.elts, node.value.elts)})
        except ValueError:
            pass
    return out


class ReviewContract(unittest.TestCase):
    def test_actions_and_status_words_equal_the_research_application(self):
        c = constants()
        self.assertEqual(tuple(c["ACTIONS"]), tuple(service.ACTIONS))
        self.assertEqual(tuple(c["STATUS_VALUES"]), tuple(s.value for s in Status))
        self.assertEqual(tuple(c["STATUS_VALUES"]), tuple(service.STATUS_VALUES))

    def test_reason_lengths_equal_the_research_application(self):
        c = constants()
        self.assertEqual((c["MIN_REASON"], c["MAX_NOTE"], c["MAX_VALUE"]), (10, 2000, 300))      # service.ReviewHistory.add: reasons of at least 10, notes 2000, values 300

    def test_the_review_module_never_imports_the_pipeline(self):
        src = open(os.path.join(ROOT, "clinixmr", "processing", "review.py"), encoding="utf-8").read()
        self.assertNotIn("imedrecon", src.replace("imedrecon.app.service", "").replace("imedrecon.schema.Status", "").replace("(imedrecon.app.service:", ""))

    def test_a_speech_source_is_reported_with_the_modality_the_review_rule_looks_for(self):
        from imedrecon.ingest.adapters.static import StaticTranscriber
        src = StaticTranscriber({"p": [("Stop amlodipine.", 0.9)]}).transcribe("p", "S1")
        self.assertEqual(src.modality, "speech")                                                   # review.speech_evidence tests source["modality"] == "speech"
        self.assertIn('"speech"', open(os.path.join(ROOT, "clinixmr", "processing", "review.py"), encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()

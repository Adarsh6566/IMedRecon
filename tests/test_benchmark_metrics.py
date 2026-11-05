"""imrbench metric functions, checked against hand-computed values, and the extraction-audit scorer checked with a stub extractor (so the scoring rules are tested independently of
the parser, whose behaviour will change in later milestones)."""
import os
import sys
import unittest

import e1_common as C

if C.ROOT not in sys.path:
    sys.path.insert(0, C.ROOT)

from imedrecon.ingest.parse import ExtractionConfig, FieldValue, Statement, Unresolved  # noqa: E402
from imedrecon.schema import Duration, Frequency  # noqa: E402
from imrbench import audit, metrics as M  # noqa: E402


class EditDistance(unittest.TestCase):
    def test_levenshtein_known_values(self):
        self.assertEqual(M.edit_distance("kitten", "sitting"), 3)
        self.assertEqual(M.edit_distance("", "abc"), 3)
        self.assertEqual(M.edit_distance("abc", "abc"), 0)
        self.assertEqual(M.edit_distance(["a", "b"], ["a", "c", "b"]), 1)

    def test_cer_and_wer_counts(self):
        self.assertEqual(M.cer_counts("abc", "abd"), (1, 3))
        self.assertEqual(M.cer_counts("a  b", "a b"), (0, 3))                    # whitespace collapsed
        self.assertEqual(M.cer_counts("AbC", "abc"), (2, 3))
        self.assertEqual(M.cer_counts("AbC", "abc", casefold=True), (0, 3))
        self.assertEqual(M.wer_counts("the cat sat".split(), "the cat".split()), (1, 3))
        self.assertEqual(M.wer_counts([], ["x"]), (1, 0))

    def test_micro_average_weights_by_reference_length(self):
        self.assertAlmostEqual(M.micro([(1, 10), (1, 2)]), 2 / 12)               # not the mean of 0.1 and 0.5
        self.assertIsNone(M.micro([(3, 0)]))
        self.assertIsNone(M.micro([]))

    def test_alignment_labels_hypothesis_words(self):
        self.assertEqual(M.align(["a", "b", "c"], ["a", "x", "c", "d"]), ["match", "sub", "match", "ins"])
        self.assertEqual(M.align(["a", "b"], ["b"]), ["match"])
        self.assertEqual(M.align([], ["q"]), ["ins"])


class DigitsNamesNumbers(unittest.TestCase):
    def test_digit_sequences_and_match(self):
        self.assertEqual(M.digit_sequences("Tab 500 mg 1-0-1 x 2.5"), ["500", "1", "0", "1", "2.5"])
        self.assertEqual(M.digit_match("Tab 500 mg 1-0-1", "Tab 5OO mg 1-0-1"), (3, 4))      # 500 misread, 1/0/1 right
        self.assertEqual(M.digit_match("5 mg", "50 mg"), (0, 1))                           # whole-sequence match only
        self.assertEqual(M.digit_match("1 1", "1"), (1, 2))                                # multiset: a hypothesis digit is used once

    def test_name_outcome(self):
        self.assertEqual(M.name_outcome("Zentora", "Start - Tab - ZENTORA - 1 tab"), "exact")
        self.assertEqual(M.name_outcome("Zentora", "Start Tab Zendora 1 tab"), "near")
        self.assertEqual(M.name_outcome("Zentora", "Start Tab Metformin"), "miss")
        self.assertIsNone(M.name_outcome(None, "anything"))
        self.assertEqual(M.name_outcome("Glucora", "Glucora-G 500"), "exact")             # the name appears as a token prefix of a hyphenated brand

    def test_normalize_spoken_reaches_the_same_tokens_from_both_sides(self):
        self.assertEqual(M.normalize_spoken("Five hundred milligram, twice a day."), ["500", "mg", "twice", "a", "day"])
        self.assertEqual(M.normalize_spoken("500 mg twice a day"), ["500", "mg", "twice", "a", "day"])
        self.assertEqual(M.normalize_spoken("twenty five microgram"), ["25", "mcg"])
        self.assertEqual(M.normalize_spoken("two point five milligrams"), ["2.5", "mg"])

    def test_number_unit_pairs(self):
        g = M.normalize_spoken("five hundred milligram and ten units")
        self.assertEqual(M.number_unit_pairs(g), [("500", "mg"), ("10", "units")])
        self.assertEqual(M.pair_match(g, M.normalize_spoken("500 mg and 15 units")), (1, 2))


class CalibrationGeometry(unittest.TestCase):
    def test_ece_hand_computed(self):
        e, rows = M.ece([0.9, 0.9, 0.1, 0.1], [True, True, False, False])
        self.assertAlmostEqual(e, 0.1)
        self.assertEqual([r[2] for r in rows], [2, 2])
        e, _ = M.ece([0.9, 0.9, 0.9, 0.9], [True, False, True, False])               # confidence 0.9, accuracy 0.5
        self.assertAlmostEqual(e, 0.4)
        self.assertEqual(M.ece([], []), (None, []))
        e, _ = M.ece([1.0], [True])
        self.assertEqual(e, 0.0)

    def test_iou_inside_median_prf(self):
        self.assertAlmostEqual(M.iou([0, 0, 10, 10], [5, 0, 10, 10]), 50 / 150)
        self.assertEqual(M.iou([0, 0, 1, 1], [5, 5, 1, 1]), 0.0)
        self.assertTrue(M.inside((5, 5), [0, 0, 10, 10]))
        self.assertFalse(M.inside((11, 5), [0, 0, 10, 10]))
        self.assertTrue(M.inside((11, 5), [0, 0, 10, 10], pad=2))
        self.assertEqual(M.median([3, 1, 2]), 2)
        self.assertEqual(M.median([1, 2, 3, 4]), 2.5)
        self.assertIsNone(M.median([]))
        r = M.prf(8, 2, 2)
        self.assertEqual((r["precision"], r["recall"]), (0.8, 0.8))
        self.assertAlmostEqual(r["f1"], 16 / 20)
        self.assertIsNone(M.prf(0, 0, 0)["f1"])


def _fv(field, raw, start, value):
    return FieldValue(field, raw, start, start + len(raw), value, None, None, [])


def _stmt(text, name, fields=None, unresolved=None, flags=None, excluded=None):
    i = text.lower().find(name.lower())
    f = {"identity": _fv("identity", text[i:i + len(name)], i, name)}
    f.update(fields or {})
    return Statement("u", 0, text, 0, len(text), f, unresolved or [], None, flags or [], False, False, excluded)


def probe(text, attrs, statements=("metformin",), category="x"):
    return {"id": "T", "category": category, "text": text, "statements": list(statements), "attributes": attrs}


class AuditScoring(unittest.TestCase):
    cfg = ExtractionConfig()

    def score(self, pr, stmts):
        r = audit.run_probe(pr, self.cfg, extractor=lambda unit, cfg: stmts)
        return [a["outcome"] for a in r["attributes"]], r

    def test_correct_and_correct_partial_drop(self):
        text = "Metformin 500 mg BD after food and dinner"
        st = _stmt(text, "Metformin", {"strength": _fv("strength", "500 mg", 10, ((500,), "mg")), "frequency": _fv("frequency", "BD", 17, Frequency("BD", times_per_day=2)),
                                       "food_timing": _fv("food_timing", "after food", 20, "after_food")})
        attrs = [{"name": "metformin", "field": "strength", "surface": "500 mg", "kind": "value", "value": [500, "mg"]},
                 {"name": "metformin", "field": "food_timing", "surface": "after food and dinner", "kind": "value", "value": "after_food"}]
        out, _ = self.score(probe(text, attrs), [st])
        self.assertEqual(out, ["correct", "correct_partial_drop"])               # 'dinner' is in no field, no unresolved item, no residual flag

    def test_silent_drop_vs_flagged(self):
        text = "Metformin 500 mg half a tablet"
        a = {"name": "metformin", "field": "dose_quantity", "surface": "half a tablet", "kind": "value", "value": [0.5, "tab"]}
        out, _ = self.score(probe(text, [a]), [_stmt(text, "Metformin")])
        self.assertEqual(out, ["silent_drop"])
        out, _ = self.score(probe(text, [a]), [_stmt(text, "Metformin", flags=["unparsed_residual:half,tablet"])])
        self.assertEqual(out, ["flagged"])                                         # residual words account for the phrase
        i = text.index("half")
        u = Unresolved("dose_quantity", "unsupported_fraction", "half a tablet", i, i + 13, None, [])
        out, _ = self.score(probe(text, [a]), [_stmt(text, "Metformin", unresolved=[u])])
        self.assertEqual(out, ["flagged"])                                         # an unresolved item accounts for it too

    def test_wrong_value_and_forbidden_value(self):
        text = "Metformin 500 mg once weekly"
        st = _stmt(text, "Metformin", {"frequency": _fv("frequency", "once", 17, Frequency("OD", times_per_day=1))})
        flag = {"name": "metformin", "field": "frequency", "surface": "once weekly", "kind": "flag", "forbid": [{"tpd": 1}]}
        out, _ = self.score(probe(text, [flag]), [st])
        self.assertEqual(out, ["wrong_value"])                                     # once weekly stated as once a day
        allowed = _stmt(text, "Metformin", {"frequency": _fv("frequency", "once weekly", 17, Frequency("OW", times_per_day=None))})
        out, _ = self.score(probe(text, [flag]), [allowed])
        self.assertEqual(out, ["resolved"])                                        # a value that is not forbidden is allowed, not required
        val = {"name": "metformin", "field": "strength", "surface": "500 mg", "kind": "value", "value": [500, "mg"]}
        wrong = _stmt(text, "Metformin", {"strength": _fv("strength", "500 mg", 10, ((50,), "mg"))})
        self.assertEqual(self.score(probe(text, [val]), [wrong])[0], ["wrong_value"])

    def test_absent_kind(self):
        text = "Stopped metformin two weeks ago"
        absent = {"name": "metformin", "field": "duration", "surface": "two weeks ago", "kind": "absent"}
        bad = _stmt(text, "metformin", {"duration": _fv("duration", "two weeks", 17, Duration(2, "week"))})
        self.assertEqual(self.score(probe(text, [absent]), [bad])[0], ["wrong_value"])
        good = _stmt(text, "metformin", flags=["unparsed_residual:two,weeks,ago"])
        self.assertEqual(self.score(probe(text, [absent]), [good])[0], ["flagged"])
        silent = _stmt(text, "metformin")
        self.assertEqual(self.score(probe(text, [absent]), [silent])[0], ["silent_drop"])

    def test_statement_counts_and_excluded(self):
        text = "Do not take amlodipine."
        pr = probe(text, [], statements=[])
        _, r = self.score(pr, [_stmt(text, "amlodipine", excluded="negated")])
        self.assertEqual((r["statements_missing"], r["statements_spurious"]), (0, 0))   # an excluded statement is not a prescribed medication
        _, r = self.score(pr, [_stmt(text, "amlodipine")])
        self.assertEqual(r["statements_spurious"], 1)
        _, r = self.score(probe("x", [], statements=["a"]), [])
        self.assertEqual(r["statements_missing"], 1)

    def test_accounting_ignores_function_words_and_trailing_punctuation(self):
        ok, missing = audit.accounted((0, 9), "Stop the amlodipine.", [_stmt("Stop the amlodipine.", "amlodipine", {"status": _fv("status", "Stop", 0, "stopped")})])
        self.assertTrue(ok)                                                               # "Stop" is a stated field, "the" is a function word
        self.assertEqual(missing, [])
        text = "Stop the amlodipine now."
        ok, missing = audit.accounted((0, len(text)), text, [_stmt(text, "amlodipine", {"status": _fv("status", "Stop", 0, "stopped")})])
        self.assertFalse(ok)
        self.assertEqual(missing, ["now."])                                              # an unclaimed word is reported with its original spelling


class AuditCorpus(unittest.TestCase):
    def test_corpus_is_well_formed(self):
        doc = audit.load()
        self.assertEqual((doc["audit_id"], doc["version"]), ("imr-extraction-audit", "1.0.0"))
        self.assertIn("SYNTHETIC", doc["label"])
        ids = [p["id"] for p in doc["probes"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 60)
        for p in doc["probes"]:
            for a in p["attributes"]:
                self.assertIn(a["kind"], ("value", "flag", "absent"))
                self.assertIn(a["surface"], p["text"], (p["id"], a))                 # every expectation points at words that are in the text
                if a["kind"] == "value":
                    self.assertIn("value", a)
            names = {a["name"] for a in p["attributes"] if a.get("name")}
            self.assertTrue(names <= set(p["statements"]) or not p["statements"], p["id"])
        cats = {p["category"] for p in doc["probes"]}
        for needed in ("dose_fraction", "strength_unitless", "duration_abbrev", "past_reference", "combination", "allergy", "negation", "meal_list"):
            self.assertIn(needed, cats)

    def test_run_is_deterministic_and_reports_the_acceptance_scope(self):
        a, b = audit.run(), audit.run()
        self.assertEqual(a, b)
        s = a["summary"]
        self.assertEqual(sum(s["outcomes"].values()), s["attributes"])
        self.assertIn("SYNTHETIC", s["label"])
        self.assertIn("THIS versioned corpus", audit.__doc__)                         # the guarantee is stated as corpus-scoped

    def test_silent_drop_rate_is_recomputable_from_per_attribute_rows(self):
        out = audit.run()
        s, rows = out["summary"], [a for r in out["results"] for a in r["attributes"]]
        self.assertEqual((s["probes"], s["attributes"]), (66, 160))                    # denominator of imr-extraction-audit 1.0.0
        self.assertEqual(len(rows), 160)
        silent = sum(1 for a in rows if a["outcome"] in ("silent_drop", "correct_partial_drop"))
        self.assertEqual(silent, s["silent_drops"])
        self.assertAlmostEqual(silent / len(rows), s["silent_drop_rate"])
        for a in rows:                                                                 # a silent drop always leaves words of the input unaccounted for
            if a["outcome"] in ("silent_drop", "correct_partial_drop"):
                self.assertTrue(a["unaccounted_words"], a)
        self.assertEqual(sum(f["silent_drops"] for f in s["by_field"].values()), silent)


if __name__ == "__main__":
    unittest.main()

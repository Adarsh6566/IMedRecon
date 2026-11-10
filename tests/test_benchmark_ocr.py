"""OCR comparison harness: committed artifacts are intact, coordinate mapping through pre-processing is exact, and the critical-token scoring does what it says. No OCR engine is needed."""
import hashlib
import json
import os
import tempfile
import unittest
import zipfile

from imedrecon.ingest.contract import RecognizedSource, TextUnit, Token, box

from imrbench import ocr_compare as oc, ocr_stress as st
from imrbench.candidates.common import prepare, source_from_lines

try:
    import PIL.Image  # noqa: F401
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False


class CommittedArtifacts(unittest.TestCase):
    def test_the_committed_images_are_the_i1_renders_bit_for_bit(self):
        manifest = oc.load_baseline_manifest()
        with zipfile.ZipFile(oc.IMAGES_ZIP) as z:
            names = set(z.namelist())
            for it in manifest["plan"]["images"]:
                r = manifest["renders"][it["id"]]
                self.assertIn(r["file"], names)
                self.assertEqual(hashlib.sha256(z.read(r["file"])).hexdigest(), r["sha256"], it["id"])
        self.assertEqual(len(names), 196)

    def test_the_stress_set_is_intact_and_its_gold_is_consistent(self):
        with tempfile.TemporaryDirectory() as d:
            manifest = st.unpack(st.STRESS_ZIP, d)
        self.assertEqual(len(manifest["cases"]), 12)
        for c in manifest["cases"]:
            for page in c["pages"]:
                W, H = page["size"]
                for ln in page["lines"]:
                    x, y, w, h = ln["bbox"]
                    self.assertTrue(0 <= x and 0 <= y and x + w <= W + 2 and y + h <= H + 2, (c["id"], ln["bbox"], page["size"]))
                    self.assertEqual(ln["critical"], st.critical_tokens(ln["text"]) if c["kind"] != "table" else ln["critical"])
        self.assertTrue(any(c["kind"] == "pdf" and len(c["pages"]) == 3 for c in manifest["cases"]))
        self.assertTrue(any(c["kind"] == "table" for c in manifest["cases"]))


class CoordinateMapping(unittest.TestCase):
    @unittest.skipUnless(HAVE_PIL, "Pillow needed")
    def test_an_upscaled_copy_maps_boxes_back_to_the_original_pixel_grid(self):
        from PIL import Image, ImageDraw
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "page.png")
            img = Image.new("RGB", (400, 120), (255, 255, 255))
            ImageDraw.Draw(img).rectangle([40, 30, 139, 69], fill=(0, 0, 0))                  # a 100x40 block at (40, 30)
            img.save(path)
            for scale in (1.0, 1.5, 2.0, 3.0):
                p = prepare(path, scale)
                self.addCleanup(p.close)
                self.assertEqual(p.size_prepared, (round(400 * scale), round(120 * scale)))
                with Image.open(p.path) as big:
                    px = big.convert("L").load()
                    xs = [x for x in range(big.width) for y in range(big.height) if px[x, y] < 128]
                    ys = [y for x in range(big.width) for y in range(big.height) if px[x, y] < 128]
                x, y, w, h = p.to_original(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
                self.assertAlmostEqual(x, 40, delta=1.5)
                self.assertAlmostEqual(y, 30, delta=1.5)
                self.assertAlmostEqual(w, 100, delta=2.5)
                self.assertAlmostEqual(h, 40, delta=2.5)

    def test_mapped_boxes_never_leave_the_page_and_are_at_least_one_pixel(self):
        class P:
            pass
        from imedrecon.ingest.adapters.ocr_prep import Prepared
        p = Prepared("x", (100, 50), (200, 100), 2.0, 0.0, (200, 100))
        x, y, w, h = p.to_original(190, 90, 40, 40)                      # partly outside the prepared page
        self.assertLessEqual(x + w, 100)
        self.assertLessEqual(y + h, 50)
        self.assertGreaterEqual(w, 1)
        self.assertGreaterEqual(h, 1)

    @unittest.skipUnless(HAVE_PIL, "Pillow needed")
    def test_source_from_lines_keeps_words_boxes_and_confidences(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.png")
            open(path, "wb").close()
            rs = source_from_lines("e", "v1", path, "S1", [{"words": [("Tab", (10, 5, 30, 12), 0.9), ("Metformin", (45, 5, 80, 12), None)], "conf": None}], page=2)
        u = rs.units[0]
        self.assertEqual(u.text, "Tab Metformin")
        self.assertEqual([(t.start, t.end, t.confidence, t.locator.page, t.locator.bbox) for t in u.tokens], [(0, 3, 0.9, 2, [10, 5, 30, 12]), (4, 13, None, 2, [45, 5, 80, 12])])


def fake_source(case, edit=None, conf=0.95, drop=None):
    """A RecognizedSource built from the gold lines of a stress case, optionally with one text edit per line (edit(text) -> text) or a dropped line."""
    units = []
    for page in case["pages"]:
        for i, ln in enumerate(page["lines"]):
            if drop and (page["page"], i) in drop:
                continue
            text = edit(ln["text"]) if edit else ln["text"]
            x, y, w, h = ln["bbox"]
            pos, toks, out = 0, [], ""
            words = text.split()
            for k, wd in enumerate(words):
                if out:
                    out += " "
                    pos += 1
                toks.append(Token(pos, pos + len(wd), box(page["page"], x + w * k / len(words), y, w / len(words), h), conf))
                out += wd
                pos += len(wd)
            units.append(TextUnit("u%d" % len(units), len(units), out, toks, None, None, None, {}))
    return RecognizedSource(case["id"], "document", "p", "h", "fake", None, units, False, {})


class CriticalTokenScoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            cls.manifest = st.unpack(st.STRESS_ZIP, d)
        cls.case = next(c for c in cls.manifest["cases"] if c["id"] == "S01-clean-30px")

    def test_a_perfect_read_scores_everything_exact(self):
        r = st.score_case(self.case, fake_source(self.case), False)
        self.assertEqual(r["cer"], 0.0)
        for k, v in r["classes"].items():
            self.assertEqual(v.get("wrong", 0) + v.get("missing", 0), 0, k)
        self.assertEqual(r["confidently_wrong"], [])

    def test_a_substituted_strength_is_wrong_and_confidently_wrong_when_the_engine_is_sure(self):
        r = st.score_case(self.case, fake_source(self.case, edit=lambda t: t.replace("500 mg", "50 mg").replace("850 mg", "85 mg"), conf=0.97), False)
        self.assertGreaterEqual(r["classes"]["strength"]["wrong"], 1)
        self.assertTrue(any(x["class"] == "strength" for x in r["confidently_wrong"]))

    def test_the_same_error_with_low_confidence_is_flagged_not_confidently_wrong(self):
        r = st.score_case(self.case, fake_source(self.case, edit=lambda t: t.replace("500 mg", "50 mg"), conf=0.4), False)
        self.assertGreaterEqual(r["classes"]["strength"]["wrong"], 1)
        self.assertEqual(r["confidently_wrong"], [])
        self.assertGreaterEqual(r["classes"]["strength"].get("flagged_by_confidence", 0), 1)

    def test_a_dropped_line_is_missing_not_wrong(self):
        r = st.score_case(self.case, fake_source(self.case, drop={(1, 0)}), False)
        self.assertGreaterEqual(r["classes"]["frequency"]["missing"], 1)
        self.assertEqual(r["classes"]["frequency"].get("wrong", 0), 0)

    def test_a_dropped_token_with_no_confidence_at_all_counts_as_unflagged(self):
        r = st.score_case(self.case, fake_source(self.case, edit=lambda t: t.replace(" 1-0-1", ""), conf=None), False)
        self.assertGreaterEqual(r["classes"]["frequency"].get("silent_wrong_or_missing", 0), 1)

    def test_critical_token_extraction(self):
        c = st.critical_tokens("Syp Paracetamol 250 mg/5 ml 5 ml TDS x 3 days")
        self.assertEqual(c, {"strength": "250 mg/5 ml", "quantity": "5 ml", "frequency": "TDS", "duration": "x 3 days", "name": "Paracetamol"})
        self.assertEqual(st.critical_tokens("Tab Amlodipine 10 mg 1/2 tab OD x 15 days")["quantity"], "1/2 tab")
        self.assertEqual(st.critical_tokens("Tab Metformin 500 mg 1 tab 1-0-1 after food x 30 days")["frequency"], "1-0-1")


class ConfidenceAndLocatorMetrics(unittest.TestCase):
    def test_locator_quality_is_one_when_the_boxes_are_the_gold_boxes_and_zero_when_shifted(self):
        manifest = oc.load_baseline_manifest()
        plan = dict(manifest["plan"])
        it = plan["images"][0]
        plan["images"] = [it]
        boxes = manifest["renders"][it["id"]]["boxes"]
        units, k = [], 0
        for ln, b in zip(it["lines"], boxes):
            x, y, w, h = b["bbox"]
            units.append(TextUnit("u%d" % k, k, "word", [Token(0, 4, box(1, x, y, w, h), 0.9)], None, None, None, {}))
            k += 1
        good = RecognizedSource(it["source_id"], "document", "p", "h", "fake", None, units, False, {})
        lq = oc.locator_quality(plan, manifest, {it["id"]: good})
        self.assertGreater(lq["mean_iou_of_line_union"], 0.95)
        shifted = RecognizedSource(it["source_id"], "document", "p", "h", "fake", None, [TextUnit(u.unit_id, u.index, u.text, [Token(t.start, t.end, box(1, t.locator.bbox[0] + 5000, t.locator.bbox[1], 10, 10), 0.9) for t in u.tokens], None, None, None, {}) for u in units], False, {})
        lq2 = oc.locator_quality(plan, manifest, {it["id"]: shifted})
        self.assertEqual(lq2["lines_with_a_located_word"], 0)
        self.assertEqual(lq2["share_words_outside_every_gold_line"], 1.0)


if __name__ == "__main__":
    unittest.main()

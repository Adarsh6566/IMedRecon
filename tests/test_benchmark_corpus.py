"""imrbench corpus: seed determinism, ground-truth integrity, honest accounting of what is and is not rendered, geometry of degradations, audio DSP, and the synthetic label."""
import array
import copy
import json
import math
import os
import shutil
import sys
import tempfile
import unittest

import e1_common as C

if C.ROOT not in sys.path:
    sys.path.insert(0, C.ROOT)

from imedrecon.pilot.generate import generate_pilot  # noqa: E402
from imrbench import SYNTHETIC_LABEL, corpus, evaluate as E, render_audio as RA, render_image as RI  # noqa: E402
from imrbench.__main__ import COMMITTED_PLAN  # noqa: E402
from imrbench.profiles import AUDIO_PROFILES, IMAGE_PROFILES  # noqa: E402
from imrbench.report import tables  # noqa: E402

try:
    FONTS_OK = all(RI.font_hash(f) for f in ("arial.ttf", "cour.ttf", "times.ttf"))
except Exception:
    FONTS_OK = False


def sapi_ok():
    if os.name != "nt":
        return False
    from imedrecon.ingest.adapters.windows_ocr import windows_ocr_available
    return windows_ocr_available()


class PlanDeterminism(unittest.TestCase):
    def test_same_seed_same_plan_different_seed_different_plan(self):
        a, b = corpus.plan(0, 6), corpus.plan(0, 6)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(a["gold_hash"], b["gold_hash"])
        self.assertNotEqual(a["gold_hash"], corpus.plan(1, 6)["gold_hash"])

    def test_committed_plan_matches_the_generator(self):
        if not os.path.exists(COMMITTED_PLAN):
            self.skipTest("plan not committed yet")
        with open(COMMITTED_PLAN, encoding="utf-8") as fh:
            committed = json.load(fh)
        fresh = corpus.plan(committed["seed"], committed["n_patients"])
        self.assertEqual(committed["gold_hash"], fresh["gold_hash"])                    # drift in the pilot generator or the plan would show here
        self.assertEqual(json.dumps(committed, sort_keys=True), json.dumps(fresh, sort_keys=True))

    def test_plan_carries_the_synthetic_label_and_versions(self):
        p = corpus.plan(0, 3)
        self.assertEqual(p["label"], SYNTHETIC_LABEL)
        self.assertIn("SYNTHETIC", p["label"])
        self.assertEqual((p["corpus_id"], p["corpus_version"]), ("imr-mm-bench", "1.0.0"))


class GroundTruthIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = corpus.plan(0, 8)

    def test_gold_equals_the_pilot_mentions(self):
        self.assertEqual(corpus.verify_gold(self.plan), [])
        ds = generate_pilot(0, 8)
        men = {m.mention_id: m for p in ds.patients for m in p.mentions}
        n = 0
        for kind in ("images", "audios"):
            for it in self.plan[kind]:
                for ln in it["lines"]:
                    if ln["role"] != "gold":
                        continue
                    m = men[ln["mention_id"]]
                    self.assertEqual(ln["text"], m.rendered_text)                         # the CLEAN text, never the corrupted one
                    self.assertEqual(ln["intended_text"], m.intended_text)
                    self.assertEqual(set(ln["fields"]), {f for f in m.evidence})
                    n += 1
        self.assertGreater(n, 40)

    def test_tampering_is_detected(self):
        bad = copy.deepcopy(self.plan)
        ln = next(l for l in bad["images"][0]["lines"] if l["role"] == "gold")
        ln["text"] = ln["text"].replace("mg", "mcg") if "mg" in ln["text"] else ln["text"] + " x"
        self.assertTrue(corpus.verify_gold(bad))
        bad2 = copy.deepcopy(self.plan)
        gl = next(l for l in bad2["audios"][0]["lines"] if l["role"] == "gold")
        gl["fields"]["strength"] = [["metformin", 999.0, "mg"]]
        self.assertTrue(corpus.verify_gold(bad2))
        bad3 = copy.deepcopy(self.plan)
        bad3["seed"] = 5
        self.assertTrue(corpus.verify_gold(bad3))                                       # a different seed is a different pilot dataset

    def test_everything_not_rendered_is_accounted_for(self):
        t, x = self.plan["totals"], self.plan["not_rendered"]
        self.assertEqual(t["mentions"], t["rx_printed_lines"] + t["dictation_en_lines"] + x["rx_handwritten_lines"] + x["dictation_non_english_lines"] + x["history_lines"])
        for it in self.plan["images"]:
            self.assertTrue(it["source_id"].endswith("-RX"))
        ds = generate_pilot(0, 8)
        src = {s.source_id: s for p in ds.patients for s in p.sources}
        for it in self.plan["audios"]:
            self.assertEqual(src[it["source_id"]].source_type.value, "dictation")
        langs = {m.meta.language for p in ds.patients for m in p.mentions if m.source_id in {i["source_id"] for i in self.plan["audios"]}}
        self.assertEqual(langs, {"en"})                                                    # only English dictations are rendered; the rest is counted, not hidden

    def test_every_item_has_every_profile(self):
        ip, ap = set(self.plan["image_profiles"]), set(self.plan["audio_profiles"])
        self.assertEqual(ip, set(IMAGE_PROFILES))
        self.assertEqual(ap, set(AUDIO_PROFILES))
        by = {}
        for it in self.plan["images"]:
            by.setdefault(it["source_id"], set()).add(it["profile"])
        self.assertTrue(all(v == ip for v in by.values()))

    def test_system_input_does_not_depend_on_gold_events_pairs_or_ids(self):
        ds = generate_pilot(0, 4)
        p = ds.patients[1]
        a = [E.dump(rs) if rs.modality != "history" else {"rows": [u.text for u in rs.units]} for enc in E.build_inputs(E.system_view(p, "rendered_text"), "rendered_text", {}) for rs in enc.sources]
        q = copy.deepcopy(p)
        q.events, q.pairs = [], []
        for m in q.mentions:                      # identifiers and gold links must not matter either
            m.event_id = ""
        b = [E.dump(rs) if rs.modality != "history" else {"rows": [u.text for u in rs.units]} for enc in E.build_inputs(E.system_view(q, "rendered_text"), "rendered_text", {}) for rs in enc.sources]
        self.assertEqual(a, b)
        for enc in E.build_inputs(E.system_view(p, "rendered_text"), "rendered_text", {}):
            for rs in enc.sources:
                blob = json.dumps(E.dump(rs)) if rs.modality != "history" else " ".join(u.text for u in rs.units)
                for ev in p.events:
                    self.assertNotIn(ev.event_id, blob)
                    self.assertNotIn(ev.lineage_id, blob)


@unittest.skipUnless(FONTS_OK, "required fonts not available")
class ImageRendering(unittest.TestCase):
    def test_parameters_are_keyed_not_ordered(self):
        a = RI.draw_params(0, "S-P001-1-RX", "P2")
        self.assertEqual(a, RI.draw_params(0, "S-P001-1-RX", "P2"))
        self.assertNotEqual(RI.draw_params(0, "S-P001-1-RX", "P2")["rotate_deg"], RI.draw_params(1, "S-P001-1-RX", "P2")["rotate_deg"])   # the seed matters
        self.assertEqual(RI.draw_params(0, "S-P001-1-RX", "P0")["rotate_deg"], 0.0)
        self.assertLessEqual(abs(RI.draw_params(0, "S-P001-1-RX", "P3")["rotate_deg"]), IMAGE_PROFILES["P3"]["rotate_deg"])
        self.assertEqual(RI.draw_params(0, "S-P001-1-RX", "P1")["font"], RI.draw_params(0, "S-P001-1-RX", "P3")["font"])   # same source, same font across profiles

    def test_rotated_gold_box_matches_the_pixels(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (400, 240), "white")
        ImageDraw.Draw(img).rectangle([60, 80, 60 + 220, 80 + 30], fill="black")
        for ang in (0.0, 2.0, -3.5, 5.0):
            aabb, poly, size = RI.rotate_box([60, 80, 221, 31], (400, 240), ang)
            rot = img.rotate(ang, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255)).convert("L")
            self.assertLessEqual(abs(rot.size[0] - size[0]), 1)
            self.assertLessEqual(abs(rot.size[1] - size[1]), 1)
            dark = rot.point(lambda v: 255 if v < 128 else 0).getbbox()
            self.assertIsNotNone(dark)
            x0, y0, x1, y1 = dark
            self.assertLessEqual(abs(aabb[0] - x0), 3, ang)
            self.assertLessEqual(abs(aabb[1] - y0), 3, ang)
            self.assertLessEqual(abs(aabb[0] + aabb[2] - x1), 3, ang)
            self.assertLessEqual(abs(aabb[1] + aabb[3] - y1), 3, ang)

    def test_renders_are_reproducible_and_degradation_changes_pixels(self):
        d1, d2 = tempfile.mkdtemp(), tempfile.mkdtemp()
        try:
            m1 = corpus.build(d1, 0, 2, with_audio=False)
            m2 = corpus.build(d2, 0, 2, with_audio=False)
            self.assertEqual(m1["plan"]["gold_hash"], m2["plan"]["gold_hash"])
            self.assertEqual({k: v["sha256"] for k, v in m1["renders"].items()}, {k: v["sha256"] for k, v in m2["renders"].items()})
            self.assertEqual(m1["render_hash"], m2["render_hash"])
            src = m1["plan"]["images"][0]["source_id"]
            by_profile = {k.rsplit("-", 1)[1]: v["sha256"] for k, v in m1["renders"].items() if k.startswith("IMG-" + src)}
            self.assertEqual(len(set(by_profile.values())), len(by_profile))             # every profile produces different pixels
            self.assertIn("arial.ttf", m1["environment"]["fonts"])
            with open(os.path.join(d1, "manifest.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["plan"]["label"], SYNTHETIC_LABEL)
            # the boxes of a clean render are the unrotated text boxes; heavy rotation moves them
            r0 = m1["renders"]["IMG-%s-P0" % src]["boxes"]
            self.assertTrue(all(b["polygon"] is None and b["bbox"] == b["bbox_clean"] for b in r0))
        finally:
            shutil.rmtree(d1, ignore_errors=True)
            shutil.rmtree(d2, ignore_errors=True)


class AudioDsp(unittest.TestCase):
    def tone(self, seconds=1.0, amp=8000, hz=300):
        n = int(seconds * RA.RATE)
        return array.array("h", [int(amp * math.sin(2 * math.pi * hz * i / RA.RATE)) for i in range(n)])

    def test_compose_gives_exact_line_spans(self):
        a, b = self.tone(0.5), self.tone(0.25)
        samples, spans = RA.compose([a, b])
        self.assertEqual(len(spans), 2)
        self.assertAlmostEqual(spans[0][0], 0.5, places=3)                             # lead
        self.assertAlmostEqual(spans[0][1] - spans[0][0], 0.5, places=2)
        self.assertAlmostEqual(spans[1][0] - spans[0][1], 1.0, places=2)               # gap
        self.assertAlmostEqual(spans[1][1] - spans[1][0], 0.25, places=2)
        self.assertAlmostEqual(len(samples) / RA.RATE, 0.5 + 0.5 + 1.0 + 0.25 + 0.5, places=2)
        t0, t1 = spans[0]
        seg = samples[int(t0 * RA.RATE):int(t1 * RA.RATE)]
        self.assertEqual(list(seg[:100]), list(a[:100]))                              # the speech sits exactly where the span says

    def test_degradations_are_deterministic_and_keyed(self):
        x = self.tone(0.6)
        p = AUDIO_PROFILES["A2"]
        y1 = RA.degrade(x, p, 0, "S1", "A2")
        self.assertEqual(y1, RA.degrade(x, p, 0, "S1", "A2"))
        self.assertNotEqual(y1, RA.degrade(x, p, 0, "S2", "A2"))
        self.assertNotEqual(y1, RA.degrade(x, p, 1, "S1", "A2"))
        self.assertEqual(RA.degrade(x, AUDIO_PROFILES["A0"], 0, "S1", "A0"), x)         # the clean profile changes nothing
        self.assertEqual(len(y1), len(x))                                               # no time stretching: gold spans stay valid

    def test_noise_level_matches_the_requested_snr(self):
        x = self.tone(1.0)
        for snr in (20.0, 10.0):
            y = RA.add_noise(x, snr, 0, "S", "A")
            noise = [a - b for a, b in zip(y, x)]
            rms = lambda v: math.sqrt(sum(t * t for t in v) / len(v))
            measured = 20 * math.log10(rms(list(x)) / rms(noise))
            self.assertLess(abs(measured - snr), 1.0)

    def test_telephone_band_removes_low_and_high_content(self):
        low, high = self.tone(0.5, hz=60), self.tone(0.5, hz=6000)
        mid = self.tone(0.5, hz=1000)
        rms = lambda v: math.sqrt(sum(t * t for t in v) / len(v))
        self.assertLess(rms(RA.telephone(low)), 0.4 * rms(low))
        self.assertLess(rms(RA.telephone(high)), 0.4 * rms(high))
        self.assertGreater(rms(RA.telephone(mid)), 0.6 * rms(mid))

    def test_control_clips(self):
        s = RA.control_clip("silence", 1.0, 0, "c")
        self.assertEqual(set(s), {0})
        n1, n2 = RA.control_clip("noise", 1.0, 0, "c"), RA.control_clip("noise", 1.0, 0, "c")
        self.assertEqual(n1, n2)
        self.assertNotEqual(n1, RA.control_clip("noise", 1.0, 1, "c"))


@unittest.skipUnless(sapi_ok(), "Windows speech engine not available")
class AudioRendering(unittest.TestCase):
    def test_tts_corpus_is_reproducible(self):
        d1, d2 = tempfile.mkdtemp(), tempfile.mkdtemp()
        try:
            kw = dict(seed=0, n_patients=3, image_profiles=["P0"], audio_profiles=["A0", "A1"], with_images=False)
            m1, m2 = corpus.build(d1, **kw), corpus.build(d2, **kw)
            self.assertTrue(m1["plan"]["audios"])
            self.assertEqual({k: v["sha256"] for k, v in m1["renders"].items()}, {k: v["sha256"] for k, v in m2["renders"].items()})
            a = m1["plan"]["audios"][0]
            self.assertEqual(len(m1["renders"][a["id"]]["spans"]), len(a["lines"]))
        finally:
            shutil.rmtree(d1, ignore_errors=True)
            shutil.rmtree(d2, ignore_errors=True)


class ReportLabelling(unittest.TestCase):
    def test_every_report_starts_with_the_synthetic_label(self):
        res = {"corpus": {"id": "x", "version": "1", "seed": 0, "n_patients": 1, "gold_hash": "a" * 64, "render_hash": "b" * 64,
                          "totals": {"mentions": 1, "rx_printed_lines": 1, "dictation_en_lines": 0}, "images": 0, "audios": 0,
                          "not_rendered": {"rx_handwritten_lines": 0, "dictation_non_english_lines": 0, "dictation_non_english_sources": 0, "history_lines": 0}},
               "ocr": {}, "asr": {}, "asr_controls": {}}
        out = tables(res)
        self.assertTrue(out.lstrip().startswith("> **SYNTHETIC - not evidence of clinical or real-world performance**"))


if __name__ == "__main__":
    unittest.main()

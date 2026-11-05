"""Reader adapters: contract conformance with fakes, and the real components (Windows OCR, Ghostscript, faster-whisper) where they exist on this machine."""
import math
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

import e1_common as C  # noqa: F401
from imedrecon.ingest.adapters.dispatch import DocumentDispatcher
from imedrecon.ingest.adapters.ghostscript_pdf import GhostscriptPdfReader, ghostscript_available
from imedrecon.ingest.adapters.static import StaticDocumentReader, StaticTranscriber
from imedrecon.ingest.adapters.whisper_asr import WhisperTranscriber, whisper_available
from imedrecon.ingest.adapters.windows_ocr import WindowsOcrReader, windows_ocr_available
from imedrecon.ingest.contract import AdapterError, DocumentReader, RecognizedSource, SpeechTranscriber, file_sha256, locate_span, merge_locators, box, time_span
from imedrecon.ingest.demo import synthesize_speech, write_image, write_text_pdf
from imedrecon.schema import LocatorKind


def fake_whisper(words_per_segment, language="en", prob=0.98, avg_logprob=-0.2, fail=False):
    class Model:
        def transcribe(self, path, **kw):
            if fail:
                raise RuntimeError("decoder exploded")
            segs = []
            for (t0, words) in words_per_segment:
                ws = [SimpleNamespace(word=w, start=t0 + 0.4 * i, end=t0 + 0.4 * (i + 1), probability=p) for i, (w, p) in enumerate(words)]
                segs.append(SimpleNamespace(start=t0, end=t0 + 0.4 * len(ws), text="".join(w for w, _ in words), avg_logprob=avg_logprob, no_speech_prob=0.01, words=ws))
            return iter(segs), SimpleNamespace(language=language, language_probability=prob)
    return Model()


class Contract(unittest.TestCase):
    def test_adapters_satisfy_the_protocols(self):
        self.assertIsInstance(StaticDocumentReader({}), DocumentReader)
        self.assertIsInstance(StaticTranscriber({}), SpeechTranscriber)
        self.assertIsInstance(WindowsOcrReader(), DocumentReader)
        self.assertIsInstance(GhostscriptPdfReader(), DocumentReader)
        self.assertIsInstance(WhisperTranscriber(model_object=object()), SpeechTranscriber)
        self.assertIsInstance(DocumentDispatcher(), DocumentReader)

    def test_locator_helpers(self):
        a, b = box(1, 10, 20, 30, 10), box(1, 50, 18, 20, 14)
        m = merge_locators([a, b])
        self.assertEqual((m.page, m.bbox), (1, [10, 18, 60, 14]))
        s = merge_locators([time_span(1.0, 1.4), time_span(2.0, 2.5)])
        self.assertEqual((s.t_start, s.t_end), (1.0, 2.5))
        self.assertGreater(time_span(3.0, 3.0).t_end, 3.0)         # a span is never empty
        self.assertGreaterEqual(box(1, 5, 5, 0, 0).bbox[2], 1)

    def test_locate_span_uses_overlapping_tokens_and_the_weakest_confidence(self):
        src = StaticTranscriber({"x": [("alpha beta gamma", 0.9)]}).transcribe("x", "S")
        unit = src.units[0]
        unit.tokens[1].confidence = 0.5
        loc, conf, flag = locate_span(unit, 6, 10)              # "beta"
        self.assertEqual((loc.kind, conf, flag), (LocatorKind.SPAN, 0.5, None))
        loc, conf, flag = locate_span(unit, 100, 120)           # outside every token: the unit as a whole, flagged
        self.assertEqual(flag, "unit_level_locator")


class WhisperAdapter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.wav")
        with open(self.path, "wb") as fh:
            fh.write(b"RIFFfakewave")

    def tearDown(self):
        self.tmp.cleanup()

    def test_words_become_tokens_with_times_and_probabilities(self):
        model = fake_whisper([(0.0, [(" Start", 0.9), (" tablet", 0.8), (" metformin", 0.4), (" 500", 0.95), (" mg", 0.6)])])
        src = WhisperTranscriber(model_object=model).transcribe(self.path, "S1")
        (u,) = src.units
        self.assertEqual(u.text, "Start tablet metformin 500 mg")
        self.assertEqual([u.text[t.start:t.end] for t in u.tokens], ["Start", "tablet", "metformin", "500", "mg"])
        self.assertEqual([t.confidence for t in u.tokens], [0.9, 0.8, 0.4, 0.95, 0.6])
        self.assertEqual((u.tokens[2].locator.kind, u.tokens[2].locator.t_start, u.tokens[2].locator.t_end), (LocatorKind.SPAN, 0.8, 1.2))
        self.assertAlmostEqual(u.confidence, math.exp(-0.2))
        self.assertEqual((u.language, u.language_probability), ("en", 0.98))
        self.assertEqual((src.modality, src.sha256, src.engine), ("speech", file_sha256(self.path), "faster-whisper"))

    def test_punctuation_stays_in_the_text_but_outside_the_word_span(self):
        model = fake_whisper([(0.0, [(" Stop", 0.9), (" amlodipine.", 0.8)])])
        (u,) = WhisperTranscriber(model_object=model).transcribe(self.path, "S1").units
        self.assertEqual(u.text, "Stop amlodipine.")
        self.assertEqual(u.text[u.tokens[1].start:u.tokens[1].end], "amlodipine.")

    def test_a_segment_without_word_times_keeps_whole_segment_evidence_and_says_so(self):
        class M:
            def transcribe(self, path, **kw):
                return iter([SimpleNamespace(start=1.0, end=3.0, text=" Stop amlodipine.", avg_logprob=-0.3, no_speech_prob=0.0, words=None)]), SimpleNamespace(language="en", language_probability=1.0)
        src = WhisperTranscriber(model_object=M()).transcribe(self.path, "S1")
        (u,) = src.units
        self.assertEqual((u.tokens[0].locator.t_start, u.tokens[0].locator.t_end, u.tokens[0].confidence), (1.0, 3.0, None))
        self.assertTrue(src.notes)

    def test_failures_are_errors_not_empty_results(self):
        with self.assertRaises(AdapterError):
            WhisperTranscriber(model_object=fake_whisper([], fail=True)).transcribe(self.path, "S1")
        with self.assertRaises(AdapterError):
            WhisperTranscriber(model="no-such-model-xyz").transcribe(self.path, "S1")


@unittest.skipUnless(ghostscript_available(), "Ghostscript not available")
class GhostscriptReader(unittest.TestCase):
    def test_text_layer_lines_words_and_boxes(self):
        lines = ["Tab. Metformin 500 mg BD after food x 14 days", "STOP Tab Glimepiride 2 mg"]
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "t.pdf")
            write_text_pdf(pdf, lines)
            src = GhostscriptPdfReader().read(pdf, "S1")
        self.assertEqual([u.text.strip() for u in src.units], lines)
        self.assertTrue(all(u.extras["exact"] for u in src.units))
        self.assertEqual(src.page_units, {1: "pt"})
        u = src.units[0]
        words = [u.text[t.start:t.end] for t in u.tokens]
        self.assertEqual(words, lines[0].split())
        xs = [t.locator.bbox[0] for t in u.tokens]
        self.assertEqual(xs, sorted(xs))
        self.assertTrue(all(t.locator.page == 1 and t.locator.bbox[2] >= 1 and t.locator.bbox[3] >= 1 for t in u.tokens))
        self.assertGreater(src.units[1].tokens[0].locator.bbox[1], u.tokens[0].locator.bbox[1])       # second line lower on the page

    def test_a_page_without_text_goes_to_the_image_reader_and_keeps_its_page_number(self):
        from PIL import Image
        seen = {}

        class FakeImage:
            name = "fake-image-reader"

            def read(self, path, source_id):
                seen["called"] = (os.path.basename(path), source_id)
                return StaticDocumentReader({path: [["Tab Ramipril 5 mg OD"]]}).read(path, source_id)
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            Image.new("RGB", (300, 200), "white").save(pdf)
            src = GhostscriptPdfReader(image_reader=FakeImage(), dpi=72).read(pdf, "S9")
        self.assertEqual(seen["called"][0], "page1.png")
        self.assertEqual([u.text for u in src.units], ["Tab Ramipril 5 mg OD"])
        self.assertFalse(src.units[0].extras["exact"])
        self.assertTrue(all(t.locator.page == 1 for t in src.units[0].tokens))
        self.assertIn("px@72dpi", src.page_units.values())
        self.assertTrue(any("no text layer" in n for n in src.notes))

    def test_without_an_image_reader_an_empty_page_is_reported_not_invented(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "scan.pdf")
            Image.new("RGB", (300, 200), "white").save(pdf)
            src = GhostscriptPdfReader().read(pdf, "S9")
        self.assertEqual(src.units, [])
        self.assertTrue(src.notes)

    def test_a_missing_or_broken_pdf_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.pdf")
            with open(bad, "wb") as fh:
                fh.write(b"this is not a pdf")
            with self.assertRaises(AdapterError):
                GhostscriptPdfReader().read(bad, "S1")


class Dispatcher(unittest.TestCase):
    def test_routing_and_refusals(self):
        img = StaticDocumentReader({"a.png": [["Tab X 5 mg"]]})
        pdf = StaticDocumentReader({"a.pdf": [["Tab Y 5 mg"]]})
        d = DocumentDispatcher(img, pdf)
        self.assertEqual(d.read("a.png", "S").units[0].text, "Tab X 5 mg")
        self.assertEqual(d.read("a.pdf", "S").units[0].text, "Tab Y 5 mg")
        with self.assertRaises(AdapterError):
            d.read("a.docx", "S")
        with self.assertRaises(AdapterError):
            DocumentDispatcher(None, pdf).read("a.png", "S")


@unittest.skipUnless(windows_ocr_available(), "Windows OCR not available")
class WindowsOcr(unittest.TestCase):
    def test_reads_a_rendered_prescription_with_word_boxes(self):
        lines = ["Tab. Metformin 500 mg 1 tab BD after food x 14 days", "Cap. Amoxicillin 250 mg TDS x 5 days", "STOP Tab Glimepiride 2 mg"]
        with tempfile.TemporaryDirectory() as tmp:
            png = os.path.join(tmp, "rx.png")
            write_image(png, lines)
            src = WindowsOcrReader().read(png, "S1")
        self.assertEqual([u.text for u in src.units], lines)
        self.assertEqual(src.engine, "windows-media-ocr")
        u = src.units[0]
        self.assertEqual([u.text[t.start:t.end] for t in u.tokens], lines[0].split(" "))
        self.assertTrue(all(t.confidence is None for t in u.tokens))          # the engine reports none: never treated as high confidence
        self.assertTrue(all(t.locator.kind == LocatorKind.BOX and t.locator.page == 1 for t in u.tokens))
        self.assertLess(src.units[0].tokens[0].locator.bbox[1], src.units[2].tokens[0].locator.bbox[1])

    def test_a_missing_file_is_an_error(self):
        with self.assertRaises(AdapterError):
            WindowsOcrReader().read(os.path.join(tempfile.gettempdir(), "no-such-image-xyz.png"), "S1")


def _tts_ok():
    if sys.platform != "win32":
        return False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            synthesize_speech(os.path.join(tmp, "t.wav"), "test")
        return True
    except Exception:
        return False


@unittest.skipUnless(whisper_available("small") and _tts_ok(), "faster-whisper model 'small' (cached) or Windows speech synthesis not available")
class RealWhisper(unittest.TestCase):
    def test_transcribes_synthetic_speech_with_word_times_and_confidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = os.path.join(tmp, "d.wav")
            synthesize_speech(wav, "Start tablet metformin 500 milligram twice a day after food. Stop amlodipine.")
            src = WhisperTranscriber(model="small").transcribe(wav, "S1")
        text = " ".join(u.text for u in src.units).lower()
        for word in ("metformin", "500", "twice a day", "stop"):
            self.assertIn(word, text)
        u = src.units[0]
        self.assertEqual(u.language, "en")
        self.assertTrue(all(t.confidence is not None and 0.0 <= t.confidence <= 1.0 for t in u.tokens))
        self.assertEqual(u.tokens[0].locator.kind, LocatorKind.SPAN)
        times = [t.locator.t_start for t in u.tokens]
        self.assertEqual(times, sorted(times))


if __name__ == "__main__":
    unittest.main()

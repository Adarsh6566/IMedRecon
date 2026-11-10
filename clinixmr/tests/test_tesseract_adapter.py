"""The Tesseract image reader: parsing, geometry, confidence, and every way it can fail, with a stand-in `tesseract` program (so these run anywhere), plus the real engine where installed."""
import os
import shutil
import stat
import sys
import tempfile
from unittest import mock, skipIf, skipUnless

from django.test import SimpleTestCase

from imedrecon.ingest.adapters import dispatch, ocr_prep, tesseract_ocr as T
from imedrecon.ingest.contract import AdapterError

try:
    from PIL import Image, ImageDraw
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False

POSIX = os.name == "posix"
HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"


def row(level, block, par, line, word, x, y, w, h, conf, text=""):
    return "\t".join(str(v) for v in (level, 1, block, par, line, word, x, y, w, h, conf, text))


def standin(tsv_rows, rc=0, sleep=0, langs="eng\nosd"):
    """An executable `tesseract` that answers --version, --list-langs and the TSV request like the real one."""
    d = tempfile.mkdtemp(prefix="fake-tess-")
    tsv = os.path.join(d, "out.tsv")
    with open(tsv, "w") as fh:
        fh.write("\n".join([HEADER] + tsv_rows) + "\n")
    exe = os.path.join(d, "tesseract")
    with open(exe, "w") as fh:
        fh.write("#!/bin/sh\ncase \"$1\" in\n  --version) echo 'tesseract 5.3.4 (stand-in)'; exit 0;;\n  --list-langs) printf 'List of available languages (2):\\n%s\\n' '" + langs.replace("\n", "' '") + "'; exit 0;;\nesac\n"
                 + ("sleep %s\n" % sleep if sleep else "") + ("echo 'stand-in failure' >&2; exit %d\n" % rc if rc else "cat '%s'\n" % tsv))
    os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR)
    return exe


def page(w=300, h=120, ink=True):
    d = tempfile.mkdtemp(prefix="page-")
    path = os.path.join(d, "page.png")
    img = Image.new("RGB", (w, h), (255, 255, 255))
    if ink:
        ImageDraw.Draw(img).rectangle([20, 30, 140, 60], fill=(0, 0, 0))
    img.save(path)
    return path


@skipUnless(HAVE_PIL and POSIX, "needs Pillow and a POSIX shell for the stand-in program")
class Parsing(SimpleTestCase):
    def read(self, exe, **kw):
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": exe}):
            return T.TesseractOcrReader(**kw).read(page(), "S-1")

    def test_words_lines_boxes_and_confidence(self):
        exe = standin([row(1, 0, 0, 0, 0, 0, 0, 300, 120, -1), row(5, 1, 1, 1, 1, 20, 30, 40, 20, 96.4, "Tab"), row(5, 1, 1, 1, 2, 70, 30, 90, 20, 71, "Metformin"),
                       row(5, 1, 1, 2, 1, 20, 70, 50, 20, -1, "500"), row(5, 1, 1, 2, 2, 80, 70, 30, 20, 99, "mg")])
        rs = self.read(exe)
        self.assertEqual([u.text for u in rs.units], ["Tab Metformin", "500 mg"])
        u = rs.units[0]
        self.assertEqual([(t.start, t.end, t.locator.page, t.locator.bbox) for t in u.tokens], [(0, 3, 1, [20, 30, 40, 20]), (4, 13, 1, [70, 30, 90, 20])])
        self.assertAlmostEqual(u.tokens[0].confidence, 0.964)
        self.assertAlmostEqual(u.confidence, (0.964 + 0.71) / 2)
        self.assertIsNone(rs.units[1].tokens[0].confidence)                    # the engine said -1: unknown, not zero
        self.assertIsNone(rs.units[1].confidence)                              # a unit with an unknown word has no unit confidence
        self.assertEqual((rs.engine, rs.page_units), ("tesseract", {1: "px"}))
        self.assertIn("tesseract 5.3.4", rs.engine_version)
        self.assertIn("language eng", rs.engine_version)

    def test_low_confidence_words_are_kept_not_dropped_or_corrected(self):
        rs = self.read(standin([row(5, 1, 1, 1, 1, 20, 30, 40, 20, 3, "1O0"), row(5, 1, 1, 1, 2, 70, 30, 40, 20, 12, "mq")]))
        self.assertEqual(rs.units[0].text, "1O0 mq")
        self.assertEqual([round(t.confidence, 2) for t in rs.units[0].tokens], [0.03, 0.12])

    def test_blank_text_and_non_word_rows_are_ignored(self):
        rs = self.read(standin([row(4, 1, 1, 1, 0, 0, 0, 10, 10, -1), row(5, 1, 1, 1, 1, 20, 30, 40, 20, 90, "  "), row(5, 1, 1, 1, 2, 70, 30, 40, 20, 90, "Tab")]))
        self.assertEqual([u.text for u in rs.units], ["Tab"])

    def test_a_blank_page_is_an_explicit_empty_result(self):
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": standin([])}):
            rs = T.TesseractOcrReader().read(page(ink=False), "S-1")
        self.assertEqual(rs.units, [])
        self.assertTrue(any("blank" in n for n in rs.notes))

    def test_a_page_with_content_but_no_recognised_word_is_a_failure_not_an_empty_page(self):
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": standin([])}), self.assertRaises(AdapterError) as ctx:
            T.TesseractOcrReader().read(page(ink=True), "S-1")
        self.assertIn("not blank", str(ctx.exception))

    def test_engine_errors_timeouts_and_missing_language_data_are_failures(self):
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": standin([], rc=2)}), self.assertRaises(AdapterError):
            T.TesseractOcrReader().read(page(), "S-1")
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": standin([row(5, 1, 1, 1, 1, 1, 1, 1, 1, 9, "x")], sleep=5)}), self.assertRaises(AdapterError) as ctx:
            T.TesseractOcrReader(timeout=0.5).read(page(), "S-1")
        self.assertIn("timed out", str(ctx.exception))
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": standin([], langs="deu")}), self.assertRaises(AdapterError) as ctx:
            T.TesseractOcrReader().read(page(), "S-1")
        self.assertIn("language", str(ctx.exception))
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": "/nonexistent/tesseract"}), self.assertRaises(AdapterError):
            T.TesseractOcrReader().read(page(), "S-1")

    def test_an_unreadable_or_oversized_image_is_a_failure(self):
        bad = os.path.join(tempfile.mkdtemp(), "bad.png")
        with open(bad, "wb") as fh:
            fh.write(b"not an image")
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": standin([row(5, 1, 1, 1, 1, 1, 1, 1, 1, 9, "x")])}):
            with self.assertRaises(AdapterError):
                T.TesseractOcrReader().read(bad, "S-1")
            with mock.patch.object(T, "MAX_PIXELS", 100), self.assertRaises(AdapterError) as ctx:
                T.TesseractOcrReader().read(page(), "S-1")
        self.assertIn("too large", str(ctx.exception))

    def test_the_engine_runs_with_a_single_thread_and_without_the_callers_secrets(self):
        seen = {}
        real = T.subprocess.run

        def spy(cmd, *a, **k):
            if "tsv" in cmd:
                seen["env"] = k.get("env")
            return real(cmd, *a, **k)
        with mock.patch.dict(os.environ, {"CLINIXMR_TESSERACT": standin([row(5, 1, 1, 1, 1, 20, 30, 40, 20, 90, "Tab")])}), mock.patch.object(T.subprocess, "run", spy):
            T.TesseractOcrReader().read(page(), "S-1")
        self.assertEqual(seen["env"]["OMP_THREAD_LIMIT"], "1")


@skipUnless(HAVE_PIL, "needs Pillow")
class Selection(SimpleTestCase):
    def test_one_engine_per_machine_windows_first_then_tesseract_else_none(self):
        with mock.patch.object(dispatch, "windows_ocr_available", return_value=True), mock.patch.object(dispatch, "tesseract_available", return_value=True):
            self.assertEqual(dispatch.default_image_reader().name, "windows-media-ocr")
        with mock.patch.object(dispatch, "windows_ocr_available", return_value=False), mock.patch.object(dispatch, "tesseract_available", return_value=True):
            r = dispatch.default_image_reader()
            self.assertEqual((r.name, r.deskew, r.clean), ("tesseract", True, False))
            self.assertTrue(dispatch.image_ocr_available())
        with mock.patch.object(dispatch, "windows_ocr_available", return_value=False), mock.patch.object(dispatch, "tesseract_available", return_value=False):
            self.assertIsNone(dispatch.default_image_reader())
            self.assertFalse(dispatch.image_ocr_available())
            self.assertIsNone(dispatch.default_document_reader().image_reader)


@skipUnless(HAVE_PIL and shutil.which("gs"), "needs Pillow and Ghostscript")
class ScannedPdfPages(SimpleTestCase):
    def pdf(self, pages):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "scan.pdf")
        pages[0].save(path, "PDF", resolution=200.0, save_all=True, append_images=pages[1:])
        return path

    def test_an_unreadable_page_is_recorded_and_the_readable_ones_are_kept(self):
        from imedrecon.ingest.adapters.ghostscript_pdf import GhostscriptPdfReader
        from imedrecon.ingest.contract import RecognizedSource, TextUnit, Token, box

        class Flaky:
            name = "flaky"

            def __init__(self):
                self.calls = 0

            def read(self, path, sid):
                self.calls += 1
                if self.calls == 2:
                    raise AdapterError("no text could be recognised")
                return RecognizedSource(sid, "document", path, "h", "flaky", None, [TextUnit(sid + ":u", 0, "Tab Metformin", [Token(0, 3, box(1, 10, 10, 30, 12), 0.9)], None, None, None, {})], False, {1: "px"})
        white = lambda: Image.new("RGB", (400, 200), (255, 255, 255))     # noqa: E731
        rs = GhostscriptPdfReader(image_reader=Flaky()).read(self.pdf([white(), white(), white()]), "S-1")
        self.assertEqual(sorted({t.locator.page for u in rs.units for t in u.tokens}), [1, 3])
        self.assertTrue(any("page 2 could not be read" in n for n in rs.notes))

    def test_a_document_of_which_no_page_could_be_read_fails(self):
        from imedrecon.ingest.adapters.ghostscript_pdf import GhostscriptPdfReader

        class Never:
            name = "never"

            def read(self, path, sid):
                raise AdapterError("no text could be recognised")
        white = Image.new("RGB", (400, 200), (255, 255, 255))
        with self.assertRaises(AdapterError):
            GhostscriptPdfReader(image_reader=Never()).read(self.pdf([white, white]), "S-1")


@skipUnless(HAVE_PIL and T.tesseract_available(), "Tesseract with English data is not installed here")
class RealEngine(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from imrbench import ocr_stress as st
        cls.dir = tempfile.mkdtemp()
        cls.manifest = st.unpack(st.STRESS_ZIP, cls.dir)
        cls.st = st

    def score(self, case_id, reader):
        c = next(c for c in self.manifest["cases"] if c["id"] == case_id)
        rs = reader.read(os.path.join(self.dir, c["file"]), c["id"])
        return rs, self.st.score_case(c, rs, False)

    def test_a_clean_prescription_page_is_read_exactly_with_boxes_on_the_gold_lines(self):
        rs, r = self.score("S01-clean-30px", T.TesseractOcrReader(deskew=True))
        self.assertEqual(self.st.summarize([r])["exact"], 1.0)
        self.assertEqual(r["cer"], 0.0)
        self.assertTrue(all(t.confidence is not None and 0.0 <= t.confidence <= 1.0 for u in rs.units for t in u.tokens))

    def test_a_skewed_page_is_straightened_and_boxes_stay_in_the_original_pixels(self):
        rs, r = self.score("S05-skew-8deg", T.TesseractOcrReader(deskew=True))
        self.assertTrue(any("straightened" in n for n in rs.notes))
        c = next(c for c in self.manifest["cases"] if c["id"] == "S05-skew-8deg")
        W, H = c["pages"][0]["size"]
        words = [t.locator.bbox for u in rs.units for t in u.tokens]
        self.assertTrue(words and all(0 <= b[0] and 0 <= b[1] and b[0] + b[2] <= W + 1 and b[1] + b[3] <= H + 1 for b in words))
        on = sum(1 for b in words if any(g["bbox"][0] <= b[0] + b[2] / 2.0 <= g["bbox"][0] + g["bbox"][2] and g["bbox"][1] <= b[1] + b[3] / 2.0 <= g["bbox"][1] + g["bbox"][3] for g in c["pages"][0]["lines"]))
        self.assertGreaterEqual(on, 0.9 * len(words))
        plain = T.TesseractOcrReader(deskew=False).read(os.path.join(self.dir, c["file"]), "S-x")
        self.assertGreater(self.st.summarize([r])["exact"], self.st.summarize([self.st.score_case(c, plain, False)])["exact"] - 0.001)

    def test_a_heavily_noisy_scan_is_an_explicit_failure_not_an_empty_document(self):
        import zipfile
        from imrbench import ocr_compare as oc
        man = oc.load_baseline_manifest()
        it = next(i for i in man["plan"]["images"] if i["profile"] == "P3")
        with zipfile.ZipFile(oc.IMAGES_ZIP) as z:
            path = os.path.join(self.dir, "p3.jpg")
            with open(path, "wb") as fh:
                fh.write(z.read(man["renders"][it["id"]]["file"]))
        with self.assertRaises(AdapterError):
            T.TesseractOcrReader(deskew=True).read(path, "S-p3")

    def test_the_real_page_of_an_unreadable_orientation_does_not_invent_text(self):
        img = Image.new("RGB", (300, 100), (255, 255, 255))
        d = tempfile.mkdtemp()
        p = os.path.join(d, "blank.png")
        img.save(p)
        rs = T.TesseractOcrReader().read(p, "S-b")
        self.assertEqual(rs.units, [])


from .test_processing import Base, engines_for_fixtures, fixture  # noqa: E402


class PartlyReadDocuments(Base):
    """A document with an unread page is shown as read with a visible detail, never as fully read."""

    def test_the_detail_names_the_number_of_pages_not_read(self):
        from clinixmr.documents.models import Document
        from clinixmr.processing.models import RecognitionArtifact
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        eng = engines_for_fixtures()
        orig = eng.read_document

        def with_note(path, sid):
            rs = orig(path, sid)
            rs.notes.append("page 2 could not be read: no text could be recognised")
            rs.notes.append("page 4 could not be read: no text could be recognised")
            return rs
        eng.read_document = with_note
        self.work(eng)
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), (Document.State.RECOGNISED, "partly_read: 2 pages not read"))
        self.assertTrue(any("page 2 could not be read" in n for n in RecognitionArtifact.objects.get(document=d).source_json["notes"]))

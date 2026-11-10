"""OCR pre-processing: boxes found in a prepared (cleaned, straightened, scaled) image map back to the original page exactly; the skew estimate is right and leaves straight pages alone."""
import os
import tempfile
import unittest

from imedrecon.ingest.adapters import ocr_prep as P

try:
    from PIL import Image, ImageDraw
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False

from imrbench import ocr_stress as st


@unittest.skipUnless(HAVE_PIL, "Pillow needed")
class Mapping(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.src = os.path.join(self.dir, "page.png")
        img = Image.new("RGB", (500, 200), (255, 255, 255))
        ImageDraw.Draw(img).rectangle([100, 60, 219, 99], fill=(0, 0, 0))              # 120 x 40 block at (100, 60): centre (160, 80)
        img.save(self.src)

    def block(self, path):
        with Image.open(path) as im:
            g = im.convert("L")
            px = g.load()
            pts = [(x, y) for x in range(g.width) for y in range(g.height) if px[x, y] < 128]
        return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts) - min(p[0] for p in pts) + 1, max(p[1] for p in pts) - min(p[1] for p in pts) + 1

    def test_scale_only_round_trip(self):
        for scale in (1.0, 1.5, 2.0, 3.0):
            p = P.prepare(self.src, scale=scale)
            self.addCleanup(p.close)
            x, y, w, h = p.to_original(*self.block(p.path))
            self.assertAlmostEqual(x, 100, delta=1.5)
            self.assertAlmostEqual(y, 60, delta=1.5)
            self.assertAlmostEqual(w, 120, delta=2.5)
            self.assertAlmostEqual(h, 40, delta=2.5)

    def test_rotation_inverse_maps_the_centre_back_within_a_pixel_and_the_box_covers_the_original(self):
        for angle in (-12.0, -5.0, 3.0, 8.0):
            with Image.open(self.src) as img:
                rot = img.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))
            rpath = os.path.join(self.dir, "rot.png")
            rot.save(rpath)
            X, Y, W, H = self.block(rpath)
            prep = P.Prepared(self.src, (500, 200), rot.size, 1.0, angle, rot.size)
            cx, cy = prep.point_to_original(X + W / 2.0, Y + H / 2.0)
            self.assertAlmostEqual(cx, 160, delta=1.5, msg=angle)
            self.assertAlmostEqual(cy, 80, delta=1.5, msg=angle)
            x, y, w, h = prep.to_original(X, Y, W, H)
            self.assertTrue(x <= 101 and y <= 61 and x + w >= 219 and y + h >= 99, (angle, x, y, w, h))

    def test_scale_and_rotation_compose(self):
        with Image.open(self.src) as img:
            rot = img.rotate(6.0, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))
            big = rot.resize((rot.width * 2, rot.height * 2))
        bpath = os.path.join(self.dir, "big.png")
        big.save(bpath)
        prep = P.Prepared(self.src, (500, 200), big.size, 2.0, 6.0, rot.size)
        X, Y, W, H = self.block(bpath)
        cx, cy = prep.point_to_original(X + W / 2.0, Y + H / 2.0)
        self.assertAlmostEqual(cx, 160, delta=1.5)
        self.assertAlmostEqual(cy, 80, delta=1.5)

    def test_boxes_are_clipped_to_the_page_and_at_least_one_pixel(self):
        prep = P.Prepared(self.src, (500, 200), (1000, 400), 2.0, 0.0, (1000, 400))
        x, y, w, h = prep.to_original(980, 390, 100, 100)
        self.assertLessEqual(x + w, 500)
        self.assertLessEqual(y + h, 200)
        self.assertGreaterEqual(min(w, h), 1)

    def test_nothing_to_do_returns_the_original_file(self):
        p = P.prepare(self.src)
        self.assertEqual(p.path, self.src)
        self.assertEqual((p.scale, p.angle), (1.0, 0.0))


@unittest.skipUnless(HAVE_PIL, "Pillow needed")
class SkewEstimate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.manifest = st.unpack(st.STRESS_ZIP, cls.dir)

    def estimate(self, case_id):
        c = next(c for c in self.manifest["cases"] if c["id"] == case_id)
        with Image.open(os.path.join(self.dir, c["file"])) as im:
            return P.estimate_skew(im.convert("L"))

    def test_skewed_pages_are_levelled_in_the_right_direction(self):
        self.assertAlmostEqual(self.estimate("S05-skew-8deg"), -8.0, delta=0.6)
        self.assertAlmostEqual(self.estimate("S06-skew-12deg"), 12.0, delta=0.6)

    def test_straight_pages_are_left_alone(self):
        for cid in ("S01-clean-30px", "S02-small-18px", "S07-fax-binarised", "S11-ambiguous-pairs"):
            self.assertEqual(self.estimate(cid), 0.0, cid)

    def test_a_blank_page_has_no_skew(self):
        self.assertEqual(P.estimate_skew(Image.new("L", (300, 200), 255)), 0.0)

    def test_deskewed_page_maps_its_boxes_back_into_the_true_line_boxes(self):
        c = next(c for c in self.manifest["cases"] if c["id"] == "S05-skew-8deg")
        p = P.prepare(os.path.join(self.dir, c["file"]), deskew=True)
        self.addCleanup(p.close)
        self.assertAlmostEqual(p.angle, -8.0, delta=0.6)
        self.assertNotEqual(p.size_prepared, p.size_original)
        # a box covering the first gold line, seen in the original page, maps into the prepared page and back to (about) itself
        gx, gy, gw, gh = c["pages"][0]["lines"][0]["bbox"]
        pts = [(gx, gy), (gx + gw, gy), (gx + gw, gy + gh), (gx, gy + gh)]
        # forward-map with the same rotation Pillow applied, then use to_original to come back
        import math
        w, h = p.size_original
        th = math.radians(p.angle)
        cth, sth = math.cos(th), math.sin(th)
        c0, c1, _, _, ox, oy = p._rotation_offsets()
        fwd = [((x - w / 2.0) * cth + (y - h / 2.0) * sth - ox, -(x - w / 2.0) * sth + (y - h / 2.0) * cth - oy) for x, y in pts]
        bx0, by0 = min(f[0] for f in fwd), min(f[1] for f in fwd)
        bx1, by1 = max(f[0] for f in fwd), max(f[1] for f in fwd)
        x, y, ww, hh = p.to_original(bx0, by0, bx1 - bx0, by1 - by0)
        self.assertTrue(x <= gx + 1 and y <= gy + 1 and x + ww >= gx + gw - 1 and y + hh >= gy + gh - 1)


if __name__ == "__main__":
    unittest.main()

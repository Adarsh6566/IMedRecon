"""Image pre-processing for OCR with an EXACT mapping of every recognised box back to the original page.

Whatever an OCR adapter does to the image internally (noise removal, straightening, scaling), the boxes it reports must be in the pixel grid of the image it was given: that is the
canonical page the review screen shows and the coordinate system of every evidence locator. `Prepared.to_original` is the single place where that conversion happens (inverse scale, then
inverse rotation, then the axis-aligned box of the four mapped corners), and it is tested against Pillow's own transforms.

Steps (all optional, applied in this order): `clean` (median filter + contrast stretch, geometry unchanged), `deskew` (estimate a small skew by the horizontal-projection method and rotate
the page level, expanding the canvas), `scale` (uniform resize). Pillow is imported by name at call time (this package's modules are standard-library only at import).
"""
from __future__ import annotations

import importlib
import math
import os
import tempfile

MAX_SKEW_DEGREES = 15.0
MIN_SKEW_TO_CORRECT = 0.7        # below this the page is left alone: a correction smaller than the estimate's noise would only blur it
MIN_RELATIVE_GAIN = 0.03         # the levelled page must be this much more "line-like" than the original


def _pil():
    return importlib.import_module("PIL.Image"), importlib.import_module("PIL.ImageFilter"), importlib.import_module("PIL.ImageOps")


class Prepared:
    def __init__(self, path: str, size_original: tuple, size_prepared: tuple, scale: float = 1.0, angle: float = 0.0, canvas_before_scale: tuple | None = None, tmp=None):
        self.path, self.size_original, self.size_prepared = path, size_original, size_prepared
        self.scale, self.angle = scale, angle                   # angle: degrees, counter-clockwise, as given to Pillow's rotate()
        self.canvas = canvas_before_scale or size_prepared      # size of the canvas right after the rotation (before the uniform scale)
        self._tmp = tmp

    # -- geometry ---------------------------------------------------------------------------------------------------------------------
    def _rotation_offsets(self):
        w, h = self.size_original
        th = math.radians(self.angle)
        c, s = math.cos(th), math.sin(th)
        cx, cy = w / 2.0, h / 2.0
        pts = []
        for x, y in ((0, 0), (w, 0), (w, h), (0, h)):
            dx, dy = x - cx, y - cy
            pts.append((dx * c + dy * s, -dx * s + dy * c))
        return c, s, cx, cy, math.floor(min(p[0] for p in pts)), math.floor(min(p[1] for p in pts))

    def point_to_original(self, X: float, Y: float) -> tuple:
        X, Y = X / self.scale, Y / self.scale
        if not self.angle:
            return X, Y
        c, s, cx, cy, ox, oy = self._rotation_offsets()
        u, v = X + ox, Y + oy
        return cx + u * c - v * s, cy + u * s + v * c

    def to_original(self, x: float, y: float, w: float, h: float) -> tuple:
        """The box (x, y, w, h) in the prepared image -> the axis-aligned box covering it in the ORIGINAL image, clipped to the page, at least 1 x 1."""
        pts = [self.point_to_original(px, py) for px, py in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
        W, H = self.size_original
        x0, y0 = max(0.0, min(p[0] for p in pts)), max(0.0, min(p[1] for p in pts))
        x1, y1 = min(float(W), max(p[0] for p in pts)), min(float(H), max(p[1] for p in pts))
        x1, y1 = max(x0, x1), max(y0, y1)
        return x0, y0, max(1.0, x1 - x0), max(1.0, y1 - y0)

    def close(self):
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None


# ---------------------------------------------------------------------------------------------------------------------------------------


def _ink(gray, threshold=None):
    """Binary image, ink = 255. Threshold: halfway between the 5th and 95th percentile grey levels (robust on scans with a grey background)."""
    hist = gray.histogram()
    total = sum(hist)
    acc, lo, hi = 0, 0, 255
    for v, n in enumerate(hist):
        acc += n
        if acc >= 0.05 * total:
            lo = v
            break
    acc = 0
    for v in range(255, -1, -1):
        acc += hist[v]
        if acc >= 0.05 * total:
            hi = v
            break
    t = threshold if threshold is not None else (lo + hi) / 2.0
    return gray.point(lambda v: 255 if v < t else 0)


def _line_score(bw, angle, Image):
    r = bw.rotate(angle, resample=Image.NEAREST, fillcolor=0)
    rows = list(r.resize((1, r.height), Image.BOX).tobytes())
    m = sum(rows) / len(rows)
    return sum((v - m) ** 2 for v in rows)


def estimate_skew(gray) -> float:
    """Degrees (counter-clockwise, Pillow convention) to rotate `gray` so that text lines are horizontal; 0.0 if there is no clear evidence."""
    Image, _, _ = _pil()
    small = gray.copy()
    small.thumbnail((640, 640))
    bw = _ink(small)
    if bw.getbbox() is None:
        return 0.0
    base = _line_score(bw, 0.0, Image)
    if base <= 0:
        return 0.0
    best, best_score = 0.0, base
    a = -MAX_SKEW_DEGREES
    while a <= MAX_SKEW_DEGREES + 1e-9:
        sc = _line_score(bw, a, Image)
        if sc > best_score:
            best, best_score = a, sc
        a += 1.0
    lo, a = best, best - 1.0
    while a <= lo + 1.0 + 1e-9:
        sc = _line_score(bw, a, Image)
        if sc > best_score:
            best, best_score = a, sc
        a += 0.25
    if abs(best) < MIN_SKEW_TO_CORRECT or best_score < base * (1.0 + MIN_RELATIVE_GAIN):
        return 0.0
    return round(best, 2)


def has_content(path: str) -> bool:
    """Is there anything on the page besides paper? True if at least 0.2% of the pixels are clearly darker than the page background (the median grey level). Used to tell a blank page
    (no text, legitimately) from a page the engine could not read (heavy noise, tiny text, a layout it does not handle)."""
    Image = importlib.import_module("PIL.Image")
    with Image.open(path) as img:
        gray = img.convert("L")
        gray.thumbnail((800, 800))
    hist = gray.histogram()
    total = sum(hist)
    acc, median = 0, 255
    for v, n in enumerate(hist):
        acc += n
        if acc >= total / 2:
            median = v
            break
    dark = sum(hist[:max(0, median - 40)])
    return dark >= 0.002 * total


def prepare(path: str, scale: float = 1.0, clean: bool = False, deskew: bool = False) -> Prepared:
    Image, ImageFilter, ImageOps = _pil()
    with Image.open(path) as img:
        img.load()
        original = img.size
        if scale == 1.0 and not clean and not deskew:
            return Prepared(path, original, original)
        work = img.convert("RGB")
    angle = 0.0
    if clean:
        g = work.convert("L").filter(ImageFilter.MedianFilter(3))
        g = ImageOps.autocontrast(g, cutoff=1)
        work = g.convert("RGB")
    if deskew:
        angle = estimate_skew(work.convert("L"))
        if angle:
            work = work.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))
    canvas = work.size
    if scale != 1.0:
        work = work.resize((max(1, round(canvas[0] * scale)), max(1, round(canvas[1] * scale))), Image.LANCZOS)
    tmp = tempfile.TemporaryDirectory(prefix="ocrprep-")
    out = os.path.join(tmp.name, "prepared.png")
    work.save(out, "PNG")
    return Prepared(out, original, work.size, scale, angle, canvas, tmp)

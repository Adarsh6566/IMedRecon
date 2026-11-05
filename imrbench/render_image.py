"""Render prescription lines to an image and apply controlled, seeded degradations (Pillow only). Gold geometry (one box per line) is transformed along with the pixels so
that every recognised box can later be checked against where the line really is."""
from __future__ import annotations

import hashlib
import importlib
import math

from .detbytes import det_bytes, det_choice, det_range
from .profiles import FONTS, IMAGE_PROFILES

BASE_FONT_SIZE = 30
MARGIN_X = 40
MARGIN_Y = 30
LINE_GAP = 38


def _pil():
    return tuple(importlib.import_module("PIL." + n) for n in ("Image", "ImageDraw", "ImageFont", "ImageFilter", "ImageChops", "ImageEnhance"))


def font_path(name: str) -> str:
    ImageFont = _pil()[2]
    f = ImageFont.truetype(name, 20)
    return f.path


def font_hash(name: str) -> str:
    with open(font_path(name), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def draw_params(seed, item_id: str, profile: str) -> dict:
    """The exact degradation parameters of one item (ranges of the profile resolved by a keyed stream)."""
    p = IMAGE_PROFILES[profile]
    rot = det_range(-p["rotate_deg"], p["rotate_deg"], seed, "rot", item_id, profile) if p["rotate_deg"] else 0.0
    return {"profile": profile, "font": det_choice(FONTS, seed, "font", item_id), "rotate_deg": round(rot, 3), "blur": p["blur"], "noise_sigma": p["noise_sigma"],
            "jpeg": p["jpeg"], "contrast": p["contrast"], "downscale": p["downscale"], "shade": p["shade"]}


def rotate_box(bbox, size, angle_deg):
    """Axis-aligned box of a (x, y, w, h) rectangle after Pillow's `rotate(angle, expand=True)` of an image of `size` = (w, h) (counter-clockwise on screen).
    Returns (aabb [x, y, w, h], polygon, new_size)."""
    w, h = size
    th = math.radians(angle_deg)
    c, s = math.cos(th), math.sin(th)
    cx, cy = w / 2.0, h / 2.0

    def fwd(x, y):
        dx, dy = x - cx, y - cy
        return dx * c + dy * s, -dx * s + dy * c            # y axis points down: a counter-clockwise turn on screen
    corners = [fwd(0, 0), fwd(w, 0), fwd(w, h), fwd(0, h)]
    minx, miny = min(p[0] for p in corners), min(p[1] for p in corners)
    nw = math.ceil(max(p[0] for p in corners)) - math.floor(minx)
    nh = math.ceil(max(p[1] for p in corners)) - math.floor(miny)
    ox, oy = math.floor(minx), math.floor(miny)
    x, y, bw, bh = bbox
    poly = [fwd(x, y), fwd(x + bw, y), fwd(x + bw, y + bh), fwd(x, y + bh)]
    poly = [(px - ox, py - oy) for px, py in poly]
    x0, y0 = min(p[0] for p in poly), min(p[1] for p in poly)
    x1, y1 = max(p[0] for p in poly), max(p[1] for p in poly)
    aabb = [int(math.floor(x0)), int(math.floor(y0)), max(1, int(math.ceil(x1 - x0))), max(1, int(math.ceil(y1 - y0)))]
    return aabb, [(round(px, 2), round(py, 2)) for px, py in poly], (nw, nh)


def render_lines(lines: list, params: dict, seed, item_id: str, out_path: str) -> dict:
    """lines: [{"role": "gold"|"furniture", "text": str}]. Writes the image; returns {"size", "lines": [... with "bbox_clean" and "bbox" (after degradation)], "sha256"}."""
    Image, ImageDraw, ImageFont, ImageFilter, ImageChops, ImageEnhance = _pil()
    font = ImageFont.truetype(params["font"], BASE_FONT_SIZE)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    boxes, widest = [], 0
    for i, ln in enumerate(lines):
        y = MARGIN_Y + i * (BASE_FONT_SIZE + LINE_GAP)
        l, t, r, b = probe.textbbox((MARGIN_X, y), ln["text"], font=font)
        boxes.append([l, t, r - l, b - t])
        widest = max(widest, r)
    width = int(widest + MARGIN_X)
    height = int(MARGIN_Y * 2 + len(lines) * (BASE_FONT_SIZE + LINE_GAP))
    img = Image.new("RGB", (width, height), (255, 255, 255))
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        d.text((MARGIN_X, MARGIN_Y + i * (BASE_FONT_SIZE + LINE_GAP)), ln["text"], fill=(0, 0, 0), font=font)
    # ---- degradations, in a fixed order (geometry-changing steps update the gold boxes)
    if params["downscale"] < 1.0:
        small = img.resize((max(1, int(width * params["downscale"])), max(1, int(height * params["downscale"]))), Image.BILINEAR)
        img = small.resize((width, height), Image.BILINEAR)
    if params["contrast"] != 1.0:
        img = ImageEnhance.Contrast(img).enhance(params["contrast"])
    out_boxes = [list(b) for b in boxes]
    polys = [None] * len(boxes)
    size = (width, height)
    if params["rotate_deg"]:
        out_boxes, polys = [], []
        new_size = size
        for b in boxes:
            aabb, poly, new_size = rotate_box(b, size, params["rotate_deg"])
            out_boxes.append(aabb)
            polys.append(poly)
        img = img.rotate(params["rotate_deg"], resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))
        size = img.size
        assert abs(size[0] - new_size[0]) <= 1 and abs(size[1] - new_size[1]) <= 1, (size, new_size)
    if params["shade"]:
        lut = [int(round(255 - params["shade"] * 255 * (v / 255.0))) for v in range(256)]
        grad = Image.linear_gradient("L").resize(size).point(lut)
        img = ImageChops.multiply(img, Image.merge("RGB", (grad, grad, grad)))
    if params["blur"]:
        img = img.filter(ImageFilter.GaussianBlur(params["blur"]))
    if params["noise_sigma"]:
        k = params["noise_sigma"] / 73.9                       # uniform bytes have sigma about 73.9
        lut = [max(0, min(255, int(round(128 + (v - 128) * k)))) for v in range(256)]
        noise = Image.frombytes("L", size, det_bytes(size[0] * size[1], seed, "noise", item_id, params["profile"])).point(lut)
        img = ImageChops.add(img, Image.merge("RGB", (noise, noise, noise)), 1.0, -128)
    if params["jpeg"]:
        img.save(out_path, "JPEG", quality=int(params["jpeg"]), optimize=False)
    else:
        img.save(out_path, "PNG", compress_level=6)
    with open(out_path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    rows = []
    for ln, b0, b1, poly in zip(lines, boxes, out_boxes, polys):
        rows.append(dict(ln, bbox_clean=[int(v) for v in b0], bbox=[int(v) for v in b1], polygon=poly))
    return {"size": list(size), "lines": rows, "sha256": digest}

"""OCR failure-case set (SYNTHETIC): conditions the main corpus does not cover - small and low-resolution text, strong skew, fax-like binarised scans, heavy noise, a table, a multi-page
image-only PDF, and look-alike drug names / strengths / dosage codes - with the CRITICAL tokens of every line tracked separately (drug name, strength, quantity, frequency, duration).

    python -m imrbench.ocr_stress build --out DIR                 # render the set (needs the Windows fonts of the I-1 corpus) and write DIR/manifest.json
    python -m imrbench.ocr_stress run --engine windows|tesseract|rapidocr [--psm N --scale S] --out DIR [--corpus DIR | --zip ZIP]
    python -m imrbench.ocr_stress report --runs DIR DIR ... [--out FILE.md]

The committed set (`imrbench/corpus/imr-ocr-stress-1.0.0.zip`) is what the reported numbers use. For every critical token of every gold line the outcome is: exact; wrong (another value
of the same class is read); missing. A wrong-or-missing token whose engine confidence is at or above the pipeline's CLEAR threshold is a CONFIDENTLY WRONG read - the dangerous kind.
Nothing here is clinical evidence; the text is invented and the degradations are controlled.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import sys
import tempfile
import time
import zipfile
from collections import Counter, defaultdict

from . import SYNTHETIC_LABEL, metrics as M
from .detbytes import det_bytes
from .render_image import rotate_box

HERE = os.path.dirname(os.path.abspath(__file__))
STRESS_ZIP = os.path.join(HERE, "corpus", "imr-ocr-stress-1.0.0.zip")
CLEAR = 0.85
SEED = 17

CLASSES = {
    "strength": re.compile(r"\d+(?:\.\d+)?\s?(?:mg|mcg|ml)(?:/\d+\s?ml)?", re.I),
    "quantity": re.compile(r"(?:\d+/\d+|\d+(?:\.\d+)?)\s(?:tab|cap|ml)\b", re.I),
    "frequency": re.compile(r"(?<![\w-])(?:\d-\d-\d|OD|BD|TDS|QID|HS|SOS)(?![\w-])"),
    "duration": re.compile(r"x\s\d+\s(?:days|weeks|month)", re.I),
    "name": re.compile(r"(?<=\b(?:Tab|Cap|Syp)\s)[A-Za-z]+"),
}

LINES = [
    "Tab Metformin 500 mg 1 tab 1-0-1 after food x 30 days", "Tab Metformin 850 mg 1 tab TDS x 14 days", "Tab Glimepiride 2 mg 1 tab OD before breakfast x 30 days",
    "Tab Glipizide 5 mg 1 tab BD x 30 days", "Tab Amlodipine 5 mg 1 tab 0-0-1 x 30 days", "Tab Amlodipine 10 mg 1/2 tab OD x 15 days", "Tab Levothyroxine 50 mcg 1 tab OD x 90 days",
    "Tab Levothyroxine 100 mcg 1 tab OD x 90 days", "Cap Omeprazole 20 mg 1 cap BD before food x 14 days", "Tab Atorvastatin 40 mg 1 tab HS x 30 days", "Tab Atenolol 25 mg 1 tab OD x 30 days",
    "Tab Atenolol 50 mg 1/2 tab OD x 30 days", "Syp Paracetamol 250 mg/5 ml 5 ml TDS x 3 days", "Tab Metoprolol 25 mg 1 tab BD x 30 days", "Tab Ramipril 2.5 mg 1 tab OD x 30 days",
    "Tab Ramipril 10 mg 1 tab 1-0-0 x 30 days", "Tab Clopidogrel 75 mg 1 tab 0-1-0 x 30 days", "Tab Pantoprazole 40 mg 1 tab OD x 14 days", "Cap Duloxetine 30 mg 1 cap HS x 30 days",
    "Tab Prednisolone 5 mg 1 tab 1-0-1 x 7 days", "Tab Prednisolone 20 mg 1 tab OD x 5 days", "Tab Warfarin 2 mg 1 tab HS x 30 days", "Tab Warfarin 5 mg 1/2 tab HS x 30 days",
]
# confusable pairs sit together in the 'ambiguous' case: (Glimepiride/Glipizide), (Amlodipine/Atenolol), (500/850 mg), (5/50/500), (2/2.5), (0.5 mg vs 5 mg style decimals), (10 vs 100)
AMBIGUOUS = [3, 2, 0, 1, 5, 4, 6, 7, 10, 11, 15, 14, 20, 19, 21, 22]
FONT_ARIAL, FONT_COUR, FONT_TIMES = "arial.ttf", "cour.ttf", "times.ttf"

CASES = [
    # id, scenario, kind, font, size, lines (indices into LINES), degradation parameters
    ("S01-clean-30px", "clean, 30 px text", "image", FONT_ARIAL, 30, list(range(0, 8)), {}),
    ("S02-small-18px", "small text, 18 px", "image", FONT_ARIAL, 18, list(range(4, 12)), {}),
    ("S03-small-14px-courier", "very small text, 14 px, Courier", "image", FONT_COUR, 14, list(range(8, 16)), {}),
    ("S04-lowres-0.4", "low resolution (30 px text shrunk to 0.4, kept small)", "image", FONT_ARIAL, 30, list(range(12, 20)), {"shrink": 0.4}),
    ("S05-skew-8deg", "skew 8 degrees", "image", FONT_TIMES, 28, list(range(0, 8)), {"rotate": 8.0}),
    ("S06-skew-12deg", "skew 12 degrees", "image", FONT_COUR, 26, list(range(6, 14)), {"rotate": -12.0}),
    ("S07-fax-binarised", "fax-like: binarised, speckle", "image", FONT_ARIAL, 24, list(range(10, 18)), {"binarise": 150, "speckle": 0.004}),
    ("S08-noisy-blurred", "heavy noise + blur + low contrast + JPEG 30", "image", FONT_ARIAL, 30, list(range(14, 22)), {"blur": 1.6, "noise": 28.0, "contrast": 0.6, "jpeg": 30}),
    ("S09-table", "table with grid lines and columns", "table", FONT_ARIAL, 24, list(range(0, 8)), {}),
    ("S10-pdf-3-pages", "image-only PDF, 3 pages, 200 dpi", "pdf", FONT_ARIAL, 28, list(range(0, 12)), {"per_page": 4}),
    ("S11-ambiguous-pairs", "look-alike names, strengths and codes, 30 px", "image", FONT_ARIAL, 30, AMBIGUOUS[:8], {}),
    ("S12-ambiguous-pairs-small", "look-alike names, strengths and codes, 16 px", "image", FONT_TIMES, 16, AMBIGUOUS[8:], {}),
]


def _pil():
    return tuple(importlib.import_module("PIL." + n) for n in ("Image", "ImageDraw", "ImageFont", "ImageFilter", "ImageChops", "ImageEnhance"))


def critical_tokens(text: str) -> dict:
    out = {}
    for cls, rx in CLASSES.items():
        m = rx.search(text)
        if m:
            out[cls] = m.group(0)
    return out


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.casefold()).strip()


# ------------------------------------------------------------------ rendering

def _render_page(lines: list, font_path: str, size: int, params: dict, case_id: str, page_no: int) -> tuple:
    Image, ImageDraw, ImageFont, ImageFilter, ImageChops, ImageEnhance = _pil()
    font = ImageFont.truetype(font_path, size)
    gap = int(size * 1.3)
    margin = max(16, size)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    boxes, widest = [], 0
    for i, t in enumerate(lines):
        l, tp, r, b = probe.textbbox((margin, margin + i * (size + gap)), t, font=font)
        boxes.append([l, tp, r - l, b - tp])
        widest = max(widest, r)
    w, h = int(widest + margin), int(margin * 2 + len(lines) * (size + gap))
    img = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    for i, t in enumerate(lines):
        d.text((margin, margin + i * (size + gap)), t, fill=(0, 0, 0), font=font)
    out_boxes = [list(b) for b in boxes]
    if params.get("shrink"):
        f = params["shrink"]
        img = img.resize((max(1, int(w * f)), max(1, int(h * f))), Image.BILINEAR)
        out_boxes = [[int(b[0] * f), int(b[1] * f), max(1, int(round(b[2] * f))), max(1, int(round(b[3] * f)))] for b in out_boxes]
        w, h = img.size
    if params.get("contrast"):
        img = ImageEnhance.Contrast(img).enhance(params["contrast"])
    polys = [None] * len(out_boxes)
    if params.get("rotate"):
        new_boxes, polys, new_size = [], [], (w, h)
        for b in out_boxes:
            aabb, poly, new_size = rotate_box(b, (w, h), params["rotate"])
            new_boxes.append(aabb)
            polys.append(poly)
        img = img.rotate(params["rotate"], resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))
        out_boxes = new_boxes
        w, h = img.size
    if params.get("blur"):
        img = img.filter(ImageFilter.GaussianBlur(params["blur"]))
    if params.get("noise"):
        k = params["noise"] / 73.9
        lut = [max(0, min(255, int(round(128 + (v - 128) * k)))) for v in range(256)]
        noise = Image.frombytes("L", (w, h), det_bytes(w * h, SEED, "noise", case_id, page_no)).point(lut)
        img = ImageChops.add(img, Image.merge("RGB", (noise, noise, noise)), 1.0, -128)
    if params.get("binarise"):
        g = img.convert("L").point(lambda v: 255 if v > params["binarise"] else 0)
        img = g.convert("RGB")
    if params.get("speckle"):
        raw = det_bytes(w * h, SEED, "speckle", case_id, page_no)
        thr = int(255 * params["speckle"])
        px = img.load()
        for i in range(w * h):
            if raw[i] < thr:
                px[i % w, i // w] = (0, 0, 0)
    return img, out_boxes, polys


def _render_table(lines: list, font_path: str, size: int, case_id: str) -> tuple:
    """A grid: Drug | Strength | Quantity | Frequency | Duration. The gold 'line' of a row is its cells joined by single spaces; its box is the row rectangle."""
    Image, ImageDraw, ImageFont, *_ = _pil()
    font = ImageFont.truetype(font_path, size)
    heads = ["Drug", "Strength", "Qty", "Freq", "Duration"]
    rows = []
    for t in lines:
        c = critical_tokens(t)
        rows.append([c.get("name", ""), c.get("strength", ""), c.get("quantity", ""), c.get("frequency", ""), c.get("duration", "")])
    pad, rh = 14, int(size * 2.0)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    widths = [int(max(probe.textlength(r[k], font=font) for r in rows + [heads]) + 2 * pad) for k in range(5)]
    W, H = sum(widths) + 1, rh * (len(rows) + 1) + 1
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    x = 0
    for k, wk in enumerate(widths):
        d.line([(x, 0), (x, H)], fill=(0, 0, 0), width=2)
        x += wk
    d.line([(W - 1, 0), (W - 1, H)], fill=(0, 0, 0), width=2)
    for i in range(len(rows) + 2):
        d.line([(0, i * rh), (W, i * rh)], fill=(0, 0, 0), width=2)
    for r_i, row in enumerate([heads] + rows):
        x = 0
        for k, cell in enumerate(row):
            d.text((x + pad, r_i * rh + (rh - size) // 2 - 2), cell, fill=(0, 0, 0), font=font)
            x += widths[k]
    boxes = [[4, (i + 1) * rh + 4, W - 8, rh - 8] for i in range(len(rows))]
    texts = [" ".join(c for c in row if c) for row in rows]
    return img, boxes, texts


def build(out_dir: str) -> dict:
    Image = _pil()[0]
    os.makedirs(os.path.join(out_dir, "images"), exist_ok=True)
    cases = []
    for cid, scenario, kind, font, size, idxs, params in CASES:
        texts = [LINES[i] for i in idxs]
        pages = []
        if kind == "table":
            img, boxes, texts = _render_table(texts, font, size, cid)
            imgs, page_texts, page_boxes, page_polys = [img], [texts], [boxes], [[None] * len(boxes)]
        elif kind == "pdf":
            per = params["per_page"]
            imgs, page_texts, page_boxes, page_polys = [], [], [], []
            for p in range(0, len(texts), per):
                im, bx, pl = _render_page(texts[p:p + per], font, size, params, cid, p // per)
                imgs.append(im)
                page_texts.append(texts[p:p + per])
                page_boxes.append(bx)
                page_polys.append(pl)
        else:
            im, bx, pl = _render_page(texts, font, size, params, cid, 0)
            imgs, page_texts, page_boxes, page_polys = [im], [texts], [bx], [pl]
        if kind == "pdf":
            rel = "images/%s.pdf" % cid
            imgs[0].save(os.path.join(out_dir, rel), "PDF", resolution=200.0, save_all=True, append_images=imgs[1:])
        else:
            ext = "jpg" if params.get("jpeg") else "png"
            rel = "images/%s.%s" % (cid, ext)
            if params.get("jpeg"):
                imgs[0].save(os.path.join(out_dir, rel), "JPEG", quality=int(params["jpeg"]))
            else:
                imgs[0].save(os.path.join(out_dir, rel), "PNG")
        for pno, (pt, pb, pp, im) in enumerate(zip(page_texts, page_boxes, page_polys, imgs), 1):
            pages.append({"page": pno, "size": list(im.size), "lines": [dict({"text": t, "bbox": b, "critical": critical_tokens(t)}, **({"polygon": [[round(x, 2), round(y, 2)] for x, y in poly]} if poly else {}))
                                                                      for t, b, poly in zip(pt, pb, pp)]})
        with open(os.path.join(out_dir, rel), "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        cases.append({"id": cid, "scenario": scenario, "kind": kind, "font": font, "size": size, "params": params, "file": rel, "sha256": digest, "pages": pages})
    manifest = {"corpus_id": "imr-ocr-stress", "corpus_version": "1.0.0", "label": SYNTHETIC_LABEL, "seed": SEED, "cases": cases,
                "note": "text is invented; fonts Arial, Courier New, Times New Roman as on the machine that built it (hashes of the files are in `sha256`)"}
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, sort_keys=True, indent=1, ensure_ascii=False)
    return manifest


def pack(corpus_dir: str, zip_path: str) -> None:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as z:
        z.write(os.path.join(corpus_dir, "manifest.json"), "manifest.json")
        for name in sorted(os.listdir(os.path.join(corpus_dir, "images"))):
            z.write(os.path.join(corpus_dir, "images", name), "images/" + name)


def unpack(zip_path: str, dest: str) -> dict:
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(dest)
    with open(os.path.join(dest, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    for c in manifest["cases"]:
        with open(os.path.join(dest, c["file"]), "rb") as fh:
            if hashlib.sha256(fh.read()).hexdigest() != c["sha256"]:
                raise SystemExit("stress case %s was altered" % c["id"])
    return manifest


# ------------------------------------------------------------------ scoring

def _in_polygon(pt, poly) -> bool:
    x, y = pt
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi, xj, yj = poly[i][0], poly[i][1], poly[j][0], poly[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


def _assign(rs, pages: list) -> list:
    """per page, per line: [(x, text, confidence)] of the recognised words whose centre lies on the gold line: inside the tilted line polygon when the page is skewed (the bounding
    boxes of neighbouring tilted lines overlap), else inside the line box."""
    per = [[[] for _ in p["lines"]] for p in pages]
    for u in rs.units:
        for t in u.tokens:
            loc = t.locator
            if loc is None or loc.bbox is None:
                continue
            pno = max(1, min(len(pages), loc.page or 1))
            lines = pages[pno - 1]["lines"]
            c = M.center(loc.bbox)
            hit = []
            for i, ln in enumerate(lines):
                if ln.get("polygon"):
                    pad = 0.25 * ln["bbox"][3]
                    if _in_polygon(c, ln["polygon"]) or any(_in_polygon((c[0] + dx, c[1] + dy), ln["polygon"]) for dx, dy in ((0, pad), (0, -pad))):
                        hit.append(i)
                elif M.inside(c, ln["bbox"], pad=0.45 * ln["bbox"][3]):
                    hit.append(i)
            if hit:
                i = min(hit, key=lambda k: abs(c[1] - (lines[k]["bbox"][1] + lines[k]["bbox"][3] / 2.0)))
                per[pno - 1][i].append((loc.bbox[0], u.text[t.start:t.end], t.confidence))
    return per


def score_case(case: dict, rs, failed: bool) -> dict:
    per = _assign(rs, case["pages"])
    cls = {k: Counter() for k in CLASSES}
    lines, edits, total, confident_wrong = [], 0, 0, []
    for pno, page in enumerate(case["pages"]):
        for i, ln in enumerate(page["lines"]):
            toks = sorted(per[pno][i])
            hyp = " ".join(t[1] for t in toks)
            e, n = M.cer_counts(ln["text"], hyp)
            edits, total = edits + e, total + n
            hn = _norm(hyp)
            for k, gold_tok in ln["critical"].items():
                if _norm(gold_tok) in hn:
                    outcome = "exact"
                else:
                    outcome = "wrong" if CLASSES[k].search(hyp) else "missing"
                confs = [c for x, w, c in toks if c is not None]
                sure = bool(confs) and min(confs) >= CLEAR if k != "name" else bool(confs) and min(confs) >= CLEAR
                cls[k][outcome] += 1
                if outcome != "exact":
                    cls[k]["silent_wrong_or_missing" if (not confs or min(confs) >= CLEAR) else "flagged_by_confidence"] += 1
                    if sure:
                        confident_wrong.append({"gold": gold_tok, "hyp": hyp, "class": k})
            lines.append({"gold": ln["text"], "hyp": hyp, "cer": [e, n]})
    return {"id": case["id"], "scenario": case["scenario"], "failed": failed, "cer": (edits / total) if total else None, "classes": {k: dict(v) for k, v in cls.items()}, "lines": lines,
            "confidently_wrong": confident_wrong, "words": sum(len(u.tokens) for u in rs.units)}


def summarize(cases: list) -> dict:
    tot = {k: Counter() for k in CLASSES}
    for c in cases:
        for k, v in c["classes"].items():
            tot[k].update(v)
    all_ = Counter()
    for k in tot:
        all_.update({x: y for x, y in tot[k].items()})
    n = sum(tot[k]["exact"] + tot[k]["wrong"] + tot[k]["missing"] for k in tot)
    return {"critical_tokens": n, "exact": M.rate(sum(tot[k]["exact"] for k in tot), n), "wrong": M.rate(sum(tot[k]["wrong"] for k in tot), n), "missing": M.rate(sum(tot[k]["missing"] for k in tot), n),
            "confidently_wrong_or_unflagged_missing": sum(tot[k]["silent_wrong_or_missing"] for k in tot), "flagged_by_low_confidence": sum(tot[k]["flagged_by_confidence"] for k in tot),
            "by_class": {k: {"n": tot[k]["exact"] + tot[k]["wrong"] + tot[k]["missing"], "exact": M.rate(tot[k]["exact"], tot[k]["exact"] + tot[k]["wrong"] + tot[k]["missing"]),
                             "wrong": tot[k]["wrong"], "missing": tot[k]["missing"]} for k in tot}}


def make_reader(engine: str, psm: int, scale: float, clean: bool = False, deskew: bool = False):
    if engine == "windows":
        from imedrecon.ingest.adapters.windows_ocr import WindowsOcrReader
        r = WindowsOcrReader()
        r.config = "default"
        return r
    from .ocr_compare import make_reader as mk
    return mk(engine, psm, scale, clean, deskew)


def run(engine: str, corpus_dir: str, manifest: dict, psm: int = 3, scale: float = 1.0, reader=None, clean: bool = False, deskew: bool = False) -> dict:
    from imedrecon.ingest.adapters.ghostscript_pdf import GhostscriptPdfReader
    from imedrecon.ingest.contract import AdapterError, RecognizedSource
    reader = reader or make_reader(engine, psm, scale, clean, deskew)
    out, seconds = [], 0.0
    for c in manifest["cases"]:
        path = os.path.join(corpus_dir, c["file"])
        failed = False
        t = time.perf_counter()
        try:
            rs = (GhostscriptPdfReader(image_reader=reader) if c["kind"] == "pdf" else reader).read(path, c["id"])
        except AdapterError as exc:
            failed = True
            rs = RecognizedSource(c["id"], "document", path, "", getattr(reader, "name", "?"), None, [], False, {}, ["engine failure: %s" % exc])
        seconds += time.perf_counter() - t
        res = score_case(c, rs, failed)
        res["notes"] = rs.notes[:3]
        res["page_units"] = {str(k): v for k, v in rs.page_units.items()}
        out.append(res)
    return {"label": "%s [%s]" % (getattr(reader, "name", engine), getattr(reader, "config", "")), "cases": out, "summary": summarize(out), "seconds_total": round(seconds, 2)}


def markdown(results: list) -> str:
    L = ["# OCR failure-case set (SYNTHETIC)", "", SYNTHETIC_LABEL, "", "## Critical tokens (drug name, strength, quantity, frequency, duration)", "",
         "| engine | critical tokens | exact | wrong value | missing | wrong/missing with NO low-confidence signal | wrong/missing flagged by low confidence |", "|---|---|---|---|---|---|---|"]
    for r in results:
        s = r["summary"]
        L.append("| %s | %d | %s | %s | %s | %d | %d |" % (r["label"], s["critical_tokens"], _p(s["exact"]), _p(s["wrong"]), _p(s["missing"]), s["confidently_wrong_or_unflagged_missing"], s["flagged_by_low_confidence"]))
    L += ["", "## By class (exact %)", "", "| engine | " + " | ".join(CLASSES) + " |", "|---|" + "---|" * len(CLASSES)]
    for r in results:
        L.append("| %s | %s |" % (r["label"], " | ".join(_p(r["summary"]["by_class"][k]["exact"]) for k in CLASSES)))
    L += ["", "## By scenario (CER; critical tokens exact)", "", "| scenario | " + " | ".join(r["label"] for r in results) + " |", "|---|" + "---|" * len(results)]
    ids = [c["id"] for c in results[0]["cases"]]
    for i, cid in enumerate(ids):
        row = []
        for r in results:
            c = r["cases"][i]
            n = sum(v.get("exact", 0) + v.get("wrong", 0) + v.get("missing", 0) for v in c["classes"].values())
            e = sum(v.get("exact", 0) for v in c["classes"].values())
            row.append("%s / %s%s" % (_p(c["cer"]), _p(e / n if n else None), " FAILED" if c["failed"] else ""))
        L.append("| %s %s | %s |" % (cid, results[0]["cases"][i]["scenario"], " | ".join(row)))
    return "\n".join(L)


def _p(x):
    return "-" if x is None else "%.1f%%" % (100 * x)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m imrbench.ocr_stress", description=SYNTHETIC_LABEL)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", required=True)
    b.add_argument("--zip")
    r = sub.add_parser("run")
    r.add_argument("--engine", required=True)
    r.add_argument("--psm", type=int, default=3)
    r.add_argument("--scale", type=float, default=1.0)
    r.add_argument("--clean", action="store_true")
    r.add_argument("--deskew", action="store_true")
    r.add_argument("--out", required=True)
    r.add_argument("--zip", default=STRESS_ZIP)
    p = sub.add_parser("report")
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--out")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        m = build(a.out)
        print("built %d cases" % len(m["cases"]))
        if a.zip:
            pack(a.out, a.zip)
            print("packed", a.zip, round(os.path.getsize(a.zip) / 1e6, 2), "MB")
        return 0
    if a.cmd == "report":
        results = []
        for d in a.runs:
            with open(os.path.join(d, "stress.json"), encoding="utf-8") as fh:
                results.append(json.load(fh))
        text = markdown(results)
        if a.out:
            with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text + "\n")
        print(text)
        return 0
    tmp = tempfile.mkdtemp(prefix="ocr-stress-")
    manifest = unpack(a.zip, tmp)
    result = run(a.engine, tmp, manifest, a.psm, a.scale, clean=a.clean, deskew=a.deskew)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "stress.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(result, fh, sort_keys=True, indent=1, default=str)
    print(markdown([result]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

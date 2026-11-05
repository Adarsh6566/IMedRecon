"""Image OCR through the Windows built-in engine (Windows.Media.Ocr), called through Windows PowerShell 5.1 (`winocr.ps1`).

Pretrained, ships with Windows, no download and no Python dependency. Limits: printed text only (no handwriting), Windows only, it reports no word
confidence (tokens carry `confidence = None`, which the schema mapping treats as degraded evidence, never as clear).
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys

from ..contract import AdapterError, RecognizedSource, TextUnit, Token, box, file_sha256

SCRIPT = os.path.join(os.path.dirname(__file__), "winocr.ps1")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif")


def _powershell():
    return shutil.which("powershell") or shutil.which("powershell.exe")


def windows_ocr_available() -> bool:
    return sys.platform == "win32" and _powershell() is not None and os.path.exists(SCRIPT)


def _as_list(x):
    return [] if x is None else (x if isinstance(x, list) else [x])


class WindowsOcrReader:
    name = "windows-media-ocr"

    def __init__(self, language: str | None = None, timeout: float = 120.0, page: int = 1):
        self.language, self.timeout, self.page = language, timeout, page

    def read(self, path: str, source_id: str) -> RecognizedSource:
        if not windows_ocr_available():
            raise AdapterError("Windows OCR is not available (needs Windows with Windows PowerShell 5.1)")
        cmd = [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", SCRIPT, "-Path", os.path.abspath(path)]
        if self.language:
            cmd += ["-Language", self.language]
        try:
            run = subprocess.run(cmd, capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as exc:
            raise AdapterError("Windows OCR timed out on %s" % path) from exc
        if run.returncode != 0:
            raise AdapterError("Windows OCR failed on %s: %s" % (path, run.stderr.decode("utf-8", "replace").strip()[:300]))
        try:
            data = json.loads(run.stdout.decode("utf-8-sig"))
        except ValueError as exc:
            raise AdapterError("Windows OCR returned unreadable output for %s" % path) from exc
        notes = []
        units = []
        for i, line in enumerate(_as_list(data.get("lines"))):
            words = _as_list(line.get("words"))
            text, tokens, pos = "", [], 0
            for w in words:
                if text:
                    text += " "
                    pos += 1
                tokens.append(Token(pos, pos + len(w["text"]), box(self.page, w["x"], w["y"], w["w"], w["h"]), None))
                text += w["text"]
                pos += len(w["text"])
            if text != line.get("text"):
                notes.append("line %d: engine line text differs from its joined words; words are used" % i)
            if text:
                units.append(TextUnit("%s:p%d:l%d" % (source_id, self.page, i), len(units), text, tokens, None, data.get("engine_language"), None, {"exact": False}))
        return RecognizedSource(source_id, "document", path, file_sha256(path), self.name, "Windows %s, OCR language %s" % (platform.release(), data.get("engine_language")),
                                units, False, {self.page: "px"}, notes)

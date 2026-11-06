"""Upload validation: size caps, magic-byte allow-list, extension consistency, safe display names, light structural checks.

What is checked here is cheap defence in depth done while the file is still in quarantine. It is NOT a substitute for the sandboxed structural checks of the processing worker
(architecture F.6): PDF scanning below is a byte-level token search that obfuscated or compressed content can evade, image checks read only the declared dimensions, audio duration
is not checked, and nothing here decodes or renders a file. Extension and the client's Content-Type are advisory; the detected type decides.
"""
import csv
import io
import json
import codecs
import os
import re
import unicodedata

MB = 1 << 20
MAX_BYTES = {"png": 25 * MB, "jpeg": 25 * MB, "pdf": 50 * MB, "wav": 100 * MB, "mp3": 100 * MB, "m4a": 100 * MB, "flac": 100 * MB, "ogg": 100 * MB, "csv": 10 * MB, "json": 10 * MB}
EXTENSIONS = {"png": {".png"}, "jpeg": {".jpg", ".jpeg"}, "pdf": {".pdf"}, "wav": {".wav"}, "mp3": {".mp3"}, "m4a": {".m4a"}, "flac": {".flac"}, "ogg": {".ogg", ".oga"},
              "csv": {".csv"}, "json": {".json"}}
KIND = {"png": "document", "jpeg": "document", "pdf": "document", "wav": "dictation", "mp3": "dictation", "m4a": "dictation", "flac": "dictation", "ogg": "dictation",
        "csv": "history", "json": "history"}
MEDIA_TYPE = {"png": "image/png", "jpeg": "image/jpeg", "pdf": "application/pdf", "wav": "audio/wav", "mp3": "audio/mpeg", "m4a": "audio/mp4", "flac": "audio/flac", "ogg": "audio/ogg",
              "csv": "text/csv", "json": "application/json"}
MAX_PIXELS = 50_000_000
MAX_CSV_ROWS, MAX_CSV_COLUMNS, MAX_CSV_FIELD = 200_000, 100, 64 * 1024
MAX_JSON_DEPTH = 50
HEADER_BYTES = 64 * 1024
PDF_FORBIDDEN = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFiles?|Encrypt|RichMedia|XFA)(?![A-Za-z0-9])")
PDF_OVERLAP = 32


class UploadRejected(Exception):
    """`code` is a short machine-readable reason (audited); `message` is shown to the user and never contains file content."""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def detect(header: bytes):
    """File type from magic bytes, or None. Text formats (csv, json) have no magic and are decided by extension, then validated as text."""
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith(b"%PDF-"):
        return "pdf"
    if header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return "wav"
    if header.startswith(b"fLaC"):
        return "flac"
    if header.startswith(b"OggS"):
        return "ogg"
    if header[4:8] == b"ftyp" and header[8:12] in (b"M4A ", b"M4B "):
        return "m4a"
    if header.startswith(b"ID3") or (len(header) > 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0 and (header[1] & 0x06) != 0x00):
        return "mp3"
    return None


def safe_display_name(raw: str) -> str:
    """A name safe to show and to put in a Content-Disposition header. Never used to build a path. Directory parts, control and format characters (including bidi overrides),
    leading dots and reserved separators are removed; the result is at most 100 characters and keeps the extension."""
    name = unicodedata.normalize("NFC", raw or "")
    name = name.replace("\x00", "")
    name = re.split(r"[\\/]", name)[-1]                                   # basename for both separators
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    name = re.sub(r'[<>:"|?*;]', "_", name)
    name = re.sub(r"\s+", " ", name).strip().lstrip(".").strip()
    if not name:
        return "unnamed"
    if len(name) > 100:
        stem, ext = os.path.splitext(name)
        name = stem[:100 - len(ext[:12])] + ext[:12]
    return name


def extension_of(name: str) -> str:
    return os.path.splitext(name)[1].lower()


def sniff_type(display_name: str, header: bytes):
    """Detected type, checked against the extension. csv/json are accepted only when the extension says so (and the content then has to be valid text)."""
    ftype = detect(header)
    ext = extension_of(display_name)
    if ftype is None:
        for t in ("csv", "json"):
            if ext in EXTENSIONS[t]:
                return t
        raise UploadRejected("type_not_allowed", "This file type is not accepted. Allowed: PNG, JPEG, PDF, WAV, MP3, M4A, FLAC, OGG, CSV, JSON.")
    if ext not in EXTENSIONS[ftype]:
        raise UploadRejected("extension_mismatch", "The file extension does not match the file content.")
    return ftype


def check_size(ftype, size):
    if size <= 0:
        raise UploadRejected("empty", "The file is empty.")
    if size > MAX_BYTES[ftype]:
        raise UploadRejected("too_large", "The file is larger than the %d MB limit for this type." % (MAX_BYTES[ftype] // MB), 413)


def _png_dims(header):
    if len(header) < 24 or header[12:16] != b"IHDR":
        raise UploadRejected("malformed", "The image is malformed.")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def _jpeg_dims(header):
    i = 2
    while i + 9 < len(header):
        if header[i] != 0xFF:
            i += 1
            continue
        marker = header[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            i += 1 if marker == 0xFF else 2
            continue
        length = int.from_bytes(header[i + 2:i + 4], "big")
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(header[i + 7:i + 9], "big"), int.from_bytes(header[i + 5:i + 7], "big")
        i += 2 + max(length, 2)
    raise UploadRejected("malformed", "The image is malformed.")


def check_image(ftype, header):
    width, height = _png_dims(header) if ftype == "png" else _jpeg_dims(header)
    if width <= 0 or height <= 0 or width * height > MAX_PIXELS:
        raise UploadRejected("image_too_large", "The image dimensions are outside the accepted range.")


def scan_pdf_chunk(tail: bytes, chunk: bytes):
    """Called per chunk while streaming; `tail` is the last PDF_OVERLAP bytes of the previous chunk. Returns the new tail."""
    data = tail + chunk
    if PDF_FORBIDDEN.search(data):
        raise UploadRejected("pdf_active_content", "PDFs with scripts, launch actions, embedded files or encryption are not accepted.")
    return data[-PDF_OVERLAP:]


def check_text(ftype, path):
    """csv / json: strict UTF-8, no NUL or control characters, size-bounded structure."""
    decoder = codecs.getincrementaldecoder("utf-8-sig")("strict")
    parts = []
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                if b"\x00" in block:
                    raise UploadRejected("not_text", "The file is not valid text.")
                parts.append(decoder.decode(block))
        parts.append(decoder.decode(b"", final=True))
    except UnicodeDecodeError:
        raise UploadRejected("not_text", "The file is not valid UTF-8 text.")
    text = "".join(parts)
    if any(ord(c) < 32 and c not in "\t\r\n" for c in text):
        raise UploadRejected("not_text", "The file contains control characters.")
    if ftype == "json":
        _check_json(text)
    else:
        _check_csv(text)


def _check_json(text):
    def reject_constant(_):
        raise ValueError("non-finite number")
    try:
        value = json.loads(text, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise UploadRejected("invalid_json", "The file is not valid JSON.")
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            raise UploadRejected("json_too_deep", "The JSON is nested too deeply.")
        if isinstance(item, dict):
            stack.extend((v, depth + 1) for v in item.values())
        elif isinstance(item, list):
            stack.extend((v, depth + 1) for v in item)


def _check_csv(text):
    try:
        rows = 0
        for row in csv.reader(io.StringIO(text, newline=""), strict=True):
            rows += 1 if any(f.strip() for f in row) else 0
            if rows > MAX_CSV_ROWS or len(row) > MAX_CSV_COLUMNS or any(len(f) > MAX_CSV_FIELD for f in row):
                raise UploadRejected("csv_too_large", "The CSV has too many rows, columns or an over-long field.")
        if rows == 0:
            raise UploadRejected("empty", "The file is empty.")
    except csv.Error:
        raise UploadRejected("invalid_csv", "The file is not valid CSV.")

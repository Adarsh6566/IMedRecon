"""Test doubles for the recognition engines. Lives in the clinical adapter because it uses the intelligence package's own static readers; only tests import it.

`FakeEngines` is keyed by the SHA-256 of the staged file's bytes, so a test decides what each uploaded file "reads" as without any OCR or ASR running. The readers it returns are
the package's static readers: geometry is declared, not recognised (the engine name says `static-*`), and that shows in the stored provenance.
"""
import hashlib

from imedrecon.ingest.adapters.static import StaticDocumentReader, StaticTranscriber
from imedrecon.ingest.contract import AdapterError


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeEngines:
    def __init__(self, documents=None, dictations=None, unavailable=None, fail_with=None, confidence=None, fail_for=None):
        self.documents = dict(documents or {})        # sha256 -> list of lines
        self.dictations = dict(dictations or {})      # sha256 -> list of (text, confidence) segments
        self.unavailable_map = dict(unavailable or {})    # kind -> reason code
        self.fail_with = fail_with                    # an exception instance raised by every read
        self.fail_for = dict(fail_for or {})          # sha256 -> exception instance raised only when that file is read
        self.confidence = confidence
        self.calls = []

    def unavailable(self, kind, file_type):
        return self.unavailable_map.get(kind)

    def _bytes(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def read_document(self, path, sid):
        self.calls.append(("document", path))
        if self.fail_with is not None:
            raise self.fail_with
        digest = sha_of(self._bytes(path))
        if digest in self.fail_for:
            raise self.fail_for[digest]
        lines = self.documents[digest]
        return StaticDocumentReader({path: [lines]}, confidence=self.confidence).read(path, sid)

    def transcribe(self, path, sid):
        self.calls.append(("dictation", path))
        if self.fail_with is not None:
            raise self.fail_with
        segs = self.dictations[sha_of(self._bytes(path))]
        return StaticTranscriber({path: segs}).transcribe(path, sid)


class RaisesAdapterError(FakeEngines):
    def __init__(self, message="reader crashed on <path>"):
        super().__init__(fail_with=AdapterError(message))


def real_readers_problem(sample_image_path):
    """None if the real Windows OCR and Ghostscript readers work on this machine, else a short reason (tests skip with it rather than fail)."""
    from imedrecon.ingest.adapters.ghostscript_pdf import ghostscript_available
    from imedrecon.ingest.adapters.windows_ocr import WindowsOcrReader, windows_ocr_available
    if not (windows_ocr_available() and ghostscript_available()):
        return "Windows OCR and Ghostscript are needed"
    try:                                          # the engine can exist and still lack an OCR language pack
        WindowsOcrReader().read(sample_image_path, "S-PROBE")
    except AdapterError as exc:
        return "Windows OCR cannot read here: %s" % str(exc)[:80]
    return None


def speech_engine_available():
    from imedrecon.ingest.adapters.whisper_asr import whisper_available
    return whisper_available()

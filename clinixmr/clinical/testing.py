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
        self.vocabularies = []                        # the per-case speech vocabulary each dictation was read with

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

    def transcribe(self, path, sid, vocabulary=()):
        self.calls.append(("dictation", path))
        self.vocabularies.append(tuple(vocabulary))
        if self.fail_with is not None:
            raise self.fail_with
        segs = self.dictations[sha_of(self._bytes(path))]
        return StaticTranscriber({path: segs}).transcribe(path, sid)


class RaisesAdapterError(FakeEngines):
    def __init__(self, message="reader crashed on <path>"):
        super().__init__(fail_with=AdapterError(message))


def real_readers_problem(sample_image_path):
    """None if this machine's real image reader (Windows OCR, or Tesseract on Linux) and Ghostscript work, else a short reason (tests skip with it rather than fail)."""
    from imedrecon.ingest.adapters.dispatch import default_image_reader
    from imedrecon.ingest.adapters.ghostscript_pdf import ghostscript_available
    reader = default_image_reader()
    if reader is None or not ghostscript_available():
        return "an OCR engine (Windows OCR or Tesseract) and Ghostscript are needed"
    try:                                          # the engine can exist and still lack an OCR language pack
        reader.read(sample_image_path, "S-PROBE")
    except AdapterError as exc:
        return "%s cannot read here: %s" % (getattr(reader, "name", "the OCR engine"), str(exc)[:80])
    return None


def static_document_dump(lines, source_id="S1"):
    """A stored-artefact dump of a replayed document (the static reader), for tests of what is derived from stored artefacts."""
    from . import artifacts
    return artifacts.dump_source(StaticDocumentReader({"p": [list(lines)]}).read("p", source_id))


def static_dictation_dump(text, confidence=0.9, source_id="S2"):
    from . import artifacts
    return artifacts.dump_source(StaticTranscriber({"q": [(text, confidence)]}).transcribe("q", source_id))


def audio_too_long_error(message="the recording is 960 s long; the limit is 900 s"):
    """The adapter's explicit refusal of a recording over the duration limit (carries the machine-readable code `audio_too_long`)."""
    from imedrecon.ingest.adapters.whisper_validated import AudioTooLong
    return AudioTooLong(message)


def speech_engine_available():
    from imedrecon.ingest.adapters.whisper_asr import whisper_available
    return whisper_available()

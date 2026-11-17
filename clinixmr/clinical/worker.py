"""WORKER-SIDE ONLY. The only place besides `service.py` that touches the intelligence package, and the only place in the platform where an untrusted file is opened by a decoder.
The web process never imports this module (a test checks it). Nothing here re-implements extraction, timeline or reconciliation: it calls the existing readers, `IngestPipeline`,
`reconcile` and the application's finding builder, and reports what they return.

Explicit non-results: a file type with no route is `Unsupported`; a route whose engine is not installed on the worker is `EngineUnavailable`; an engine that raises on this file is
`RecognitionFailed`. None of them produces text, events or findings.
"""
import json
import re

from imedrecon.app.service import Analysis, _View
from imedrecon.ingest.adapters.ghostscript_pdf import ghostscript_available
from imedrecon.ingest.adapters.dispatch import image_ocr_available
from imedrecon.ingest.contract import CONTRACT_VERSION, AdapterError
from imedrecon.ingest.druglex import DrugLex
from imedrecon.ingest.history import read_history
from imedrecon.ingest.pipeline import INGEST_VERSION, IngestPipeline, RecognizedEncounter
from imedrecon.reconcile import reconcile
from imedrecon.reconcile.model import RECONCILE_VERSION
from imedrecon.schema import SCHEMA_VERSION

from . import artifacts

# detected file type -> (kind, extension used for the staged copy; the stored file has no extension and adapters choose by suffix)
ROUTES = {"png": ("document", ".png"), "jpeg": ("document", ".jpg"), "pdf": ("document", ".pdf"), "wav": ("dictation", ".wav"), "mp3": ("dictation", ".mp3"),
          "m4a": ("dictation", ".m4a"), "flac": ("dictation", ".flac"), "ogg": ("dictation", ".ogg"), "csv": ("history", ".csv"), "json": ("history", ".json")}
SCRATCH_PATH = re.compile(r"[A-Za-z]:\\[^\s'\"]+|/[^\s'\"]+")


class Unsupported(Exception):
    code = "unsupported_format"


class EngineUnavailable(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class RecognitionFailed(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code, self.detail = code, SCRATCH_PATH.sub("<path>", str(detail))[:200]


ASR_MODES = ("off", "experimental")


class Engines:
    """The real engines: Windows OCR for images, Ghostscript for PDFs (text layer first), faster-whisper for audio. Created on first use.

    Speech recognition is behind an explicit boundary: `asr_mode` "off" (the default) never opens an audio file (an explicit `asr_disabled` non-result); "experimental" uses the I-4 validated
    configuration (`whisper_validated`: voice-activity gate, per-case medication prompt, provenance, standing limitation note). The unvalidated baseline configuration is not offered here."""

    def __init__(self, whisper_model="small", asr_mode="off", vocabulary=(), asr_max_seconds=None):
        if asr_mode not in ASR_MODES:
            raise ValueError("asr_mode must be one of %s" % ", ".join(ASR_MODES))
        self.whisper_model, self.asr_mode, self.vocabulary = whisper_model, asr_mode, tuple(vocabulary)
        self.asr_max_seconds = asr_max_seconds                       # recordings longer than this are refused before the model is loaded (None: no limit)
        self._doc = None

    def unavailable(self, kind, file_type):
        """None if the engine for this input exists on this worker, else the reason code."""
        if kind == "document":
            if file_type == "pdf":
                return None if ghostscript_available() else "pdf_engine_unavailable"
            return None if image_ocr_available() else "ocr_unavailable"
        if kind == "dictation":
            if self.asr_mode != "experimental":
                return "asr_disabled"
            from imedrecon.ingest.adapters.whisper_asr import whisper_available
            return None if whisper_available(self.whisper_model) else "asr_unavailable"
        return None

    def read_document(self, path, sid):
        if self._doc is None:
            from imedrecon.ingest.adapters.dispatch import default_document_reader
            self._doc = default_document_reader()
        return self._doc.read(path, sid)

    def transcribe(self, path, sid, vocabulary=None):
        from imedrecon.ingest.adapters.whisper_validated import ValidatedWhisperTranscriber
        terms = self.vocabulary if vocabulary is None else vocabulary
        return ValidatedWhisperTranscriber(model=self.whisper_model, vocabulary=terms, max_audio_seconds=self.asr_max_seconds, digest_model=True).transcribe(path, sid)


def case_vocabulary(dumps) -> list:
    """Medication names for the speech prompt, from recognition artefacts of the case's NON-dictation documents that already exist (the caller passes only those). The names are found by the
    unchanged parser, then sanitised (`whisper_validated.sanitize_vocabulary`): no free text, at most 40 names. Best effort: a source the parser cannot read contributes nothing."""
    from imedrecon.ingest import parse
    from imedrecon.ingest.adapters.whisper_validated import sanitize_vocabulary
    names = set()
    for d in dumps:
        try:
            src = artifacts.load_source(d)
            if src.modality == "speech":
                continue
            for unit in src.units:
                for st in parse.extract_statements(unit):
                    fv = st.fields.get("identity")
                    if fv is not None and isinstance(fv.value, str):
                        names.update(re.split(r"[+/\s]+", fv.value))
        except Exception:                                   # noqa: BLE001  vocabulary is an aid; it must never stop a recording being read
            continue
    return sanitize_vocabulary(names)


def recognise(engines, staged_path, file_type, source_id, vocabulary=()):
    """RecognizedSource for one staged file, or one of the three explicit non-results."""
    route = ROUTES.get(file_type)
    if route is None:
        raise Unsupported()
    kind = route[0]
    reason = engines.unavailable(kind, file_type)
    if reason:
        raise EngineUnavailable(reason)
    try:
        if kind == "document":
            return engines.read_document(staged_path, source_id)
        if kind == "dictation":
            return engines.transcribe(staged_path, source_id, vocabulary=tuple(vocabulary))
        return read_history(staged_path, source_id)
    except AdapterError as exc:
        raise RecognitionFailed(getattr(exc, "code", "recognition_failed"), exc)       # an adapter may name a permanent, explicit reason (audio_too_long)
    except (OSError, ValueError, KeyError) as exc:
        raise RecognitionFailed("unreadable_input" if kind == "history" else "recognition_failed", "%s: %s" % (type(exc).__name__, exc))


def provisional_source_id(document_id):
    return "REC-" + str(document_id).replace("-", "")[:16]


def pipeline_versions():
    lex = DrugLex.load()
    return {"schema": SCHEMA_VERSION, "ingest": INGEST_VERSION, "contract": CONTRACT_VERSION, "reconcile": RECONCILE_VERSION, "lexicon": lex.version}


def analyse(patient_id, encounters):
    """encounters: [{label, date, sources: [{document_id, kind, artifact: <dump>}]}] in timeline order. Returns plain JSON-safe dicts: findings, snapshot, pipeline."""
    lexicon = DrugLex.load()
    pipe = IngestPipeline(lexicon=lexicon)
    recognized, files = [], {}
    for k, enc in enumerate(encounters, 1):
        srcs, counters = [], {"document": 0, "speech": 0, "history": 0}
        for s in enc["sources"]:
            modality = {"dictation": "speech"}.get(s["kind"], s["kind"])
            counters[modality] += 1
            sid = pipe._source_id(patient_id, k, modality, counters[modality])
            srcs.append(artifacts.load_source(artifacts.rebind(s["artifact"], sid)))
            files[sid] = {"name": str(s["document_id"]), "path": "", "kind": s["kind"], "encounter": enc["label"]}
        recognized.append(RecognizedEncounter(enc["label"], enc["date"], srcs))
    result = pipe.ingest_recognized(patient_id, recognized)
    timeline = result.timeline()
    rec = reconcile(result.record, timeline)
    analysis = Analysis(patient_id, result, timeline, rec, files, [], "stored recognition artefacts")
    view = _View(analysis)
    out = {"findings": view.build(), "events": view.events_view(), "timeline": view.timeline_view(),
           "ingest_problems": list(result.report.validation_problems), "source_map": {sid: f["name"] for sid, f in files.items()}}
    return json.loads(json.dumps(out)), pipeline_versions()

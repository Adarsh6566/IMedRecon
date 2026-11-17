"""EXPERIMENTAL speech recognition: faster-whisper `small` with the decoding options validated in I-4 (docs/benchmark/I-4_asr_validation.md). Pretrained, nothing is trained.

It does not replace `whisper_asr.WhisperTranscriber` (whose defaults are the frozen I-1 baseline). It runs the same adapter with a thin wrapper that overrides the decoding options of the
model call, exactly as the validation did, and adds what the validation required of an integration:

  * a speech gate (voice-activity detection): audio with no speech is returned with no units (explicit "no text found"), never as hallucinated text; speech that was detected but
    produced no words is an `AdapterError` (an explicit failure);
  * `condition_on_previous_text` off; no `hotwords` (they turned silence into drug lists); a medication-name `initial_prompt` built from the case's own earlier documents only
    (`sanitize_vocabulary`: lower-case alphabetic words of 4-31 letters, de-duplicated, sorted, at most 40; free text can never reach the prompt);
  * provenance: library versions, model revision (the Hugging Face snapshot directory), decoding options, prompt hash and size, audio duration and the speech the gate kept, in
    `engine_version` (at most 64 characters) and `notes`;
  * a standing limitation note on every recognised source: this configuration was validated on synthetic audio only and misheard status words in noise ("stop" -> "stock",
    "hold" -> "whole", "start" -> "stark") - every statement from this source needs human review and none is a definitive status.

Word timestamps and word probabilities are kept as in the baseline (time-span locators on the original audio's timeline, probability as confidence).
"""
from __future__ import annotations

import dataclasses
import hashlib
import importlib
import os
import re

from ..contract import AdapterError, RecognizedSource
from .whisper_asr import WhisperTranscriber

NAME_RX = re.compile(r"^[a-z][a-z-]{2,29}[a-z]$")
MAX_TERMS = 40
PROMPT_HEAD = "Medication dictation: "
MIN_SPEECH_SECONDS = 0.5
LIMITATION_NOTE = ("EXPERIMENTAL speech recognition, validated on synthetic audio only: in noisy audio status words can be misheard (stop heard as 'stock', hold as 'whole', start as 'stark') "
                   "and a drug name can be garbled; every statement taken from this source needs human review and none is a definitive status")


def sanitize_vocabulary(terms) -> list:
    """The prompt vocabulary: lower-case words made only of letters (and inner hyphens), 4-31 characters, de-duplicated, sorted, at most MAX_TERMS."""
    seen = set()
    for t in terms or ():
        if not isinstance(t, str):
            continue
        w = t.strip().lower()
        if NAME_RX.match(w):
            seen.add(w)
    return sorted(seen)[:MAX_TERMS]


def prompt_for(terms) -> str:
    terms = sanitize_vocabulary(terms)
    return PROMPT_HEAD + ", ".join(terms) + "." if terms else ""


def vocabulary_hash(terms) -> str:
    return hashlib.sha256("\n".join(sanitize_vocabulary(terms)).encode("utf-8")).hexdigest()


class _OptionsProxy:
    """Wraps the faster-whisper model object: the adapter's own call is made, then the validated options override it. Records the audio duration and the duration kept by the gate."""

    def __init__(self, model, options):
        self.model, self.options, self.info = model, options, None

    def transcribe(self, path, **kw):
        kw.update(self.options)
        segments, info = self.model.transcribe(path, **kw)
        segments = list(segments)
        duration = float(getattr(info, "duration", 0.0) or 0.0)
        self.info = {"duration": duration, "kept": float(getattr(info, "duration_after_vad", duration) or 0.0)}
        return segments, info


def _version(module: str) -> str:
    try:
        return str(getattr(importlib.import_module(module), "__version__", "unknown"))
    except Exception:                                                      # noqa: BLE001  provenance only: a missing module is reported as unknown
        return "unknown"


def _model_revision(model_name: str) -> str:
    """The pinned revision the weights were loaded from: the name of the Hugging Face snapshot directory ("unknown" when the model is not in such a cache)."""
    try:
        path = importlib.import_module("faster_whisper.utils").download_model(model_name, local_files_only=True)
        return os.path.basename(os.path.normpath(path))
    except Exception:                                                      # noqa: BLE001
        return "unknown"


class AudioTooLong(AdapterError):
    """The recording is longer than the configured limit: an explicit, permanent failure (retrying cannot help), decided BEFORE the model is loaded."""
    code = "audio_too_long"


def audio_seconds(path: str):
    """Length of a recording in seconds without decoding it, or None if it cannot be determined. WAV: the header (standard library). Other formats: the container's duration, or the sum of the
    packet durations (PyAV, no decoding)."""
    import wave
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:                                                      # noqa: BLE001  not a WAV (or a damaged one): try the container
        pass
    try:
        av = importlib.import_module("av")
        with av.open(path) as container:
            if container.duration:
                return container.duration / float(av.time_base)
            stream = next((s for s in container.streams if s.type == "audio"), None)
            if stream is None or not stream.time_base:
                return None
            total = sum((p.duration or 0) for p in container.demux(stream) if p.stream is stream)
            return float(total * stream.time_base) if total else None
    except Exception:                                                      # noqa: BLE001
        return None


_DIGESTS: dict = {}


def model_digest(model_name: str) -> str:
    """SHA-256 of the weights file the model loads from (the Hugging Face snapshot's model.bin); "unknown" if there is no such file. Cached per process."""
    try:
        base = importlib.import_module("faster_whisper.utils").download_model(model_name, local_files_only=True)
        path = os.path.join(base, "model.bin")
        key = (path, os.path.getsize(path), os.path.getmtime(path))
        if key not in _DIGESTS:
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    h.update(block)
            _DIGESTS[key] = h.hexdigest()
        return _DIGESTS[key]
    except Exception:                                                      # noqa: BLE001
        return "unknown"


class ValidatedWhisperTranscriber(WhisperTranscriber):
    """The I-4 validated configuration. `vocabulary` is the per-case list of medication names (may be empty: then no prompt is given). `max_audio_seconds` (None = no limit) refuses longer
    recordings before the model is loaded; `digest_model` records the SHA-256 of the weights actually loaded."""

    name = "faster-whisper"

    def __init__(self, model: str = "small", vocabulary=(), device: str = "cpu", compute_type: str = "int8", language: str | None = None, beam_size: int = 5,
                 local_files_only: bool = True, model_object=None, min_speech_seconds: float = MIN_SPEECH_SECONDS, max_audio_seconds: float | None = None, digest_model: bool = False):
        super().__init__(model=model, device=device, compute_type=compute_type, language=language, beam_size=beam_size, local_files_only=local_files_only, model_object=model_object)
        self.vocabulary = sanitize_vocabulary(vocabulary)
        self.min_speech_seconds = min_speech_seconds
        self.max_audio_seconds, self.digest_model = max_audio_seconds, digest_model

    def options(self) -> dict:
        o = {"vad_filter": True, "condition_on_previous_text": False}
        prompt = prompt_for(self.vocabulary)
        if prompt:
            o["initial_prompt"] = prompt
        return o

    def _load(self):
        if not isinstance(self._model, _OptionsProxy):
            self._model = _OptionsProxy(super()._load(), self.options())
        return self._model

    def transcribe(self, path: str, source_id: str) -> RecognizedSource:
        if self.max_audio_seconds:
            seconds = audio_seconds(path)
            if seconds is None:
                raise AdapterError("the length of this recording could not be determined, so the %d s limit cannot be applied" % self.max_audio_seconds)
            if seconds > self.max_audio_seconds:
                raise AudioTooLong("the recording is %d s long; the limit is %d s" % (round(seconds), self.max_audio_seconds))
        src = super().transcribe(path, source_id)                         # the baseline adapter, with the validated options applied inside the model call
        info = self._model.info or {"duration": 0.0, "kept": 0.0}
        if not src.units and info["kept"] >= self.min_speech_seconds:
            raise AdapterError("speech was detected (%.1f s) but no words could be recognised" % info["kept"])
        revision = _model_revision(self.model_name)
        fw, ct = _version("faster_whisper"), _version("ctranslate2")
        ph = vocabulary_hash(self.vocabulary)[:8] if self.vocabulary else "none"
        version = ("fw%s ct%s %s@%s %s exp-vad-p%s" % (fw, ct, self.model_name, revision[:8], self.compute_type, ph))[:64]
        notes = list(src.notes) + [LIMITATION_NOTE,
                                   "asr-config: voice-activity gate on (library default); condition_on_previous_text off; beam %d; temperature 0; no hotwords; prompt %s" % (
                                       self.beam_size, ("%d medication names from the case's earlier documents (sha256 %s)" % (len(self.vocabulary), vocabulary_hash(self.vocabulary)[:16])) if self.vocabulary else "none"),
                                   "asr-model: %s, revision %s, %s, faster-whisper %s, ctranslate2 %s%s" % (self.model_name, revision, self.compute_type, fw, ct,
                                                                                                        (", model.bin sha256 %s" % model_digest(self.model_name)) if self.digest_model else ""),
                                   "asr-audio: %.1f s, %.1f s kept by the voice-activity gate" % (info["duration"], info["kept"])]
        if not src.units:
            notes.append("no speech was detected in this audio (the voice-activity gate kept %.1f s)" % info["kept"])
        return dataclasses.replace(src, engine_version=version, notes=notes)

"""Speech recognition with faster-whisper (CTranslate2 build of OpenAI Whisper, MIT). Pretrained; nothing is trained here.

Dependency: `faster-whisper` (which brings `ctranslate2`, `av`, `onnxruntime`, `tokenizers`, `huggingface_hub`). The model is loaded from the local Hugging Face
cache (`local_files_only=True` by default): this adapter never downloads weights. Word timestamps and word probabilities are kept as token geometry and
confidence; the language is detected unless one is given, and a non-English unit is later reported as unsupported rather than parsed.
"""
from __future__ import annotations

import importlib
import math

from ..contract import AdapterError, RecognizedSource, TextUnit, Token, file_sha256, time_span

AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma", ".webm", ".mp4")


def whisper_available(model: str = "small") -> bool:
    try:
        importlib.import_module("faster_whisper")      # optional dependency, imported by name at call time
        importlib.import_module("faster_whisper.utils").download_model(model, local_files_only=True)
        return True
    except Exception:
        return False


class WhisperTranscriber:
    name = "faster-whisper"

    def __init__(self, model: str = "small", device: str = "cpu", compute_type: str = "int8", language: str | None = None, beam_size: int = 5,
                 local_files_only: bool = True, model_object=None):
        self.model_name, self.device, self.compute_type, self.language = model, device, compute_type, language
        self.beam_size, self.local_files_only = beam_size, local_files_only
        self._model = model_object          # injectable for tests

    def _load(self):
        if self._model is None:
            try:
                WhisperModel = importlib.import_module("faster_whisper").WhisperModel
                self._model = WhisperModel(self.model_name, device=self.device, compute_type=self.compute_type, local_files_only=self.local_files_only)
            except Exception as exc:
                raise AdapterError("could not load the Whisper model %r (offline cache only: %s)" % (self.model_name, exc)) from exc
        return self._model

    def transcribe(self, path: str, source_id: str) -> RecognizedSource:
        model = self._load()
        try:
            segments, info = model.transcribe(path, language=self.language, word_timestamps=True, beam_size=self.beam_size, vad_filter=False, temperature=0.0)
            segments = list(segments)
        except Exception as exc:
            raise AdapterError("speech recognition failed on %s: %s" % (path, exc)) from exc
        units, notes = [], []
        for i, seg in enumerate(segments):
            words = list(getattr(seg, "words", None) or [])
            text, tokens = "", []
            for w in words:
                piece = w.word
                if not text:
                    piece = piece.lstrip()
                start = len(text) + (len(piece) - len(piece.lstrip()))
                body = piece.strip()
                text += piece
                if body:
                    tokens.append(Token(start, start + len(body), time_span(w.start, w.end), float(w.probability)))
            text = text.rstrip()
            if not words:
                text = seg.text.strip()
                tokens = [Token(0, len(text), time_span(seg.start, seg.end), None)] if text else []
                notes.append("segment %d has no word timestamps; the whole segment is the evidence" % i)
            if not text:
                continue
            unit_conf = math.exp(seg.avg_logprob) if getattr(seg, "avg_logprob", None) is not None else None
            units.append(TextUnit("%s:s%d" % (source_id, i), len(units), text, tokens, unit_conf, getattr(info, "language", None),
                                  getattr(info, "language_probability", None), {"exact": False, "no_speech_prob": getattr(seg, "no_speech_prob", None),
                                                                                "t_start": float(seg.start), "t_end": float(seg.end)}))
        return RecognizedSource(source_id, "speech", path, file_sha256(path), self.name, "faster-whisper model=%s %s" % (self.model_name, self.compute_type),
                                units, False, {}, notes)

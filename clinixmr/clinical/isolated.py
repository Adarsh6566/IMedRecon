"""WORKER-SIDE ONLY. Reads one staged file in a restricted child process (clinixmr.clinical.sandbox) instead of inside the worker, and maps every way the child can go wrong onto the
three explicit non-results the runner already handles (Unsupported, EngineUnavailable, RecognitionFailed). Nothing the child says is trusted beyond JSON parsing: the answer is a plain
dict that the runner stores like any other artefact.
"""
import importlib.util
import json
import os

import clinixmr

from . import sandbox, worker

AUDIO_TYPES = {"wav", "mp3", "m4a", "flac", "ogg"}


def _limits(file_type, base):
    if file_type in AUDIO_TYPES:                                     # speech models need more memory and time than a page of text
        return sandbox.Limits(wall_seconds=base.wall_seconds * 5, cpu_seconds=base.cpu_seconds * 5, memory_bytes=max(base.memory_bytes, 6 << 30), max_processes=base.max_processes,
                              max_scratch_bytes=base.max_scratch_bytes, max_result_bytes=base.max_result_bytes, max_open_files=base.max_open_files)
    return base


class IsolatedEngines:
    """Used by `process_jobs` in place of the in-process engines. `isolated_read` is what the runner calls."""

    mode = "process"

    def __init__(self, whisper_model="small", limits=None, python_paths=None):
        self.whisper_model = whisper_model
        self.limits = limits or sandbox.Limits()
        self.paths = python_paths or [os.path.dirname(os.path.dirname(os.path.abspath(clinixmr.__file__))), os.path.dirname(os.path.dirname(os.path.abspath(importlib.util.find_spec("imedrecon").origin)))]
        self.last_controls = ()

    def isolated_read(self, staged_path, file_type, source_id):
        cmd, extra = sandbox.python_child("clinixmr.clinical.sandbox_child", ["--input", staged_path, "--type", file_type, "--sid", source_id, "--whisper", self.whisper_model], self.paths)
        out = sandbox.run(cmd, _limits(file_type, self.limits), extra_env=extra)
        self.last_controls = out.controls
        if not out.ok:
            raise worker.RecognitionFailed("recognition_failed", "sandbox_" + out.reason)
        try:
            answer = json.loads(out.result.decode("utf-8"))
            status = answer["status"]
        except (ValueError, KeyError, TypeError):
            raise worker.RecognitionFailed("recognition_failed", "sandbox_bad_result")
        if status == "ok" and isinstance(answer.get("dump"), dict):
            dump = answer["dump"]
            try:                                                      # the child is not trusted: the answer must load as a recognition artefact for exactly this file
                from . import artifacts
                artifacts.load_source(dump)
                if dump["source_id"] != source_id or not isinstance(dump["engine"], str):
                    raise ValueError("wrong source")
            except Exception:                                         # noqa: BLE001
                raise worker.RecognitionFailed("recognition_failed", "sandbox_bad_result")
            return dump
        if status == "unsupported":
            raise worker.Unsupported()
        if status == "engine_unavailable" and isinstance(answer.get("code"), str):
            raise worker.EngineUnavailable(answer["code"])
        if status == "failed" and isinstance(answer.get("code"), str):
            raise worker.RecognitionFailed(answer["code"], answer.get("detail", ""))
        raise worker.RecognitionFailed("recognition_failed", "sandbox_bad_result")

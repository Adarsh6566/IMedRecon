"""WORKER-SIDE ONLY. Reads one staged file in a restricted child process (clinixmr.clinical.sandbox) instead of inside the worker, and maps every way the child can go wrong onto the
three explicit non-results the runner already handles (Unsupported, EngineUnavailable, RecognitionFailed). Nothing the child says is trusted beyond JSON parsing: the answer is a plain
dict that the runner stores like any other artefact.
"""
import importlib.util
import json
import os
import shutil
import tempfile

import clinixmr

from . import fs_policy, fs_probe, sandbox, worker

AUDIO_TYPES = {"wav", "mp3", "m4a", "flac", "ogg"}


def _limits(file_type, base):
    if file_type in AUDIO_TYPES:                                     # speech models need more memory and time than a page of text
        return sandbox.Limits(wall_seconds=base.wall_seconds * 5, cpu_seconds=base.cpu_seconds * 5, memory_bytes=max(base.memory_bytes, 6 << 30), max_processes=base.max_processes,
                              max_scratch_bytes=base.max_scratch_bytes, max_result_bytes=base.max_result_bytes, max_open_files=base.max_open_files)
    return base


class IsolatedEngines:
    """Used by `process_jobs` in place of the in-process engines. `isolated_read` is what the runner calls."""

    mode = "process"

    def __init__(self, whisper_model="small", limits=None, python_paths=None, fs_mode="auto", asr_mode="off", asr_max_seconds=0):
        """fs_mode: "off" | "auto" | "required" (see clinixmr.clinical.sandbox). "required" never starts a decoder without the kernel-enforced filesystem policy.
        asr_mode: "off" (audio is never opened) | "experimental" (the I-4 validated speech configuration; see worker.Engines). asr_max_seconds: longest recording transcribed (0: no limit);
        the sandbox's wall-clock, CPU-time and address-space limits for audio apply on top."""
        self.whisper_model = whisper_model
        self.limits = limits or sandbox.Limits()
        self.fs_mode = fs_mode
        self.asr_mode, self.asr_max_seconds = asr_mode, int(asr_max_seconds or 0)
        self.package_dirs = [os.path.dirname(os.path.abspath(clinixmr.__file__)), os.path.dirname(os.path.abspath(importlib.util.find_spec("imedrecon").origin))]
        self.paths = python_paths or [os.path.dirname(d) for d in self.package_dirs]
        self.last_controls = ()

    def audit_label(self):
        """What actually isolated the last read, for the audit trail."""
        return "process+landlock" if any(c.startswith("fs_landlock") for c in self.last_controls) else "process"

    def asr_read_paths(self):
        """The read-only additions a speech decoder needs and no other decoder gets (found by the I-4 container validation): the model cache (the Hugging Face cache directory that holds
        the pinned model revision) and /proc/cpuinfo (ONNX Runtime, the voice-activity gate, aborts without it). Only paths that exist are listed."""
        home = os.environ.get("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface")
        return [p for p in (home, "/proc/cpuinfo") if os.path.exists(p)]

    def _policy(self, scratch, staged_path, extra_read=()):
        """The decoder may read: its one input file, the interpreter and libraries, and exactly the two code packages it needs (linked into its scratch directory, so the rest of the
        application tree, the storage directory and the secrets stay out of reach); it may write only in its scratch directory. `extra_read` is empty for every file type except
        audio with speech recognition switched on."""
        code = os.path.join(scratch, "code")
        os.makedirs(code, exist_ok=True)
        for name, target in (("clinixmr", self.package_dirs[0]), ("imedrecon", self.package_dirs[1])):
            os.symlink(target, os.path.join(code, name))
        return fs_policy.decoder_policy(scratch, staged_path, extra_read_exec=list(self.package_dirs) + list(extra_read))

    def isolated_read(self, staged_path, file_type, source_id, vocabulary=()):
        args = ["--input", staged_path, "--type", file_type, "--sid", source_id, "--whisper", self.whisper_model]
        speech = file_type in AUDIO_TYPES and self.asr_mode == "experimental"
        if file_type in AUDIO_TYPES and not speech:                    # speech recognition is off: the recording is never opened by any decoder
            raise worker.EngineUnavailable("asr_disabled")
        if speech:
            args += ["--asr", self.asr_mode]
            if self.asr_max_seconds:
                args += ["--asr-max-seconds", str(self.asr_max_seconds)]
            if vocabulary:
                args += ["--vocab", ",".join(vocabulary)]
        extra_read = self.asr_read_paths() if speech else ()
        restricted = self.fs_mode != "off" and sandbox.fs_isolation_possible()
        cmd, extra = sandbox.python_child("clinixmr.clinical.sandbox_child", args, [] if restricted else self.paths)
        out = sandbox.run(cmd, _limits(file_type, self.limits), extra_env=extra, fs_mode=self.fs_mode,
                          fs_policy=(lambda scratch: self._policy(scratch, staged_path, extra_read)) if self.fs_mode != "off" else None)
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


    # ------------------------------------------------------------------ self-test of the filesystem boundary (used at worker start-up and by `manage.py sandbox_selftest`)

    def selftest(self, storage_root, secret_paths=(), tcp=None, work_root=None, control=False):
        """Run the adversarial probes of `fs_probe` against THIS deployment's real targets (the real storage directory and its files, the real secret files, the database address) in a
        child restricted exactly like a decoder. Returns {"problems": [...], "results": {...}, "controls": (...), "not_enforced": (...)}; no problems means the boundary held.
        `control=True` runs the same probes WITHOUT the policy and expects them to succeed, which shows the probes can see a hole."""
        base = tempfile.mkdtemp(prefix="selftest-", dir=work_root or None)
        decoy_dir = tempfile.mkdtemp(prefix="selftest-decoy-")
        try:
            job = os.path.join(base, "job-1")
            os.makedirs(job)
            assigned, sibling = os.path.join(job, "input.bin"), os.path.join(job, "other-job-input.bin")
            for path in (assigned, sibling):
                with open(path, "wb") as fh:
                    fh.write(os.urandom(64))
            decoy = os.path.join(decoy_dir, "another-patients-record")
            with open(decoy, "wb") as fh:
                fh.write(b"decoy")
            program = os.path.join(base, "not-allowed-to-run.sh")
            with open(program, "w") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(program, 0o755)
            stored = []
            objects = os.path.join(storage_root, "objects")
            for dirpath, _dirs, files in os.walk(objects):
                stored += [os.path.join(dirpath, f) for f in files]
                if len(stored) >= 3:
                    break
            files = [decoy] + [p for p in secret_paths if os.path.isfile(p)] + stored[:3]
            dirs = [d for d in {storage_root, objects, os.path.dirname(base), *[os.path.dirname(p) for p in secret_paths]} if os.path.isdir(d)]
            writable = [d for d in (job, os.path.dirname(base), storage_root, objects) if os.path.isdir(d)]
            cfg = fs_probe.config(assigned, sibling, files, sorted(dirs), writable, exec_target=program, tcp=tcp)
            builder = lambda scratch: fs_policy.decoder_policy(scratch, assigned)          # noqa: E731
            mode = "off" if control else ("required" if self.fs_mode == "required" else "auto")
            results, outcome = fs_probe.run_probes(sandbox, builder, mode, cfg)
            if results is None:
                return {"problems": ["the probe child did not run: %s %s" % (outcome.reason, outcome.stderr_tail[-200:])], "results": {}, "controls": outcome.controls,
                        "not_enforced": outcome.not_enforced}
            from . import landlock
            applied = any(c.startswith("fs_landlock") for c in outcome.controls)
            if not control and not applied:
                problems = ["the filesystem policy was not applied (%s)" % "; ".join(outcome.not_enforced)]
            else:
                problems = fs_probe.evaluate(results, cfg, landlock.abi_version(), control=control)
            return {"problems": problems, "results": results, "controls": outcome.controls, "not_enforced": outcome.not_enforced,
                    "targets": {"forbidden_files": files, "forbidden_dirs": sorted(dirs), "stored_uploads_among_them": len(stored[:3])}}
        finally:
            shutil.rmtree(base, ignore_errors=True)
            shutil.rmtree(decoy_dir, ignore_errors=True)

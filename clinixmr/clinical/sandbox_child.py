"""CHILD PROCESS ONLY (started by `clinixmr.clinical.isolated`, never imported by the platform). It opens one staged file with the existing reader and writes the recognition artefact
to $CLINIXMR_RESULT. It has no database connection, no Django settings and no secrets in its environment; the parent stores the result.

    python -m clinixmr.clinical.sandbox_child --input F --type png --sid S [--whisper small]

Exit codes: 0 answered (see the result file), 2 bad arguments, 3 unexpected error (class name on stderr, no message: it may quote file content).
"""
import argparse
import json
import os
import sys


def main(argv):
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--type", required=True)
    p.add_argument("--sid", required=True)
    p.add_argument("--whisper", default="small")
    p.add_argument("--asr", default="off")                       # off | experimental (see worker.Engines)
    p.add_argument("--vocab", default="")                        # comma-separated medication names for the speech prompt (sanitised again by the adapter)
    p.add_argument("--asr-max-seconds", type=int, default=0)     # longest recording that will be transcribed (0: no limit)
    try:
        a = p.parse_args(argv)
    except SystemExit:
        return 2
    out = os.environ.get("CLINIXMR_RESULT")
    if not out:
        return 2
    from clinixmr.clinical import artifacts, worker
    try:
        vocabulary = tuple(v for v in a.vocab.split(",") if v)
        source = worker.recognise(worker.Engines(a.whisper, asr_mode=a.asr if a.asr in worker.ASR_MODES else "off", asr_max_seconds=a.asr_max_seconds or None), a.input, a.type, a.sid, vocabulary=vocabulary)
        answer = {"status": "ok", "dump": artifacts.dump_source(source)}
    except worker.Unsupported:
        answer = {"status": "unsupported"}
    except worker.EngineUnavailable as exc:
        answer = {"status": "engine_unavailable", "code": exc.code}
    except worker.RecognitionFailed as exc:
        answer = {"status": "failed", "code": exc.code, "detail": exc.detail}
    except Exception as exc:                                       # noqa: BLE001
        sys.stderr.write("unexpected error: %s\n" % type(exc).__name__)
        return 3
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(answer, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

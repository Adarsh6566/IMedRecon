"""The worker entry point: a separate process from the web server.

    python manage.py process_jobs            # run until interrupted, polling the queue
    python manage.py process_jobs --once     # drain the queue and exit

It claims jobs from the database, opens uploaded files (the only place decoders run), and writes immutable machine results. Several workers can run at once.
Uploaded files are opened by a restricted child process (clinixmr.clinical.sandbox: scrubbed environment, scratch directory, time/memory/process limits, on Linux a network
namespace where available). The worker itself still has the database credentials; it must run inside an operating-system sandbox/container for network and file isolation.
"""
import logging
import os
import socket
import threading
import time

from django.core.management.base import BaseCommand


def start_heartbeat(path, interval=10.0):
    def beat():
        while True:
            try:
                with open(path, "w") as fh:
                    fh.write(str(int(time.time())))
            except OSError:
                pass
            time.sleep(interval)
    threading.Thread(target=beat, name="heartbeat", daemon=True).start()


class Command(BaseCommand):
    help = "Worker: read queued documents and analyse cases."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="drain the queue and exit")
        parser.add_argument("--poll", type=float, default=2.0, help="seconds between polls when idle")
        parser.add_argument("--max-jobs", type=int, default=None)
        parser.add_argument("--whisper-model", default="small")

    def preflight(self, engines, settings):
        """Before taking any job: prove, with the adversarial probes and this deployment's real files and secrets, that the decoder cannot reach them. With
        CLINIXMR_FS_ISOLATION=required a failure stops the worker (the container never becomes healthy); with auto it is logged."""
        from django.core.management.base import CommandError
        from clinixmr.processing.management.commands.sandbox_selftest import run_selftest
        if settings.FS_ISOLATION == "off":
            logging.getLogger("clinixmr.worker").warning("filesystem isolation of the decoder is OFF")
            return
        report = run_selftest(engines)
        log = logging.getLogger("clinixmr.worker")
        if report["problems"]:
            for problem in report["problems"]:
                log.error("decoder boundary self-test: %s", problem)
            if settings.FS_ISOLATION == "required":
                raise CommandError("the decoder filesystem boundary does not hold; the worker will not start")
        else:
            log.info("decoder boundary self-test passed", extra={"controls": ",".join(report["controls"])})

    def verify_speech_model(self, settings):
        """With speech recognition switched on, the model the worker will load must be exactly the pinned one: otherwise the worker does not start (it never offers a feature it can not
        deliver or whose weights are not the validated ones). Logs the revision and the digest of the weights."""
        from django.core.management.base import CommandError
        from clinixmr.clinical import asr_model
        log = logging.getLogger("clinixmr.worker")
        report = asr_model.verify()
        if not report["ok"]:
            for problem in report["problems"]:
                log.error("speech model: %s", problem)
            raise CommandError("CLINIXMR_ASR_MODE=experimental but the pinned speech model is not available intact; the worker will not start (set CLINIXMR_ASR_MODE=off to run without speech recognition)")
        log.info("speech model verified", extra={"repo": report["repo"], "revision": report["revision"], "model_bin_sha256": report["files"].get("model.bin", "")})

    def handle(self, *args, once, poll, max_jobs, whisper_model, **options):
        from django.conf import settings
        from django.core.exceptions import ImproperlyConfigured
        from clinixmr.processing import runner
        if settings.ASR_MODE == "experimental":
            self.verify_speech_model(settings)
        if settings.WORKER_ISOLATION == "process":
            from clinixmr.clinical.isolated import IsolatedEngines     # imported here: only the worker process loads the intelligence readers
            engines = IsolatedEngines(whisper_model, fs_mode=settings.FS_ISOLATION, asr_mode=settings.ASR_MODE, asr_max_seconds=settings.ASR_MAX_AUDIO_SECONDS)      # every uploaded file is opened by a restricted child process, not by this one
            self.preflight(engines, settings)
        elif settings.WORKER_ISOLATION == "none":
            from clinixmr.clinical.worker import Engines
            engines = Engines(whisper_model, asr_mode=settings.ASR_MODE, asr_max_seconds=settings.ASR_MAX_AUDIO_SECONDS)      # development only: readers run inside the worker (settings.prod refuses this)
        else:
            raise ImproperlyConfigured("CLINIXMR_WORKER_ISOLATION must be 'process' or 'none'")
        worker_id = "%s-%d" % (socket.gethostname()[:40], os.getpid())
        beat = os.environ.get("CLINIXMR_HEARTBEAT_FILE")
        if beat:
            start_heartbeat(beat)                                       # a thread: it proves the process is alive even during a long job; stuck jobs are visible through `queue_status`
        logging.getLogger("clinixmr.worker").info("worker started", extra={"worker": worker_id, "isolation": settings.WORKER_ISOLATION})
        total = 0
        while True:
            n = runner.work(worker_id, engines, max_jobs=None if max_jobs is None else max_jobs - total)
            total += n
            if once or (max_jobs is not None and total >= max_jobs):
                break
            if n == 0:
                time.sleep(poll)
        self.stdout.write("worker %s processed %d job(s)" % (worker_id, total))

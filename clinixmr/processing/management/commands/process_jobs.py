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

    def handle(self, *args, once, poll, max_jobs, whisper_model, **options):
        from django.conf import settings
        from django.core.exceptions import ImproperlyConfigured
        from clinixmr.processing import runner
        if settings.WORKER_ISOLATION == "process":
            from clinixmr.clinical.isolated import IsolatedEngines     # imported here: only the worker process loads the intelligence readers
            engines = IsolatedEngines(whisper_model)                   # every uploaded file is opened by a restricted child process, not by this one
        elif settings.WORKER_ISOLATION == "none":
            from clinixmr.clinical.worker import Engines
            engines = Engines(whisper_model)                           # development only: readers run inside the worker (settings.prod refuses this)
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

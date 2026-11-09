"""The worker entry point: a separate process from the web server.

    python manage.py process_jobs            # run until interrupted, polling the queue
    python manage.py process_jobs --once     # drain the queue and exit

It claims jobs from the database, opens uploaded files (the only place decoders run), and writes immutable machine results. Several workers can run at once.
This is NOT a sandbox: it runs with the application's privileges; the restricted worker image of architecture A.7 / F.6 is a later milestone.
"""
import os
import socket
import time

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Worker: read queued documents and analyse cases."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="drain the queue and exit")
        parser.add_argument("--poll", type=float, default=2.0, help="seconds between polls when idle")
        parser.add_argument("--max-jobs", type=int, default=None)
        parser.add_argument("--whisper-model", default="small")

    def handle(self, *args, once, poll, max_jobs, whisper_model, **options):
        from clinixmr.clinical.worker import Engines          # imported here: only the worker process loads the intelligence readers
        from clinixmr.processing import runner
        engines = Engines(whisper_model)
        worker_id = "%s-%d" % (socket.gethostname()[:40], os.getpid())
        total = 0
        while True:
            n = runner.work(worker_id, engines, max_jobs=None if max_jobs is None else max_jobs - total)
            total += n
            if once or (max_jobs is not None and total >= max_jobs):
                break
            if n == 0:
                time.sleep(poll)
        self.stdout.write("worker %s processed %d job(s)" % (worker_id, total))

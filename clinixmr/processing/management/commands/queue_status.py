"""Queue and worker visibility for operators and monitors. Prints one JSON object (counts and ages only; no case, document or user data).

    python manage.py queue_status
    python manage.py queue_status --max-queued-age 300 --fail-on-stale     # exit status 1 when the queue looks stuck

Stuck means: a job has waited longer than the limit, or a job is "running" past its lease (its worker died and nothing has reclaimed it yet), or a job has failed in the window.
"""
import datetime
import json

from django.core.management.base import BaseCommand
from django.db.models import Count
from django.utils import timezone

from clinixmr.processing.models import Job

# job outcomes that mean "this file cannot be read on this deployment" (explicit non-results), as opposed to something going wrong
EXPECTED_NON_RESULTS = {"unsupported_format", "ocr_unavailable", "pdf_engine_unavailable", "asr_unavailable", "asr_disabled", "audio_too_long"}


class Command(BaseCommand):
    help = "Print queue statistics as JSON; optionally exit non-zero when the queue looks stuck."

    def add_arguments(self, parser):
        parser.add_argument("--max-queued-age", type=int, default=600, help="seconds a job may wait before the queue counts as stuck")
        parser.add_argument("--window-hours", type=int, default=24)
        parser.add_argument("--fail-on-stale", action="store_true")

    def handle(self, *args, max_queued_age, window_hours, fail_on_stale, **options):
        now = timezone.now()
        counts = {r["state"]: r["n"] for r in Job.objects.values("state").annotate(n=Count("id"))}
        oldest = Job.objects.filter(state="queued").order_by("created_at").values_list("created_at", flat=True).first()
        age = int((now - oldest).total_seconds()) if oldest else 0
        expired = Job.objects.filter(state="running", lease_until__lt=now).count()
        since = now - datetime.timedelta(hours=window_hours)
        recent = {(r["outcome"] or "unknown"): r["n"] for r in Job.objects.filter(state="failed", finished_at__gte=since).values("outcome").annotate(n=Count("id"))}
        non_results = {k: v for k, v in recent.items() if k in EXPECTED_NON_RESULTS}          # a file nobody can read here is an answer, not a malfunction
        failed = {k: v for k, v in recent.items() if k not in EXPECTED_NON_RESULTS}
        problems = []
        if age > max_queued_age:
            problems.append("queued_too_long")
        if expired:
            problems.append("running_past_lease")
        if failed:
            problems.append("recent_failures")
        report = {"queued": counts.get("queued", 0), "running": counts.get("running", 0), "succeeded": counts.get("succeeded", 0), "failed_total": counts.get("failed", 0),
                  "oldest_queued_seconds": age, "running_past_lease": expired, "failed_in_window": failed, "explicit_non_results_in_window": non_results, "window_hours": window_hours, "problems": problems}
        self.stdout.write(json.dumps(report, sort_keys=True))
        if fail_on_stale and problems:
            raise SystemExit(1)

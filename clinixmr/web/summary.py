"""What a reader needs to see about a case at a glance: files by state, whether the worker is busy, the latest analysis and the review queue. Read-only; web process only (no pipeline import)."""
from django.db.models import Count

from clinixmr.documents.models import Document
from clinixmr.processing import review
from clinixmr.processing.models import AnalysisRun, Finding, Job

WAITING_STATES = ("queued", "recognising")
FAILED_STATES = ("failed", "unsupported", "engine_unavailable")


def case_summary(case) -> dict:
    states = {r["state"]: r["n"] for r in Document.objects.filter(case=case).values("state").annotate(n=Count("id"))}
    run = AnalysisRun.objects.filter(case=case).order_by("-number").first()
    out = {"case": case, "files": sum(states.values()), "waiting": sum(states.get(s, 0) for s in WAITING_STATES), "failed": sum(states.get(s, 0) for s in FAILED_STATES),
           "read": states.get("recognised", 0), "not_queued": states.get("stored", 0), "states": states, "run": run,
           "busy": Job.objects.filter(case=case, state__in=("queued", "running")).count(), "findings": 0, "to_review": 0, "speech": 0, "speech_to_review": 0, "reviewed": 0,
           "complete": bool(run and run.snapshot.get("complete"))}
    if run is not None:
        rows = list(Finding.objects.filter(run=run, routine=False))
        states_by_key = review.states_for(case, rows)
        out["findings"] = len(rows)
        for f in rows:
            open_ = states_by_key[f.key]["state"] in ("machine", "superseded")
            asr = review.is_asr_derived(f.payload)
            out["to_review"] += 1 if open_ else 0
            out["reviewed"] += 0 if open_ else 1
            out["speech"] += 1 if asr else 0
            out["speech_to_review"] += 1 if (asr and open_) else 0
    out["next"] = next_step(out)
    return out


def next_step(s) -> str:
    """One plain sentence on what to do next with this case."""
    if s["files"] == 0:
        return "Upload the first file."
    if s["waiting"] or s["busy"]:
        return "The worker is reading files; the analysis runs when the last one is done."
    if s["failed"]:
        return "%d file%s could not be read: open Processing to see why and to retry." % (s["failed"], "" if s["failed"] == 1 else "s")
    if s["run"] is None:
        return "No analysis yet: open Processing and analyse what has been read."
    if s["to_review"]:
        return "%d finding%s waiting for a reviewer%s." % (s["to_review"], "" if s["to_review"] == 1 else "s", " (%d rest on experimental speech recognition)" % s["speech_to_review"] if s["speech_to_review"] else "")
    return "Every finding has a decision."

"""Views of machine results and the human review of them. They read persisted rows only: the web process never runs the pipeline and never imports it. Machine results are never
edited; a reviewer's decision is a separate append-only record (`review.py`) that only an explicit reviewer request creates."""
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from clinixmr.cases.authz import allowed_actions, case_view
from clinixmr.documents.models import Document

from . import review
from .models import AnalysisRun, Finding, RecognitionArtifact

GROUPS = [("contradictions", "Contradictions"), ("recognition_errors", "Possible recognition errors"), ("temporal_changes", "Temporal changes"),
          ("unresolved", "Unresolved"), ("missing", "Missing information"), ("agreements", "Agreements")]
GROUP_TITLES = dict(GROUPS)
STATE_LABELS = {"unsupported": "unsupported format", "engine_unavailable": "reader not available", "failed": "could not be read", "queued": "waiting to be read", "recognising": "being read",
                "stored": "not queued", "no_encounter": "no encounter"}


def latest_run(case):
    return AnalysisRun.objects.filter(case=case).order_by("-number").first()


def mark_evidence(text, span):
    """(before, evidence, after) around the evidence span, or the whole text when the span is not usable."""
    text = text or ""
    if isinstance(span, (list, tuple)) and len(span) == 2 and 0 <= span[0] < span[1] <= len(text):
        return text[:span[0]], text[span[0]:span[1]], text[span[1]:]
    return text, "", ""


@case_view("view")
@require_GET
def finding_list(request, case):
    run = latest_run(case)
    from .jobs import case_unsettled
    ctx = {"case": case, "run": run, "groups": GROUPS, "docs": Document.objects.filter(case=case), "unsettled": case_unsettled(case.pk),
           "runs": [{"number": r.number, "created_at": r.created_at, "findings": r.finding_count, "documents": len(r.snapshot.get("documents", {})), "complete": r.snapshot.get("complete")}
                    for r in AnalysisRun.objects.filter(case=case)]}
    if run is not None:
        in_run = run.snapshot.get("documents", {})
        listed_out = {e["document_id"] for e in run.snapshot.get("excluded_documents", [])}
        engines = run.pipeline.get("engines", {})
        ctx["inputs"] = [{"id": i, "name": d["name"], "encounter": d["encounter"], "date": d["encounter_date"], "file_type": d["file_type"], "sha": d["sha256"][:12],
                          "engine": engines.get(i, {}).get("engine"), "engine_version": engines.get(i, {}).get("engine_version"), "units": engines.get(i, {}).get("units")}
                         for i, d in sorted(in_run.items(), key=lambda kv: (kv[1]["encounter_date"], kv[1]["name"]))]
        ctx["not_in_run"] = [d for d in Document.objects.filter(case=case).select_related("encounter").order_by("uploaded_at") if str(d.pk) not in in_run and str(d.pk) not in listed_out]
        ctx["complete"] = bool(run.snapshot.get("complete"))
        show_routine = request.GET.get("routine") == "1"
        rows = Finding.objects.filter(run=run)
        ctx["routine_count"] = rows.filter(routine=True).count()
        if not show_routine:
            rows = rows.filter(routine=False)
        by_group = {g: [] for g, _ in GROUPS}
        listed = list(rows.order_by("group", "title"))
        states = review.states_for(case, listed)
        for f in listed:
            f.review, f.asr = states[f.key], review.is_asr_derived(f.payload)
            by_group.setdefault(f.group, []).append(f)
        ctx["queue"] = {"unreviewed": sum(1 for f in listed if states[f.key]["state"] in ("machine", "superseded")), "asr": sum(1 for f in listed if f.asr),
                        "asr_unreviewed": sum(1 for f in listed if f.asr and states[f.key]["state"] in ("machine", "superseded"))}
        want = request.GET.get("review") if request.GET.get("review") in ("open", "reviewed") else ""           # a display filter only: the counts above are over the whole list
        if want:
            is_open = lambda f: states[f.key]["state"] in ("machine", "superseded")                          # noqa: E731
            by_group = {g: [f for f in fs if is_open(f) == (want == "open")] for g, fs in by_group.items()}
        ctx["review_filter"] = want
        ctx.update({"by_group": [(g, t, by_group.get(g, [])) for g, t in GROUPS], "show_routine": show_routine, "excluded": run.snapshot.get("excluded_documents", []),
                    "state_labels": STATE_LABELS, "pipeline": run.pipeline, "total": run.finding_count})
    return render(request, "web/processing/findings.html", ctx)


def _finding_or_404(case, key):
    run = latest_run(case)
    finding = Finding.objects.filter(run=run, key=key).first() if run and "\x00" not in key else None   # PostgreSQL rejects NUL in text: that key cannot exist, so it is a 404, not a 500
    if finding is None:                                         # also covers a key that only exists in an older run or another case
        raise Http404
    return run, finding


def _finding_context(request, case, run, finding, error=None, form=None):
    p = finding.payload
    docs = run.snapshot.get("documents", {})
    cards = []
    for ev in p.get("evidence", []):
        src = ev.get("source") or {}
        doc = docs.get(src.get("name"), {})
        before, hit, after = mark_evidence(ev.get("recognized_text"), ev.get("span"))
        art = run.pipeline.get("engines", {}).get(src.get("name"), {})
        speech = src.get("modality") == "speech"
        notes = []
        if speech and art.get("artifact"):
            row = RecognitionArtifact.objects.filter(pk=art["artifact"]).only("source_json").first()
            notes = [n for n in ((row.source_json or {}).get("notes") or [])][:8] if row else []
        conf = ev.get("confidence")
        cards.append({"ev": ev, "document_id": src.get("name"), "document_name": doc.get("name", "(document no longer in this run)"), "encounter": doc.get("encounter"), "before": before, "hit": hit,
                      "after": after, "engine": art.get("engine") or src.get("engine"), "engine_version": art.get("engine_version"), "artifact": art.get("artifact"), "file_type": doc.get("file_type"),
                      "speech": speech, "asr_notes": notes, "low_confidence": speech and (conf is None or conf < 0.85)})
    decisions = review.history(case, finding.key)
    allowed = allowed_actions(request.user, case)
    asr = review.is_asr_derived(p)
    return {"case": case, "run": run, "f": finding, "p": p, "cards": cards, "group_title": GROUP_TITLES.get(finding.group, finding.group), "can_download": "download_original" in allowed,
            "pipeline": run.pipeline, "decisions": decisions, "review": review.state_of(decisions, finding.fingerprint), "can_decide": "decide" in allowed, "asr": asr,
            "asr_notice": review.ASR_NOTICE, "status_sensitive": review.status_sensitive(p, finding.kind), "status_values": review.STATUS_VALUES, "error": error, "form": form or {}}


@case_view("view")
@require_GET
def finding_detail(request, case, key):
    run, finding = _finding_or_404(case, key)
    return render(request, "web/processing/finding.html", _finding_context(request, case, run, finding))


@case_view("decide")
@require_POST
def decide(request, case, key):
    """Record a reviewer's decision about this finding of the latest run. The only code path that creates a decision."""
    run, finding = _finding_or_404(case, key)
    post = request.POST
    try:
        review.record(request.user, case, run, finding, post.get("action", ""), post.get("corrected_value", ""), post.get("note", ""), post.get("asr_checked") == "on")
    except review.ReviewError as exc:
        return render(request, "web/processing/finding.html", _finding_context(request, case, run, finding, error=str(exc), form=post), status=400)
    return redirect("processing:finding", case_id=case.pk, key=finding.key)


# ------------------------------------------------------------------ processing status and retry

CATEGORIES = {"queued": ("Queued", "queued"), "recognising": ("Processing", "processing"), "recognised": ("Completed", "completed"), "unsupported": ("Failed", "failed"),
              "engine_unavailable": ("Failed", "failed"), "failed": ("Failed", "failed"), "stored": ("Not queued", "idle")}


DETAIL_HELP = {"asr_disabled": "Speech recognition is switched off on this installation (it is experimental). The recording is stored but was not transcribed; nothing was invented from it.",
               "asr_unavailable": "Speech recognition is switched on but the model is not available to the worker. The recording was not transcribed; retry once the worker has the model.",
               "audio_too_long": "This recording is longer than the limit for speech recognition on this installation. It was not transcribed; split it into shorter recordings and upload them.",
               "no_text_found": "No text was found in this file."}


def _status_context(request, case, error=None):
    from .jobs import ACTIVE, case_unsettled, retry_reason
    from .models import Job
    docs = list(Document.objects.filter(case=case).select_related("encounter", "uploaded_by").order_by("encounter__date", "uploaded_at"))
    latest = {}
    for j in Job.objects.filter(case=case, kind="recognise").order_by("created_at"):
        latest[j.document_id] = j
    run = latest_run(case)
    in_run = set((run.snapshot.get("documents") or {}).keys()) if run else set()
    rows, counts = [], {"queued": 0, "processing": 0, "completed": 0, "failed": 0, "idle": 0}
    for d in docs:
        label, cat = CATEGORIES.get(d.state, (d.state, "idle"))
        counts[cat] += 1
        j = latest.get(d.pk)
        why = retry_reason(d) if cat == "failed" else ("n/a",)
        rows.append({"doc": d, "label": label, "category": cat, "job": j, "attempts": j.attempts if j else 0, "retryable": cat == "failed" and why is None, "detail_help": DETAIL_HELP.get(d.status_detail),
                     "retry_note": None if why is None or cat != "failed" else why[1], "in_run": str(d.pk) in in_run})
    analyse_job = Job.objects.filter(case=case, kind="analyse").order_by("-created_at").first()
    return {"case": case, "rows": rows, "counts": counts, "run": run, "unsettled": case_unsettled(case.pk), "active_jobs": Job.objects.filter(case=case, state__in=ACTIVE).count(),
            "analyse_job": analyse_job, "error": error, "can_process": "process" in allowed_actions(request.user, case),
            "behind": [r["doc"] for r in rows if r["category"] == "completed" and run is not None and not r["in_run"]]}


@case_view("view")
@require_GET
def status(request, case):
    return render(request, "web/processing/status.html", _status_context(request, case))


@case_view("process")
@require_POST
def retry(request, case, document_id):
    from .jobs import RetryRefused, retry_document
    doc = Document.objects.filter(pk=document_id, case=case).first()
    if doc is None:
        raise Http404
    try:
        retry_document(doc.pk, request.user)
    except RetryRefused as exc:
        return render(request, "web/processing/status.html", _status_context(request, case, error=exc.message), status=409)
    return redirect("processing:status", case_id=case.pk)


@case_view("process")
@require_POST
def retry_all(request, case):
    from .jobs import retry_all as do_retry_all
    do_retry_all(case, request.user)
    return redirect("processing:status", case_id=case.pk)


@case_view("process")
@require_POST
def reanalyse(request, case):
    """Queue an analysis of what has been read so far. Harmless if nothing changed: the same inputs map to the same run and no new run is created."""
    from .jobs import enqueue_analyse
    enqueue_analyse(case.pk, request.user)
    return redirect("processing:status", case_id=case.pk)

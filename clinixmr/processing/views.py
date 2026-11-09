"""Read-only views of machine results. They read persisted rows only: the web process never runs the pipeline and never imports it. Human review is separate and not part of
this milestone: nothing here records or alters a decision."""
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.http import require_GET

from clinixmr.cases.authz import allowed_actions, case_view
from clinixmr.documents.models import Document

from .models import AnalysisRun, Finding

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
    ctx = {"case": case, "run": run, "groups": GROUPS, "docs": Document.objects.filter(case=case)}
    if run is not None:
        show_routine = request.GET.get("routine") == "1"
        rows = Finding.objects.filter(run=run)
        ctx["routine_count"] = rows.filter(routine=True).count()
        if not show_routine:
            rows = rows.filter(routine=False)
        by_group = {g: [] for g, _ in GROUPS}
        for f in rows.order_by("group", "title"):
            by_group.setdefault(f.group, []).append(f)
        ctx.update({"by_group": [(g, t, by_group.get(g, [])) for g, t in GROUPS], "show_routine": show_routine, "excluded": run.snapshot.get("excluded_documents", []),
                    "state_labels": STATE_LABELS, "pipeline": run.pipeline, "total": run.finding_count})
    return render(request, "web/processing/findings.html", ctx)


@case_view("view")
@require_GET
def finding_detail(request, case, key):
    run = latest_run(case)
    finding = Finding.objects.filter(run=run, key=key).first() if run else None
    if finding is None:                                         # also covers a key that only exists in an older run or another case
        raise Http404
    p = finding.payload
    docs = run.snapshot.get("documents", {})
    cards = []
    for ev in p.get("evidence", []):
        src = ev.get("source") or {}
        doc = docs.get(src.get("name"), {})
        before, hit, after = mark_evidence(ev.get("recognized_text"), ev.get("span"))
        art = run.pipeline.get("engines", {}).get(src.get("name"), {})
        cards.append({"ev": ev, "document_id": src.get("name"), "document_name": doc.get("name", "(document no longer in this run)"), "encounter": doc.get("encounter"), "before": before, "hit": hit,
                      "after": after, "engine": art.get("engine") or src.get("engine"), "engine_version": art.get("engine_version"), "artifact": art.get("artifact"), "file_type": doc.get("file_type")})
    can_download = "download_original" in allowed_actions(request.user, case)
    return render(request, "web/processing/finding.html", {"case": case, "run": run, "f": finding, "p": p, "cards": cards, "group_title": GROUP_TITLES.get(finding.group, finding.group),
                                                           "can_download": can_download, "pipeline": run.pipeline})

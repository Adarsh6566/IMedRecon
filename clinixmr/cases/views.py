"""Thin views: parse input, call authz and services, render. No clinical logic."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from clinixmr.processing.models import AnalysisRun

from . import services
from .authz import admin_case_view, allowed_actions, case_view, require_global
from .forms import CaseEditForm, CaseForm, GrantForm
from .models import Case, CaseAccess


def _finding_groups(case):
    from clinixmr.processing.models import AnalysisRun, Finding
    run = AnalysisRun.objects.filter(case=case).first()
    if run is None:
        return []
    return list(Finding.objects.filter(run=run, routine=False).values("group").annotate(n=Count("id")).order_by("group"))


def case_list(request):
    cases = Case.objects.for_user(request.user).select_related("created_by")
    return render(request, "web/cases/list.html", {"cases": cases, "can_create": request.user.role == "coordinator"})


@require_http_methods(["GET", "POST"])
def case_create(request):
    require_global(request.user, "create_case")
    form = CaseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        case = services.create_case(request.user, form.cleaned_data["label"])
        return redirect("cases:detail", case_id=case.pk)
    return render(request, "web/cases/form.html", {"form": form, "title": "New case", "submit": "Create case"})


@case_view("view")
def case_detail(request, case):
    actions = allowed_actions(request.user, case)
    members = CaseAccess.objects.filter(case=case).select_related("user").order_by("user__username")
    run = AnalysisRun.objects.filter(case=case).first()
    # The web image has no intelligence package (by design), so the web process must never import it: the data contract shown here is the one the latest analysis stored.
    pipeline = {"schema_version": (run.pipeline or {}).get("schema") if run else None}
    return render(request, "web/cases/detail.html", {"case": case, "can_edit": "edit" in actions, "can_see_activity": "view_activity" in actions, "members": members, "pipeline": pipeline,
                                                                 "document_count": case.documents.count(), "doc_states": list(case.documents.values("state").annotate(n=Count("id")).order_by("state")),
                                                                 "run": run, "finding_groups": _finding_groups(case)})


ACTIVITY_LABELS = {"case.created": "Case created", "case.updated": "Case edited", "document.uploaded": "File uploaded", "document.downloaded": "Original file downloaded",
                   "document.recognised": "File read", "document.not_recognised": "File could not be read", "analysis.run_created": "Analysis run created", "job.failed": "Processing job failed",
                   "review.decided": "Reviewer decision recorded", "access.denied": "Access denied", "case.access_granted": "Access granted", "case.access_revoked": "Access revoked",
                   "encounter.created": "Encounter created", "document.rejected": "Upload rejected", "job.queued": "Processing queued", "job.retried": "Processing retried",
                   "job.requeued": "Processing requeued (worker lost)", "job.superseded": "Processing job superseded"}
ACTIVITY_LIMIT = 300


@case_view("view_activity")
def case_activity(request, case):
    """The audit history of this case: who did what and when, newest first. The audit trail holds identifiers and non-content facts only (never file names, labels, notes or clinical values),
    so that is all this page can show. The hash chain itself is checked by `manage.py verify_integrity`."""
    from clinixmr.audit.models import AuditEvent
    events = list(AuditEvent.objects.filter(case_id=case.pk).order_by("-seq")[:ACTIVITY_LIMIT])
    names = {str(u.pk): u.display_name for u in get_user_model().objects.filter(pk__in={e.actor_id for e in events if e.actor_id})}
    rows = [{"seq": e.seq, "at": e.created_at, "type": e.type, "label": ACTIVITY_LABELS.get(e.type, e.type), "actor": names.get(str(e.actor_id), "system" if e.actor_id is None else "unknown user"),
             "details": ", ".join("%s=%s" % (k, v) for k, v in sorted(e.payload.items()) if v not in (None, ""))} for e in events]
    return render(request, "web/cases/activity.html", {"case": case, "rows": rows, "limit": ACTIVITY_LIMIT, "truncated": len(events) == ACTIVITY_LIMIT})


@case_view("edit")
@require_http_methods(["GET", "POST"])
def case_edit(request, case):
    form = CaseEditForm(request.POST or None, instance=case, initial={"label": case.label, "status": case.status})
    if request.method == "POST" and form.is_valid():
        services.update_case(request.user, case, form.cleaned_data["label"], form.cleaned_data["status"])
        return redirect("cases:detail", case_id=case.pk)
    return render(request, "web/cases/form.html", {"form": form, "title": "Edit case", "submit": "Save", "case": case})


@admin_case_view
@require_http_methods(["GET", "POST"])
def case_members(request, case):
    """Administrators grant and revoke membership. They see user names and roles, never case content."""
    form = GrantForm(request.POST or None, case=case)
    if request.method == "POST" and form.is_valid():
        services.grant_access(request.user, case, form.cleaned_data["user"])
        return redirect("cases:members", case_id=case.pk)
    members = CaseAccess.objects.filter(case=case).select_related("user").order_by("user__username")
    return render(request, "web/cases/members.html", {"case": case, "members": members, "form": form})


@admin_case_view
@require_POST
def case_member_revoke(request, case, user_id):
    user = get_user_model().objects.filter(pk=user_id).first()
    if user is None:
        raise Http404
    services.revoke_access(request.user, case, user)
    return redirect("cases:members", case_id=case.pk)


def access_overview(request):
    """Administrator: all cases by label with member counts, to reach the membership screens. No case content exists in this list."""
    require_global(request.user, "manage_access")
    from django.db.models import Count
    return render(request, "web/cases/access_overview.html", {"cases": Case.objects.annotate(n=Count("access")).order_by("label")})

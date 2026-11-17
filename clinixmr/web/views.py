from django.db.models import Count
from django.shortcuts import render

from clinixmr.accounts.models import Role
from clinixmr.cases.models import Case

from .summary import case_summary


def dashboard(request):
    user = request.user
    ctx = {"is_admin": user.role == Role.ADMIN}
    if user.role == Role.ADMIN:
        from django.contrib.auth import get_user_model
        ctx["user_counts"] = list(get_user_model().objects.filter(is_active=True).values("role").annotate(n=Count("id")).order_by("role"))   # counts only: administrators see no case data
    else:
        mine = Case.objects.for_user(user)
        rows = [case_summary(c) for c in mine.filter(status="open").order_by("-updated_at")[:8]]
        ctx["open_cases"] = mine.filter(status="open").count()
        ctx["archived_cases"] = mine.filter(status="archived").count()
        ctx["recent"] = mine.order_by("-updated_at")[:5]
        ctx["rows"] = rows
        ctx["totals"] = {"waiting": sum(r["waiting"] for r in rows), "failed": sum(r["failed"] for r in rows), "to_review": sum(r["to_review"] for r in rows),
                         "speech_to_review": sum(r["speech_to_review"] for r in rows)}
        ctx["can_create"] = user.role == Role.COORDINATOR
        ctx["is_reviewer"] = user.role == Role.REVIEWER
    return render(request, "web/dashboard.html", ctx)

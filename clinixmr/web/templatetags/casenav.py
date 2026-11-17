"""The case sub-navigation (breadcrumb and tabs) shared by every page of a case. Only tabs the user's role may open are shown."""
from django import template

from clinixmr.cases.authz import allowed_actions

register = template.Library()


@register.inclusion_tag("web/_casenav.html", takes_context=True)
def case_nav(context, case, active):
    request = context["request"]
    actions = allowed_actions(request.user, case)
    return {"case": case, "active": active, "can_activity": "view_activity" in actions}

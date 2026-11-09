"""Case operations. Audit payloads hold ids only (never the label)."""
from django.db import transaction

from clinixmr.audit import services as audit

from .models import Case, CaseAccess


@transaction.atomic
def create_case(actor, label, retention_until=None):
    case = Case.objects.create(label=label, created_by=actor, retention_until=retention_until)
    CaseAccess.objects.create(case=case, user=actor, granted_by=actor)
    audit.record("case.created", actor=actor, case=case)
    return case


def update_case(actor, case, label, status):
    changed = [f for f, new in (("label", label), ("status", status)) if getattr(case, f) != new]
    case.label, case.status = label, status
    case.save()
    audit.record("case.updated", actor=actor, case=case, fields=changed)
    return case


@transaction.atomic
def grant_access(actor, case, user):
    access, created = CaseAccess.objects.get_or_create(case=case, user=user, defaults={"granted_by": actor})
    if created:
        audit.record("case.access_granted", actor=actor, case=case, user=str(user.pk))
    return access, created


@transaction.atomic
def revoke_access(actor, case, user):
    n, _ = CaseAccess.objects.filter(case=case, user=user).delete()
    if n:
        audit.record("case.access_revoked", actor=actor, case=case, user=str(user.pk))
    return bool(n)


def create_encounter(actor, case, label, date):
    from .models import Encounter
    enc = Encounter.objects.create(case=case, label=label, date=date, created_by=actor)
    audit.record("encounter.created", actor=actor, case=case, encounter=str(enc.pk))
    return enc

import uuid

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class CaseQuerySet(models.QuerySet):
    def for_user(self, user):
        """The only way to list cases: those the user is an explicit member of. Administrators are not members by default (separation of duties); anonymous users get nothing."""
        if user is None or not getattr(user, "is_authenticated", False) or not user.is_active:
            return self.none()
        return self.filter(access__user=user).distinct()


class Case(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=80, help_text="A pseudonymous case label. Do not enter names, dates of birth or record numbers.")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    retention_until = models.DateField(null=True, blank=True)
    objects = CaseQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(Lower("label"), name="case_label_unique_ci"),
            models.CheckConstraint(condition=models.Q(status__in=["open", "archived"]), name="case_status_valid"),
        ]
        indexes = [models.Index(fields=["status", "created_at"])]

    def __str__(self):
        return self.label


class CaseAccess(models.Model):
    """Explicit membership. What a member may do is decided by the user's role in `cases.authz`."""
    id = models.BigAutoField(primary_key=True)
    case = models.ForeignKey(Case, on_delete=models.CASCADE, related_name="access")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="case_access")
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["case", "user"], name="case_access_unique")]
        indexes = [models.Index(fields=["user", "case"])]


class Encounter(models.Model):
    """A visit or episode of a case. Documents belong to an encounter; the order of encounters (by date, then label) is the order the timeline and reconciliation see."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="encounters")
    label = models.CharField(max_length=40, help_text="A short label such as E1 or Visit-2025-01. No patient identifiers.")
    date = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["date", "label"]
        constraints = [models.UniqueConstraint(fields=["case", "label"], name="encounter_label_unique_per_case")]
        indexes = [models.Index(fields=["case", "date"])]

    def __str__(self):
        return "%s (%s)" % (self.label, self.date)

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone


class Role(models.TextChoices):
    ADMIN = "admin", "Administrator"
    COORDINATOR = "coordinator", "Coordinator"
    REVIEWER = "reviewer", "Reviewer"
    AUDITOR = "auditor", "Auditor"
    VIEWER = "viewer", "Viewer"


class UserManager(BaseUserManager):
    use_in_migrations = False

    def create_user(self, username, password, role=Role.VIEWER, display_name="", can_approve=False, must_change_password=False):
        if not password:
            raise ValueError("a password is required")
        user = self.model(username=username.strip().lower(), role=role, display_name=display_name or username, can_approve=can_approve, must_change_password=must_change_password)
        user.set_password(password)
        user.full_clean(exclude=["password"])
        user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    """A person who signs in. No Django-admin flags: there is no admin site and no Django permission system; what a user may do is decided in `cases.authz`."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username = models.CharField(max_length=64, unique=True, validators=[RegexValidator(r"^[a-z0-9][a-z0-9._-]{2,63}$", "3-64 characters: lower-case letters, digits, . _ -")])
    display_name = models.CharField(max_length=80)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.VIEWER)
    can_approve = models.BooleanField(default=False)                 # capability of a Reviewer (second reviewer); not used until P-5
    is_active = models.BooleanField(default=True)
    must_change_password = models.BooleanField(default=False)
    failed_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["display_name"]
    objects = UserManager()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(role__in=[r.value for r in Role]), name="user_role_valid"),
            models.CheckConstraint(condition=models.Q(can_approve=False) | models.Q(role="reviewer"), name="user_can_approve_only_reviewer"),
        ]

    def __str__(self):
        return self.username

    @property
    def is_admin(self):
        return self.role == Role.ADMIN


class MfaDevice(models.Model):
    """The user's authenticator. `secret_enc` is the TOTP secret encrypted at rest (accounts.crypto) with the user id as associated data; `pending_secret_enc` is a secret shown during
    enrolment that has not yet been proved with a code. `last_used_step` is the newest accepted time step: a code for that step or an older one is a replay and is refused."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="mfa")
    secret_enc = models.TextField(blank=True)
    pending_secret_enc = models.TextField(blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_used_step = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)


class RecoveryCode(models.Model):
    """One single-use recovery code, stored only as a salted slow hash. A set is a `batch`; making a new set revokes every earlier code."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="recovery_codes")
    batch = models.UUIDField()
    code_hash = models.CharField(max_length=255)
    created_at = models.DateTimeField(default=timezone.now)
    used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "used_at", "revoked_at"])]

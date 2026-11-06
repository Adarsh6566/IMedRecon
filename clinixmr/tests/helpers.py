import time
import uuid

from django.contrib.auth import get_user_model

from clinixmr.accounts.models import Role
from clinixmr.cases import services as case_services

PASSWORD = "correct horse battery staple 42"


def make_user(username, role=Role.VIEWER, **kw):
    return get_user_model().objects.create_user(username, PASSWORD, role=role, display_name=username.title(), **kw)


def sign_in(client, user):
    """A session as sign-in would create it (including the absolute-lifetime anchor)."""
    client.force_login(user)
    session = client.session
    session["started_at"] = int(time.time())
    session.save()
    return client


def make_case(owner, label=None):
    return case_services.create_case(owner, label or "CASE-%s" % uuid.uuid4().hex[:8])

from django.contrib.auth import get_user_model


class PasswordBackend:
    """Password check only. Lockout, throttling and auditing are done by accounts.services.sign_in, which is the only caller of authenticate()."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or not password:
            return None
        User = get_user_model()
        try:
            user = User.objects.get(username=username.strip().lower())
        except User.DoesNotExist:
            return None
        if user.is_active and user.check_password(password):
            return user
        return None

    def get_user(self, user_id):
        User = get_user_model()
        try:
            user = User.objects.get(pk=user_id)
        except (User.DoesNotExist, ValueError):
            return None
        return user if user.is_active else None

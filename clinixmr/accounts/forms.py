from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm  # noqa: F401  (re-exported for the account view)
from django.contrib.auth.password_validation import validate_password

from .models import Role


class LoginForm(forms.Form):
    username = forms.CharField(max_length=64, strip=True, widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}))
    password = forms.CharField(max_length=256, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class MfaCodeForm(forms.Form):
    code = forms.CharField(max_length=40, strip=True, label="Authenticator code or recovery code", widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "autofocus": True}))


class EnrolForm(forms.Form):
    password = forms.CharField(max_length=256, strip=False, label="Your password", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    code = forms.CharField(max_length=12, strip=True, label="Code from the authenticator", widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}))


class RegenerateForm(forms.Form):
    password = forms.CharField(max_length=256, strip=False, label="Your password", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    code = forms.CharField(max_length=12, strip=True, label="Current authenticator code", widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}))


class UserCreateForm(forms.Form):
    username = forms.CharField(max_length=64, help_text="3-64 characters: lower-case letters, digits, . _ -")
    display_name = forms.CharField(max_length=80)
    role = forms.ChoiceField(choices=Role.choices)
    can_approve = forms.BooleanField(required=False, help_text="Reviewers only: may act as second reviewer (used from a later milestone).")
    password = forms.CharField(strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}), help_text="Initial password; the user must change it at first sign-in.")

    def clean_username(self):
        name = self.cleaned_data["username"].strip().lower()
        if get_user_model().objects.filter(username=name).exists():
            raise forms.ValidationError("That username is taken.")
        return name

    def clean(self):
        data = super().clean()
        if data.get("password") and data.get("username"):
            probe = get_user_model()(username=data["username"], display_name=data.get("display_name", ""))
            validate_password(data["password"], probe)
        if data.get("can_approve") and data.get("role") != Role.REVIEWER:
            self.add_error("can_approve", "Only reviewers can be second reviewers.")
        return data


class RoleForm(forms.Form):
    role = forms.ChoiceField(choices=Role.choices)
    can_approve = forms.BooleanField(required=False)

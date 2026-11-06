from django import forms
from django.contrib.auth import get_user_model

from .models import Case


class CaseForm(forms.Form):
    label = forms.CharField(max_length=80, strip=True, help_text="A pseudonymous label (for example DEMO-014). Do not enter names, dates of birth or record numbers.")

    def clean_label(self):
        label = self.cleaned_data["label"]
        qs = Case.objects.filter(label__iexact=label)
        if getattr(self, "instance", None) is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("That label is already in use.")      # visible to any coordinator: labels are not secret within the organisation, patient data must not be in them
        return label

    def __init__(self, *args, instance=None, **kwargs):
        self.instance = instance
        super().__init__(*args, **kwargs)


class CaseEditForm(CaseForm):
    status = forms.ChoiceField(choices=Case.Status.choices)


class GrantForm(forms.Form):
    user = forms.ModelChoiceField(queryset=get_user_model().objects.none(), empty_label="Choose a user")

    def __init__(self, *args, case=None, **kwargs):
        super().__init__(*args, **kwargs)
        members = case.access.values_list("user_id", flat=True) if case else []
        self.fields["user"].queryset = get_user_model().objects.filter(is_active=True).exclude(pk__in=members).order_by("username")
        self.fields["user"].label_from_instance = lambda u: "%s (%s)" % (u.username, u.get_role_display() if hasattr(u, "get_role_display") else u.role)

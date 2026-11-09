from django import forms

from clinixmr.cases.models import Encounter


class UploadForm(forms.Form):
    file = forms.FileField(allow_empty_file=False, max_length=255, label="File",
                           help_text="PNG, JPEG, PDF, WAV, MP3, M4A, FLAC, OGG, CSV or JSON. Images 25 MB, PDF 50 MB, audio 100 MB, CSV/JSON 10 MB. Use synthetic or de-identified data only.")
    encounter = forms.ModelChoiceField(queryset=Encounter.objects.none(), required=False, empty_label="New encounter (fill in below)", label="Encounter")
    new_label = forms.CharField(max_length=40, required=False, label="New encounter label", help_text="For example E1. No patient identifiers.")
    new_date = forms.DateField(required=False, label="New encounter date", widget=forms.DateInput(attrs={"type": "date"}), help_text="The date of the visit; it orders the timeline.")

    def __init__(self, *args, case=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.case = case
        if case is not None:
            self.fields["encounter"].queryset = Encounter.objects.filter(case=case)

    def clean(self):
        data = super().clean()
        if data.get("encounter"):
            return data
        label, date = (data.get("new_label") or "").strip(), data.get("new_date")
        if not label:
            self.add_error("new_label", "Choose an encounter or give the new one a label.")
        if not date:
            self.add_error("new_date", "A new encounter needs its date.")
        if label and self.case is not None and Encounter.objects.filter(case=self.case, label=label).exists():
            self.add_error("new_label", "This case already has an encounter with that label; choose it from the list.")
        data["new_label"] = label
        return data

from django import forms


class UploadForm(forms.Form):
    file = forms.FileField(allow_empty_file=False, max_length=255, label="File",
                           help_text="PNG, JPEG, PDF, WAV, MP3, M4A, FLAC, OGG, CSV or JSON. Images 25 MB, PDF 50 MB, audio 100 MB, CSV/JSON 10 MB. Use synthetic or de-identified data only.")

"""Thin views. Every one goes through cases.authz (`case_view`); files are never reachable except through `document_download`, which needs a session, membership and the
`download_original` right, and answers with an attachment (never inline) under an opaque document id."""
from django.conf import settings
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from clinixmr.audit import services as audit
from clinixmr.cases.authz import allowed_actions, case_view

from . import services
from .forms import UploadForm
from .models import Document
from .storage import StorageError, get_storage
from .validation import UploadRejected


def _page(request, case, form, error=None, status=200):
    actions = allowed_actions(request.user, case)
    docs = Document.objects.filter(case=case).select_related("uploaded_by", "encounter")
    return render(request, "web/documents/list.html", {"case": case, "documents": docs, "form": form, "error": error, "can_upload": "upload" in actions and case.status == "open",
                                                       "can_download": "download_original" in actions, "archived": case.status != "open",
                                                       "asr_mode": settings.ASR_MODE}, status=status)


@case_view("view")
@require_GET
def document_list(request, case):
    return _page(request, case, UploadForm(case=case))


@case_view("upload")
@require_POST
def document_upload(request, case):
    form = UploadForm(request.POST, request.FILES, case=case)
    if not form.is_valid():
        return _page(request, case, form, status=400)
    try:
        new = None if form.cleaned_data.get("encounter") else (form.cleaned_data["new_label"], form.cleaned_data["new_date"])
        services.store_upload(request.user, case, form.cleaned_data["file"], encounter=form.cleaned_data.get("encounter"), new_encounter=new)
    except UploadRejected as exc:
        return _page(request, case, UploadForm(case=case), error=exc.message, status=exc.status)
    return redirect("documents:list", case_id=case.pk)


@case_view("download_original")
@require_GET
def document_download(request, case, document_id):
    doc = Document.objects.filter(pk=document_id, case=case).first()          # a document id from another case is simply not found
    if doc is None:
        raise Http404
    try:
        handle = get_storage().open(doc.storage_key)
    except (StorageError, FileNotFoundError):
        raise Http404
    audit.record("document.downloaded", actor=request.user, case=case, document=str(doc.pk))
    response = FileResponse(handle, as_attachment=True, filename=doc.original_name, content_type="application/octet-stream")
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    response["X-Content-Type-Options"] = "nosniff"
    return response

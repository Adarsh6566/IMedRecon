"""Receive an upload: stream it into quarantine, validate, commit to private storage, persist metadata, audit. Nothing is trusted from the client except the bytes.

Order of events: (1) stream chunks into `incoming/` hashing and counting, stopping at the hard cap; (2) detect the type from magic bytes and check the extension; (3) per-type checks;
(4) duplicate and quota checks; (5) move to a random storage key; (6) insert the row inside a transaction (the file is removed again if the insert fails). A crash between (5) and (6)
can leave an orphan file under objects/ that no row points to; a reconciliation job for that belongs to the processing milestone.
The audit trail records document ids, sizes, types and rejection reason codes only, never file names or content.
"""
import hashlib
import logging

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Sum

from clinixmr.audit import services as audit

from . import validation as V
from .models import Document
from .storage import get_storage

log = logging.getLogger("clinixmr.documents")


def _reject(user, case, exc):
    audit.record("document.rejected", actor=user, case=case, reason=exc.code)
    log.info("upload rejected case=%s reason=%s", case.pk, exc.code)
    return exc


def store_upload(user, case, uploaded):
    """`uploaded` is a Django UploadedFile. Returns the new Document or raises UploadRejected."""
    if case.status != "open":
        raise _reject(user, case, V.UploadRejected("case_archived", "This case is archived; reopen it before uploading.", 409))
    storage = get_storage()
    display = V.safe_display_name(getattr(uploaded, "name", ""))
    out, path = storage.new_incoming()
    digest, size, header, pdf_tail, committed, ftype = hashlib.sha256(), 0, b"", b"", False, None
    try:
        with out:
            for chunk in uploaded.chunks(1 << 20):
                if ftype is None:                                  # the first chunk decides the type (magic bytes + extension) before anything else is accepted
                    header = chunk[: V.HEADER_BYTES]
                    ftype = V.sniff_type(display, header)
                size += len(chunk)
                if size > V.MAX_BYTES[ftype]:
                    raise V.UploadRejected("too_large", "The file is larger than the %d MB limit for this type." % (V.MAX_BYTES[ftype] // V.MB), 413)
                digest.update(chunk)
                out.write(chunk)
                if ftype == "pdf":
                    pdf_tail = V.scan_pdf_chunk(pdf_tail, chunk)
            if ftype is None:
                raise V.UploadRejected("empty", "The file is empty.")
        V.check_size(ftype, size)
        if ftype in ("png", "jpeg"):
            V.check_image(ftype, header)
        elif ftype in ("csv", "json"):
            V.check_text(ftype, path)
        sha = digest.hexdigest()
        agg = Document.objects.filter(case=case).aggregate(n=Count("id"), total=Sum("size"))
        if Document.objects.filter(case=case, sha256=sha).exists():
            raise V.UploadRejected("duplicate", "This exact file is already in the case.", 409)
        if (agg["n"] or 0) >= settings.DOCUMENT_MAX_FILES_PER_CASE or (agg["total"] or 0) + size > settings.DOCUMENT_QUOTA_BYTES_PER_CASE:
            raise V.UploadRejected("quota", "The case has reached its storage quota.", 409)
        key = storage.commit(path)
        committed = True
        try:
            with transaction.atomic():
                doc = Document.objects.create(case=case, kind=V.KIND[ftype], file_type=ftype, media_type=V.MEDIA_TYPE[ftype], original_name=display, size=size, sha256=sha,
                                              declared_media_type=(getattr(uploaded, "content_type", "") or "")[:100], storage_key=key, uploaded_by=user)
                audit.record("document.uploaded", actor=user, case=case, document=str(doc.pk), size=size, file_type=ftype)
        except IntegrityError:
            storage.delete(key)
            raise V.UploadRejected("duplicate", "This exact file is already in the case.", 409)
        except Exception:
            storage.delete(key)
            raise
        return doc
    except V.UploadRejected as exc:
        raise _reject(user, case, exc)
    finally:
        if not committed:
            storage.discard(path)

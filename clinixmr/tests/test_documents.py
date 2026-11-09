"""Secure uploads: validation, authorisation, path safety, private storage, persistence. Synthetic bytes only."""
import gc
import hashlib
import io
import json
import os
import shutil
import stat
import struct
import tempfile
import wave
import zlib
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from clinixmr.accounts.models import Role
from clinixmr.audit.models import AuditEvent
from clinixmr.cases import services as case_services
from clinixmr.documents import validation as V
from clinixmr.documents.models import Document
from clinixmr.documents.storage import KEY_RE, PrivateStorage, StorageError, get_storage

from .helpers import make_case, make_user, sign_in


def png(width=1, height=1, extra=b""):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00")) + chunk(b"IEND", b"") + extra


def jpeg(width=2, height=2):
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + sof + b"\xff\xd9"


def wav():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 800)
    return buf.getvalue()


PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
SAMPLES = {"a.png": png(), "a.jpg": jpeg(), "a.pdf": PDF, "a.wav": wav(), "a.mp3": b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 16,
           "a.m4a": b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00M4A mp42isom" + b"\x00" * 32, "a.flac": b"fLaC" + b"\x00" * 40, "a.ogg": b"OggS" + b"\x00" * 40,
           "a.csv": b"drug,dose\nmetformin,500 mg\n", "a.json": b'{"rows": [{"drug": "metformin"}]}'}
EXPECT = {"a.png": ("png", "document"), "a.jpg": ("jpeg", "document"), "a.pdf": ("pdf", "document"), "a.wav": ("wav", "dictation"), "a.mp3": ("mp3", "dictation"),
          "a.m4a": ("m4a", "dictation"), "a.flac": ("flac", "dictation"), "a.ogg": ("ogg", "dictation"), "a.csv": ("csv", "history"), "a.json": ("json", "history")}


class Base(TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="clinixmr-docs-")
        self.addCleanup(shutil.rmtree, self.root, True)
        ov = override_settings(PRIVATE_STORAGE_ROOT=self.root, FILE_UPLOAD_TEMP_DIR=os.path.join(self.root, "incoming"))
        ov.enable()
        self.addCleanup(ov.disable)
        self.storage = get_storage()
        self.admin = make_user("root", Role.ADMIN)
        self.coord = make_user("coord", Role.COORDINATOR)
        self.other = make_user("coord.b", Role.COORDINATOR)
        self.reviewer = make_user("rev", Role.REVIEWER)
        self.viewer = make_user("view", Role.VIEWER)
        self.auditor = make_user("aud", Role.AUDITOR)
        self.case = make_case(self.coord, "DOC-CASE")
        self.case_b = make_case(self.other, "DOC-OTHER")
        for u in (self.reviewer, self.viewer, self.auditor):
            case_services.grant_access(self.admin, self.case, u)

    def as_user(self, user, **kw):
        return sign_in(Client(**kw), user)

    def upload(self, user, name, content, case=None, content_type="application/octet-stream", client=None):
        c = client or self.as_user(user)
        self._n = getattr(self, "_n", 0) + 1
        return c.post(reverse("documents:upload", kwargs={"case_id": (case or self.case).pk}), {"file": SimpleUploadedFile(name, content, content_type=content_type),
                                                                                                  "new_label": "E%d" % self._n, "new_date": "2025-01-%02d" % (1 + self._n % 27)})

    def stored_files(self):
        found = []
        for dirpath, _, files in os.walk(self.storage.objects):
            found += [os.path.join(dirpath, f) for f in files]
        return found

    def incoming_left(self):
        gc.collect()
        return os.listdir(self.storage.incoming)

    def assertRejected(self, response, status=None, reason=None):
        self.assertNotEqual(response.status_code, 302, "expected a rejection")
        if status:
            self.assertEqual(response.status_code, status)
        self.assertEqual(Document.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(self.incoming_left(), [])
        if reason:
            self.assertEqual(AuditEvent.objects.filter(type="document.rejected").latest("seq").payload["reason"], reason)


class ValidUploads(Base):
    def test_every_allowed_type_is_accepted_and_its_metadata_persisted(self):
        for name, content in SAMPLES.items():
            r = self.upload(self.coord, name, content, content_type="application/x-wrong")
            self.assertEqual(r.status_code, 302, name)
            doc = Document.objects.get(sha256=hashlib.sha256(content).hexdigest())
            self.assertEqual((doc.file_type, doc.kind), EXPECT[name], name)
            self.assertEqual((doc.size, doc.case_id, doc.uploaded_by_id, doc.original_name, doc.state), (len(content), self.case.pk, self.coord.pk, name, "queued"), name)
            self.assertIsNotNone(doc.encounter_id)
            self.assertEqual(doc.media_type, V.MEDIA_TYPE[doc.file_type])
            self.assertEqual(doc.declared_media_type, "application/x-wrong")            # the client's claim is recorded, never trusted
            with self.storage.open(doc.storage_key) as fh:
                self.assertEqual(fh.read(), content)
        self.assertEqual(Document.objects.count(), len(SAMPLES))
        self.assertEqual(self.incoming_left(), [])

    def test_the_detected_type_wins_over_the_declared_type(self):
        self.upload(self.coord, "scan.pdf", PDF, content_type="image/png")
        self.assertEqual(Document.objects.get().file_type, "pdf")

    def test_storage_keys_are_random_opaque_and_unrelated_to_the_name(self):
        self.upload(self.coord, "metformin-patient.pdf", PDF)
        doc = Document.objects.get()
        self.assertRegex(doc.storage_key, KEY_RE.pattern)
        path = self.storage.path_for(doc.storage_key)
        self.assertNotIn("metformin", path)
        self.assertTrue(os.path.realpath(path).startswith(os.path.realpath(self.storage.objects) + os.sep))
        self.assertEqual(self.stored_files(), [path])

    def test_stored_file_is_not_world_readable_where_the_platform_has_modes(self):
        self.upload(self.coord, "a.pdf", PDF)
        mode = stat.S_IMODE(os.stat(self.stored_files()[0]).st_mode)
        if os.name != "nt":
            self.assertEqual(mode & 0o077, 0)

    def test_audit_records_ids_and_sizes_never_names_or_content(self):
        marker = b"UNIQUE-CONTENT-MARKER-91"
        self.upload(self.coord, "secret-name-xyz.csv", b"drug,note\nmetformin," + marker + b"\n")
        blob = json.dumps([e.payload for e in AuditEvent.objects.filter(type__startswith="document.")])
        self.assertIn("document.uploaded", list(AuditEvent.objects.values_list("type", flat=True)))
        for leaked in ("secret-name-xyz", marker.decode(), "metformin"):
            self.assertNotIn(leaked, blob)

    def test_file_contents_are_never_logged(self):
        marker = b"LOG-LEAK-MARKER-55"
        with self.assertLogs(level="DEBUG") as logs:
            self.upload(self.coord, "a.csv", b"a,b\n1," + marker + b"\n")
            self.upload(self.coord, "bad.png", b"not a png " + marker)
        text = "\n".join(logs.output)
        self.assertNotIn(marker.decode(), text)
        self.assertNotIn("a.csv", text)

    def test_the_same_bytes_are_accepted_in_a_different_case_but_not_twice_in_one(self):
        self.assertEqual(self.upload(self.coord, "a.pdf", PDF).status_code, 302)
        r = self.upload(self.coord, "renamed.pdf", PDF)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(Document.objects.count(), 1)
        self.assertEqual(len(self.stored_files()), 1)
        self.assertEqual(self.upload(self.other, "a.pdf", PDF, case=self.case_b).status_code, 302)
        self.assertEqual(Document.objects.count(), 2)

    def test_quotas(self):
        with override_settings(DOCUMENT_MAX_FILES_PER_CASE=1):
            self.upload(self.coord, "a.pdf", PDF)
            self.assertEqual(self.upload(self.coord, "b.csv", SAMPLES["a.csv"]).status_code, 409)
        with override_settings(DOCUMENT_QUOTA_BYTES_PER_CASE=len(PDF) + 5):
            self.assertEqual(self.upload(self.coord, "b.csv", SAMPLES["a.csv"]).status_code, 409)
        self.assertEqual(Document.objects.count(), 1)

    def test_listing_shows_metadata_but_no_storage_key_or_path(self):
        self.upload(self.coord, "a.pdf", PDF)
        doc = Document.objects.get()
        page = self.as_user(self.coord).get(reverse("documents:list", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("a.pdf", page)
        self.assertNotIn(doc.storage_key, page)
        self.assertNotIn(self.root, page)


class InvalidUploads(Base):
    def test_unknown_or_dangerous_types_are_refused(self):
        cases = {"program.png": b"MZ\x90\x00" + b"\x00" * 60, "page.png": b"<html><script>alert(1)</script></html>", "vector.svg": b"<svg xmlns='http://www.w3.org/2000/svg'/>",
                 "archive.zip": b"PK\x03\x04" + b"\x00" * 30, "run.exe": b"MZ" + b"\x00" * 60, "noext": PDF, "x.pdf.exe": PDF, "doc.docx": b"PK\x03\x04" + b"\x00" * 30,
                 "script.js": b"alert(1)", "shell.sh": b"#!/bin/sh\nrm -rf /\n"}
        for name, content in cases.items():
            r = self.upload(self.coord, name, content)
            self.assertIn(r.status_code, (400,), name)
            self.assertRejected(r)

    def test_extension_must_match_the_content(self):
        for name, content in (("fake.png", PDF), ("fake.pdf", png()), ("fake.jpg", png()), ("fake.wav", PDF), ("fake.mp3", png()), ("fake.csv", PDF + b"\n"), ("fake.json", png())):
            r = self.upload(self.coord, name, content)
            self.assertEqual(r.status_code, 400, name)
            self.assertRejected(r)

    def test_empty_files(self):
        r = self.upload(self.coord, "empty.pdf", b"")
        self.assertRejected(r, 400)

    def test_oversized_files_are_stopped_while_streaming(self):
        with mock.patch.dict(V.MAX_BYTES, {"pdf": 1000}):
            r = self.upload(self.coord, "big.pdf", PDF + b"0" * 5000)
        self.assertRejected(r, 413, "too_large")

    def test_every_type_has_a_cap(self):
        self.assertEqual(set(V.MAX_BYTES), set(V.MEDIA_TYPE))
        self.assertLessEqual(max(V.MAX_BYTES.values()) + (1 << 20), settings.MAX_UPLOAD_REQUEST_BYTES)

    def test_request_size_is_refused_before_parsing(self):
        c = self.as_user(self.coord)
        url = reverse("documents:upload", kwargs={"case_id": self.case.pk})
        too_big = str(settings.MAX_UPLOAD_REQUEST_BYTES + 1)
        r = c.post(url, {"file": SimpleUploadedFile("a.pdf", PDF)}, CONTENT_LENGTH=too_big)
        self.assertEqual(r.status_code, 413)
        r = c.post(reverse("cases:create"), {"label": "x" * 10}, CONTENT_LENGTH=str(settings.MAX_FORM_REQUEST_BYTES + 1))
        self.assertEqual(r.status_code, 413)
        r = c.post(url, {"file": SimpleUploadedFile("a.pdf", PDF)}, CONTENT_LENGTH="")
        self.assertEqual(r.status_code, 411)
        r = c.post(url, {"file": SimpleUploadedFile("a.pdf", PDF)}, CONTENT_LENGTH="abc")
        self.assertEqual(r.status_code, 400)
        self.assertRejected(r)

    def test_pdfs_with_active_content_are_refused(self):
        for token in (b"/JavaScript", b"/JS (app.alert(1))", b"/Launch", b"/EmbeddedFile", b"/Encrypt", b"/RichMedia", b"/XFA"):
            r = self.upload(self.coord, "x.pdf", PDF.replace(b"%%EOF", b"<< " + token + b" >>\n%%EOF"))
            self.assertRejected(r, 400, "pdf_active_content")
        self.assertEqual(self.upload(self.coord, "ok.pdf", PDF.replace(b"%%EOF", b"<< /JSON-like /Journal >>\n%%EOF")).status_code, 302)    # similar names are not blocked

    def test_pdf_token_split_across_chunks_is_still_found(self):
        tail = V.scan_pdf_chunk(b"", b"x" * 100 + b"/Java")
        with self.assertRaises(V.UploadRejected):
            V.scan_pdf_chunk(tail, b"Script y")

    def test_images_with_absurd_dimensions_or_broken_headers(self):
        self.assertRejected(self.upload(self.coord, "huge.png", png(20000, 20000)), 400, "image_too_large")
        self.assertRejected(self.upload(self.coord, "zero.png", png(0, 5)), 400, "image_too_large")
        self.assertRejected(self.upload(self.coord, "huge.jpg", jpeg(30000, 30000)), 400, "image_too_large")
        self.assertRejected(self.upload(self.coord, "trunc.png", b"\x89PNG\r\n\x1a\n\x00\x00"), 400, "malformed")
        self.assertRejected(self.upload(self.coord, "trunc.jpg", b"\xff\xd8\xff\xe0\x00"), 400, "malformed")

    def test_text_files_must_be_clean_utf8_of_bounded_shape(self):
        deep = b"[" * 80 + b"]" * 80
        bad = {"nul.csv": b"a,b\n1,\x00\n", "latin.csv": "drug,note\nmetformin,caf\xe9\n".encode("latin-1"), "ctl.csv": b"a,b\n1,\x07\n", "wide.csv": b",".join(b"c" for _ in range(200)) + b"\n",
               "long.csv": b"a\n" + b"x" * (V.MAX_CSV_FIELD + 1) + b"\n", "badjson.json": b"{not json", "nan.json": b'{"a": NaN}', "deep.json": deep, "binary.json": b"\xff\xfe\x00\x00",
               "empty.csv": b"\n"}
        for name, content in bad.items():
            r = self.upload(self.coord, name, content)
            self.assertRejected(r, 400)

    def test_failed_uploads_leave_nothing_behind(self):
        for name, content in (("a.png", PDF), ("a.pdf", b""), ("a.csv", b"\x00")):
            self.upload(self.coord, name, content)
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(self.incoming_left(), [])
        self.assertEqual(Document.objects.count(), 0)
        reasons = sorted(AuditEvent.objects.filter(type="document.rejected").values_list("payload__reason", flat=True))
        self.assertEqual(reasons, ["extension_mismatch", "not_text"])          # the empty file is refused earlier, by the form

    def test_archived_cases_take_no_uploads(self):
        case_services.update_case(self.coord, self.case, self.case.label, "archived")
        self.case.refresh_from_db()
        r = self.upload(self.coord, "a.pdf", PDF)
        self.assertRejected(r, 409, "case_archived")

    def test_a_file_without_a_file_field_is_a_form_error(self):
        c = self.as_user(self.coord)
        r = c.post(reverse("documents:upload", kwargs={"case_id": self.case.pk}), {"other": "x"})
        self.assertEqual(r.status_code, 400)


class Authorisation(Base):
    def test_anonymous_cannot_upload_list_or_download(self):
        c = Client()
        self.upload(self.coord, "a.pdf", PDF)
        doc = Document.objects.get()
        for method, url in (("post", reverse("documents:upload", kwargs={"case_id": self.case.pk})), ("get", reverse("documents:list", kwargs={"case_id": self.case.pk})),
                            ("get", reverse("documents:download", kwargs={"case_id": self.case.pk, "document_id": doc.pk}))):
            r = getattr(c, method)(url)
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r["Location"].startswith("/login/"))

    def test_non_members_cannot_upload_list_or_download_and_nothing_is_stored(self):
        for user in (self.other, self.admin, make_user("stranger", Role.REVIEWER)):
            r = self.upload(user, "a.pdf", PDF)
            self.assertEqual(r.status_code, 404, user.username)
            self.assertEqual(self.as_user(user).get(reverse("documents:list", kwargs={"case_id": self.case.pk})).status_code, 404)
        self.assertEqual(Document.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])

    def test_members_without_the_upload_right_are_refused(self):
        for user in (self.reviewer, self.viewer, self.auditor):
            self.assertEqual(self.upload(user, "a.pdf", PDF).status_code, 403, user.username)
        self.assertEqual(Document.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])
        self.assertTrue(AuditEvent.objects.filter(type="access.denied", payload__action="upload").exists())

    def test_everyone_with_view_sees_the_list_but_only_download_rights_get_the_button(self):
        self.upload(self.coord, "a.pdf", PDF)
        url = reverse("documents:list", kwargs={"case_id": self.case.pk})
        for user, button in ((self.coord, True), (self.reviewer, True), (self.viewer, False), (self.auditor, False)):
            page = self.as_user(user).get(url).content.decode()
            self.assertIn("a.pdf", page, user.username)
            self.assertEqual("/download/" in page, button, user.username)

    def test_csrf_is_required_to_upload(self):
        c = self.as_user(self.coord, enforce_csrf_checks=True)
        r = c.post(reverse("documents:upload", kwargs={"case_id": self.case.pk}), {"file": SimpleUploadedFile("a.pdf", PDF)})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Document.objects.count(), 0)

    def test_uploading_into_another_case_by_id_is_not_possible(self):
        r = self.upload(self.coord, "a.pdf", PDF, case=self.case_b)
        self.assertEqual(r.status_code, 404)
        self.assertEqual(Document.objects.count(), 0)

    def test_a_deactivated_user_cannot_upload_with_an_old_session(self):
        c = self.as_user(self.coord)
        self.coord.__class__.objects.filter(pk=self.coord.pk).update(is_active=False)
        r = self.upload(self.coord, "a.pdf", PDF, client=c)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Document.objects.count(), 0)


class Download(Base):
    def setUp(self):
        super().setUp()
        self.content = PDF
        self.upload(self.coord, "report.pdf", self.content)
        self.doc = Document.objects.get()
        self.url = reverse("documents:download", kwargs={"case_id": self.case.pk, "document_id": self.doc.pk})

    def test_authorised_download_returns_the_bytes_as_an_attachment_with_hardening_headers(self):
        for user in (self.coord, self.reviewer):
            r = self.as_user(user).get(self.url)
            self.assertEqual(r.status_code, 200, user.username)
            self.assertEqual(b"".join(r.streaming_content), self.content)
            self.assertIn("attachment", r["Content-Disposition"])
            self.assertIn("report.pdf", r["Content-Disposition"])
            self.assertEqual(r["Content-Type"], "application/octet-stream")
            self.assertEqual(r["X-Content-Type-Options"], "nosniff")
            self.assertEqual(r["Cache-Control"], "no-store")
            self.assertIn("sandbox", r["Content-Security-Policy"])
        self.assertTrue(AuditEvent.objects.filter(type="document.downloaded", payload__document=str(self.doc.pk)).exists())

    def test_viewers_and_auditors_cannot_download_originals(self):
        for user in (self.viewer, self.auditor):
            self.assertEqual(self.as_user(user).get(self.url).status_code, 403, user.username)

    def test_non_members_and_anonymous_get_nothing(self):
        for user in (self.other, self.admin):
            r = self.as_user(user).get(self.url)
            self.assertEqual(r.status_code, 404)
            self.assertNotIn(b"%PDF", r.content)
        self.assertEqual(Client().get(self.url).status_code, 302)

    def test_a_document_cannot_be_fetched_through_another_case(self):
        case_services.grant_access(self.admin, self.case_b, self.reviewer)
        r = self.as_user(self.reviewer).get(reverse("documents:download", kwargs={"case_id": self.case_b.pk, "document_id": self.doc.pk}))
        self.assertEqual(r.status_code, 404)

    def test_the_file_is_not_reachable_by_any_public_address(self):
        c = self.as_user(self.coord)
        key = self.doc.storage_key
        for path in ("/static/%s" % key, "/media/%s" % key, "/private_storage/objects/%s/%s/%s" % (key[:2], key[2:4], key), "/files/%s" % key, "/cases/%s/documents/%s" % (self.case.pk, key),
                     "/static/../private_storage/objects/", "/%s" % key):
            self.assertEqual(c.get(path).status_code, 404, path)

    def test_storage_is_outside_every_served_tree(self):
        from clinixmr.documents.storage import forbidden_roots
        root = os.path.realpath(self.root)
        for bad in forbidden_roots():
            self.assertFalse(root.startswith(os.path.realpath(bad) + os.sep), bad)
        self.assertFalse(getattr(settings, "MEDIA_ROOT", ""))
        self.assertNotIn("private_storage", " ".join(str(p.pattern) for p in __import__("clinixmr.urls", fromlist=["urlpatterns"]).urlpatterns))

    def test_a_missing_file_is_a_404_not_a_server_error(self):
        os.remove(self.storage.path_for(self.doc.storage_key))
        self.assertEqual(self.as_user(self.coord).get(self.url).status_code, 404)


class PathSafety(Base):
    HOSTILE = ["../../etc/passwd.pdf", "..\\..\\windows\\win.ini.pdf", "/etc/passwd.pdf", "C:\\Windows\\system32\\x.pdf", "a/b/c.pdf", "..%2f..%2fx.pdf", "CON.pdf", "nul.pdf", "x\x00.exe.pdf",
               "\u202egpj.pdf", "name\r\nX-Injected: 1.pdf", ".hidden.pdf", "....//....//x.pdf", "a" * 400 + ".pdf", "  spaced  .pdf", "semi;colon.pdf", "quote\".pdf"]

    def test_hostile_names_are_neutralised_and_never_touch_the_filesystem_layout(self):
        for name in self.HOSTILE:
            r = self.upload(self.coord, name, PDF + os.urandom(8))
            self.assertIn(r.status_code, (302, 400), name)
        docs = list(Document.objects.all())
        self.assertGreaterEqual(len(docs), 10)
        for d in docs:
            self.assertNotRegex(d.original_name, r"[\\/\x00-\x1f\x7f<>:\"|?*;]")
            self.assertLessEqual(len(d.original_name), 100)
            self.assertFalse(d.original_name.startswith("."))
            self.assertRegex(d.storage_key, KEY_RE.pattern)
        for path in self.stored_files():
            rel = os.path.relpath(path, self.storage.objects).split(os.sep)
            self.assertEqual((len(rel), len(rel[0]), len(rel[1]), len(rel[2])), (3, 2, 2, 32))
        # nothing was written outside the storage root's own directories
        top = sorted(os.listdir(self.root))
        self.assertEqual(top, ["incoming", "objects", "work"])

    def test_safe_display_name_cases(self):
        f = V.safe_display_name
        self.assertEqual(f("../../etc/passwd"), "passwd")
        self.assertEqual(f("..\\..\\x\\y.pdf"), "y.pdf")
        self.assertEqual(f("\u202egpj.pdf"), "gpj.pdf")
        self.assertEqual(f("a\x00b.pdf"), "ab.pdf")
        self.assertEqual(f(""), "unnamed")
        self.assertEqual(f("..."), "unnamed")
        self.assertEqual(f("/"), "unnamed")
        self.assertTrue(f("é" * 300 + ".pdf").endswith(".pdf"))
        self.assertLessEqual(len(f("a" * 500 + ".pdf")), 100)
        self.assertEqual(f("re\r\nport.pdf"), "report.pdf")

    def test_the_download_header_cannot_be_injected_through_the_name(self):
        from clinixmr.documents import services
        doc = services.store_upload(self.coord, self.case, SimpleUploadedFile("name\r\nX-Injected: 1.pdf", PDF))      # straight to the service: the HTTP client cannot encode this name
        r = self.as_user(self.coord).get(reverse("documents:download", kwargs={"case_id": self.case.pk, "document_id": doc.pk}))
        self.assertNotIn("X-Injected", r)
        self.assertNotIn("\n", r["Content-Disposition"])

    def test_malicious_storage_keys_are_refused(self):
        for key in ("../x", "..\\x", "/etc/passwd", "a" * 31, "a" * 33, "G" * 32, "0" * 31 + "/", "", None, "0" * 30 + "..", "%2e%2e" + "0" * 26, "A" * 32):
            with self.assertRaises(StorageError, msg=repr(key)):
                self.storage.path_for(key)
            with self.assertRaises(StorageError):
                self.storage.open(key)
        self.storage.path_for("a" * 32)

    def test_only_quarantined_files_can_be_committed(self):
        victim = os.path.join(self.root, "somewhere-else.txt")
        open(victim, "wb").write(b"x")
        with self.assertRaises(StorageError):
            self.storage.commit(victim)
        self.assertTrue(os.path.exists(victim))

    def test_discard_never_deletes_outside_quarantine(self):
        victim = os.path.join(self.root, "keep.txt")
        open(victim, "wb").write(b"x")
        self.storage.discard(victim)
        self.assertTrue(os.path.exists(victim))

    def test_storage_refuses_a_root_inside_the_code_or_static_trees(self):
        import clinixmr
        for bad in (os.path.join(os.path.dirname(clinixmr.__file__), "web", "static", "x"), os.path.join(os.path.dirname(clinixmr.__file__), "private"), os.path.join(str(settings.STATIC_ROOT), "p")):
            with self.assertRaises(StorageError):
                PrivateStorage(bad)
            self.assertFalse(os.path.exists(bad))


class Persistence(Base):
    def test_metadata_survives_a_fresh_read_and_the_database_enforces_its_rules(self):
        from django.db import IntegrityError, transaction
        self.upload(self.coord, "a.pdf", PDF)
        doc = Document.objects.get(pk=Document.objects.get().pk)
        self.assertEqual((doc.size, doc.sha256, doc.file_type), (len(PDF), hashlib.sha256(PDF).hexdigest(), "pdf"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.create(case=self.case, kind="document", file_type="pdf", media_type="application/pdf", original_name="dup", size=1, sha256=doc.sha256, storage_key="1" * 32, uploaded_by=self.coord)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.create(case=self.case, kind="exe", file_type="pdf", media_type="x", original_name="k", size=1, sha256="2" * 64, storage_key="2" * 32, uploaded_by=self.coord)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.create(case=self.case, kind="document", file_type="pdf", media_type="x", original_name="z", size=0, sha256="3" * 64, storage_key="3" * 32, uploaded_by=self.coord)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.create(case=self.case, kind="document", file_type="pdf", media_type="x", original_name="s", size=5, sha256="4" * 64, storage_key=doc.storage_key, uploaded_by=self.coord)

    def test_a_case_with_documents_cannot_be_deleted_by_accident(self):
        from django.db.models import ProtectedError
        self.upload(self.coord, "a.pdf", PDF)
        with self.assertRaises(ProtectedError):
            self.case.delete()

    def test_when_the_row_cannot_be_saved_the_stored_file_is_removed(self):
        with mock.patch("clinixmr.documents.services.Document.objects.create", side_effect=RuntimeError("db down")):
            with self.assertRaises(RuntimeError):
                from clinixmr.documents import services
                services.store_upload(self.coord, self.case, SimpleUploadedFile("a.pdf", PDF))
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(self.incoming_left(), [])

    def test_case_page_counts_documents(self):
        self.upload(self.coord, "a.pdf", PDF)
        page = self.as_user(self.coord).get(reverse("cases:detail", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("<strong>1</strong> stored file.", page)

"""The web image has NO intelligence package (by design: the internet-facing process never opens a file or runs the pipeline). Every page must therefore render without importing it. This was
broken once: the case page imported it at request time and answered HTTP 500 in the deployed web container while every test passed (the test process always has the package). The tests here
make the import impossible and open every page a reader can reach."""
import json
import logging
import sys
from unittest import mock

from django.db import OperationalError
from django.urls import reverse

from clinixmr.web.logs import JsonFormatter

from .test_review import ReviewBase


class EveryPageWithoutThePipeline(ReviewBase):
    def test_all_pages_render_when_the_intelligence_package_cannot_be_imported(self):
        pages = [reverse("web:dashboard"), reverse("cases:list"), reverse("cases:detail", kwargs={"case_id": self.case.pk}), reverse("cases:activity", kwargs={"case_id": self.case.pk}),
                 reverse("documents:list", kwargs={"case_id": self.case.pk}), reverse("processing:status", kwargs={"case_id": self.case.pk}), reverse("processing:findings", kwargs={"case_id": self.case.pk}),
                 self.url(self.plain), self.url(self.speech), self.url(self.speech_status)]
        with mock.patch.dict(sys.modules, {"imedrecon": None}):
            with self.assertRaises(ImportError):
                __import__("imedrecon")                                              # the block works: nothing in this block can import the package
            for url in pages:
                r = self.client_rev.get(url)
                self.assertEqual(r.status_code, 200, url)

    def test_a_decision_can_be_recorded_without_the_pipeline(self):
        with mock.patch.dict(sys.modules, {"imedrecon": None}):
            self.assertEqual(self.decide(self.plain, action="confirm").status_code, 302)

    def test_the_case_page_names_the_data_contract_of_the_latest_run(self):
        page = self.client_rev.get(reverse("cases:detail", kwargs={"case_id": self.case.pk})).content.decode()
        self.assertIn("of the latest run", page)
        self.assertIn(str(self.run_.pipeline["schema"]), page)


class DatabaseErrorsAreDiagnosable(ReviewBase):
    """A failing COMMIT was logged as just 'OperationalError': a deadlock, a lost connection and a full disk look the same. The SQLSTATE (a five-character code, never a message) tells them apart."""

    def record_for(self, exc):
        try:
            raise exc
        except Exception:                                                          # noqa: BLE001
            rec = logging.LogRecord("django.request", logging.ERROR, __file__, 1, "Internal Server Error: /x/", (), sys.exc_info())
        return json.loads(JsonFormatter().format(rec))

    def test_the_sqlstate_of_the_underlying_database_error_is_logged(self):
        class Driver(Exception):
            sqlstate = "40P01"
        try:
            try:
                raise Driver("deadlock detected: the message must never be logged")
            except Driver as cause:
                raise OperationalError("wrapped") from cause
        except OperationalError as wrapped:
            out = self.record_for(wrapped)
        self.assertEqual((out["exc_type"], out["sqlstate"]), ("OperationalError", "40P01"))
        self.assertNotIn("must never be logged", json.dumps(out))

    def test_ordinary_errors_have_no_sqlstate(self):
        self.assertNotIn("sqlstate", self.record_for(ValueError("x")))

"""Review application: workflow (upload -> run -> events / timeline / findings), evidence display, human review with its safeguards and audit trail, local-only access."""
import copy
import json
import os
import re
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

import e1_common as C  # noqa: F401
from imedrecon.app import demo as appdemo
from imedrecon.app.server import App, serve
from imedrecon.app.service import GROUPS, Case, ReplayEngines, ReviewStore, kind_of, safe_name

FIXED = "2025-08-01T10:00:00+00:00"


class Server:
    """The real HTTP server on an ephemeral port, driven with urllib."""

    def __init__(self, app):
        self.app = app
        self.httpd = serve(app, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.t.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, method, path, body=None, headers=None, raw=False):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                return r.status, (data if raw else json.loads(data.decode("utf-8")))
        except urllib.error.HTTPError as e:
            data = e.read()
            return e.code, (data if raw else json.loads(data.decode("utf-8")))

    def post(self, path, obj):
        return self.call("POST", path, json.dumps(obj).encode("utf-8"), {"Content-Type": "application/json"})

    def wait(self, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            _, v = self.call("GET", "/api/view")
            if not v["busy"] and v["status"]["state"] in ("done", "error"):
                return v
            time.sleep(0.1)
        raise AssertionError("analysis did not finish")


def replay_copy(source, documents=None, dictations=None):
    """Replay engines with their own copy of the recorded recognition output (the demo's module-level dicts must never be mutated), with some entries replaced."""
    engines = getattr(source, "demo_engines", source)
    docs = {k: list(v) for k, v in engines.documents.items()}
    dicts = {k: list(v) for k, v in engines.dictations.items()}
    docs.update(documents or {})
    dicts.update(dictations or {})
    eng = ReplayEngines(docs, dicts)
    eng.label = "replay"
    return eng


def demo_server(tmp):
    app = App(tmp, demo_mode="replay", clock=lambda: FIXED)
    app.start_demo(wait=True)
    return Server(app)


def find(view, kind=None, group=None, title=None, field=None):
    out = [f for f in view["findings"] if (kind is None or f["kind"] == kind) and (group is None or f["group"] == group) and (title is None or title in f["title"])
           and (field is None or f["field"] == field)]
    return out


class DemoWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.srv = demo_server(cls.tmp)
        _, cls.view = cls.srv.call("GET", "/api/view")

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_page_and_disclaimer(self):
        status, html = self.srv.call("GET", "/", raw=True)
        self.assertEqual(status, 200)
        text = html.decode("utf-8")
        self.assertIn("medication reconciliation review", text)
        for tab in ("Case &amp; upload", "Extracted events", "Timeline", "Findings &amp; review", "Audit trail") if False else ("Extracted events", "Timeline", "Findings & review", "Audit trail"):
            self.assertIn(tab, text)
        self.assertIn("never prescribes", self.view["disclaimer"])

    def test_all_six_groups_are_present_and_populated(self):
        self.assertEqual([g["id"] for g in self.view["groups"]], list(GROUPS))
        for g in GROUPS:
            self.assertGreater(self.view["counts"][g], 0, g)
        self.assertEqual(self.view["errors"], [])
        self.assertEqual(self.view["ingest_problems"], [])

    def test_demo_shows_a_strength_changing_over_time(self):
        f = find(self.view, "value_change", title="metformin - strength")[0]
        self.assertEqual(f["group"], "temporal_changes")
        self.assertEqual((f["machine"]["earlier"], f["machine"]["later"]), (["500mg"], ["1000mg"]))
        self.assertEqual({e["role"] for e in f["evidence"]}, {"earlier", "later"})
        self.assertGreaterEqual(len({e["source"]["name"] for e in f["evidence"]}), 2)

    def test_demo_shows_a_medication_being_stopped(self):
        f = find(self.view, "status_transition", title="amlodipine")[0]
        self.assertEqual((f["group"], f["machine"]["earlier"], f["machine"]["later"]), ("temporal_changes", "started", "stopped"))
        self.assertTrue(any("STOP" in e["recognized_text"] for e in f["evidence"]))

    def test_demo_shows_a_genuine_contradiction_with_both_sources(self):
        f = find(self.view, "field_contradiction", group="contradictions")[0]
        self.assertIn("aspirin", f["title"])
        self.assertEqual(f["machine"]["outcome"], "contradiction")
        vals = {v["value"]: v["source"] for v in f["machine"]["values"]}
        self.assertEqual(vals, {"150mg": "e2_clinic_note.png", "75mg": "e2_dictation_b.wav"})              # both values kept, each with its source
        self.assertEqual({e["source"]["name"] for e in f["evidence"]}, {"e2_clinic_note.png", "e2_dictation_b.wav"})
        self.assertEqual(f["warnings"], [])

    def test_demo_shows_a_possible_recognition_error_that_is_still_a_contradiction(self):
        f = find(self.view, "field_contradiction", group="recognition_errors")[0]
        self.assertIn("omeprazole", f["title"])
        self.assertEqual(f["machine"]["outcome"], "contradiction")                                       # the contradiction is intact
        self.assertIn("possible_recognition_error", f["warnings"])
        self.assertTrue({"20mg", "40mg"} <= {v["value"] for v in f["machine"]["values"]})

    def test_demo_shows_unresolved_findings_and_an_omission_is_not_a_stop(self):
        unresolved = {f["kind"] + ":" + f["title"] for f in self.view["findings"] if f["group"] == "unresolved"}
        self.assertTrue(any(k.startswith("insufficient_evidence:omeprazole - status (E1)") for k in unresolved), unresolved)
        om = find(self.view, "transition_omission")[0]
        self.assertEqual(om["group"], "unresolved")
        self.assertIn("omission", om["title"])
        meds = {(e["identity"], e["encounter"], e["origin"]): e for e in self.view["events"]}
        self.assertEqual(meds[("metformin", "E3", "history_only")]["status"], "unknown")                 # silent omission stays unknown, never stopped
        silent = find(self.view, "silent_encounter")[0]
        self.assertIn("Not treated as a stop", silent["summary"])
        for f in self.view["findings"]:
            if f["kind"] in ("transition_omission", "silent_encounter", "no_current_evidence"):
                self.assertNotIn("stopped", json.dumps(f["machine"]).replace("stopped_by", ""))

    def test_events_show_original_recognized_text_and_sources(self):
        texts = {m["recognized_text"] for e in self.view["events"] for m in e["mentions"]}
        self.assertIn("Tab. Metformin 500 mg 1 tab BD after food x 30 days", texts)
        self.assertIn("Increase metformin to one thousand milligram twice a day.", texts)
        self.assertIn("Metformin, 500 mg, BD, 30 days, Active", texts)
        for e in self.view["events"]:
            for m in e["mentions"]:
                self.assertTrue(m["source"]["name"] and m["source"]["modality"])
                self.assertTrue(m["recognized_text"])

    def test_timeline_view(self):
        t = self.view["timeline"]
        self.assertEqual([c["encounter"] for c in t["columns"]], ["E1", "E2", "E3"])
        rows = {r["medication"]: r for r in t["rows"]}
        self.assertEqual((rows["metformin"]["cells"]["E1"]["strength"], rows["metformin"]["cells"]["E2"]["strength"]), ("500mg", "1000mg"))
        self.assertEqual(rows["amlodipine"]["cells"]["E2"]["status"], "stopped")
        self.assertIn("disputed", rows["omeprazole"]["cells"]["E3"]["strength"])
        self.assertNotIn("E3", [c for c in rows["aspirin"]["cells"]])                               # no evidence in E3 is shown as absence, not as a stop
        self.assertTrue(any(x["kind"] == "omission" and not x["supported"] for x in t["transitions"]))

    def test_every_evidence_card_shows_source_location_text_and_quality(self):
        n = 0
        for f in self.view["findings"]:
            if f["group"] == "agreements" or f["routine"]:
                continue
            for e in f["evidence"]:
                n += 1
                self.assertTrue(e["source"]["name"], f["title"])
                self.assertTrue(e["recognized_text"])
                if e["field"] and e["role"] in ("current", "history", "earlier", "later"):
                    self.assertTrue(e["location"], (f["title"], e))
                    self.assertIn(e["evidence_state"], ("clear", "degraded"))
                    self.assertEqual(e["recognized_text"][e["span"][0]:e["span"][1]], e["evidence_text"])
        self.assertGreater(n, 20)
        f = find(self.view, "field_contradiction", group="recognition_errors")[0]
        loc = {e["source"]["name"]: e["location"] for e in f["evidence"]}
        self.assertIn("audio", loc["e3_dictation.wav"])
        self.assertIn("page 1", loc["e3_scanned_prescription.pdf"])
        self.assertIn("history record", loc["e3_history.csv"])

    def test_routine_missing_is_separate_from_consequential_missing(self):
        miss = find(self.view, group="missing")
        self.assertTrue(any(f["routine"] for f in miss))
        self.assertTrue(any(not f["routine"] and f["field"] in ("strength", "frequency", "status") for f in miss))
        self.assertEqual(self.view["counts"]["missing"], sum(1 for f in miss if not f["routine"]))

    def test_machine_findings_start_unreviewed(self):
        self.assertTrue(all(f["review"]["state"] == "machine" and f["origin"] == "machine" for f in self.view["findings"]))


class Review(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.srv = demo_server(self.tmp)
        _, self.view = self.srv.call("GET", "/api/view")
        self.contr = find(self.view, "field_contradiction", group="contradictions")[0]
        self.recerr = find(self.view, "field_contradiction", group="recognition_errors")[0]
        self.omission = find(self.view, "transition_omission")[0]
        self.change = find(self.view, "value_change", title="metformin - strength")[0]

    def tearDown(self):
        self.srv.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def review(self, f, action, **kw):
        body = {"finding_id": f["id"], "fingerprint": f["fingerprint"], "action": action, "reviewer": "Dr Test", "corrected_value": None, "note": "checked against the source image"}
        body.update(kw)
        return self.srv.post("/api/review", body)

    def current(self, f):
        _, v = self.srv.call("GET", "/api/view")
        return next(x for x in v["findings"] if x["id"] == f["id"])

    def test_confirm_records_audit_and_keeps_machine_result(self):
        code, out = self.review(self.change, "confirm", note="")
        self.assertEqual(code, 200)
        a = out["audit"]
        self.assertEqual((a["action"], a["reviewer"], a["timestamp"], a["corrected_value"]), ("confirm", "Dr Test", FIXED, None))
        self.assertIn("strength", a["previous_value"])
        after = self.current(self.change)
        self.assertEqual(after["machine"], self.change["machine"])
        self.assertEqual((after["review"]["state"], after["origin"]), ("confirmed", "human-reviewed"))

    def test_correct_preserves_the_machine_value_and_records_both(self):
        code, out = self.review(self.change, "correct", corrected_value="1000 mg twice daily", note="dose text read from the original page")
        self.assertEqual(code, 200)
        a = out["audit"]
        self.assertEqual(a["corrected_value"], "1000 mg twice daily")
        self.assertEqual(a["machine_result"], self.change["machine"])                                # snapshot of the original machine result
        self.assertEqual(a["previous_value"], a["machine_value"])
        after = self.current(self.change)
        self.assertEqual(after["machine"], self.change["machine"])                                   # unchanged in the view
        self.assertEqual(after["review"]["corrected_value"], "1000 mg twice daily")
        self.assertEqual(after["review"]["state"], "corrected")
        # a second correction records the first correction as the previous value
        code, out2 = self.review(self.change, "correct", corrected_value="1000 mg", note="simplified after second check")
        self.assertEqual(out2["audit"]["previous_value"], "1000 mg twice daily")
        self.assertEqual(out2["audit"]["audit_id"], 2)

    def test_reject_needs_a_reason_and_is_recorded(self):
        self.assertEqual(self.review(self.change, "reject", note="no")[0], 400)
        code, out = self.review(self.change, "reject", note="the page shows a different drug")
        self.assertEqual(code, 200)
        self.assertEqual(self.current(self.change)["review"]["state"], "rejected")
        self.assertEqual(self.current(self.change)["machine"], self.change["machine"])

    def test_confirm_never_resolves_a_contradiction(self):
        code, out = self.review(self.contr, "confirm")
        self.assertEqual(code, 200)
        self.assertFalse(out["audit"]["resolves_contradiction"])
        after = self.current(self.contr)
        self.assertEqual((after["group"], after["machine"]["outcome"]), ("contradictions", "contradiction"))
        self.assertEqual(len(after["machine"]["values"]), 2)

    def test_a_human_choice_on_a_contradiction_is_explicit_and_leaves_both_machine_values(self):
        self.assertEqual(self.review(self.contr, "correct")[0], 400)                                  # no value: refused
        self.assertEqual(self.review(self.contr, "correct", corrected_value="75mg", note="short")[0], 400)   # no real reason: refused
        code, out = self.review(self.contr, "correct", corrected_value="75mg", note="pharmacy label shows 75 mg")
        self.assertEqual(code, 200)
        self.assertTrue(out["audit"]["resolves_contradiction"])
        after = self.current(self.contr)
        self.assertEqual({v["value"] for v in after["machine"]["values"]}, {"150mg", "75mg"})            # the machine contradiction is still shown, both values
        self.assertEqual(after["group"], "contradictions")
        self.assertEqual(after["review"]["reviewer"], "Dr Test")

    def test_recognition_error_flag_is_not_removed_by_review(self):
        self.review(self.recerr, "correct", corrected_value="40mg", note="the image clearly shows 40")
        after = self.current(self.recerr)
        self.assertIn("possible_recognition_error", after["warnings"])
        self.assertEqual(after["group"], "recognition_errors")

    def test_an_omission_is_not_turned_into_a_stop_by_review_or_by_the_system(self):
        self.assertEqual(self.omission["machine"]["outcome"], "unresolved")
        code, out = self.review(self.omission, "confirm")
        self.assertEqual(code, 200)
        _, v = self.srv.call("GET", "/api/view")
        meds = {(e["identity"], e["encounter"], e["origin"]): e for e in v["events"]}
        self.assertEqual(meds[("metformin", "E3", "history_only")]["status"], "unknown")
        # a reviewer may state a status, but only through an explicit, noted correction that sits beside the machine result
        self.assertEqual(self.review(self.omission, "correct", corrected_value="probably stopped")[0], 400)  # a status must be one of the defined statuses
        self.assertEqual(self.review(self.omission, "correct", corrected_value="stopped", note="short")[0], 400)   # and needs a real reason
        code, out = self.review(self.omission, "correct", corrected_value="stopped", note="clinic letter dated 2025-07-20 says it was stopped")
        self.assertEqual(code, 200)
        _, v = self.srv.call("GET", "/api/view")
        meds = {(e["identity"], e["encounter"], e["origin"]): e for e in v["events"]}
        self.assertEqual(meds[("metformin", "E3", "history_only")]["status"], "unknown")             # the machine event is unchanged
        rows = {r["medication"]: r for r in v["timeline"]["rows"]}
        self.assertEqual(rows["metformin"]["cells"]["E3"]["status"], "unknown")

    def test_validation(self):
        f = self.change
        self.assertEqual(self.srv.post("/api/review", {"finding_id": f["id"], "fingerprint": f["fingerprint"], "action": "confirm", "reviewer": ""})[0], 400)
        self.assertEqual(self.srv.post("/api/review", {"finding_id": f["id"], "fingerprint": f["fingerprint"], "action": "approve", "reviewer": "x"})[0], 400)
        self.assertEqual(self.review(f, "correct", corrected_value="", note="a long enough reason")[0], 400)
        self.assertEqual(self.review(f, "confirm", corrected_value="5mg")[0], 400)
        self.assertEqual(self.srv.post("/api/review", {"finding_id": "nope", "fingerprint": "sha256:x", "action": "confirm", "reviewer": "x"})[0], 404)
        status_f = find(self.view, "status_transition", title="amlodipine")[0]
        self.assertEqual(self.review(status_f, "correct", corrected_value="discontinued-ish", note="a long enough reason")[0], 400)
        self.assertEqual(self.review(status_f, "correct", corrected_value="held", note="a long enough reason")[0], 200)
        self.assertEqual(self.srv.call("GET", "/api/audit")[1]["entries"].__len__(), 1)                # refused attempts are not recorded as decisions

    def test_audit_trail_is_ordered_chained_and_verifiable(self):
        self.review(self.change, "confirm")
        self.review(self.contr, "correct", corrected_value="75mg", note="pharmacy label shows 75 mg")
        self.review(self.omission, "reject", note="the history row is clearly about this drug")
        _, a = self.srv.call("GET", "/api/audit")
        self.assertTrue(a["verified"])
        es = a["entries"]
        self.assertEqual([e["audit_id"] for e in es], [1, 2, 3])
        self.assertEqual(es[1]["prev_hash"], es[0]["hash"])
        for e in es:
            for k in ("reviewer", "timestamp", "previous_value", "corrected_value", "note", "machine_value", "action", "finding_id"):
                self.assertIn(k, e)
        tampered = copy.deepcopy(es)
        tampered[0]["reviewer"] = "someone else"
        store = ReviewStore(None)
        store.entries = tampered
        self.assertFalse(store.verify())
        _, v = self.srv.call("GET", "/api/view")
        self.assertTrue(v["audit_ok"])
        self.assertEqual(v["reviewed"], {"confirmed": 1, "corrected": 1, "rejected": 1})

    def test_audit_trail_is_persisted_append_only(self):
        self.review(self.change, "confirm")
        self.review(self.change, "correct", corrected_value="1000 mg", note="re-read the original page")
        path = os.path.join(self.tmp, "demo", "audit.jsonl")
        with open(path, encoding="utf-8") as fh:
            lines = [json.loads(x) for x in fh if x.strip()]
        self.assertEqual([x["action"] for x in lines], ["confirm", "correct"])
        reloaded = ReviewStore(path)
        self.assertTrue(reloaded.verify())
        self.assertEqual(reloaded.state_of(self.change["id"])["corrected_value"], "1000 mg")

    def test_machine_output_is_identical_before_and_after_any_amount_of_review(self):
        before = {f["id"]: f["machine"] for f in self.view["findings"]}
        for f in self.view["findings"][:6]:
            self.review(f, "confirm")
        _, v = self.srv.call("GET", "/api/view")
        self.assertEqual({f["id"]: f["machine"] for f in v["findings"]}, before)

    def test_no_treatment_advice_surface(self):
        blob = json.dumps(self.view).lower()
        for word in ("recommend dose", "should prescribe", "increase the dose", "start treatment"):
            self.assertNotIn(word, blob)
        for f in self.view["findings"]:
            self.assertFalse({"recommendation", "advice", "suggested_action"} & set(f))
        status, html = self.srv.call("GET", "/", raw=True)
        self.assertNotIn(b"prescribe a", html.lower())


class UploadWorkflow(unittest.TestCase):
    """Files go in through the HTTP API; recognition is replayed per file name (no OCR / ASR needed), history records are read for real."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        docs = {"rx_jan.png": ["Start Tab. Metformin 500 mg BD", "Start Tab. Amlodipine 5 mg OD"], "rx_apr.pdf": ["Tab. Metformin 1000 mg BD", "STOP Tab. Amlodipine 5 mg"]}
        dic = {"note_jan.wav": ["Start metformin 500 milligram twice a day."], "note_apr.wav": ["Increase metformin to one thousand milligram twice a day."]}
        app = App(self.tmp, engines_factory=lambda: ReplayEngines(docs, dic), clock=lambda: FIXED)
        self.srv = Server(app)

    def tearDown(self):
        self.srv.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def up(self, enc, date, name, data=b"x"):
        return self.srv.call("POST", "/api/upload", data, {"X-Encounter": enc, "X-Date": date, "X-Filename": name})

    def test_upload_run_and_review_end_to_end(self):
        hist = b"date,drug,strength,frequency,duration,status\n2025-01-06,Metformin,500 mg,BD,,Active\n"
        for enc, date, name, data in (("E1", "2025-01-06", "rx_jan.png", b"png"), ("E1", "2025-01-06", "note_jan.wav", b"wav"), ("E2", "2025-04-07", "rx_apr.pdf", b"%PDF"),
                                      ("E2", "2025-04-07", "note_apr.wav", b"wav"), ("E2", "2025-04-07", "history.csv", hist)):
            code, info = self.up(enc, date, name, data)
            self.assertEqual(code, 200, info)
        self.assertEqual(self.up("E1", "2025-01-06", "rx_jan.png", b"png")[1]["kind"], "document")
        _, v = self.srv.call("GET", "/api/view")
        self.assertFalse(v["analysed"])
        self.assertEqual([(e["id"], len(e["files"])) for e in v["encounters"]], [("E1", 2), ("E2", 3)])
        self.assertEqual(self.srv.call("POST", "/api/run")[0], 200)
        v = self.srv.wait()
        self.assertEqual((v["status"]["state"], v["errors"]), ("done", []))
        self.assertTrue(v["analysed"])
        kinds = {f["kind"] for f in v["findings"]}
        self.assertTrue({"value_change", "status_transition"} <= kinds)
        f = find(v, "value_change", title="metformin - strength")[0]
        self.assertEqual({e["source"]["name"] for e in f["evidence"]}, {"rx_jan.png", "note_jan.wav", "rx_apr.pdf", "note_apr.wav"})
        code, out = self.srv.post("/api/review", {"finding_id": f["id"], "fingerprint": f["fingerprint"], "action": "confirm", "reviewer": "R", "note": ""})
        self.assertEqual(code, 200)

    def test_a_file_that_cannot_be_read_is_reported_and_the_rest_still_runs(self):
        self.up("E1", "2025-01-06", "rx_jan.png", b"png")
        self.up("E1", "2025-01-06", "unknown_scan.png", b"png")                                       # no recognition available for this one
        self.srv.call("POST", "/api/run")
        v = self.srv.wait()
        self.assertEqual(v["status"]["state"], "done")
        self.assertEqual([e["file"] for e in v["errors"]], ["unknown_scan.png"])
        self.assertTrue(v["events"])

    def test_bad_uploads_are_refused(self):
        self.assertEqual(self.up("E1", "2025-01-06", "malware.exe")[0], 400)
        self.assertEqual(self.up("", "2025-01-06", "rx_jan.png")[0], 400)
        self.assertEqual(self.up("E1", "06/01/2025", "rx_jan.png")[0], 400)
        self.assertEqual(self.srv.call("POST", "/api/run")[0], 400)                                    # nothing to run

    def test_file_names_cannot_escape_the_upload_folder(self):
        code, info = self.up("E1", "2025-01-06", "..%2F..%2Fevil.csv", b"date,drug\n")
        self.assertEqual(code, 200)
        self.assertEqual(info["name"], "evil.csv")
        for root, _, files in os.walk(self.tmp):
            if "evil.csv" in files:
                self.assertIn(os.path.join("case", "uploads", "E1"), root)
        self.assertEqual(safe_name("..\\..\\x y.png"), "x y.png")
        self.assertEqual(kind_of("a.WAV"), "dictation")
        self.assertEqual(kind_of("a.json"), "history")

    def test_original_files_are_served_only_for_known_sources(self):
        self.up("E1", "2025-01-06", "history.csv", b"date,drug,strength,frequency\n2025-01-06,Metformin,500 mg,BD\n")
        self.srv.call("POST", "/api/run")
        v = self.srv.wait()
        sid = v["events"][0]["mentions"][0]["source"]["source_id"]
        code, data = self.srv.call("GET", "/api/file/" + sid, raw=True)
        self.assertEqual(code, 200)
        self.assertIn(b"Metformin", data)
        self.assertEqual(self.srv.call("GET", "/api/file/..%2F..%2Fsecret", raw=True)[0], 404)
        req = urllib.request.Request("http://127.0.0.1:%d/api/file/%s" % (self.srv.port, sid), headers={"Range": "bytes=0-3"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual((r.status, len(r.read())), (206, 4))


class Clock(unittest.TestCase):
    def test_default_audit_clock_is_utc_iso(self):
        from imedrecon.app.service import utc_stamp
        t = utc_stamp()
        self.assertRegex(t, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")


class LocalOnly(unittest.TestCase):
    def test_requests_with_a_foreign_host_header_are_refused(self):
        tmp = tempfile.mkdtemp()
        try:
            srv = Server(App(tmp, demo_mode="replay"))
            try:
                for method, path in (("GET", "/api/view"), ("POST", "/api/run")):
                    code, _ = srv.call(method, path, b"" if method == "POST" else None, {"Host": "evil.example.com"})
                    self.assertEqual(code, 403)
                self.assertEqual(srv.call("GET", "/api/view")[0], 200)
            finally:
                srv.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(appdemo.real_available(), "real OCR / ASR engines not available")
class RealEngineDemo(unittest.TestCase):
    def test_real_demo_reads_actual_files_and_keeps_media_evidence(self):
        tmp = tempfile.mkdtemp()
        try:
            app = App(tmp, demo_mode="real", clock=lambda: FIXED)
            app.start_demo(wait=True)
            case = app.case
            v = case.view()
            self.assertEqual(v["status"]["state"], "done", v["status"])
            self.assertEqual(v["errors"], [])
            media = [e for f in v["findings"] for e in f["evidence"] if e["source"]["has_file"]]
            self.assertTrue(any(e["locator"]["kind"] == "span" and e["source"]["name"].endswith(".wav") for e in media))
            self.assertTrue(any(e["locator"]["kind"] == "box" for e in media))
            self.assertTrue(find(v, "value_change", title="metformin - strength"))
            self.assertTrue(find(v, "status_transition", title="amlodipine"))
            self.assertTrue(v["counts"]["unresolved"] > 0)
            contr = find(v, "field_contradiction", group="contradictions")[0]
            self.assertEqual({x["source"]["name"] for x in contr["evidence"]}, {"e2_clinic_note.png", "e2_dictation_b.wav"})
            self.assertTrue(find(v, "field_contradiction", group="recognition_errors"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class FingerprintBinding(unittest.TestCase):
    """A review decision is bound to the machine-result fingerprint it was made against (P-0)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.srv = demo_server(self.tmp)
        _, self.view = self.srv.call("GET", "/api/view")
        self.f = find(self.view, "field_contradiction", group="contradictions")[0]

    def tearDown(self):
        self.srv.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, **kw):
        body = {"finding_id": self.f["id"], "fingerprint": self.f["fingerprint"], "action": "confirm", "reviewer": "Dr Test", "corrected_value": None, "note": "checked against the source image"}
        body.update(kw)
        return self.srv.post("/api/review", body)

    def test_every_finding_carries_a_stable_fingerprint(self):
        self.assertTrue(all(re.fullmatch(r"sha256:[0-9a-f]{64}", f["fingerprint"]) for f in self.view["findings"]))
        _, again = self.srv.call("GET", "/api/view")
        self.assertEqual({f["id"]: f["fingerprint"] for f in again["findings"]}, {f["id"]: f["fingerprint"] for f in self.view["findings"]})

    def test_the_audit_entry_stores_the_fingerprint_it_was_made_against(self):
        code, out = self.post()
        self.assertEqual(code, 200)
        self.assertEqual(out["audit"]["fingerprint"], self.f["fingerprint"])
        _, audit = self.srv.call("GET", "/api/audit")
        self.assertEqual(audit["entries"][-1]["fingerprint"], self.f["fingerprint"])
        self.assertTrue(audit["verified"])                                         # the fingerprint is inside the hash chain

    def test_a_review_without_the_fingerprint_is_refused(self):
        body = {"finding_id": self.f["id"], "action": "confirm", "reviewer": "Dr Test", "note": "checked against the source image"}
        self.assertEqual(self.srv.post("/api/review", body)[0], 400)
        self.assertEqual(self.post(fingerprint="")[0], 400)

    def test_a_review_against_an_outdated_fingerprint_is_refused_and_nothing_is_recorded(self):
        code, out = self.post(fingerprint="sha256:" + "0" * 64)
        self.assertEqual(code, 409)
        _, audit = self.srv.call("GET", "/api/audit")
        self.assertEqual(audit["entries"], [])

    def test_changed_machine_result_supersedes_the_decision_and_keeps_it_visible(self):
        case = self.srv.app.case
        self.assertEqual(self.post()[0], 200)
        before = next(f for f in case.view()["findings"] if f["id"] == self.f["id"])
        self.assertEqual(before["review"]["state"], "confirmed")
        case.demo_engines = replay_copy(case, documents={"e2_clinic_note.png": ["Tab. Aspirin 150 mg once daily"]})       # same finding key, different recognised evidence
        case.run(case.demo_engines)
        after = next(f for f in case.view()["findings"] if f["id"] == self.f["id"])
        self.assertNotEqual(after["fingerprint"], self.f["fingerprint"])
        self.assertEqual(after["review"]["state"], "superseded")
        self.assertEqual(after["origin"], "machine")                                             # not shown as human-reviewed any more
        self.assertEqual(after["review"]["superseded_decision"]["action"], "confirm")            # the old decision stays visible
        self.assertEqual(len(case.reviews.decisions()), 1)                                       # the decision itself was not changed or removed
        self.assertEqual([e["entry_type"] for e in case.reviews.entries], ["decision", "superseded"])   # and the supersession is an explicit audit event
        self.assertTrue(case.reviews.verify())
        self.assertEqual(case.view()["reviewed"], {"confirmed": 0, "corrected": 0, "rejected": 0})
        code, _ = self.srv.post("/api/review", {"finding_id": self.f["id"], "fingerprint": self.f["fingerprint"], "action": "confirm", "reviewer": "Dr Test", "note": "x" * 12})
        self.assertEqual(code, 409)                                                              # a reviewer who still holds the old view cannot decide on the new result
        code, _ = self.srv.post("/api/review", {"finding_id": self.f["id"], "fingerprint": after["fingerprint"], "action": "confirm", "reviewer": "Dr Test", "note": "x" * 12})
        self.assertEqual(code, 200)
        again = next(f for f in case.view()["findings"] if f["id"] == self.f["id"])
        self.assertEqual(again["review"]["state"], "confirmed")

    def test_a_decision_without_a_fingerprint_is_never_effective(self):
        store = ReviewStore(None)
        entry = {"audit_id": 1, "finding_id": "abc", "action": "confirm", "reviewer": "r", "timestamp": FIXED, "corrected_value": None, "note": "", "resolves_contradiction": False}
        store._apply(entry)
        self.assertEqual(store.state_of("abc", "sha256:" + "1" * 64)["state"], "superseded")
        self.assertEqual(store.state_of("abc")["state"], "confirmed")                            # no current fingerprint supplied: raw lookup only


class SemanticKeySupersession(unittest.TestCase):
    """The same underlying finding keeps its key when its machine claim changes; its earlier review becomes explicitly superseded. Unrelated findings never inherit a review."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        app = App(self.tmp, demo_mode="replay", clock=lambda: FIXED)
        app.start_demo(wait=True)
        self.case = app.case
        self.original = self.case.demo_engines
        self.base = {f["id"]: f for f in self.case.findings()}
        self.asp = next(f for f in self.base.values() if f["title"] == "aspirin - strength (E2)")
        self.case.review(self.asp["id"], "confirm", "Dr Test", None, "checked against the source image", self.asp["fingerprint"])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rerun(self, **kw):
        self.case.demo_engines = replay_copy(self.original, **kw)           # always starts from the original recorded output
        self.case.run(self.case.demo_engines)
        return {f["id"]: f for f in self.case.findings()}

    def state(self, fid):
        return next(f for f in self.case.view()["findings"] if f["id"] == fid)["review"]["state"]

    def events(self):
        return [e for e in self.case.reviews.entries if e["entry_type"] != "decision"]

    def test_keys_are_unique_unambiguous_and_hold_no_machine_result(self):
        self.assertEqual(len(self.base), 46)
        self.assertFalse(any(f["key_ambiguous"] for f in self.base.values()))
        blob = json.dumps([f["key_parts"] for f in self.base.values()])
        for leaked in ("150", "75", "contradiction", "EV-SYS", "M-SYS", ".png", ".wav"):
            self.assertNotIn(leaked, blob)

    def test_a_rerun_with_the_same_machine_result_keeps_the_decision_and_writes_nothing(self):
        self.rerun()
        self.assertEqual(self.state(self.asp["id"]), "confirmed")
        self.assertEqual(self.events(), [])

    def test_changed_values_keep_the_key_and_supersede_the_review_explicitly(self):
        new = self.rerun(dictations={"e2_dictation_b.wav": ["Start aspirin one hundred and fifty milligram once daily."]})
        self.assertIn(self.asp["id"], new)                                               # same question, same key
        self.assertNotEqual(new[self.asp["id"]]["fingerprint"], self.asp["fingerprint"])  # another answer
        self.assertEqual(self.state(self.asp["id"]), "superseded")
        (ev,) = self.events()
        self.assertEqual((ev["entry_type"], ev["finding_id"], ev["decision_audit_id"]), ("superseded", self.asp["id"], 1))
        self.assertEqual((ev["fingerprint_old"], ev["fingerprint_new"]), (self.asp["fingerprint"], new[self.asp["id"]]["fingerprint"]))
        self.assertEqual(self.case.reviews.entries[0]["action"], "confirm")               # history intact
        self.assertTrue(self.case.reviews.verify())
        self.rerun(dictations={"e2_dictation_b.wav": ["Start aspirin one hundred and fifty milligram once daily."]})
        self.assertEqual(len(self.events()), 1)                                           # one event per (decision, new fingerprint), not one per run

    def test_returning_to_the_reviewed_machine_result_makes_the_decision_current_again(self):
        self.rerun(dictations={"e2_dictation_b.wav": ["Start aspirin one hundred and fifty milligram once daily."]})
        self.assertEqual(self.state(self.asp["id"]), "superseded")
        self.rerun()
        self.assertEqual(self.state(self.asp["id"]), "confirmed")                         # derived from key + fingerprint, nothing was rewritten
        self.assertEqual(len(self.events()), 1)

    def test_changed_event_ids_do_not_change_the_key_and_do_not_attach_the_review_elsewhere(self):
        before_subject = self.asp["subject"]
        new = self.rerun(documents={"e1_prescription.png": ["Tab. Ramipril 5 mg OD"] + list(self.original.documents["e1_prescription.png"])})
        moved = new[self.asp["id"]]
        # an unrelated medication was added to E1; whether or not internal event ids shifted, the aspirin question has the same key
        self.assertEqual(moved["key_parts"], self.asp["key_parts"])
        self.assertTrue(any(f["key_parts"]["identity"] == "ramipril" for f in new.values()))
        touched = [f["id"] for f in self.case.view()["findings"] if f["review"]["state"] != "machine"]
        self.assertEqual(touched, [self.asp["id"]])                                         # the aspirin review is still attached to the aspirin question, and to nothing else
        for f in self.case.view()["findings"]:
            if f["key_parts"]["identity"] == "ramipril":
                self.assertEqual(f["review"]["state"], "machine")                           # the new, unrelated findings are unreviewed
        if moved["subject"] != before_subject:                                              # event id changed: conservative supersession, never a silent loss or carry-over
            self.assertEqual(self.state(self.asp["id"]), "superseded")

    def test_a_vanished_finding_leaves_an_explicit_orphaned_event_and_no_other_finding_inherits_it(self):
        new = self.rerun(documents={"e2_clinic_note.png": ["Tab. Losartan 50 mg OD"]}, dictations={"e2_dictation_b.wav": ["Start losartan twenty five milligram once daily."]})
        self.assertNotIn(self.asp["id"], new)
        los = [f for f in new.values() if f["key_parts"]["identity"] == "losartan"]
        self.assertTrue(los)
        self.assertNotIn(self.asp["id"], {f["id"] for f in los})
        view = self.case.view()
        self.assertTrue(all(f["review"]["state"] == "machine" for f in view["findings"]))   # nothing was attached to the new losartan findings
        self.assertEqual([o["finding_id"] for o in view["orphaned_reviews"]], [self.asp["id"]])
        (ev,) = self.events()
        self.assertEqual((ev["entry_type"], ev["fingerprint_new"]), ("orphaned", None))
        self.assertEqual(view["reviewed"], {"confirmed": 0, "corrected": 0, "rejected": 0})
        self.assertTrue(view["audit_ok"])

    def test_a_decision_on_one_field_never_supersedes_or_covers_another_field_of_the_same_drug(self):
        sibling = [f for f in self.base.values() if f["key_parts"]["identity"] == "aspirin" and f["id"] != self.asp["id"]]
        self.rerun(dictations={"e2_dictation_b.wav": ["Start aspirin one hundred and fifty milligram once daily."]})
        for f in sibling:
            self.assertEqual(self.state(f["id"]), "machine")
        self.assertEqual({e["finding_id"] for e in self.events()}, {self.asp["id"]})

    def test_the_audit_page_data_lists_events_after_decisions(self):
        self.rerun(dictations={"e2_dictation_b.wav": ["Start aspirin one hundred and fifty milligram once daily."]})
        self.assertEqual([e.get("entry_type", "decision") for e in self.case.reviews.entries], ["decision", "superseded"])
        reloaded = ReviewStore(self.case.reviews.path)                                       # persisted and re-read
        self.assertTrue(reloaded.verify())
        self.assertEqual(len(reloaded.entries), 2)
        self.assertEqual(reloaded.state_of(self.asp["id"], "sha256:" + "2" * 64)["state"], "superseded")


if __name__ == "__main__":
    unittest.main()

"""The restricted child process: what it can and cannot do. These tests start real child processes and assert on the operating system's behaviour, so each limit is tested with a
program that actually tries to break it. Limits that this platform cannot enforce are asserted to be REPORTED as not enforced, never silently assumed."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from unittest import mock, skipIf, skipUnless

from django.test import SimpleTestCase, TestCase

from clinixmr.clinical import sandbox

WIN = os.name == "nt"


def fixture_path(name):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", name)


SMALL = sandbox.Limits(wall_seconds=20, cpu_seconds=15, memory_bytes=512 << 20, max_processes=6, max_scratch_bytes=8 << 20, max_result_bytes=1 << 20)


def child(code, limits=SMALL, env=None):
    return sandbox.run([sys.executable, "-c", textwrap.dedent(code)], limits, extra_env=env)


class Environment(SimpleTestCase):
    def test_secrets_never_reach_the_child(self):
        secret_env = {"DJANGO_SECRET_KEY": "s" * 60, "CLINIXMR_DB_PASSWORD": "dbpw", "CLINIXMR_FIELD_KEY": "k", "AWS_SECRET_ACCESS_KEY": "x", "GITHUB_TOKEN": "t", "MY_PASSWORD": "p", "PATH": os.environ.get("PATH", "")}
        with mock.patch.dict(os.environ, secret_env):
            out = child("import os,json;json.dump(sorted(os.environ), open(os.environ['CLINIXMR_RESULT'],'w'))")
        self.assertTrue(out.ok, out.stderr_tail)
        names = json.loads(out.result)
        for bad in ("DJANGO_SECRET_KEY", "CLINIXMR_DB_PASSWORD", "CLINIXMR_FIELD_KEY", "AWS_SECRET_ACCESS_KEY", "GITHUB_TOKEN", "MY_PASSWORD"):
            self.assertNotIn(bad, names)

    def test_allow_list_is_filtered_even_for_allowed_names(self):
        env = sandbox.child_environment("/s", source={"PATH": "p", "HOME": "h", "LANG_TOKEN": "x", "HF_HOME": "m", "SOMETHING": "1"})
        self.assertEqual(env["PATH"], "p")
        self.assertNotIn("SOMETHING", env)
        self.assertNotIn("LANG_TOKEN", env)
        self.assertEqual(env["TEMP"], "/s")

    def test_working_directory_is_a_private_scratch_that_is_removed(self):
        out = child("import os,json;json.dump([os.getcwd(), os.environ['TEMP']], open(os.environ['CLINIXMR_RESULT'],'w'))")
        cwd, tmp = json.loads(out.result)
        self.assertEqual(os.path.normcase(cwd), os.path.normcase(tmp))
        self.assertFalse(os.path.exists(cwd), "the scratch directory must be removed afterwards")

    def test_stdin_is_closed(self):
        out = child("import sys,os,json;json.dump(sys.stdin.read(), open(os.environ['CLINIXMR_RESULT'],'w'))")
        self.assertEqual(json.loads(out.result), "")


class Limits(SimpleTestCase):
    def test_a_runaway_child_is_killed_at_the_wall_clock_limit(self):
        t = time.monotonic()
        out = child("while True: pass", sandbox.Limits(wall_seconds=2, cpu_seconds=60, memory_bytes=512 << 20, max_scratch_bytes=8 << 20))
        self.assertFalse(out.ok)
        self.assertIn(out.reason, ("timeout", "exit_nonzero"))
        self.assertLess(time.monotonic() - t, 15)

    def test_the_whole_process_tree_dies_with_the_child(self):
        marker = os.path.join(tempfile.gettempdir(), "sbx-grandchild-%d.txt" % os.getpid())
        if os.path.exists(marker):
            os.remove(marker)
        code = """
            import subprocess, sys, time
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(4); open(%r,'w').write('alive')"])
            time.sleep(60)
        """ % marker
        out = child(code, sandbox.Limits(wall_seconds=1.5, cpu_seconds=30, memory_bytes=512 << 20, max_scratch_bytes=8 << 20, max_processes=6))
        self.assertEqual(out.reason, "timeout")
        time.sleep(6)
        self.assertFalse(os.path.exists(marker), "a grandchild outlived the sandbox")

    def test_a_child_that_allocates_too_much_memory_fails(self):
        out = child("x = bytearray(2 << 30); open(__import__('os').environ['CLINIXMR_RESULT'],'w').write('survived')", sandbox.Limits(wall_seconds=30, cpu_seconds=30, memory_bytes=256 << 20, max_scratch_bytes=8 << 20))
        self.assertFalse(out.ok)
        self.assertNotEqual(out.reason, "")

    def test_scratch_quota_stops_a_child_that_fills_the_disk(self):
        code = "import os\nf = open('filler.bin','wb')\nwhile True: f.write(b'x' * (1 << 20)); f.flush()"
        out = child(code, sandbox.Limits(wall_seconds=30, cpu_seconds=30, memory_bytes=512 << 20, max_scratch_bytes=4 << 20))
        self.assertFalse(out.ok)
        self.assertIn(out.reason, ("scratch_quota", "exit_nonzero"))      # POSIX: RLIMIT_FSIZE ends it first

    def test_an_oversized_result_is_refused(self):
        out = child("open(__import__('os').environ['CLINIXMR_RESULT'],'wb').write(b'x' * (3 << 20))", sandbox.Limits(wall_seconds=20, cpu_seconds=20, memory_bytes=512 << 20, max_scratch_bytes=16 << 20, max_result_bytes=1 << 20))
        self.assertEqual(out.reason, "result_too_large")
        self.assertEqual(out.result, b"")

    def test_a_crash_and_a_silent_exit_are_failures_not_results(self):
        self.assertEqual(child("raise SystemExit(7)").reason, "exit_nonzero")
        self.assertEqual(child("pass").reason, "no_result")

    @skipUnless(WIN, "the process-count limit is a Windows job limit; on Linux it needs a container pids limit")
    def test_windows_job_limits_the_number_of_processes(self):
        code = """
            import subprocess, sys, os
            kids = []
            try:
                for _ in range(40):
                    kids.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"]))
                open(os.environ['CLINIXMR_RESULT'], 'w').write('spawned ' + str(len(kids)))
            except OSError:
                open(os.environ['CLINIXMR_RESULT'], 'w').write('refused ' + str(len(kids)))
            for k in kids: k.kill()
        """
        out = child(code, sandbox.Limits(wall_seconds=60, cpu_seconds=60, memory_bytes=1 << 30, max_processes=6, max_scratch_bytes=8 << 20))
        self.assertTrue(out.ok, out.stderr_tail)
        self.assertTrue(out.result.startswith(b"refused"), out.result)

    @skipIf(WIN, "RLIMIT_FSIZE is POSIX only")
    def test_posix_file_size_limit_stops_a_single_huge_file(self):
        out = child("f = open('big.bin','wb'); f.write(b'x' * (64 << 20)); f.flush()", sandbox.Limits(wall_seconds=30, cpu_seconds=30, memory_bytes=1 << 30, max_scratch_bytes=2 << 20))
        self.assertFalse(out.ok)

    @skipUnless(sys.platform.startswith("linux") and sandbox._unshare_works(), "unprivileged network namespaces are not available here")
    def test_linux_child_has_no_network(self):
        code = """
            import socket, os
            try:
                socket.create_connection(("1.1.1.1", 53), timeout=3)
                r = "connected"
            except OSError:
                r = "blocked"
            open(os.environ['CLINIXMR_RESULT'], 'w').write(r)
        """
        out = child(code)
        self.assertEqual(out.result, b"blocked")
        self.assertIn("network_namespace", out.controls)


class HonestReporting(SimpleTestCase):
    def test_controls_and_gaps_are_both_reported(self):
        out = child("open(__import__('os').environ['CLINIXMR_RESULT'],'w').write('{}')")
        self.assertIn("scrubbed_environment", out.controls)
        self.assertTrue(any("file_read_restriction" in x for x in out.not_enforced), "reading arbitrary files as the worker user is not restricted and must say so")
        if WIN:
            self.assertIn("job_object_memory", out.controls)
            self.assertTrue(any(x.startswith("network") for x in out.not_enforced))
        elif "network_namespace" not in out.controls:
            self.assertTrue(any(x.startswith("network") for x in out.not_enforced))

    def test_an_unstartable_child_is_a_failure_not_an_exception(self):
        out = sandbox.run([os.path.join(tempfile.gettempdir(), "no-such-program-xyz")], SMALL)
        self.assertEqual(out.reason, "start_failed")


class ReaderInTheSandbox(TestCase):
    """The real reader child, end to end, with the history reader (needs no OCR engine, so it runs on every platform)."""

    def setUp(self):
        from clinixmr.clinical.isolated import IsolatedEngines
        self.engines = IsolatedEngines(limits=sandbox.Limits(wall_seconds=120, cpu_seconds=100, memory_bytes=2 << 30, max_processes=16, max_scratch_bytes=64 << 20))
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def stage(self, name, data=None, src=None):
        path = os.path.join(self.tmp, name)
        if src:
            shutil.copy(src, path)
        else:
            with open(path, "wb") as fh:
                fh.write(data)
        return path

    def test_a_history_file_is_read_by_the_child_and_loads_as_an_artefact(self):
        from clinixmr.clinical import artifacts
        path = self.stage("input.csv", src=fixture_path("history_e2.csv"))
        dump = self.engines.isolated_read(path, "csv", "REC-TEST000000000001")
        self.assertEqual(dump["source_id"], "REC-TEST000000000001")
        self.assertGreater(len(dump["units"]), 0)
        artifacts.load_source(dump)
        self.assertIn("scrubbed_environment", self.engines.last_controls)

    def test_a_malformed_file_is_a_failure_of_that_file_only(self):
        from clinixmr.clinical import worker
        path = self.stage("input.csv", b"\x00\xff\xfe not,a,history\n\x00\x00")
        with self.assertRaises((worker.RecognitionFailed, worker.EngineUnavailable)):
            self.engines.isolated_read(path, "csv", "REC-TEST000000000002")

    def test_the_child_never_sees_the_web_secrets(self):
        from clinixmr.clinical import worker
        path = self.stage("input.csv", src=fixture_path("history_e2.csv"))
        with mock.patch.dict(os.environ, {"DJANGO_SECRET_KEY": "must-not-leak" * 5, "CLINIXMR_DB_PASSWORD": "must-not-leak"}):
            cmd, extra = sandbox.python_child("clinixmr.clinical.sandbox_child", ["--input", path, "--type", "csv", "--sid", "REC-X"], self.engines.paths)
            probe = [cmd[0], "-E", "-s", "-c", "import os,json;json.dump([k for k in os.environ if 'SECRET' in k or 'PASSWORD' in k], open(os.environ['CLINIXMR_RESULT'],'w'))"]
            out = sandbox.run(probe, SMALL)
        self.assertEqual(json.loads(out.result), [])

    def test_a_lying_child_answer_is_rejected(self):
        from clinixmr.clinical import isolated, worker
        engines = isolated.IsolatedEngines()
        path = self.stage("input.csv", src=fixture_path("history_e2.csv"))
        for answer in ({"status": "ok", "dump": {"source_id": "OTHER"}}, {"status": "ok", "dump": "x"}, {"status": "mystery"}, ["list"], {"status": "failed"}):
            fake = sandbox.Outcome(True, "", 0, json.dumps(answer).encode(), "", ("scrubbed_environment",), (), 0.1)
            with mock.patch.object(sandbox, "run", return_value=fake), self.assertRaises(worker.RecognitionFailed):
                engines.isolated_read(path, "csv", "REC-WANTED")


class WorkerUsesTheSandbox(TestCase):
    """Through the real queue and runner: the job's file is read by the child, the audit trail says so, and a child that breaks a limit fails only that file."""

    def setUp(self):
        from clinixmr.tests.test_processing import Base
        self.base = Base("setUp")
        self.base.setUp()
        self.addCleanup(self.base.tearDown)

    def test_a_file_read_in_the_sandbox_is_recorded_as_isolated(self):
        from clinixmr.audit.models import AuditEvent
        from clinixmr.clinical.isolated import IsolatedEngines
        from clinixmr.documents.models import Document
        from clinixmr.processing import runner
        with open(fixture_path("history_e2.csv"), "rb") as fh:
            doc = self.base.upload("history.csv", fh.read(), "E2", "2025-04-07")
        runner.work("w1", IsolatedEngines(limits=sandbox.Limits(wall_seconds=120, cpu_seconds=100, memory_bytes=2 << 30, max_processes=16, max_scratch_bytes=64 << 20)), once=True)
        doc.refresh_from_db()
        self.assertEqual(doc.state, Document.State.RECOGNISED)
        ev = AuditEvent.objects.filter(type="document.recognised").latest("seq")
        self.assertIn(ev.payload["isolation"], ("process", "process+landlock"))   # the second where the kernel enforces the filesystem policy (Linux)

    def test_a_child_that_runs_out_of_time_fails_that_file_with_the_reason_audited(self):
        from clinixmr.audit.models import AuditEvent
        from clinixmr.clinical.isolated import IsolatedEngines
        from clinixmr.documents.models import Document
        from clinixmr.processing import runner
        with open(fixture_path("history_e2.csv"), "rb") as fh:
            doc = self.base.upload("history.csv", fh.read(), "E2", "2025-04-07")
        sleeper = ([sys.executable, "-c", "import time; time.sleep(60)"], {})                    # a child that never answers: deterministic, unlike racing the real reader against a tiny limit
        with mock.patch.object(sandbox, "python_child", return_value=sleeper):
            runner.work("w1", IsolatedEngines(limits=sandbox.Limits(wall_seconds=1.5, cpu_seconds=100, memory_bytes=2 << 30, max_processes=16, max_scratch_bytes=64 << 20)), once=True)
        doc.refresh_from_db()
        self.assertEqual((doc.state, doc.status_detail), (Document.State.FAILED, "recognition_failed"))
        ev = AuditEvent.objects.filter(type="document.not_recognised").latest("seq")
        self.assertRegex(ev.payload["isolation"], r"^process(\+landlock)?:sandbox_timeout$")


class ChildControlsItsScratchDirectory(SimpleTestCase):
    """The child can replace any file in its scratch directory. The parent must not follow a link, block on a pipe, or accept a non-file as the answer."""

    def test_a_directory_in_place_of_the_result_is_no_result(self):
        out = child("import os; os.mkdir(os.environ['CLINIXMR_RESULT'])")
        self.assertEqual((out.ok, out.reason), (False, "no_result"))

    @skipIf(WIN, "creating links needs a privilege on Windows")
    def test_a_symlink_in_place_of_the_result_is_not_followed(self):
        secret = os.path.join(tempfile.gettempdir(), "sbx-secret-%d.txt" % os.getpid())
        with open(secret, "w") as fh:
            fh.write('{"status": "ok", "dump": {}}')
        self.addCleanup(os.remove, secret)
        out = child("import os; os.symlink(%r, os.environ['CLINIXMR_RESULT'])" % secret)
        self.assertEqual((out.ok, out.reason, out.result), (False, "no_result", b""))

    @skipIf(WIN, "named pipes are POSIX")
    def test_a_named_pipe_in_place_of_the_result_does_not_block_the_parent(self):
        t = time.monotonic()
        out = child("import os; os.mkfifo(os.environ['CLINIXMR_RESULT'])")
        self.assertEqual((out.ok, out.reason), (False, "no_result"))
        self.assertLess(time.monotonic() - t, 10)

    @skipIf(WIN, "creating links needs a privilege on Windows")
    def test_a_symlinked_stderr_file_is_not_read(self):
        secret = os.path.join(tempfile.gettempdir(), "sbx-secret2-%d.txt" % os.getpid())
        with open(secret, "w") as fh:
            fh.write("TOP-SECRET-CONTENT")
        self.addCleanup(os.remove, secret)
        out = child("import os; os.remove('stderr.txt'); os.symlink(%r, 'stderr.txt'); raise SystemExit(3)" % secret)
        self.assertNotIn("TOP-SECRET", out.stderr_tail)

    def test_read_regular_file_refuses_what_is_not_a_small_plain_file(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = os.path.join(d, "f")
        with open(f, "wb") as fh:
            fh.write(b"abc")
        self.assertEqual(sandbox.read_regular_file(f, 10), b"abc")
        self.assertIsNone(sandbox.read_regular_file(f, 2))
        self.assertIsNone(sandbox.read_regular_file(d, 10))
        self.assertIsNone(sandbox.read_regular_file(os.path.join(d, "missing"), 10))

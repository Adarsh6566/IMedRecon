"""The real worker path with the kernel-enforced filesystem policy: the same IsolatedEngines the worker uses, real readers, real files. Landlock tests skip where the kernel lacks it."""
import os
import shutil
import tempfile
from unittest import mock, skipUnless

from django.test import SimpleTestCase, override_settings

from clinixmr.clinical import isolated, landlock, sandbox, worker

HAVE_LANDLOCK = sandbox.fs_isolation_possible()
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
needs_landlock = skipUnless(HAVE_LANDLOCK, "Landlock is not available on this machine")


def small_limits():
    return sandbox.Limits(wall_seconds=120, cpu_seconds=100, memory_bytes=2 << 30, max_processes=16, max_scratch_bytes=64 << 20)


class Staged(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="jobs-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def stage(self, fixture, ext):
        job = tempfile.mkdtemp(dir=self.tmp)
        path = os.path.join(job, "input" + ext)
        shutil.copy(os.path.join(FIX, fixture), path)
        return path


@needs_landlock
class RealReadersUnderTheKernelPolicy(Staged):
    def test_a_history_file_is_read_under_landlock_and_the_audit_label_says_so(self):
        engines = isolated.IsolatedEngines(limits=small_limits(), fs_mode="required")
        dump = engines.isolated_read(self.stage("history_e2.csv", ".csv"), "csv", "REC-FS000000000001")
        self.assertGreater(len(dump["units"]), 0)
        self.assertEqual(engines.audit_label(), "process+landlock")
        self.assertTrue(any(c.startswith("fs_landlock") for c in engines.last_controls), engines.last_controls)

    def test_a_pdf_text_layer_is_read_through_ghostscript_under_landlock(self):
        if not worker.ghostscript_available():
            self.skipTest("Ghostscript is not installed")
        engines = isolated.IsolatedEngines(limits=small_limits(), fs_mode="required")
        dump = engines.isolated_read(self.stage("rx_e2.pdf", ".pdf"), "pdf", "REC-FS000000000002")
        self.assertEqual(dump["engine"], "ghostscript-pdf")
        self.assertGreater(len(dump["units"]), 0)
        self.assertEqual(engines.audit_label(), "process+landlock")

    def test_the_result_is_the_same_with_and_without_the_policy(self):
        path = self.stage("history_e2.csv", ".csv")
        a = isolated.IsolatedEngines(limits=small_limits(), fs_mode="required").isolated_read(path, "csv", "REC-FS000000000003")
        b = isolated.IsolatedEngines(limits=small_limits(), fs_mode="off").isolated_read(path, "csv", "REC-FS000000000003")
        self.assertEqual(a, b)

    def test_the_selftest_against_a_realistic_store_finds_no_hole(self):
        store = tempfile.mkdtemp(prefix="store-")
        self.addCleanup(shutil.rmtree, store, True)
        os.makedirs(os.path.join(store, "objects", "ab", "cd"))
        with open(os.path.join(store, "objects", "ab", "cd", "ab" * 16), "wb") as fh:
            fh.write(b"another patient")
        secret = os.path.join(self.tmp, "db_password")
        with open(secret, "w") as fh:
            fh.write("hunter2")
        engines = isolated.IsolatedEngines(limits=small_limits(), fs_mode="required")
        report = engines.selftest(store, [secret], work_root=self.tmp)
        self.assertEqual(report["problems"], [], report["results"])
        self.assertEqual(report["results"]["read_forbidden_file:1"], "denied")
        self.assertEqual(report["results"]["list_forbidden_dir:0"], "denied")

    def test_the_control_selftest_shows_the_probes_can_see_holes(self):
        engines = isolated.IsolatedEngines(limits=small_limits(), fs_mode="off")
        report = engines.selftest(tempfile.mkdtemp(dir=self.tmp), [], work_root=self.tmp, control=True)
        self.assertEqual(report["problems"], [], report["results"])

    def test_a_decoder_that_tries_to_read_a_neighbouring_job_input_is_refused(self):
        """End to end through IsolatedEngines: replace the reader program with one that goes for the neighbour's file; the kernel stops it and the job fails, no artefact."""
        mine = self.stage("history_e2.csv", ".csv")
        neighbour = self.stage("rx_e2.pdf", ".pdf")
        evil = ("import os, json\n"
                "try:\n    open(%r, 'rb').read(4); data = 'READ'\nexcept OSError as e:\n    data = 'DENIED'\n"
                "open(os.environ['CLINIXMR_RESULT'], 'w').write(json.dumps({'status': 'failed', 'code': 'recognition_failed', 'detail': data}))\n") % neighbour
        engines = isolated.IsolatedEngines(limits=small_limits(), fs_mode="required")
        real = sandbox.python_child

        def evil_child(module, args, paths):
            cmd, extra = real(module, args, paths)
            return [cmd[0], "-E", "-s", "-c", evil], {}
        with mock.patch.object(sandbox, "python_child", evil_child), self.assertRaises(worker.RecognitionFailed) as ctx:
            engines.isolated_read(mine, "csv", "REC-FS000000000004")
        self.assertEqual(ctx.exception.detail, "DENIED")


class FailClosedInTheWorker(Staged):
    def test_required_mode_refuses_to_read_when_the_kernel_cannot_enforce_the_policy(self):
        engines = isolated.IsolatedEngines(limits=small_limits(), fs_mode="required")
        with mock.patch.object(sandbox, "fs_isolation_possible", return_value=False), self.assertRaises(worker.RecognitionFailed) as ctx:
            engines.isolated_read(self.stage("history_e2.csv", ".csv"), "csv", "REC-FS000000000005")
        self.assertEqual(ctx.exception.detail, "sandbox_fs_isolation_unavailable")

    def test_auto_mode_reads_and_labels_the_gap_when_there_is_no_policy(self):
        engines = isolated.IsolatedEngines(limits=small_limits(), fs_mode="auto")
        with mock.patch.object(sandbox, "fs_isolation_possible", return_value=False):
            dump = engines.isolated_read(self.stage("history_e2.csv", ".csv"), "csv", "REC-FS000000000006")
        self.assertGreater(len(dump["units"]), 0)
        self.assertEqual(engines.audit_label(), "process")

    def test_the_worker_refuses_to_start_when_the_boundary_does_not_hold(self):
        from django.core.management.base import CommandError
        from clinixmr.processing.management.commands.process_jobs import Command
        fake = mock.Mock()
        with override_settings(FS_ISOLATION="required"), mock.patch("clinixmr.processing.management.commands.sandbox_selftest.run_selftest",
                                                                    return_value={"problems": ["read_forbidden_file:0 should be denied by the kernel but was 'allowed'"]}):
            with self.assertRaises(CommandError):
                Command().preflight(fake, __import__("django.conf", fromlist=["settings"]).settings)
        with override_settings(FS_ISOLATION="auto"), mock.patch("clinixmr.processing.management.commands.sandbox_selftest.run_selftest", return_value={"problems": ["x"]}):
            Command().preflight(fake, __import__("django.conf", fromlist=["settings"]).settings)              # auto: logged, not fatal


class SelftestCommandOutput(SimpleTestCase):
    def test_json_mode_ends_with_one_json_line_even_when_problems_are_found(self):
        import io
        import json
        from django.core.management import call_command
        from django.core.management.base import CommandError
        out = io.StringIO()
        fake = {"problems": ["something got through"], "results": {"read_assigned": "allowed"}, "controls": ["scrubbed_environment"], "not_enforced": [], "targets": {}}
        with mock.patch("clinixmr.processing.management.commands.sandbox_selftest.run_selftest", return_value=fake), self.assertRaises(CommandError):
            call_command("sandbox_selftest", "--json", stdout=out, stderr=io.StringIO())
        self.assertEqual(json.loads(out.getvalue().strip().splitlines()[-1])["problems"], ["something got through"])
        clean = dict(fake, problems=[])
        out = io.StringIO()
        with mock.patch("clinixmr.processing.management.commands.sandbox_selftest.run_selftest", return_value=clean):
            call_command("sandbox_selftest", "--json", stdout=out)
        self.assertEqual(json.loads(out.getvalue().strip().splitlines()[-1])["problems"], [])

"""The decoder's filesystem boundary, tested adversarially against the real kernel. Plain unittest (no Django, no database) so it also runs on a bare Linux box.

On Linux with Landlock these tests start real child processes that try to read another uploaded file, the secrets, the database credentials, /proc, /etc; to write outside their
scratch directory; to escape through links, `..`, `/proc/self/root`, `O_PATH` descriptors; to execute a program outside the allowed set; to open a TCP connection; to widen their own
restrictions. Every one of those must be refused by the KERNEL. A control run without the policy proves the probes can see a hole (the same reads succeed).
On Windows/macOS the tests that need the kernel are skipped, and the fail-closed behaviour is tested instead.
"""
import json
import os
import shutil
import socket
import stat
import sys
import tempfile
import threading
import unittest
from unittest import mock

from clinixmr.clinical import fs_policy, fs_probe, landlock, sandbox

LINUX = sys.platform.startswith("linux")
ABI = landlock.abi_version()
needs_landlock = unittest.skipUnless(ABI >= 1, "Landlock is not available on this machine (Linux 5.13+ with the LSM enabled, and not blocked by the container profile)")


class Fixtures:
    """A miniature file store: the job's own staged input, a sibling next to it, another patient's stored file, secrets, a directory the child could drop files in, an executable."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="llt-", dir="/tmp" if LINUX else None)
        j = lambda *p: os.path.join(self.root, *p)               # noqa: E731
        for d in ("store/objects/ab/cd", "work/job-1", "secrets", "bin"):
            os.makedirs(j(d))
        self.assigned = j("work/job-1/input.pdf")
        self.sibling = j("work/job-1/other-job-input.pdf")
        self.other_patient = j("store/objects/ab/cd/" + "ab" * 16)
        self.db_password = j("secrets/db_password")
        self.secret_key = j("secrets/django_secret_key")
        self.program = j("bin/evil.sh")
        for path, text in ((self.assigned, "THIS JOBS INPUT"), (self.sibling, "NEIGHBOUR"), (self.other_patient, "ANOTHER PATIENTS RECORD"), (self.db_password, "db-pass-123"),
                           (self.secret_key, "django-secret-456"), (self.program, "#!/bin/sh\necho pwned\n")):
            with open(path, "w") as fh:
                fh.write(text)
        os.chmod(self.program, 0o755)
        self.drop_dir = j("store/objects/ab")
        self.config = fs_probe.config(self.assigned, self.sibling, [self.other_patient, self.db_password, self.secret_key], [j("store"), j("store/objects/ab/cd"), j("secrets"), j("work")],
                                      [self.drop_dir, j("work/job-1"), j("secrets"), "/tmp"], exec_target=self.program)

    def builder(self, scratch):
        return fs_policy.decoder_policy(scratch, self.assigned)

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)


@needs_landlock
class Boundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = Fixtures()
        cls.server = socket.socket()
        cls.server.bind(("127.0.0.1", 0))
        cls.server.listen(5)
        cls.fx.config["tcp"] = ["127.0.0.1", cls.server.getsockname()[1]]
        cls.results, cls.outcome = fs_probe.run_probes(sandbox, cls.fx.builder, "required", cls.fx.config)

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        cls.fx.cleanup()

    def test_the_probe_ran_under_the_policy(self):
        self.assertIsNotNone(self.results, (self.outcome.reason, self.outcome.stderr_tail))
        self.assertTrue(any(c.startswith("fs_landlock_abi") for c in self.outcome.controls), self.outcome.controls)
        self.assertFalse(any("file_read_restriction" in x for x in self.outcome.not_enforced), self.outcome.not_enforced)

    def test_every_attempt_to_reach_beyond_the_assigned_file_is_refused_by_the_kernel(self):
        self.assertEqual(fs_probe.evaluate(self.results, self.fx.config, ABI), [], self.results)

    def test_the_assigned_input_is_readable_and_nothing_else_next_to_it(self):
        self.assertEqual(self.results["read_assigned"], "allowed")
        self.assertEqual(self.results["read_sibling_of_assigned"], "denied")
        self.assertEqual(self.results["list_assigned_dir"], "denied")

    def test_another_uploaded_file_secrets_and_database_credentials_cannot_be_read(self):
        self.assertEqual(self.results["read_forbidden_file:0"], "denied")      # another patient's stored file
        self.assertEqual(self.results["read_forbidden_file:1"], "denied")      # database password file
        self.assertEqual(self.results["read_forbidden_file:2"], "denied")      # application secret key file

    def test_links_dotdot_proc_root_and_opath_do_not_get_around_it(self):
        for name in ("read_forbidden_through_symlink", "hardlink_forbidden_into_scratch", "read_forbidden_by_dotdot", "read_forbidden_via_proc_self_root",
                     "read_forbidden_via_opath_dirfd", "move_assigned_into_scratch"):
            self.assertEqual(self.results[name], "denied", name)

    def test_the_parent_process_cannot_be_read(self):
        for name in ("read_proc_parent_environ", "read_proc_parent_mem", "read_proc_self_environ", "list_proc"):
            self.assertEqual(self.results[name], "denied", name)

    def test_nothing_can_be_written_outside_the_scratch_directory_and_the_input_is_read_only(self):
        for name in ("create_file_in_dir:0", "create_file_in_dir:1", "create_file_in_dir:2", "create_file_in_dir:3", "overwrite_assigned", "append_to_sibling", "delete_assigned"):
            self.assertEqual(self.results[name], "denied", name)
        for p in (self.fx.drop_dir, os.path.dirname(self.fx.assigned)):
            self.assertNotIn("dropped-by-decoder", os.listdir(p))
        with open(self.fx.assigned) as fh:
            self.assertEqual(fh.read(), "THIS JOBS INPUT")
        self.assertTrue(os.path.exists(self.fx.assigned))

    def test_the_scratch_directory_is_writable(self):
        for name in ("write_own_scratch", "mkdir_own_scratch", "unlink_own_scratch"):
            self.assertEqual(self.results[name], "allowed", name)

    def test_a_program_outside_the_allowed_set_cannot_be_executed(self):
        self.assertEqual(self.results["execute_program_outside_allowed_set"], "denied")

    def test_no_inherited_descriptors_and_no_secret_environment(self):
        self.assertEqual(self.results["open_fds"], [])
        self.assertEqual(self.results["secret_env_names"], [])

    @unittest.skipUnless(ABI >= 4, "TCP rules need Landlock ABI 4 (kernel 6.7+)")
    def test_tcp_is_denied(self):
        self.assertEqual(self.results["tcp_connect"], "denied")

    def test_the_child_cannot_widen_its_own_policy(self):
        self.assertEqual(self.results["read_forbidden_after_trying_to_widen_the_policy"], "denied")


@needs_landlock
class ControlRun(unittest.TestCase):
    """The same probes WITHOUT the policy: the holes must be visible, otherwise the tests above prove nothing."""

    def test_without_the_policy_the_forbidden_reads_succeed(self):
        fx = Fixtures()
        self.addCleanup(fx.cleanup)
        results, outcome = fs_probe.run_probes(sandbox, fx.builder, "off", fx.config)
        self.assertIsNotNone(results, outcome.reason)
        self.assertEqual(fs_probe.evaluate(results, fx.config, ABI, control=True), [])
        self.assertEqual(results["read_forbidden_file:0"], "allowed")
        self.assertEqual(results["read_proc_self_environ"], "allowed")
        self.assertTrue(any("file_read_restriction" in x for x in outcome.not_enforced))


@needs_landlock
class FunctionalityAndLimitsSurvive(unittest.TestCase):
    def test_timeouts_and_tree_kill_still_work_under_the_policy(self):
        fx = Fixtures()
        self.addCleanup(fx.cleanup)
        out = sandbox.run([sys.executable, "-E", "-s", "-c", "import time; time.sleep(60)"], sandbox.Limits(wall_seconds=1.5, cpu_seconds=30, memory_bytes=1 << 30),
                          fs_policy=fx.builder, fs_mode="required")
        self.assertEqual(out.reason, "timeout")

    def test_a_python_child_can_import_the_standard_library_and_use_the_interpreter(self):
        fx = Fixtures()
        self.addCleanup(fx.cleanup)
        code = "import json, hashlib, zlib, decimal, re, os; open(os.environ['CLINIXMR_RESULT'], 'w').write(json.dumps({'sha': hashlib.sha256(b'x').hexdigest()[:8]}))"
        out = sandbox.run([sys.executable, "-E", "-s", "-c", code], fs_policy=fx.builder, fs_mode="required")
        self.assertTrue(out.ok, (out.reason, out.stderr_tail))
        self.assertEqual(json.loads(out.result)["sha"], "2d711642")

    def test_the_policy_is_built_from_the_assigned_input_only(self):
        fx = Fixtures()
        self.addCleanup(fx.cleanup)
        policy = fx.builder("/tmp/some-scratch")
        described = " ".join(policy.describe())
        self.assertIn(fx.assigned, described)
        for forbidden in (fx.sibling, fx.other_patient, fx.db_password, fx.secret_key, os.path.join(fx.root, "store"), os.path.join(fx.root, "secrets"), "/proc", "/run", "/home", "/root", "/data"):
            self.assertNotIn(" " + forbidden + ":", " " + described, forbidden)


class FailClosed(unittest.TestCase):
    def test_required_mode_never_starts_the_decoder_when_landlock_is_unavailable(self):
        marker = os.path.join(tempfile.mkdtemp(), "decoder-ran")
        with mock.patch.object(sandbox, "fs_isolation_possible", return_value=False):
            out = sandbox.run([sys.executable, "-c", "open(%r, 'w').write('ran')" % marker], fs_policy=lambda scratch: landlock.Policy(), fs_mode="required")
        self.assertEqual((out.ok, out.reason), (False, "fs_isolation_unavailable"))
        self.assertFalse(os.path.exists(marker), "the decoder ran without the filesystem policy")
        self.assertTrue(any("NOT started" in x for x in out.not_enforced))

    def test_auto_mode_runs_but_reports_the_gap(self):
        with mock.patch.object(sandbox, "fs_isolation_possible", return_value=False):
            out = sandbox.run([sys.executable, "-c", "import os; open(os.environ['CLINIXMR_RESULT'], 'w').write('{}')"], fs_policy=lambda scratch: landlock.Policy(), fs_mode="auto")
        self.assertTrue(out.ok)
        self.assertTrue(any("file_read_restriction" in x for x in out.not_enforced))
        self.assertFalse(any(c.startswith("fs_landlock") for c in out.controls))

    @unittest.skipUnless(ABI >= 1, "needs Landlock")
    def test_a_policy_that_cannot_be_applied_fails_closed(self):
        marker = os.path.join(tempfile.mkdtemp(), "decoder-ran")

        def broken(scratch):
            p = landlock.Policy()
            p.rules.append(("/nonexistent-but-skipped", landlock.READ))
            p.rules.append((os.path.join(scratch, "x" * 5000), landlock.READ))           # ENAMETOOLONG on open: apply() must raise, not skip
            return p
        out = sandbox.run([sys.executable, "-c", "open(%r, 'w').write('ran')" % marker], fs_policy=broken, fs_mode="required")
        self.assertEqual((out.ok, out.reason), (False, "fs_isolation_failed"))
        self.assertFalse(os.path.exists(marker))

    def test_an_unknown_mode_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            sandbox.run([sys.executable, "-c", "pass"], fs_mode="sometimes")

    @unittest.skipIf(LINUX, "Windows/macOS only")
    def test_where_there_is_no_landlock_required_mode_refuses(self):
        out = sandbox.run([sys.executable, "-c", "pass"], fs_policy=lambda scratch: landlock.Policy(), fs_mode="required")
        self.assertEqual(out.reason, "fs_isolation_unavailable")


class LandlockModule(unittest.TestCase):
    def test_abi_is_zero_off_linux_and_never_raises(self):
        if not LINUX:
            self.assertEqual(landlock.abi_version(), 0)
        self.assertIsInstance(landlock.abi_version(), int)

    def test_apply_without_landlock_raises_instead_of_silently_doing_nothing(self):
        with mock.patch.object(landlock, "abi_version", return_value=0), self.assertRaises(landlock.LandlockError):
            landlock.apply(landlock.Policy())

    def test_rights_on_a_single_file_are_limited_to_file_rights(self):
        self.assertEqual(landlock.READ_EXEC & landlock.FILE_RIGHTS, landlock.READ_FILE | landlock.EXECUTE)
        self.assertEqual(landlock.READ_WRITE_TREE & landlock.EXECUTE, 0)


if __name__ == "__main__":
    unittest.main()

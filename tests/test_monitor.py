"""The decisions of deploy/monitor.py, without a running stack: what counts as critical, that every problem carries an action, when an alert is sent (on change, on recovery,
repeated while critical), and that an undelivered alert is retried. The probes that touch Docker are exercised by deploy/smoke_test.py against the real containers."""
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("monitor", os.path.join(ROOT, "deploy", "monitor.py"))
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


def rows(**override):
    base = {s: {"Service": s, "State": "running", "Health": "healthy", "ExitCode": 0} for s in M.REQUIRED}
    base["migrate"] = {"Service": "migrate", "State": "exited", "Health": "", "ExitCode": 0}
    for k, v in override.items():
        if v is None:
            base.pop(k)
        else:
            base[k].update(v)
    return list(base.values())


class Containers(unittest.TestCase):
    def test_a_healthy_stack_is_ok(self):
        self.assertEqual(M.eval_containers(rows())["status"], M.OK)

    def test_a_stopped_unhealthy_or_missing_service_is_critical_and_named(self):
        for ov, word in (({"worker": {"State": "exited"}}, "worker is exited"), ({"web": {"Health": "unhealthy"}}, "web is unhealthy"), ({"proxy": None}, "proxy is missing")):
            r = M.eval_containers(rows(**ov))
            self.assertEqual(r["status"], M.CRIT)
            self.assertIn(word, r["message"])
            self.assertTrue(r["action"])

    def test_a_failed_migrate_job_is_critical(self):
        self.assertEqual(M.eval_containers(rows(migrate={"ExitCode": 1}))["status"], M.CRIT)


class Queue(unittest.TestCase):
    def test_idle_queue_ok(self):
        self.assertEqual(M.eval_queue({"queued": 0, "running": 0, "oldest_queued_seconds": 0, "problems": []})["status"], M.OK)

    def test_stuck_work_is_critical_and_recent_failures_only_a_warning(self):
        self.assertEqual(M.eval_queue({"problems": ["queued_too_long"]})["status"], M.CRIT)
        self.assertEqual(M.eval_queue({"problems": ["running_past_lease"]})["status"], M.CRIT)
        w = M.eval_queue({"problems": ["recent_failures"], "failed_in_window": {"recognition_failed": 2}})
        self.assertEqual(w["status"], M.WARN)
        self.assertTrue(w["action"])


class Thresholds(unittest.TestCase):
    def test_certificate(self):
        self.assertEqual(M.eval_cert(60)["status"], M.OK)
        self.assertEqual(M.eval_cert(15)["status"], M.WARN)
        self.assertEqual(M.eval_cert(3)["status"], M.CRIT)
        self.assertEqual(M.eval_cert(None)["status"], M.WARN)

    def test_backup_age_and_encryption(self):
        self.assertEqual(M.eval_backup(5, True)["status"], M.OK)
        self.assertEqual(M.eval_backup(30, True)["status"], M.WARN)
        self.assertEqual(M.eval_backup(60, True)["status"], M.CRIT)
        self.assertEqual(M.eval_backup(None, False)["status"], M.CRIT)
        self.assertEqual(M.eval_backup(1, False)["status"], M.CRIT)          # a plaintext backup is never fine, however fresh

    def test_offsite_copy(self):
        self.assertEqual(M.eval_offsite(2)["status"], M.OK)
        self.assertEqual(M.eval_offsite(30)["status"], M.WARN)
        self.assertEqual(M.eval_offsite(None)["status"], M.CRIT)

    def test_disk(self):
        self.assertEqual(M.eval_disk("/x", 0.5)["status"], M.OK)
        self.assertEqual(M.eval_disk("/x", 0.85)["status"], M.WARN)
        self.assertEqual(M.eval_disk("/x", 0.95)["status"], M.CRIT)

    def test_every_non_ok_result_says_what_to_do_and_ok_results_say_nothing(self):
        for r in (M.eval_cert(3), M.eval_backup(60, True), M.eval_offsite(None), M.eval_disk("/x", 0.95), M.eval_queue({"problems": ["queued_too_long"]}), M.eval_containers(rows(web=None))):
            self.assertTrue(r["action"], r)
        self.assertEqual(M.eval_cert(90)["action"], "")


class Alerting(unittest.TestCase):
    def test_overall_is_the_worst(self):
        self.assertEqual(M.overall([M.result("a", M.OK, ""), M.result("b", M.WARN, "")]), M.WARN)
        self.assertEqual(M.overall([M.result("a", M.WARN, ""), M.result("b", M.CRIT, "")]), M.CRIT)
        self.assertEqual(M.overall([]), M.OK)

    def test_alert_on_change_and_on_recovery_not_on_steady_state(self):
        now = time.time()
        self.assertFalse(M.should_alert(None, M.OK, now))
        self.assertTrue(M.should_alert(None, M.CRIT, now))
        self.assertTrue(M.should_alert({"status": M.OK}, M.CRIT, now))
        self.assertTrue(M.should_alert({"status": M.CRIT, "alerted_at": now}, M.OK, now))         # recovery is reported
        self.assertFalse(M.should_alert({"status": M.WARN, "alerted_at": now}, M.WARN, now))      # a standing warning is not repeated
        self.assertFalse(M.should_alert({"status": M.CRIT, "alerted_at": now - 3600}, M.CRIT, now))
        self.assertTrue(M.should_alert({"status": M.CRIT, "alerted_at": now - 13 * 3600}, M.CRIT, now))    # a standing critical is repeated
        self.assertTrue(M.should_alert({"status": "undelivered"}, M.CRIT, now))

    def test_the_alert_text_lists_only_problems_with_their_actions(self):
        t = M.alert_text([M.eval_cert(90), M.eval_backup(60, True)], M.CRIT, "h.example")
        self.assertIn("CRIT", t)
        self.assertIn("backup", t)
        self.assertIn("run deploy/backup.sh", t)
        self.assertNotIn("certificate valid", t)


class Backups(unittest.TestCase):
    def test_newest_backup_age_and_encryption_flag_come_from_the_manifest(self):
        d = tempfile.mkdtemp()
        self.assertEqual(M.newest_backup(d), (None, None))
        for name, enc, age_h in (("20250101T000000Z", True, 40), ("20250102T000000Z", False, 3)):
            os.makedirs(os.path.join(d, name))
            m = os.path.join(d, name, "manifest.json")
            json.dump({"encrypted": enc}, open(m, "w"))
            os.utime(m, (time.time() - age_h * 3600,) * 2)
        age, enc = M.newest_backup(d)
        self.assertAlmostEqual(age, 3, delta=0.1)
        self.assertFalse(enc)


class Main(unittest.TestCase):
    """The whole run with the probes replaced: exit status, state file, alert delivery and retry."""

    def run_main(self, results, env_cmd, state):
        from unittest import mock
        out = os.path.join(os.path.dirname(state), "alert.txt")
        sink = os.path.join(os.path.dirname(state), "sink.py")
        with open(sink, "w") as fh:
            fh.write("import sys; open(sys.argv[1], 'w').write(sys.stdin.read())" + chr(10))
        env = {"ALERT_COMMAND": '"%s" "%s" "%s"' % (sys.executable, sink, out)} if env_cmd else {}       # portable: no `cat`, works in cmd.exe and sh
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(M, "probe_containers", return_value=results[0]), mock.patch.object(M, "probe_https", return_value=[results[1]]), \
                mock.patch.object(M, "probe_queue", return_value=results[2]), mock.patch.object(M, "probe_backup", return_value=results[3]), mock.patch.object(M, "probe_disk", return_value=[]):
            if not env_cmd:
                os.environ.pop("ALERT_COMMAND", None)
                os.environ.pop("ALERT_WEBHOOK_FILE", None)
            code = M.main(["--url", "https://h.example", "--backup-dir", os.path.dirname(state), "--state-file", state])
        return code, out

    def test_a_critical_run_exits_2_alerts_once_and_a_recovery_alerts_again(self):
        d = tempfile.mkdtemp()
        state = os.path.join(d, "s.json")
        good = [M.result(n, M.OK, "fine") for n in ("containers", "https", "queue", "backup")]
        bad = [good[0], good[1], M.eval_queue({"problems": ["running_past_lease"]}), good[3]]
        code, out = self.run_main(bad, True, state)
        self.assertEqual(code, 2)
        self.assertIn("running_past_lease", open(out).read())
        os.remove(out)
        code, _ = self.run_main(bad, True, state)
        self.assertEqual((code, os.path.exists(out)), (2, False))                       # same state, no second alert
        code, out = self.run_main(good, True, state)
        self.assertEqual(code, 0)
        self.assertIn("all checks are ok again", open(out).read())

    def test_an_alert_with_no_working_channel_is_retried_next_time(self):
        d = tempfile.mkdtemp()
        state = os.path.join(d, "s.json")
        good = [M.result(n, M.OK, "fine") for n in ("containers", "https", "queue", "backup")]
        bad = [M.result("containers", M.CRIT, "worker is exited", "restart it")] + good[1:]
        code, _ = self.run_main(bad, False, state)
        self.assertEqual(code, 2)
        self.assertEqual(json.load(open(state))["status"], "undelivered")
        code, out = self.run_main(bad, True, state)
        self.assertIn("worker is exited", open(out).read())


if __name__ == "__main__":
    unittest.main()

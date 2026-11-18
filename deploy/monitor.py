#!/usr/bin/env python3
"""Health monitor for a running IMedRecon stack. Run it from the repository root on the HOST, from cron or a systemd timer (see docs/platform/RUNBOOK.md).

    python3 deploy/monitor.py --url https://imedrecon.example.org --backup-dir /srv/imedrecon-backups [--offsite-marker FILE] [--deep]

It checks, and for every problem says what to do about it:
  containers   db, web, worker and proxy are running and healthy; the migrate job exited 0
  https        the public URL answers /readyz/ over TLS with a valid chain (--cafile for a private CA; the database is reachable and migrations are applied) and the certificate has days left
  queue        the worker is draining the job queue (manage.py queue_status): nothing stuck, nothing past its lease, no recent failures
  backup       the newest encrypted backup is recent and really encrypted (and, with --offsite-marker, that it reached the off-host copy)
  disk         free space on the volumes that matter
  integrity    (--deep) the audit chain, stored files and review decisions agree (manage.py verify_integrity)

Exit status 0 = all ok, 1 = warnings, 2 = at least one critical problem. One JSON line is printed last. Alerts: when the overall state changed since the previous run, or a critical
problem has persisted for --repeat-hours, the alert text goes to a webhook (URL read from the file named by ALERT_WEBHOOK_FILE, never from the command line) and/or to the command in
ALERT_COMMAND (the text on its standard input; e.g. `mail -s imedrecon ops@example.org`). The state is kept in --state-file. Standard library only; it never changes the stack.
"""
import argparse
import datetime
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urlparse

OK, WARN, CRIT = "ok", "warn", "crit"
ORDER = {OK: 0, WARN: 1, CRIT: 2}
REQUIRED = ("db", "web", "worker", "proxy")


def result(name, status, message, action=""):
    return {"check": name, "status": status, "message": message, "action": action if status != OK else ""}


# ----------------------------------------------------------------------------- pure evaluation (unit-tested without a stack)

def eval_containers(rows):
    """rows: list of {"Service", "State", "Health", "ExitCode"} as `docker compose ps -a --format json` reports them."""
    by = {r.get("Service"): r for r in rows}
    bad = []
    for s in REQUIRED:
        r = by.get(s)
        if r is None:
            bad.append("%s is missing" % s)
        elif r.get("State") != "running":
            bad.append("%s is %s" % (s, r.get("State")))
        elif r.get("Health") not in ("healthy", "", None):
            bad.append("%s is %s" % (s, r.get("Health")))
    mig = by.get("migrate")
    if mig is not None and not (mig.get("State") == "exited" and int(mig.get("ExitCode") or 0) == 0):
        bad.append("the migrate job did not finish cleanly (%s, exit %s)" % (mig.get("State"), mig.get("ExitCode")))
    if bad:
        return result("containers", CRIT, "; ".join(bad), "docker compose -f deploy/compose.yaml ps -a; docker compose logs --tail 100 <service>; then `up -d` the service")
    return result("containers", OK, "db, web, worker, proxy running and healthy; migrate completed")


def eval_cert(days_left):
    if days_left is None:
        return result("certificate", WARN, "the certificate could not be read", "check the proxy and the --url host name")
    if days_left < 7:
        return result("certificate", CRIT, "certificate expires in %d day(s)" % days_left, "renew the certificate and reload the proxy (RUNBOOK section Certificates)")
    if days_left < 21:
        return result("certificate", WARN, "certificate expires in %d days" % days_left, "renew the certificate soon (RUNBOOK section Certificates)")
    return result("certificate", OK, "certificate valid for %d more days" % days_left)


def eval_queue(rep):
    """rep: the JSON of `manage.py queue_status`."""
    probs = list(rep.get("problems") or [])
    crit = [p for p in probs if p in ("queued_too_long", "running_past_lease")]
    warn = [p for p in probs if p not in crit]
    detail = "queued %s, running %s, oldest waiting %ss" % (rep.get("queued"), rep.get("running"), rep.get("oldest_queued_seconds"))
    if crit:
        return result("queue", CRIT, "%s (%s)" % (", ".join(crit), detail),
                      "the worker is stopped or stuck: `docker compose logs --tail 100 worker`, `docker compose restart worker`; an abandoned job is taken back by itself once its lease is over")
    if warn:
        return result("queue", WARN, "%s (failed in window: %s)" % (", ".join(warn), rep.get("failed_in_window")),
                      "open the Processing page of the affected case; permanent failures (unsupported or unreadable file) need a new upload, transient ones a retry")
    return result("queue", OK, detail)


def eval_backup(age_hours, encrypted, warn_hours=26.0, crit_hours=50.0):
    if age_hours is None:
        return result("backup", CRIT, "no backup found", "run deploy/backup.sh now and schedule it daily (RUNBOOK section Backups)")
    if not encrypted:
        return result("backup", CRIT, "the newest backup is not encrypted", "delete it, set BACKUP_PASSPHRASE_FILE and take a new one")
    if age_hours > crit_hours:
        return result("backup", CRIT, "newest backup is %.0f h old" % age_hours, "run deploy/backup.sh now and check the schedule (systemctl list-timers)")
    if age_hours > warn_hours:
        return result("backup", WARN, "newest backup is %.0f h old" % age_hours, "check that the daily backup timer ran")
    return result("backup", OK, "newest backup is %.1f h old, encrypted" % age_hours)


def eval_offsite(age_hours, warn_hours=26.0, crit_hours=50.0):
    if age_hours is None:
        return result("offsite", CRIT, "no off-host copy has ever been confirmed", "run deploy/backup_offsite.sh and check OFFSITE_TARGET and its ssh key")
    if age_hours > crit_hours:
        return result("offsite", CRIT, "last confirmed off-host copy is %.0f h old" % age_hours, "run deploy/backup_offsite.sh and read its error; check the remote host, key and free space there")
    if age_hours > warn_hours:
        return result("offsite", WARN, "last confirmed off-host copy is %.0f h old" % age_hours, "check that the off-host copy ran after the last backup")
    return result("offsite", OK, "off-host copy confirmed %.1f h ago" % age_hours)


def eval_disk(path, used_fraction, warn=0.80, crit=0.90):
    pct = int(used_fraction * 100)
    if used_fraction >= crit:
        return result("disk", CRIT, "%s is %d%% full" % (path, pct), "free space now: prune old backups (deploy/backup_prune.sh), `docker system prune` for unused images; extend the volume")
    if used_fraction >= warn:
        return result("disk", WARN, "%s is %d%% full" % (path, pct), "plan to free or extend space; old backups can be pruned with deploy/backup_prune.sh")
    return result("disk", OK, "%s is %d%% full" % (path, pct))


def overall(results):
    return max((r["status"] for r in results), key=lambda s: ORDER[s], default=OK)


def should_alert(prev, status, now, repeat_hours=12.0):
    """prev: {"status", "alerted_at"} or None. Alert on every change of the overall state (including recovery) and repeat a standing critical every repeat_hours."""
    if prev is None:
        return status != OK
    if prev.get("status") != status:
        return True
    if status == CRIT and now - float(prev.get("alerted_at") or 0) >= repeat_hours * 3600:
        return True
    return False


def alert_text(results, status, host):
    lines = ["IMedRecon %s on %s: %s" % (host, datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), status.upper())]
    for r in results:
        if r["status"] != OK:
            lines.append("- [%s] %s: %s -> %s" % (r["status"], r["check"], r["message"], r["action"]))
    if status == OK:
        lines.append("all checks are ok again")
    return "\n".join(lines)


# ----------------------------------------------------------------------------- probes (touch the host)

def sh(cmd, timeout=60, cwd=None):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)


def compose_cmd(args):
    cmd = ["docker", "compose", "-f", "deploy/compose.yaml"]
    if args.compose_override:
        cmd += ["-f", args.compose_override]
    return cmd


def probe_containers(args):
    p = sh(compose_cmd(args) + ["ps", "-a", "--format", "json"], cwd=args.root)
    if p.returncode != 0:
        return result("containers", CRIT, "docker compose ps failed: %s" % p.stderr.strip()[:200], "is Docker running and are you in the repository root?")
    rows = []
    for line in p.stdout.splitlines():
        line = line.strip()
        if line.startswith("["):
            rows.extend(json.loads(line))
        elif line.startswith("{"):
            rows.append(json.loads(line))
    return eval_containers(rows)


def probe_https(args):
    u = urlparse(args.url)
    host, port = u.hostname, u.port or 443
    ctx = ssl.create_default_context(cafile=args.cafile) if args.cafile else ssl.create_default_context()
    out = []
    try:
        req = urllib.request.Request(args.url.rstrip("/") + "/readyz/")
        with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
            body = json.loads(r.read(256).decode("ascii", "replace") or "{}")
            out.append(result("https", OK if (r.status == 200 and body.get("status") == "ok") else CRIT, "GET /readyz/ -> %s %s" % (r.status, body.get("status")),
                              "the application is not ready: docker compose logs --tail 100 web db"))
    except Exception as exc:                                                              # noqa: BLE001
        out.append(result("https", CRIT, "%s: %s" % (type(exc).__name__, exc), "check DNS, the proxy container, the firewall and the certificate chain"))
    days = None
    try:
        with socket.create_connection((host, port), timeout=10) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                not_after = ssl.cert_time_to_seconds(tls.getpeercert()["notAfter"])
                days = int((not_after - time.time()) // 86400)
    except Exception:                                                                     # noqa: BLE001
        days = None
    out.append(eval_cert(days))
    return out


def probe_queue(args):
    p = sh(compose_cmd(args) + ["exec", "-T", "web", "python", "manage.py", "queue_status", "--fail-on-stale"], cwd=args.root)
    lines = p.stdout.strip().splitlines()
    try:
        return eval_queue(json.loads(lines[-1]))
    except (ValueError, IndexError):
        return result("queue", CRIT, "queue_status gave no report: %s" % (p.stderr.strip() or p.stdout.strip())[:200], "is the web container up? `docker compose logs --tail 100 web`")


def probe_integrity(args):
    p = sh(compose_cmd(args) + ["exec", "-T", "web", "python", "manage.py", "verify_integrity"], timeout=600, cwd=args.root)
    try:
        rep = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return result("integrity", CRIT, "verify_integrity gave no report", "docker compose logs --tail 100 web")
    if rep.get("ok"):
        return result("integrity", OK, "audit chain, files and decisions agree (%s decisions, %s orphan files)" % (rep.get("decisions"), rep.get("orphan_files")))
    return result("integrity", CRIT, "problems: %s" % ", ".join(rep.get("problems") or ["unknown"])[:300],
                  "do NOT restart or prune; keep the volumes, take a backup of the current state and compare with the last good backup (RUNBOOK section Integrity failure)")


def newest_backup(directory):
    best = None
    if not os.path.isdir(directory):
        return None, None
    for name in os.listdir(directory):
        m = os.path.join(directory, name, "manifest.json")
        if os.path.isfile(m):
            if best is None or os.path.getmtime(m) > best[0]:
                best = (os.path.getmtime(m), m)
    if best is None:
        return None, None
    try:
        enc = bool(json.load(open(best[1])).get("encrypted"))
    except (OSError, ValueError):
        enc = False
    return (time.time() - best[0]) / 3600.0, enc


def probe_backup(args):
    age, enc = newest_backup(args.backup_dir)
    return eval_backup(age, enc, args.backup_warn_hours, args.backup_crit_hours)


def probe_offsite(args):
    age = (time.time() - os.path.getmtime(args.offsite_marker)) / 3600.0 if os.path.isfile(args.offsite_marker) else None
    return eval_offsite(age, args.backup_warn_hours, args.backup_crit_hours)


def probe_disk(args):
    out = []
    for path in dict.fromkeys([args.disk_path, args.backup_dir]):
        if path and os.path.isdir(path):
            u = shutil.disk_usage(path)
            out.append(eval_disk(path, u.used / u.total, args.disk_warn, args.disk_crit))
    return out


# ----------------------------------------------------------------------------- alerts

def send_alert(text, status):
    sent = []
    wf = os.environ.get("ALERT_WEBHOOK_FILE")
    if wf and os.path.isfile(wf):
        url = open(wf).read().strip()
        data = json.dumps({"text": text, "status": status}).encode()
        try:
            urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}), timeout=15).read()
            sent.append("webhook")
        except Exception as exc:                                                          # noqa: BLE001
            print("alert webhook failed: %s" % type(exc).__name__, file=sys.stderr)
    cmd = os.environ.get("ALERT_COMMAND")
    if cmd:
        p = subprocess.run(cmd, shell=True, input=text, capture_output=True, text=True, timeout=60)      # noqa: S602  (operator-configured command)
        if p.returncode == 0:
            sent.append("command")
        else:
            print("alert command failed (%d)" % p.returncode, file=sys.stderr)
    return sent


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True, help="public base URL, e.g. https://imedrecon.example.org")
    ap.add_argument("--cafile", help="CA bundle for a private CA or the self-signed test certificate")
    ap.add_argument("--root", default=os.getcwd(), help="repository root (where deploy/compose.yaml is)")
    ap.add_argument("--compose-override", default=os.environ.get("COMPOSE_OVERRIDE", ""), help="e.g. deploy/compose.asr.yaml")
    ap.add_argument("--backup-dir", required=True)
    ap.add_argument("--offsite-marker", help="file touched by deploy/backup_offsite.sh after a confirmed off-host copy")
    ap.add_argument("--disk-path", default="/var/lib/docker")
    ap.add_argument("--disk-warn", type=float, default=0.80, help="fraction of a volume in use that is a warning")
    ap.add_argument("--disk-crit", type=float, default=0.90, help="fraction of a volume in use that is critical")
    ap.add_argument("--backup-warn-hours", type=float, default=26.0)
    ap.add_argument("--backup-crit-hours", type=float, default=50.0)
    ap.add_argument("--state-file", default=os.path.join(os.path.expanduser("~"), ".imedrecon-monitor.json"))
    ap.add_argument("--repeat-hours", type=float, default=12.0)
    ap.add_argument("--deep", action="store_true", help="also run verify_integrity (heavier: run it daily, not every minute)")
    ap.add_argument("--no-alert", action="store_true")
    args = ap.parse_args(argv)

    results = [probe_containers(args)]
    results += probe_https(args)
    results.append(probe_queue(args))
    results.append(probe_backup(args))
    if args.offsite_marker:
        results.append(probe_offsite(args))
    results += probe_disk(args)
    if args.deep:
        results.append(probe_integrity(args))
    status = overall(results)

    for r in results:
        print("%-5s %-12s %s%s" % (r["status"].upper(), r["check"], r["message"], ("  -> " + r["action"]) if r["action"] else ""))
    now = time.time()
    prev = None
    try:
        prev = json.load(open(args.state_file))
    except (OSError, ValueError):
        pass
    alerted = []
    want = (not args.no_alert) and should_alert(prev, status, now, args.repeat_hours)
    if want:
        alerted = send_alert(alert_text(results, status, urlparse(args.url).hostname), status)
        if not alerted:
            print("no alert channel is configured or it failed: set ALERT_WEBHOOK_FILE or ALERT_COMMAND", file=sys.stderr)
    # an alert that could not be delivered is retried on the next run: the state is only advanced when it went out (or none was due)
    recorded = status if (alerted or not want) else "undelivered"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(args.state_file)), exist_ok=True)
        keep = now if alerted else ((prev or {}).get("alerted_at", 0) if (prev or {}).get("status") == status else 0)
        json.dump({"status": recorded, "alerted_at": keep, "checked_at": now}, open(args.state_file, "w"))
    except OSError as exc:
        print("could not write the state file: %s" % exc, file=sys.stderr)
    print(json.dumps({"status": status, "alerted": alerted, "checks": results}, sort_keys=True))
    return {OK: 0, WARN: 1, CRIT: 2}[status]


if __name__ == "__main__":
    sys.exit(main())

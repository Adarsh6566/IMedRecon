# Runbook: provisioning, deploying and operating IMedRecon on one Linux host

Research prototype. Synthetic or de-identified data only. This runbook has **not** been executed on a real internet-facing host: no host, domain or certificate was available. Every command
below is the one the repository's own CI and smoke test run against real containers; what differs on a real host (DNS, a CA-issued certificate, the firewall, an off-host backup
destination) is marked **[host]** and was not verified.

## 1. What the owner must supply

| # | Item | Requirement | Used for |
|---|---|---|---|
| 1 | A Linux VM | x86-64, Debian 12 or Ubuntu 22.04/24.04, kernel >= 5.13 **with Landlock** (`grep -o landlock /sys/kernel/security/lsm`), 4 vCPU, 8 GB RAM (4 GB without speech), 40 GB disk | the stack; the worker refuses to start without Landlock (`CLINIXMR_FS_ISOLATION=required`) |
| 2 | Root or sudo on it | to install Docker and open ports | installation |
| 3 | A DNS name | an A/AAAA record to the VM | the public URL |
| 4 | A TLS certificate and private key for that name | from a CA (for example Let's Encrypt); PEM | HTTPS (the generated one is self-signed, for tests) |
| 5 | Inbound ports | 443 (HTTPS) and 80 (redirect to HTTPS); 22 for administration from known addresses only | access |
| 6 | An off-host backup destination | an SSH-reachable directory (`user@host:/path`) with a dedicated key, or a mounted remote volume | disaster recovery |
| 7 | A place for the backup passphrase | a password manager or vault that is **not** on the VM | restoring backups |
| 8 | An alert channel | an e-mail command (`mail`) or a chat/incident webhook URL | monitoring |
| 9 | Outbound internet once, for the build | Docker Hub, PyPI, Debian mirrors; for speech also huggingface.co | `docker compose build` |

Nothing else is needed: no cloud API, no managed database, no message broker, no object-storage service. At run time the application containers have no route to the internet.

## 2. Prepare the host **[host]**

```bash
# as root or with sudo, once
adduser --disabled-password --gecos "" imedrecon && usermod -aG docker imedrecon      # after Docker is installed
grep -o landlock /sys/kernel/security/lsm                                              # must print: landlock
```

Install Docker Engine 24+ and the Compose plugin from Docker's official repository (follow docs.docker.com/engine/install for your distribution), then:

```bash
apt-get install -y git gnupg openssl rsync python3                                      # gnupg: backups; rsync: off-host copy; python3: monitor, smoke test
ufw default deny incoming && ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp && ufw enable
```

Do **not** publish PostgreSQL: the compose file exposes only the proxy; the database, web and worker are on internal networks.

## 3. Get the code and make the secrets **[host]**

```bash
su - imedrecon
git clone <repository-url> imedrecon && cd imedrecon && git checkout <release-commit>
sh deploy/make_secrets.sh deploy/secrets imedrecon.example.org     # creates deploy/secrets (mode 0700), refuses to overwrite
```

Put the real certificate and key over the generated self-signed pair (the **full chain** in `proxy.crt`):

```bash
cp /path/to/fullchain.pem deploy/secrets/proxy.crt && cp /path/to/privkey.pem deploy/secrets/proxy.key
chmod 0444 deploy/secrets/proxy.crt deploy/secrets/proxy.key        # readable by the container user; the 0700 directory keeps other host users out
sh deploy/check_secrets.sh deploy/secrets imedrecon.example.org     # must end with no FAIL
```

`check_secrets.sh` verifies: every file present, directory mode 0700, nothing group/world-writable, nothing tracked by git, certificate matches its key and is valid for the host name and
not about to expire, database certificate verifies against the database CA. **Copy `deploy/secrets/backup_passphrase` to your password manager now**: without it no backup can be restored.

Stack settings (environment of the compose command, or a `deploy/.env` file that is not committed):

```bash
export CLINIXMR_HOST=imedrecon.example.org
export CLINIXMR_ORIGIN=https://imedrecon.example.org
export HTTPS_PORT=443 HTTP_PORT=80
```

## 4. Start the stack and the first administrator

```bash
docker compose -f deploy/compose.yaml up -d --build                  # speech recognition OFF
sh deploy/wait_healthy.sh
docker compose -f deploy/compose.yaml exec web python manage.py bootstrap_admin <name>    # prompts for the password if CLINIXMR_BOOTSTRAP_PASSWORD is not set
curl -fsS https://imedrecon.example.org/readyz/                      # {"status":"ok"}
```

The administrator is sent to a forced password change and second-factor enrolment on first sign-in. Create the other users in the interface (**Manage users**), then grant case access (**Case access**).

**Experimental speech recognition** is a separate, deliberate decision (see README section 6): add `-f deploy/compose.asr.yaml` to every compose command (`export COMPOSE_OVERRIDE=deploy/compose.asr.yaml` makes the
helper scripts do it). The model (about 460 MB) is downloaded **at build time** and verified by SHA-256; the running worker needs no internet. If the worker logs `speech model: ...` and exits, the model files do not match their pin: rebuild; do not bypass it.

## 5. Verify the deployment (same checks as CI)

```bash
python3 deploy/smoke_test.py --port 443 --http-port 80      # DESTRUCTIVE: runs against a throw-away stack; do NOT run it against a stack that holds data
```

Run the smoke test on a **separate, empty** stack (it creates users and cases, kills the worker, and backs up, destroys and restores the volumes). On the production host verify instead with
`check_secrets.sh`, `monitor.py --deep` (section 7), a test upload by a coordinator, and a restore drill (section 6).

## 6. Backups

Encrypted (AES-256, gpg symmetric) database dump + uploaded files + manifest with checksums and the integrity report.

```bash
export BACKUP_PASSPHRASE_FILE=deploy/secrets/backup_passphrase
sh deploy/backup.sh /srv/imedrecon-backups                                   # local only
OFFSITE_TARGET=backup@storage.example.org:/srv/imedrecon OFFSITE_SSH_KEY=~/.ssh/imedrecon_backup \
  sh deploy/backup_offsite.sh /srv/imedrecon-backups                         # backup + off-host copy + checksum comparison + marker + prune
```

`backup_offsite.sh` refuses to run without the passphrase, refuses to copy anything that is not an encrypted file, compares SHA-256 of every copied file, and only then writes the marker that the monitor reads.
The passphrase is never copied with the backups. Retention: local 14 days (`BACKUP_KEEP_DAYS`, the newest two are always kept); remote retention is the destination's policy.

Schedule it daily (systemd timer, as the deploying user) **[host]**:

```ini
# /etc/systemd/system/imedrecon-backup.service
[Service]
Type=oneshot
User=imedrecon
WorkingDirectory=/home/imedrecon/imedrecon
Environment=BACKUP_PASSPHRASE_FILE=deploy/secrets/backup_passphrase OFFSITE_TARGET=backup@storage.example.org:/srv/imedrecon OFFSITE_SSH_KEY=/home/imedrecon/.ssh/imedrecon_backup
ExecStart=/bin/sh deploy/backup_offsite.sh /srv/imedrecon-backups
# /etc/systemd/system/imedrecon-backup.timer
[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true
[Install]
WantedBy=timers.target
```

`systemctl enable --now imedrecon-backup.timer`. Use `StrictHostKeyChecking=yes`: add the remote host key to the user's `known_hosts` first (`ssh-keyscan` and compare the fingerprint out of band).

**Restore** (into EMPTY volumes; this destroys the current data):

```bash
docker compose -f deploy/compose.yaml down -v
BACKUP_PASSPHRASE_FILE=deploy/secrets/backup_passphrase sh deploy/restore.sh /srv/imedrecon-backups/<UTC timestamp>
```

The script loads the dump, unpacks the files, re-applies the role grants and compares `verify_integrity` with the manifest (audit head, counts, file hashes, decisions); exit status 0 only if they agree. **Do a restore
drill on a spare host at least quarterly** and after any change to the backup scripts: an untested backup is a hope, not a backup. Never restore onto a stack you cannot afford to lose without a fresh backup of it first.

## 7. Monitoring and alerts

`deploy/monitor.py` (standard library, read-only) checks: containers running and healthy, the migrate job, `/readyz/` over TLS with the real certificate chain, certificate expiry (warn 21 days, critical 7), the job queue
(stuck or past-lease jobs critical, recent failures a warning), backup age (warn 26 h, critical 50 h, and that it is encrypted), off-host copy age, disk use (warn 80%, critical 90%), and with `--deep` the audit/files/decisions integrity.
Every problem prints the action to take. Exit status 0 / 1 / 2 = ok / warning / critical.

```bash
python3 deploy/monitor.py --url https://imedrecon.example.org --backup-dir /srv/imedrecon-backups --offsite-marker /srv/imedrecon-backups/.offsite_ok
```

Alerts go out when the overall state changes (including recovery) and repeat every 12 h while critical; an alert that could not be delivered is retried on the next run. Channels (set in the unit's environment):

* `ALERT_WEBHOOK_FILE=/home/imedrecon/.alert-webhook` - a file holding the webhook URL (kept out of the command line and process list);
* `ALERT_COMMAND='mail -s "IMedRecon" ops@example.org'` - the alert text is the command's standard input.

```ini
# /etc/systemd/system/imedrecon-monitor.service           (timer: OnCalendar=*:0/5 for the fast checks)
[Service]
Type=oneshot
User=imedrecon
WorkingDirectory=/home/imedrecon/imedrecon
Environment=ALERT_COMMAND='mail -s IMedRecon ops@example.org'
ExecStart=/usr/bin/python3 deploy/monitor.py --url https://imedrecon.example.org --backup-dir /srv/imedrecon-backups --offsite-marker /srv/imedrecon-backups/.offsite_ok
# a second unit/timer with --deep once a day runs the integrity check
```

Also useful: `docker compose -f deploy/compose.yaml exec web python manage.py queue_status` (queue and failures) and `... verify_integrity`. Logs are JSON lines (`docker compose logs`): no passwords, keys, document
content or uploaded file names appear in them (checked in the smoke test).

## 8. Operations

| Situation | Do |
|---|---|
| Worker down or a job stuck | `docker compose logs --tail 100 worker`; `docker compose restart worker`. An abandoned job is taken back by itself after its lease (10 min) and read once. Uploads keep being accepted while the worker is down. |
| A file shows *failed* | the Processing page says why and offers a retry for transient causes; permanent ones (unsupported, corrupt, too long) need a corrected upload |
| Certificate renewal | replace `deploy/secrets/proxy.crt` and `proxy.key`, run `sh deploy/check_secrets.sh deploy/secrets <host>`, then `docker compose -f deploy/compose.yaml up -d --force-recreate proxy` |
| Lost authenticator | an administrator resets the second factor: `docker compose exec web python manage.py reset_mfa --username <user> --reason <short generic reason>` |
| Rotate field-encryption keys | `manage.py rotate_field_keys` (see P3_SECURITY.md) |
| Integrity failure (`verify_integrity` not ok, or the monitor says so) | do **not** restart, prune or restore over it. Take a backup of the current state, keep the volumes, compare with the last good backup (restore it on a spare host), and treat it as a security incident until explained |
| Upgrade | `git fetch && git checkout <new-release>`; `sh deploy/backup_offsite.sh ...`; `docker compose -f deploy/compose.yaml up -d --build`; `sh deploy/wait_healthy.sh`; run `monitor.py --deep`. Migrations run in the one-shot `migrate` job; roles are re-granted after each. Roll back by checking out the previous release and restoring the backup taken just before if a migration changed the schema. |
| Take base-image security updates | pull the tags named in `deploy/Dockerfile`, copy the new `@sha256:` digests into the three `ARG`s, rebuild, run the smoke test on a spare stack, then deploy |
| Change a dependency | edit `requirements/*.txt`, then `uv pip compile` as in section 9, run `python scripts/check_locks.py`, rebuild |

## 9. Reproducible builds

* Base images are pinned by digest in `deploy/Dockerfile`.
* Python packages are installed with `pip install --require-hashes --no-deps -r requirements/lock/<web|worker|asr>.lock` (every package, direct and transitive, with SHA-256 of every acceptable file). The human-maintained
  pins stay in `requirements/*.txt`; `python scripts/check_locks.py` fails if a lock disagrees with them. To regenerate (Linux x86-64, Python 3.11 wheels):

```bash
cd requirements
uv pip compile web.txt prod.txt  --generate-hashes --python-platform x86_64-manylinux_2_28 --python-version 3.11 --no-header --no-annotate -o lock/web.lock
uv pip compile web.txt ci.txt    --generate-hashes --python-platform x86_64-manylinux_2_28 --python-version 3.11 --no-header --no-annotate -o lock/worker.lock
uv pip compile asr.txt           --generate-hashes --python-platform x86_64-manylinux_2_28 --python-version 3.11 --no-header --no-annotate -o lock/asr.lock
```

* The speech model is pinned by repository revision and per-file SHA-256 (`deploy/asr_check/model-pin.json`) and verified at build time and at worker start.
* **Not pinned:** Debian packages installed in the worker image (`ghostscript`, `tesseract-ocr`, `tesseract-ocr-eng`) come from the pinned base image's distribution repositories at build time; their exact versions are
  recorded by the CI job `deploy` (`ocr-container/engine-and-data-versions.txt`) but a rebuild months later can pull newer security releases. Developers' environments keep using `requirements/*.txt` unchanged.

## 10. Known operational limits

Single host; no high availability; no automatic certificate renewal (a CA client such as certbot can write `proxy.crt`/`proxy.key`, followed by the recreate command above); no central log shipping;
backups protect against loss, not against someone who holds both the backups and the passphrase; no intrusion detection. See [D3_RELEASE.md](D3_RELEASE.md) for the complete list.

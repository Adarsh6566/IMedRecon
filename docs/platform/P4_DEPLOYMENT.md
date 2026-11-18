# Day 4: reproducible deployment and operations

Status: **a single-host Docker Compose deployment exists and is exercised end to end in CI on a Linux runner with synthetic documents. Not production-ready.**
Section "What has been tested where" says exactly which controls were verified by which means.

## Shape

```
internet -> proxy (nginx, TLS 1.2+, static files, size/rate limits)            network: edge + app
              -> web (gunicorn, Django)                                         network: app   (internal: no route out)
                    -> db (PostgreSQL 16, TLS required)                         networks: app, jobs
worker (process_jobs; reads files, runs the decoders in a child process)        network: jobs  (internal: reaches only db)
migrate (one-shot: migrations + role grants, table-owner credentials)           network: app
```

* **Modular monolith preserved**: one codebase, two images built from it. The **web image contains no decoder and no intelligence package**; the **worker image contains Ghostscript and `src/imedrecon` and nothing that serves HTTP**.
* No Kubernetes, no orchestrator, no message broker: PostgreSQL is the queue (as before), Compose is the supervisor.

## Run it

```
sh deploy/make_secrets.sh deploy/secrets localhost       # throw-away secrets + self-signed certificates (replace proxy.crt/key with a real certificate for a real host)
docker compose -f deploy/compose.yaml up -d --build
sh deploy/wait_healthy.sh
docker compose -f deploy/compose.yaml exec -e CLINIXMR_BOOTSTRAP_PASSWORD=... web python manage.py bootstrap_admin <name>
```

The first sign-in forces a password change and TOTP enrolment (production settings require MFA). `HTTPS_PORT`, `HTTP_PORT`, `CLINIXMR_HOST`, `CLINIXMR_ORIGIN` and `SECRETS_DIR` can be set in the environment.

## Images (`deploy/Dockerfile`, one file, targets `web`, `worker`, `proxy`, `db`)

* Python 3.11 slim base, pinned requirements (`requirements/web.txt`, plus `prod.txt` for gunicorn in the web image, `ci.txt` for Pillow in the worker). Non-root user `10001`, no shell login, no pip cache, no bytecode.
* Day 3: base images are pinned by digest and pip installs use hash-pinned lock files (`requirements/lock/`, `pip --require-hashes`); see RUNBOOK.md section 9. **Still not done**: no image scan, no SBOM, no signing; Debian packages in the worker are not version-pinned.

## Container hardening (compose)

| Control | web | worker | proxy | migrate |
|---|---|---|---|---|
| read-only root filesystem | yes | yes | yes | yes |
| non-root user | 10001 | 10001 | nginx (unprivileged image) | 10001 |
| all capabilities dropped, `no-new-privileges` | yes | yes | yes | yes |
| memory / pids limits | yes | yes (4 GB, 128) | yes | yes |
| CPU limit | 1.5 | 2 | - | - |
| network | `app` (internal) | `jobs` (internal) | `edge` + `app` | `app` |
| file store | read-write | **read-only** mount | - | read-write |
| scratch | `/tmp` tmpfs | `/scratch` tmpfs, private, 1 GB | `/tmp` tmpfs | `/tmp` tmpfs |

The worker therefore has no route to the internet or to the web tier, cannot write to its root filesystem or to the stored files, and the decoder child process inside it is additionally limited by `clinical/sandbox.py` (see P3_SECURITY.md). Together this closes the two gaps Day 3 listed for the decoder: **network** (the container network is internal) and **file writes**; **file reads** by the decoder are still not restricted beyond what the container can see (the file store, read-only, and its own scratch).

## Database roles

`db/init-roles.sh` (first start only) creates `clinixmr_owner`, `clinixmr_web`, `clinixmr_worker`, none a superuser. The bootstrap superuser (`postgres`) is used by nothing else. **`clinixmr_owner` is used only by the one-shot `migrate` job and by backups**; web and worker run with the least-privilege grants of `clinixmr/dbroles.py`, which the migrate job re-applies after every migration (`manage.py apply_db_grants`). `pg_hba.conf` rejects any network connection without TLS; clients use `sslmode=verify-full` against a private CA.

## Secrets and configuration

* Secrets are files (`deploy/secrets/*`, git-ignored): Django secret key, field-encryption keys, four database passwords, TLS keys/certificates, backup passphrase. They are mounted by Compose, copied by the entrypoint into a per-container tmpfs with mode 0400, and read through the `NAME_FILE` convention. **No secret is in an image, an environment variable value, or `docker inspect` output** (checked by the smoke test).
* `make_secrets.sh` writes the files world-readable because Compose bind-mounts keep host permissions and the container user is not the host user. Protect the directory itself (0700, owned by the deploying account, ideally a tmpfs or a secret-manager mount). Replace this script with your secret manager in a real deployment.
* Production settings still fail closed on anything missing or unsafe (MFA required, field keys, TLS to the database, isolation on, https origins, exact hosts).

## Reverse proxy and TLS (`deploy/nginx`)

TLS 1.2/1.3 only, no session tickets, HTTP redirects to HTTPS, static files with a one-year immutable cache, `client_max_body_size 101m`, a rate limit on form submissions to `/login/` and `/mfa/verify/` (20/min per address, burst 10; the application keeps its per-account lockout), the client's `X-Forwarded-For` replaced, a request id generated per request and passed on, JSON access log without query strings. The certificate is **self-signed** in the generated secrets: use a real certificate (or put an ACME client or a managed load balancer in front) for any real host. HSTS and the other headers come from the application.

## Health and operational visibility

* `GET /healthz/` (liveness, no database) and `GET /readyz/` (database reachable and every migration applied): public, JSON, no detail. Web container health = `/readyz/`.
* **Worker**: a heartbeat thread writes a file every 10 s; the container health check (`manage.py worker_health`) needs a fresh heartbeat and a database answer.
* `manage.py queue_status [--max-queued-age N --fail-on-stale]`: JSON of queued/running counts, oldest wait, running-past-lease, failures in the last 24 h (and, separately, explicit non-results such as "no OCR engine here"); non-zero exit when the queue looks stuck. Counts only: no case, document or user data. Suitable for any cron or monitoring agent.
* **Logs**: one JSON object per line on stdout for web, worker and proxy; every line has a request id (returned as `X-Request-ID`); worker lines carry job id, kind, outcome, attempts, duration; exceptions are class + stack frames only, never the message. Lease expiries and abandoned jobs are logged at WARNING/ERROR. Ship them with the host's log driver; there is no log aggregation or alerting here.
* `manage.py verify_integrity`: audit chain, every stored file against its SHA-256, artefacts, finding counts, run numbering; also the audit head hash and counts a restore must reproduce.

## Backup and restore

`deploy/backup.sh DIR` writes `db.dump.gpg` (pg_dump custom format), `files.tar.gpg` (the file store) and `manifest.json` (plain checksums + the integrity report of the live system). Encryption is gpg symmetric AES-256 with the passphrase file; the script refuses to run without it unless `BACKUP_ALLOW_PLAINTEXT=1`. `deploy/restore.sh DIR` restores into **empty** volumes (`docker compose down -v` first), loads the dump as the table-owner role, unpacks the files, runs the migrate job (re-applying the grants) and compares `verify_integrity` with the manifest: audit chain valid, **same audit head hash**, same counts, every file hash matching. The CI smoke test does exactly this: back up, destroy every volume, restore, verify, sign in again and read the findings.

Not done: scheduled backups, off-host copies, retention, point-in-time recovery (WAL archiving), key management for the backup passphrase, a restore into a different PostgreSQL major version, and an RPO/RTO measurement.

## What has been tested where

| Control | Tested locally (Windows, no Docker) | Tested in CI (Linux runner, real containers) | Deployment-tested (real host, real users, real certificate) |
|---|---|---|---|
| Health endpoints, JSON logs, request ids, queue_status, worker_health, verify_integrity (logic) | yes (unit tests) | yes | no |
| Images build; stack starts; migrate job; role grants applied | no | yes (the `deploy` job) | no |
| TLS, headers, redirect, rate limit, static serving | no | yes (smoke test) | no (self-signed certificate) |
| Non-root, read-only root, caps dropped, limits, internal networks, worker cannot reach the internet | no | yes (docker inspect + attempted connections) | no |
| Database roles, TLS to the database, non-TLS refused | no (SQLite) | yes | no |
| Upload -> worker (Ghostscript PDF text layer, CSV) -> findings; explicit non-result for images | partly (Windows readers) | yes | no |
| Backup -> destroy volumes -> restore -> identical audit head | no | yes | no (never done on a real host or with real data volumes) |

CI results are recorded in the commit history of this branch; the smoke test prints PASS/FAIL per check and the job fails on any FAIL.

## Known gaps and blockers

* **Image reading on Linux** is done by Tesseract 5 with English data (selected on measured results, `docs/benchmark/I-3_linux_ocr_report.md`). Known weak spots: tables, heavy scan noise (reported as an explicit failure), binarised or very low-resolution pages; handwriting is not supported; languages other than English and pages rotated by 90/180 degrees are not handled. Real-world accuracy is unmeasured.
* Speech recognition models are not in the worker image: audio is an explicit `asr_disabled` non-result in the deployed stack (speech recognition is experimental and off by default; see D1_END_TO_END.md for what a deployment with it switched on needs).
* Single host, single database: no high availability, no failover, no zero-downtime deploy; `up` re-runs the migrate job before web and worker restart.
* No WAF, no DDoS protection, no intrusion detection, no host hardening guide, no monitoring/alerting stack, no log retention policy, no external audit-chain anchoring.
* The self-signed certificate and generated secrets are for tests. A real deployment needs a certificate, a secret manager, a firewall in front of ports 80/443, and a documented update procedure for base images and dependencies.
* The first-run bootstrap administrator password is passed on a command line (`exec -e`) in the documented command; use an interactive prompt or a secret file on a real host.

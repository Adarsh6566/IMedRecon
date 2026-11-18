# Day 2: deployment and hardening

Research prototype. Synthetic or de-identified data only. Nothing here is a claim of clinical or production readiness.

## 1. Deployment status (stated plainly)

* **No hosted deployment exists.** No domain, no host, no TLS certificate and no cloud account were provided, and none was invented. The stack is
  verified as a set of real containers on a CI runner (job `deploy`: build, start, smoke test, backup/restore, teardown), not on a host reachable by URL.
* The same Compose files start the stack on any Linux host with Docker Engine + Compose v2. What the owner must supply is in section 2.

## 2. What hosting needs (credentials, domain, infrastructure the owner must provide)

| Need | Why | Notes |
|---|---|---|
| A Linux VM (x86-64, kernel >= 5.13 with Landlock enabled, Docker Engine 24+, Compose v2) | worker isolation `FS_ISOLATION=required` fails closed without Landlock | check `cat /sys/kernel/security/lsm` contains `landlock`. 4 GB RAM minimum for the worker; 8 GB with ASR |
| A DNS name pointing at the VM | the proxy serves TLS for one name | `CLINIXMR_HOST` (-> `CLINIXMR_ALLOWED_HOSTS`) must name it |
| A TLS certificate and key for that name | the proxy refuses plain HTTP | supplied as files (`deploy/nginx` mounts them); the self-signed one the smoke test generates is for tests only |
| Secrets generated on the host (`deploy/make_secrets.sh`) | database passwords, Django secret key, field key | never committed; delivered as files and read through `*_FILE` |
| Outbound access once, to build | pulls base images and (ASR image only) one pinned model revision | at run time the stack needs no outbound access; the worker network is internal |
| A backup destination off the host | `deploy/backup.sh` writes a local archive | copying it off-host is the owner's job; this repository does not hold that credential |

Not required and not used: BigQuery or any cloud API, a message broker, an object-storage service (storage is a private directory/volume behind the app), email.

## 3. Procedure on a host

```bash
git clone <repo> && cd <repo>
sh deploy/make_secrets.sh deploy/secrets <public-host-name>   # creates the secret files on this host only; refuses to overwrite
export CLINIXMR_HOST=<public-host-name>             # becomes CLINIXMR_ALLOWED_HOSTS; put the real certificate and key where deploy/nginx expects them
docker compose -f deploy/compose.yaml up -d --build               # speech recognition OFF (default)
# optional, experimental speech recognition:
docker compose -f deploy/compose.yaml -f deploy/compose.asr.yaml up -d --build
sh deploy/wait_healthy.sh                          # waits for db, migrate, web, worker, proxy
docker compose -f deploy/compose.yaml exec -e CLINIXMR_BOOTSTRAP_PASSWORD=... web python manage.py bootstrap_admin <name>   # first administrator (P4_DEPLOYMENT.md 25; the password is on a command line: use a prompt or secret file on a real host)
```

What the stack configures (all already in `deploy/`, unchanged architecture): PostgreSQL 16 with TLS and three roles (`clinixmr_owner` for migrations only,
`clinixmr_web`, `clinixmr_worker`, least privilege; the audit and review tables are append-only for them); migrations run once in the `migrate` job before web and
worker start; documents sit in a private volume under opaque names; the worker runs on an internal network with a read-only root, 4 GB / 2 CPU / 128 pids and Landlock.

## 4. Experimental speech recognition: availability decision

* **Default and the deployed configuration: OFF.** Audio is stored, never read, and the user interface says so ("Audio is not read in this deployment").
* **Available only by choosing the override** `deploy/compose.asr.yaml`. It builds the `worker-asr` image target: pinned libraries (`requirements/asr.txt`) and one pinned
  model revision (`Systran/faster-whisper-small@536b0662...`, per-file SHA-256 in `deploy/asr_check/model-pin.json`) baked in at build time and re-verified when the worker starts.
  A worker whose model differs or is missing **does not start**: the feature is available only when it works.
* Limits: audio longer than `CLINIXMR_ASR_MAX_SECONDS` (default 900) is refused *before* the model is used (`audio_too_long`, permanent); the existing job lease bounds processing time.
* Provenance recorded with every transcript: engine and library versions, model name and the SHA-256 of the loaded `model.bin`, VAD gate settings, prompt/vocabulary rule, and the limitation note.
* Every finding that rests on speech is marked, and cannot be confirmed without an explicit acknowledgement. Validation was on synthetic audio only (`docs/benchmark/I-4_asr_validation.md`).
* The deploy CI job runs a real WAV file through the actual `worker-asr` container (Landlock on). **If that job is red, the feature is not to be offered; leave the override unused.** The result of the latest run is in the Day 2 report, not here.

## 5. Concurrency, crash recovery, consistency

* **Upload 500.** The explanation (audit-chain advisory lock vs. deferred foreign-key checks, fixed by taking constraints immediate before the lock) is *inferred*, not proven. Evidence now:
  a deterministic interleaving test, a repeated multi-round PostgreSQL stress test (`UploadStressOnPostgres`), and a smoke phase that fires 20 parallel uploads at the deployed web container. The error path now logs the SQLSTATE.
  Passing runs lower the probability of a recurrence; they do not prove its absence.
* **Worker crash.** Jobs hold a 600 s lease; an expired lease is reclaimed by the next claim. Covered by orchestration tests, a worker-down smoke phase and a smoke phase that fabricates an expired lease
  (the crash is *simulated by state*, not by killing a process mid-write). `verify_integrity` reports orphan stored files (a crash between storing and the row) and decisions with no matching finding.

## 6. Backup, restore, health, logs

* `deploy/backup.sh` / `restore.sh`: database dump plus the document volume; restore is checked by comparing document and review-decision counts and the audit chain in the deploy job.
* Health: `/healthz/` and `/readyz/` through the proxy (public, no detail), the proxy's own `/nginx-health` on the plain-HTTP port, web and worker (`manage.py worker_health`) container health checks, `deploy/wait_healthy.sh`; `manage.py queue_status` and `verify_integrity` for the operator.
* Logs: structured lines with a request id on stdout (`docker compose logs`); no document content, file names or clinical values in logs or in the audit trail.

## 7. Interface changes

Dashboard with counts and a next step per case; breadcrumb and tabs on every case page (Overview, Documents, Processing, Findings, Activity - Activity only for roles that may open it);
findings filter (all / waiting for review / reviewed) that does not change the queue counts; the upload page states whether audio is read; responsive layout and
keyboard-visible current-tab marking; no inline styles (CSP).

## 8. Unresolved limitations (not hidden)

* No real host, domain or certificate; no off-host backup; no monitoring/alerting service.
* Upload-500 cause inferred; crash recovery simulated by state.
* Base images and Python dependencies are version-pinned but not hash-pinned; the speech model is digest-pinned.
* Landlock needs a suitable kernel; hosts without it cannot run the worker (by design, fail closed).
* ASR is experimental and validated on synthetic audio only.
* Not a clinical system and not approved for patient data.

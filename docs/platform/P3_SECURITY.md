# Day 3: security and platform hardening

Status: **hardened prototype. Not production-ready.** Synthetic or de-identified data only. This page says what each control does, how it was checked, and what is *not* checked.

## Ranking of the gaps found (before Day 3)

| # | Gap | Risk | Day-3 action |
|---|---|---|---|
| 1 | Uploaded files were decoded inside the worker with the application's privileges, the database credentials and the secret key in its environment | A malicious file that exploits a decoder owns everything | Reader runs in a restricted child process (`clinical/sandbox.py`) |
| 2 | Immutability of machine results and the audit trail was enforced in Python only | A raw `UPDATE`, a bypassing queryset, an injection, a bad script could rewrite history | Database triggers + least-privilege roles |
| 3 | Same-case rules (document/encounter, finding/run, job/document) enforced only by service code | A bug or a crafted request attaches data to another patient's case | Triggers |
| 4 | Password only | A phished or reused password is a full account takeover | TOTP, recovery codes, mandatory enrolment |
| 5 | Secrets only in environment variables, no separate key for data at rest | Leaks through process listings, crash dumps, container inspect | `*_FILE` secrets, field-encryption keys, fail-closed production settings |

## 1. Worker isolation (`clinixmr/clinical/sandbox.py`, `isolated.py`, `sandbox_child.py`)

`process_jobs` (setting `CLINIXMR_WORKER_ISOLATION=process`, the default; production refuses `none`) hands each staged file to a child process. The child has no database connection, no Django settings and no secrets; it writes a JSON recognition artefact to a file in its scratch directory; the parent validates that answer (it must load as an artefact for exactly this file) before storing it.

| Control | Where | Tested how |
|---|---|---|
| Allow-listed environment; anything named like a secret is dropped even if allow-listed | all | child prints its environment with `DJANGO_SECRET_KEY`, DB password, field key, tokens set in the parent |
| Private scratch directory as cwd and TEMP, removed afterwards; stdin closed | all | child reports its cwd; directory must be gone |
| Wall-clock timeout kills the **whole process tree** | all | grandchild that would write a marker file after the kill |
| Cap on everything the child writes to scratch; cap on result size | all | child fills the disk / writes a 3 MB result |
| Job Object: job-wide memory limit, process-count limit, CPU time, kill-on-close, UI restrictions; created suspended and resumed only inside the job | Windows | child allocating 2 GB under a 256 MB limit; child spawning 40 processes under a limit of 6 |
| New session, `RLIMIT_AS/CPU/FSIZE/NOFILE/CORE`, `no_new_privs` | Linux/macOS | single 64 MB file under a 2 MB limit |
| Network namespace (`unshare --net`) when the host allows unprivileged namespaces | Linux | connection attempt from the child (test skips where namespaces are unavailable) |
| Controls in force **and gaps** returned with every run; the job audit event records `isolation=process` and the failure reason (`sandbox_timeout`, ...) | all | audit assertions |

Verified on this machine (Windows): all Windows controls above, and the real Windows OCR and Ghostscript readers working **inside** the job. Linux: the rlimit controls (file size, address space, CPU, scratch quota, tree kill, scrubbed environment) pass on the hosted Ubuntu runner. The network-namespace test was **skipped there**: GitHub's Ubuntu runner does not allow unprivileged network namespaces, so **network isolation has never been exercised on any machine**.

**Not enforced, and said so in `Outcome.not_enforced`:**
* **Network on Windows**: a Job Object cannot cut network access. Needs a firewall rule per worker account or an AppContainer.
* **File reads**: the child runs as the same operating-system user as the worker and can read whatever that user can read (including the storage directory and any readable secret file). This needs a container with a read-only root and only the scratch directory mounted, bubblewrap/Landlock, or a dedicated low-privilege account. **Run the worker in such a container in any deployment.**
* **Process count on Linux** needs a container `pids` limit (`RLIMIT_NPROC` counts the whole user).
* The worker process itself still holds the database credentials; only the decoder child does not.
* `faster-whisper` models are loaded inside the child with a larger limit (6 GB, 5x time); that path was **not** exercised (no speech engine installed here).

## 2. Database-enforced immutability and integrity (`clinixmr/dbguards.py`, migration `processing/0003`)

One set of statements per database (PostgreSQL and SQLite), installed by a migration.

* **Write-once rows** (no UPDATE, no DELETE, and no TRUNCATE on PostgreSQL): `audit_auditevent`, `processing_recognitionartifact`, `processing_analysisrun`, `processing_finding`.
* **Documents**: case, kind, file type, media type, size, SHA-256, storage key, uploader and upload time never change; an encounter, once set, never changes; a document row is never deleted. Workflow state and status do.
* **Encounters** never move to another case.
* **Same-case rules**: a document's encounter belongs to the document's case (insert and update); a finding's case is its run's case; a job's document belongs to the job's case.

Tests go *around* the Python guards (raw SQL, plain querysets, `_raw_delete`) and assert the database refuses. Removing the migration's `install` call makes 17 of them fail (checked). The old tamper-detection tests of the audit chain now suspend the guards to simulate an owner-level attacker and confirm the hash chain still notices.

**Limits.** A role that *owns* the tables can drop a trigger. Hence `clinixmr/dbroles.py` and `manage.py print_db_grants`:

| Role | May | May not |
|---|---|---|
| web | read all; create cases, documents, jobs, users; append audit events; delete sessions and case-access grants | insert machine results; update/delete audit; delete anything else; TRUNCATE; TRIGGER; DDL |
| worker | read all; insert results, audit events, follow-up jobs; update job/document state and take the per-case lock | touch accounts, sessions, access grants; delete anything; TRUNCATE; TRIGGER; DDL |

The CI job applies the grants to throw-away roles and checks them with `has_table_privilege` and by really attempting `DROP TRIGGER`, `UPDATE audit_auditevent`, `INSERT INTO processing_finding` as the web role. **Deployment must run web and worker as these roles; the migration role must be a third, offline role.** On SQLite there are no roles.

Migration caveat: on SQLite, altering a guarded table rebuilds it and drops its triggers; such a migration must call `dbguards.install` again (a test asserts all guards exist after all migrations).

## 3. Authentication hardening (`clinixmr/accounts/mfa.py`, `totp.py`, `crypto.py`)

* **TOTP** RFC 6238 (checked against the RFC vectors), 6 digits, 30 s, +/-1 step; the newest accepted step is stored and anything not newer is refused (replay), with the update conditional so two concurrent submissions of one code succeed once.
* **Sign-in is two steps**: a correct password creates only a short-lived (5 min, 5 tries) pending state, not a session. Wrong second-step attempts feed the same account lockout; a correct password does not reset the counter. Failures are uniform and never reveal whether an account has a second factor.
* **Secret at rest**: encrypted with `CLINIXMR_FIELD_KEYS` (rotation: first key encrypts, all decrypt), bound to the user id so a copied value does not decrypt, tamper-evident. **Caveat:** no `cryptography` package is approved for this project, so `crypto.py` is a hand-assembled encrypt-then-MAC (HMAC-SHA256 keystream + MAC). It is reasonable under the PRF assumption but is *not* a reviewed AEAD; replace it with AES-GCM/Fernet when the dependency is approved (one function pair).
* **Recovery codes**: 10, 16 symbols (about 79 bits), shown once, stored only as salted scrypt hashes, single use (conditional update), accepted in any case/separators, a new set revokes the old. Signing in with one forces choosing a new authenticator before anything else and gives a session that `fresh_mfa()` never accepts (recovery grants sign-in only; no approvals or exports, once those exist).
* **Enrolment and changes** need the password again; a secret shown at enrolment is not active until a code from it is proved.
* **Mandatory**: `CLINIXMR_MFA_REQUIRED=true` (production refuses to start without it); every route except enrolment, password change and sign-out redirects to enrolment until done (route-enumeration test over every URL and both GET and POST).
* No secret, code or password reaches the audit trail (tested by searching every payload for them; `audit.record` also refuses payload keys `secret`, `code`, `otp`, `recovery_code`, `key`, ...).
* A bug the tests found: a code made of non-ASCII digits (`str.isdigit` accepts them) crashed the comparison with a 500. Fixed; covered.
* `manage.py reset_mfa` is a **break-glass operator command** (needs shell access): removes device and codes, ends sessions, forces a new password and enrolment, audited.

**Not built:** the architecture's admin-assisted recovery with a second administrator's approval and out-of-band token; email/SMS notifications of recovery use; per-source rate limiting in front of sign-in; WebAuthn; a "fresh MFA" re-prompt for sensitive actions (the helper exists, nothing calls it yet because approvals and exports do not exist).

## 4. Secure configuration and secrets

* `DJANGO_SECRET_KEY`, `CLINIXMR_DB_PASSWORD`, `CLINIXMR_FIELD_KEYS` (and any variable read through `env`) can be given as `NAME_FILE=/path` (file must be a regular, non-empty file, mode 0600/0400 on POSIX; setting both forms is refused).
* Production refuses to start without: unique 50+ character secret key; exact allowed hosts; https origins; absolute storage root; TLS to the database; `MFA_REQUIRED`; field keys that decode to 32+ bytes and differ from the secret key; `WORKER_ISOLATION=process` (tests for each).
* Login and second-factor forms use `sensitive_post_parameters`. There is no admin site, no email backend, and logs carry ids only.
* No secret is committed (history scanned before the repository was pushed; the CI database password is a throw-away value for the service container).

**Not done:** a secret-manager integration (the `_FILE` mount is the interface for one), key-rotation tooling (re-encrypting stored secrets after a rotation), `SECRET_KEY` rotation procedure, dependency pinning with hashes, a software-composition scan, container images, TLS termination and proxy configuration, backups, WAF/rate limiting at the proxy.

## What is genuinely secure now versus unverified

| Claim | Status |
|---|---|
| Decoders no longer run in a process that has the DB credentials/secret key | **Verified** (Windows, real OCR/Ghostscript inside the job; env scrub test) |
| Resource limits kill runaway/over-allocating/forking children | **Verified on Windows** (all) and on hosted Linux (rlimits, scratch quota, tree kill); process count on Linux needs a container limit and is untested |
| Network isolation of the decoder | **Not enforced on Windows**; Linux only where `unshare` works; **never exercised** (skipped on the hosted runner) |
| File-read isolation of the decoder | **Not enforced** |
| Triggers fire and block tampering | **Verified on SQLite (mutation-checked) and on PostgreSQL 16 in CI** (all 301 tests ran there, including TRUNCATE refusal) |
| Least-privilege roles | **Verified on PostgreSQL 16 in CI** (privilege matrix plus real denied statements) on throw-away roles; **not** verified as the roles of a real deployment, and the full app was not run under them |
| TOTP/recovery logic | **Verified** (unit + integration) with a hand-built cipher for secrets at rest (**not an audited primitive**) |
| Admin-assisted recovery, notifications, per-source rate limits | **Not built** |
| Production readiness | **Not claimed** |

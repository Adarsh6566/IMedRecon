# P-1 web platform: setup, what works, what does not

Status: **P-1 foundation, localhost only. Not ready for deployment.** Research prototype for synthetic or de-identified data.

## What is here

`clinixmr/` is a Django 5.2 project next to the unchanged `imedrecon` package and the `imrbench` tooling.

| App | Purpose |
|---|---|
| `accounts` | custom `User` (UUID, role, `can_approve`, lockout fields), password-only sign-in with lockout and uniform failure, session revocation, user administration, `bootstrap_admin` command |
| `cases` | `Case`, `CaseAccess` (explicit membership), `authz` (the single permission chokepoint), scoped manager `Case.objects.for_user()`, case list / create / detail / edit, administrator membership screens |
| `audit` | append-only, hash-chained `AuditEvent`; ids and non-content facts only; writers serialised by a PostgreSQL advisory lock |
| `documents` | secure uploads attached to a case: private storage, strict validation, `Document` metadata, authorised download |
| `clinical` | the **only** module that imports `imedrecon` (read-only schema version in P-1; recognition and analysis arrive in P-2) |
| `web` | application shell: base layout, navigation by role, dashboard, error pages, CSS tokens, middleware (private by default, session lifetime, security headers) |

The intelligence and reconciliation code is untouched. Nothing in `src/imedrecon` imports Django (tested).

## Setup (Windows PowerShell; Linux/macOS: use `bin/python`)

```
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements\web.txt
$env:PYTHONPATH = "src"                       # or: .\.venv\Scripts\python -m pip install -e .
$env:DJANGO_SECRET_KEY = [Convert]::ToBase64String((1..48 | % { Get-Random -Max 256 }))   # development only; production: a secret manager
.\.venv\Scripts\python manage.py migrate
$env:CLINIXMR_BOOTSTRAP_PASSWORD = "<a long passphrase>"
.\.venv\Scripts\python manage.py bootstrap_admin <username>
.\.venv\Scripts\python manage.py runserver 127.0.0.1:8000
```

Sign in as the administrator (you must change the password), create users under **Users**, create a case as a coordinator, and grant others membership under **Case access**.
With no `CLINIXMR_DB_NAME` the development settings use a local SQLite file (`dev.sqlite3`, git-ignored). For PostgreSQL set `CLINIXMR_DB_NAME`, `_USER`, `_PASSWORD`, `_HOST`, `_PORT`, `_SSLMODE`.

### Environment variables (no secret has a default)

| Variable | Used by | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | all | required; production needs 50+ characters, not `django-insecure…` or `test-only…` |
| `CLINIXMR_SETTINGS` | `manage.py`, WSGI | `clinixmr.settings.dev` (default for `manage.py`), `.prod` (default for WSGI), `.test` |
| `CLINIXMR_ALLOWED_HOSTS` | prod | exact host names, no `*` |
| `CLINIXMR_CSRF_TRUSTED_ORIGINS` | prod | `https://` origins |
| `CLINIXMR_DB_NAME`, `_USER`, `_PASSWORD`, `_HOST`, `_PORT`, `_SSLMODE` | prod (and dev if set) | prod requires `require`, `verify-ca` or `verify-full` |
| `CLINIXMR_BEHIND_PROXY` | prod | trust `X-Forwarded-Proto` only when the proxy sets it |
| `CLINIXMR_STORAGE_ROOT` | all | private directory for uploaded files; absolute and required in prod; never inside the code or static trees; default in dev `private_storage/` |
| `CLINIXMR_BOOTSTRAP_PASSWORD` | `bootstrap_admin` | otherwise prompted; never a command-line argument |

Production settings **fail closed** at start-up (missing or unsafe values raise `ImproperlyConfigured`); `manage.py check --deploy --fail-level WARNING` is clean for them (tested). `security.W021` (HSTS preload) is silenced on purpose.

## Tests

```
$env:CLINIXMR_SETTINGS = "clinixmr.settings.test"; $env:PYTHONPATH = "src"
.\.venv\Scripts\python manage.py test clinixmr                # web platform: 130 tests (10 PostgreSQL-only tests skip), in-memory SQLite
python -m unittest discover -s tests -q                        # intelligence suite (unchanged)
```

## What is implemented and verified

Verified by the SQLite-run web tests (120 executed; 10 PostgreSQL-only tests skip) and by a live run over real HTTP (`runserver`, cookies, real CSRF tokens):

* **Authentication**: scrypt hashing; 12-character minimum plus common-password / numeric / similarity validators; uniform failure for unknown user, wrong password, inactive and locked accounts (with a timing equaliser); lockout after 5 failures with exponential back-off (30 s, 60 s … 15 min cap); forced password change for new accounts; password change signs out other sessions; open-redirect protection on `next`.
* **Sessions**: database-backed; session id rotated at sign-in; `HttpOnly`, `SameSite=Lax`, `Secure` (production); 30-minute sliding idle timeout and 12-hour absolute lifetime (a session without the start anchor is not trusted); deactivation, role change and password change end sessions.
* **CSRF**: token required on every state-changing request (sign-in included); token kept in the session, not in a readable cookie; cross-origin POST rejected; logout is POST-only.
* **Private by default**: every route except `/login/` redirects anonymous users to sign-in (route enumeration over the URL table, GET and POST). No admin site, no media route, no `MEDIA_ROOT`; uploaded files are not served by Django's static or media machinery (only the authorised download view reads them).
* **Case-level access control**: `cases.authz` is the only permission decision point; a non-member gets a 404 byte-identical (apart from the CSRF token) to a missing case, a member without the right gets 403; every route that takes a case id is marked as passing through the chokepoint (build fails otherwise); cross-case reads and writes tested for every role; administrators have no case data until an audited grant, and then only view; revocation and role change take effect on the next request; the creator cannot be deleted from under a case.
* **Persistence**: UUID users and cases, memberships, audit events in the database with migrations (completeness checked by `makemigrations --check`); DB-level constraints (case-insensitive unique label, unique membership, valid role/status, `can_approve` only for reviewers) tested; data survives a process restart (separate `migrate`, `bootstrap_admin` and read-back processes on a file database).
* **Audit**: hash chain, tamper and deletion detected by `verify_chain()`, the ORM refuses update/delete, payloads cannot carry content keys (label, filename, value, note, password …), denied access is recorded with actor, case id and action only.
* **Headers**: CSP without `unsafe-inline`/`unsafe-eval` and with `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy: same-origin`, `X-Frame-Options: DENY`, `Permissions-Policy`, COOP/CORP, `Cache-Control: no-store` on every non-static response; no inline script, style or handler in any template (scanned).
* **Logging**: our log lines carry event type and sequence only; request bodies and file contents are never logged.
* **Pipeline boundary**: only `clinixmr/clinical/service.py` imports `imedrecon`; `imedrecon` never imports Django or `clinixmr` (AST scans).

## Secure uploads (first vertical slice after P-1)

`/cases/<id>/documents/` lists a case's files and, for coordinators of an open case, uploads one file at a time. Reading the files is a separate worker process: see [P2_PROCESSING.md](P2_PROCESSING.md). An upload now also needs an encounter, and queues the file for that worker.

* **Private storage**: files go to `PRIVATE_STORAGE_ROOT` (`CLINIXMR_STORAGE_ROOT`; required and absolute in production; `private_storage/` in development, git-ignored), under `objects/ab/cd/<32 hex>`. The key is random, not derived from the name or content, never shown, never part of a URL. The root may not lie inside the code package, `STATIC_ROOT` or any app's `static/` directory (refused at start-up). Django's own upload temp files are redirected into `incoming/` inside the private root. Files are written 0600 and directories 0700 where the platform has modes.
* **Never a public URL**: no `MEDIA_URL`/`MEDIA_ROOT`, no static route to the files. The only way to read a file is `documents:download`, which needs a session, case membership and the `download_original` right (coordinator, reviewer; not viewer or auditor), looks the document up by id **within the case in the URL** (another case's id is a 404), and answers with `attachment`, `application/octet-stream`, `nosniff`, `Content-Security-Policy: sandbox` and `no-store`. The page and the audit trail never show the storage key or path.
* **Validation** (`documents/validation.py`), done while the file is in quarantine and streamed, never held in memory:
  * size cap per type (images 25 MB, PDF 50 MB, audio 100 MB, CSV/JSON 10 MB) enforced during streaming, plus a request-size limit applied before the body is parsed (413; 411 without a length; 1 MB for every non-upload POST);
  * magic-byte allow-list (PNG, JPEG, PDF, WAV, MP3, M4A, FLAC, OGG) and extension consistency (a mismatch is refused); CSV and JSON are decided by extension and must then be clean UTF-8 without control characters, bounded in rows, columns, field length and JSON depth, with no `NaN`;
  * the client's Content-Type is recorded as advisory and otherwise ignored;
  * image pixel cap from the PNG/JPEG header;
  * PDFs containing `/JavaScript`, `/JS`, `/Launch`, `/EmbeddedFile`, `/Encrypt`, `/RichMedia` or `/XFA` are refused (byte-level search that also works across chunk boundaries).
* **Filenames**: the client's name is only ever a display string. Directory parts for both separators, control and format characters (including bidi overrides and NUL), reserved punctuation and leading dots are removed, the length is capped at 100 and an empty result becomes `unnamed`. It is never used in a path, and the `Content-Disposition` header is built by Django from the sanitised name.
* **Ownership and rights**: only a member whose role has `upload` (coordinator) can upload; non-members get a 404 identical to a missing case, members without the right a 403, archived cases refuse uploads (409), CSRF is required. Every refusal that reaches the service is audited with a reason code only.
* **Persistence**: `Document` rows (case, kind, detected type, media type, declared type, sanitised name, size, SHA-256, random storage key, uploader, time) with database constraints (unique content per case, valid kind and state, positive size, unique key). A case cannot be deleted while it has documents (`PROTECT`). Per-case quota: 500 files, 2 GiB. Exact duplicates within a case are refused (409). If the row cannot be saved the stored file is removed.
* **Audit**: `document.uploaded` (document id, size, type), `document.rejected` (reason code), `document.downloaded`. No file name, label or content, ever; content is not logged either (tested with marker strings).

Limits of this slice: the validation is cheap defence in depth, not a sandbox. A PDF can hide active content from a byte search (compressed object streams, `#xx`-escaped names); image checks read declared dimensions only; audio duration and structure are unchecked; nothing is decoded, scanned for malware or rendered. The architecture places those checks in the sandboxed worker (P-2). A crash between committing the file and saving the row can leave an orphan file under `objects/`; there is no reconciliation job yet. One file per request; no resumable or chunked upload; no deletion or retention workflow; no per-user quota; no antivirus hook; the application does not encrypt uploaded files at rest (disk or volume encryption is the deployment's job).

## PostgreSQL

No PostgreSQL server is available on the development machine (none installed, no container runtime, none in WSL), so **nothing has been run against PostgreSQL**. What exists:

* `clinixmr/settings/ci_postgres.py` and the `postgres` job in `.github/workflows/ci.yml` (Ubuntu runner, `postgres:16` service container, health-checked): `migrate` on an empty database, `makemigrations --check`, then the whole web suite on PostgreSQL.
* `clinixmr/tests/test_postgres.py` (skipped on any other database): native `uuid`, `jsonb` and `timestamptz` column types, the `lower(label)` unique index, the CHECK constraints, membership unique and foreign keys, the audit table having no foreign keys, a case round trip, and the audit writer under concurrency (8 threads x 6 events on a seeded chain, 8 simultaneous first writers on an empty table, a rollback releasing the lock, the advisory lock being taken before the INSERT).
* `audit.services.record()` now takes a transaction-level advisory lock on PostgreSQL. The earlier `SELECT ... ORDER BY seq DESC LIMIT 1 FOR UPDATE` could hand a waiting writer the old head after the new row commits (READ COMMITTED) and cannot lock an empty table. That is reasoning, not an observation, and it is exactly what the concurrency tests are there to confirm or refute.

**Hosted execution remains unverified until the job has actually run** (the repository has no remote). Treat PostgreSQL support, the migrations on PostgreSQL and the audit locking as untested.

## Not implemented or not verified (do not treat P-1 as complete)

* **PostgreSQL has not been run** (see the section above). Migrations, constraints (including the expression unique constraint on `Lower(label)`) and the audit writer's locking are verified on SQLite only.
* **TOTP, recovery codes, admin-assisted recovery, "sign out other sessions", concurrent-session limit, per-source throttling**: not implemented (architecture F.1). Sign-in is password only.
* **Upload pipeline beyond storage and validation**: no sandboxed structural checks, antivirus hook, worker-side quarantine state, retention or deletion (see the uploads section).
* **Audit protection beyond Python**: no INSERT-only database role or triggers, no per-case chain, no HMAC checkpoints, no advisory lock for the very first concurrent inserts (architecture D.2a/F.7).
* **Organisation model** (`org`), per-membership role, second-reviewer approval, retention and deletion workflows, export.
* **Hosted CI** has not run (no git remote); the workflow file only describes the intended steps. Linux is untested.
* **Deployment**: no reverse proxy, TLS termination, static-file serving, process manager, backups, monitoring or secret manager are set up or tested. Static files are served by `runserver` in development only.
* **Browser behaviour** (cookie flags in a real browser, CSP violations on the rendered pages, accessibility audit) was checked through headers and a scripted client, not in a browser.
* Case labels are visible to every coordinator through the unique-label error message and to administrators in the access screens; the form tells users not to put identifiers in labels, but nothing enforces it.

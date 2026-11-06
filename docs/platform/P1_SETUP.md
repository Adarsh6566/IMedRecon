# P-1 web platform: setup, what works, what does not

Status: **P-1 foundation, localhost only. Not ready for deployment.** Research prototype for synthetic or de-identified data.

## What is here

`clinixmr/` is a Django 5.2 project next to the unchanged `imedrecon` package and the `imrbench` tooling.

| App | Purpose |
|---|---|
| `accounts` | custom `User` (UUID, role, `can_approve`, lockout fields), password-only sign-in with lockout and uniform failure, session revocation, user administration, `bootstrap_admin` command |
| `cases` | `Case`, `CaseAccess` (explicit membership), `authz` (the single permission chokepoint), scoped manager `Case.objects.for_user()`, case list / create / detail / edit, administrator membership screens |
| `audit` | append-only, hash-chained `AuditEvent`; ids and non-content facts only |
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
| `CLINIXMR_BOOTSTRAP_PASSWORD` | `bootstrap_admin` | otherwise prompted; never a command-line argument |

Production settings **fail closed** at start-up (missing or unsafe values raise `ImproperlyConfigured`); `manage.py check --deploy --fail-level WARNING` is clean for them (tested). `security.W021` (HSTS preload) is silenced on purpose.

## Tests

```
$env:CLINIXMR_SETTINGS = "clinixmr.settings.test"; $env:PYTHONPATH = "src"
.\.venv\Scripts\python manage.py test clinixmr                # web platform: 73 tests, in-memory SQLite
python -m unittest discover -s tests -q                        # intelligence suite (unchanged)
```

## What is implemented and verified

Verified by the 73 web tests and by a live run over real HTTP (`runserver`, cookies, real CSRF tokens):

* **Authentication**: scrypt hashing; 12-character minimum plus common-password / numeric / similarity validators; uniform failure for unknown user, wrong password, inactive and locked accounts (with a timing equaliser); lockout after 5 failures with exponential back-off (30 s, 60 s … 15 min cap); forced password change for new accounts; password change signs out other sessions; open-redirect protection on `next`.
* **Sessions**: database-backed; session id rotated at sign-in; `HttpOnly`, `SameSite=Lax`, `Secure` (production); 30-minute sliding idle timeout and 12-hour absolute lifetime (a session without the start anchor is not trusted); deactivation, role change and password change end sessions.
* **CSRF**: token required on every state-changing request (sign-in included); token kept in the session, not in a readable cookie; cross-origin POST rejected; logout is POST-only.
* **Private by default**: every route except `/login/` redirects anonymous users to sign-in (route enumeration over the URL table, GET and POST). No admin site, no media route, no `MEDIA_ROOT`; uploaded files are not served by Django at all (there are no uploads yet).
* **Case-level access control**: `cases.authz` is the only permission decision point; a non-member gets a 404 byte-identical (apart from the CSRF token) to a missing case, a member without the right gets 403; every route that takes a case id is marked as passing through the chokepoint (build fails otherwise); cross-case reads and writes tested for every role; administrators have no case data until an audited grant, and then only view; revocation and role change take effect on the next request; the creator cannot be deleted from under a case.
* **Persistence**: UUID users and cases, memberships, audit events in the database with migrations (completeness checked by `makemigrations --check`); DB-level constraints (case-insensitive unique label, unique membership, valid role/status, `can_approve` only for reviewers) tested; data survives a process restart (separate `migrate`, `bootstrap_admin` and read-back processes on a file database).
* **Audit**: hash chain, tamper and deletion detected by `verify_chain()`, the ORM refuses update/delete, payloads cannot carry content keys (label, filename, value, note, password …), denied access is recorded with actor, case id and action only.
* **Headers**: CSP without `unsafe-inline`/`unsafe-eval` and with `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy: same-origin`, `X-Frame-Options: DENY`, `Permissions-Policy`, COOP/CORP, `Cache-Control: no-store` on every non-static response; no inline script, style or handler in any template (scanned).
* **Logging**: our log lines carry event type and sequence only; request bodies and file contents are never logged.
* **Pipeline boundary**: only `clinixmr/clinical/service.py` imports `imedrecon`; `imedrecon` never imports Django or `clinixmr` (AST scans).

## Not implemented or not verified (do not treat P-1 as complete)

* **PostgreSQL has not been run.** No PostgreSQL server or Docker is available on the development machine and installing one was not done. The PostgreSQL configuration is exercised only by settings tests; the migrations, constraints (including the expression unique constraint on `Lower(label)`) and `select_for_update` in the audit writer are verified on SQLite only. Run `manage.py test clinixmr` against PostgreSQL before relying on it.
* **TOTP, recovery codes, admin-assisted recovery, "sign out other sessions", concurrent-session limit, per-source throttling**: not implemented (architecture F.1). Sign-in is password only.
* **Document upload pipeline, storage abstraction, magic-byte checks, quarantine**: not implemented (no uploads exist).
* **Audit protection beyond Python**: no INSERT-only database role or triggers, no per-case chain, no HMAC checkpoints, no advisory lock for the very first concurrent inserts (architecture D.2a/F.7).
* **Organisation model** (`org`), per-membership role, second-reviewer approval, retention and deletion workflows, export.
* **Hosted CI** has not run (no git remote); the workflow file only describes the intended steps. Linux is untested.
* **Deployment**: no reverse proxy, TLS termination, static-file serving, process manager, backups, monitoring or secret manager are set up or tested. Static files are served by `runserver` in development only.
* **Browser behaviour** (cookie flags in a real browser, CSP violations on the rendered pages, accessibility audit) was checked through headers and a scripted client, not in a browser.
* Case labels are visible to every coordinator through the unique-label error message and to administrators in the access screens; the form tells users not to put identifiers in labels, but nothing enforces it.

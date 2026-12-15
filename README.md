# IMedRecon (Clinix-MR): multimodal medication reconciliation, research prototype

> **RESEARCH PROTOTYPE. Synthetic or de-identified data only. Not a medical device, not clinically validated, not approved for patient data, not production-ready.**
> Every result is machine-generated and unreviewed until a person decides it. Nothing here is a clinical recommendation. Speech recognition is experimental, **off by default**,
> and validated on synthetic audio only.

IMedRecon reads prescriptions (images, PDFs), structured history files and, experimentally, recorded dictations; extracts medication statements with their evidence; aligns them
across encounters and sources; and reports where they **agree, change over time, contradict each other, or cannot be established**. A reviewer then confirms, corrects or rejects each
finding; every step is recorded in an append-only audit history. It does not diagnose, recommend treatment, prescribe or alter medication instructions.

## Start here (collaborators)

New to the project? Read these in order. The three **new** files are the project's hand-over material.

| Read | What it gives you |
|---|---|
| **[PROJECT_STATUS.md](PROJECT_STATUS.md)** *(new)* | where the project stands, what is verified and what is not, a map of every folder and file, the rules you must not break, a prioritised list of what to do next, a glossary |
| **[CONTRIBUTING.md](CONTRIBUTING.md)** *(new)* | how to work here: branches, the tests to run, dependency and documentation rules, commit and authorship rules |
| **[UNDERSTANDING_THE_PROJECT.md](UNDERSTANDING_THE_PROJECT.md)** *(new)* | a guided tour for complete newcomers: the problem in plain language, a glossary, a map of the repository, the step-by-step journey of one uploaded file through the real code, how to run and test it, exercises and a 7-day learning plan |
| **[interview.md](interview.md)** *(new)* | a technical study guide for explaining and defending the project: pitches, architecture, every design decision and its alternative, measured numbers, war stories, hard questions with answers |
| [docs/DEMO.md](docs/DEMO.md) | a guided synthetic walk-through of the whole workflow |
| [docs/platform/RUNBOOK.md](docs/platform/RUNBOOK.md) | provisioning, deployment, backups, monitoring, upgrades |
| [docs/platform/D3_RELEASE.md](docs/platform/D3_RELEASE.md) | the verification record and the full list of known limitations |

## 1. Architecture

One modular monolith plus one worker. No microservices, no message broker, no object-storage service.

```mermaid
flowchart LR
  user([Browser]) -- HTTPS --> proxy
  subgraph edge[edge network: published ports]
    proxy[proxy<br/>nginx, TLS, rate limits]
  end
  subgraph app[app network: internal, no route out]
    web[web<br/>Django + gunicorn<br/>NO decoders, NO imedrecon]
    migrate[migrate<br/>one-shot]
  end
  subgraph jobs[jobs network: internal, no route out]
    worker[worker<br/>Landlock-confined decoder child<br/>imedrecon pipeline]
  end
  db[(PostgreSQL 16<br/>TLS, 3 roles)]
  store[(private file store<br/>opaque names)]
  proxy --> web
  web --> db
  worker --> db
  web -- write --> store
  store -. read-only .-> worker
  migrate --> db
```

* **web** serves the interface and accepts uploads. It never opens an uploaded file with a decoder and does not contain the intelligence package (a test enforces the boundary).
* **worker** is the only process that reads uploaded files. Each decoder (Ghostscript, Tesseract, optional speech) runs in a child process under a kernel-enforced
  filesystem policy (Landlock, `CLINIXMR_FS_ISOLATION=required`: without it the worker refuses to start), on a read-only root with CPU, memory and PID limits and no network.
* **database roles**: `clinixmr_owner` (migrations and backups only), `clinixmr_web`, `clinixmr_worker`. The audit chain and the review decisions are append-only by database trigger
  and by privilege (the web role can only insert decisions; the worker can only read them).
* **`src/imedrecon`** is the intelligence package (E1 typed event model, E2 timeline builder, E3 evaluator, ingestion and reconciliation). Standard library only; frozen scorers,
  baselines and statistical methodology are untouched by the application work.

### Data flow: upload to reviewed finding

```mermaid
sequenceDiagram
  actor C as Coordinator
  actor R as Reviewer
  participant W as web
  participant D as PostgreSQL
  participant S as file store
  participant K as worker
  C->>W: upload file (case, encounter)
  W->>W: validate type, size, signature
  W->>S: store under an opaque name (SHA-256)
  W->>D: Document + Job(recognise) + audit event (one transaction)
  K->>D: claim job (lease), reclaim abandoned leases
  K->>S: read file (read-only mount)
  K->>K: decoder child under Landlock: OCR / PDF text / (experimental) speech
  K->>D: recognition artefact; when every file is settled: analysis run + findings
  R->>W: open finding: evidence, source, uncertainty
  R->>W: confirm / correct / reject with a note (speech-derived: explicit acknowledgement)
  W->>D: append-only ReviewDecision bound to (finding key, fingerprint) + audit event
  Note over D: a changed machine answer supersedes the earlier decision; nothing is edited in place
```

Trust boundaries, threat assumptions and the decisions behind this layout: [docs/platform/COMPREHENSIVE_ARCHITECTURE.md](docs/platform/COMPREHENSIVE_ARCHITECTURE.md),
[P3_SECURITY.md](docs/platform/P3_SECURITY.md), [P5_DECODER_ISOLATION.md](docs/platform/P5_DECODER_ISOLATION.md).

## 2. Repository map

| Path | Contents |
|---|---|
| `clinixmr/` | Django project: `accounts` (users, roles, two-step sign-in), `cases` (membership and the single authorisation chokepoint), `documents` (validated uploads), `processing` (jobs, findings, review), `clinical` (the only module that imports `imedrecon`), `audit` (hash-chained history), `web` (interface) |
| `src/imedrecon/` | intelligence package: E1/E2/E3, ingestion adapters, reconciliation ([README](src/imedrecon/README.md)) |
| `imrbench/` | benchmark and validation tooling (repository tooling, not shipped in images) |
| `deploy/` | Dockerfile (targets `web`, `worker`, `worker-asr`, `proxy`, `db`), `compose.yaml`, `compose.asr.yaml`, nginx, secrets, backup/restore, monitor, smoke test |
| `requirements/` | exact-version pins (`*.txt`) and hash-pinned lock files (`lock/*.lock`) used by the images |
| `docs/` | `platform/` (architecture, security, deployment, runbook, release notes), `benchmark/` (reports I-1 to I-4), `stage0/` (benchmark specification and statistics) |
| `tests/`, `clinixmr/tests/` | intelligence-package tests; web, security, PostgreSQL and sandbox tests |

## 3. Quick start (development, localhost)

Python 3.11. Windows PowerShell shown; Linux/macOS use `bin/python`.

```
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements\web.txt -r requirements\ci.txt
$env:PYTHONPATH = "src"
$env:DJANGO_SECRET_KEY = [Convert]::ToBase64String((1..48 | % { Get-Random -Max 256 }))     # development only
.\.venv\Scripts\python manage.py migrate
$env:CLINIXMR_BOOTSTRAP_PASSWORD = "<a long passphrase>"
.\.venv\Scripts\python manage.py bootstrap_admin <username>
.\.venv\Scripts\python manage.py runserver 127.0.0.1:8000        # and, in a second shell: python manage.py process_jobs
```

The development settings use SQLite and are for localhost only. Details: [docs/platform/P1_SETUP.md](docs/platform/P1_SETUP.md).

## 4. Deployment (Docker Compose, one Linux host)

```
sh deploy/make_secrets.sh deploy/secrets <public-host-name>        # throw-away self-signed certificate: replace proxy.crt/proxy.key for a real host
sh deploy/check_secrets.sh deploy/secrets <public-host-name>
docker compose -f deploy/compose.yaml up -d --build               # speech recognition OFF (default)
sh deploy/wait_healthy.sh
```

The experimental speech worker is a deliberate second step: add `-f deploy/compose.asr.yaml` (section 6). The complete, host-specific procedure (DNS, certificates, firewall, backups,
off-host copy, monitoring, upgrades, recovery) is [docs/platform/RUNBOOK.md](docs/platform/RUNBOOK.md). **No hosted deployment has been made**; see
[docs/platform/D3_RELEASE.md](docs/platform/D3_RELEASE.md) for what was verified, where, and what it needs.

### Configuration

| Variable | Meaning | Default |
|---|---|---|
| `CLINIXMR_SETTINGS` | settings module | `clinixmr.settings.prod` (containers) |
| `CLINIXMR_HOST`, `CLINIXMR_ORIGIN` | public host name and origin (`https://...`) for host and CSRF checks (compose) | `localhost`, `https://localhost:8443` |
| `HTTPS_PORT`, `HTTP_PORT` | published ports of the proxy (compose) | `8443`, `8080` |
| `DJANGO_SECRET_KEY(_FILE)`, `CLINIXMR_FIELD_KEYS(_FILE)` | Django secret; keys that encrypt second-factor secrets at rest | from `deploy/secrets` |
| `CLINIXMR_DB_*` | database name, host, port, user, password(_FILE), `SSLMODE` (`verify-full` in compose) | compose-defined |
| `CLINIXMR_MFA_REQUIRED` | require the second factor for everyone | `true` in compose |
| `CLINIXMR_FS_ISOLATION` | decoder filesystem policy: `required` / `auto` / `off` | `required` in compose |
| `CLINIXMR_ASR_MODE` | `off` or `experimental` speech recognition | **`off`** |
| `CLINIXMR_ASR_MAX_SECONDS` | longest recording read (longer is refused) | `900` |
| `CLINIXMR_JOB_LEASE_SECONDS` | how long a claimed job may run before it is taken back | `600` |
| `CLINIXMR_LOG_FORMAT` | `json` or `plain` | `json` in compose |

## 5. Testing

| Check | Command | Where it runs |
|---|---|---|
| intelligence package and tooling | `python -m unittest discover -s tests` | CI job `test` |
| web platform (SQLite) | `CLINIXMR_SETTINGS=clinixmr.settings.test python manage.py test clinixmr` | CI job `web` |
| PostgreSQL: roles, triggers, locking, upload stress | tests marked for PostgreSQL | CI job `postgres` |
| Landlock decoder boundary against a real kernel | `python -m unittest clinixmr.tests.test_landlock` | CI job `sandbox-linux` |
| the deployed containers end to end | `python deploy/smoke_test.py` | CI job `deploy` (also runnable locally with Docker) |
| lock files agree with the pins | `python scripts/check_locks.py` | CI job `test` |
| clean-clone build of the package | `python scripts/verify_build.py` | on demand |
| release check: clean clone, locks, compose, every image | `sh scripts/verify_release.sh` | on demand |

The deploy job runs real containers: HTTPS, two-step sign-in, upload, OCR, reconciliation, review, activity history, database roles, secret handling, log redaction, parallel uploads,
a genuinely killed worker, backup, restore into empty volumes, the health monitor and its alerts.

## 6. Experimental speech recognition (ASR): the boundary

* **Off by default.** Without `deploy/compose.asr.yaml` audio is stored and never read; the interface says so.
* With the override, the worker image `worker-asr` carries hash-pinned libraries and one model revision (`Systran/faster-whisper-small@536b0662...`) pinned by per-file SHA-256
  (`deploy/asr_check/model-pin.json`). The worker verifies the model files before taking a job and **does not start** if they differ.
* Recordings longer than the limit are refused before the model runs. The VAD gate is always on; a per-case vocabulary prompt comes only from documents already read; no `hotwords`.
  Every transcript records the model, library versions, the digest of the loaded weights, the VAD settings and the prompt.
* Every finding that rests on speech is labelled experimental and **cannot be confirmed without an explicit acknowledgement**.
* **Benchmark limits** ([docs/benchmark/I-4_asr_validation.md](docs/benchmark/I-4_asr_validation.md)): synthetic text-to-speech audio only, 40-term catalogue, 19 runs. Recommendation: *conditional
  go* for reviewed research use, *no-go* for unattended use. 10 of 56 noisy status-cue sentences (17.9%) lose their status word (for example "stop" heard as "stock") and the
  configuration does not fix that; a status ("stop", "hold") taken from speech must never be treated as established without a person checking it. No real speech was evaluated.

## 7. Demonstration with synthetic data

A step-by-step workflow with committed synthetic files and the findings to expect: [docs/DEMO.md](docs/DEMO.md).

## 8. Limitations and known issues

The full list, with operational requirements, is in [docs/platform/D3_RELEASE.md](docs/platform/D3_RELEASE.md). In short:

* research prototype; synthetic or de-identified data only; no clinical or regulatory claim of any kind;
* no hosted deployment exists; the stack was verified on CI runners and on a developer workstation, not on a production host;
* English-only extraction; handwriting and Indic scripts are out of scope; OCR quality depends on scan quality;
* the intelligence package is pilot code validated on synthetic benchmarks (E1/E2/E3, I-1 to I-4 reports); results do not transfer to real records without new validation;
* off-host backup is implemented and tested against a directory destination; no real remote destination was available;
* a single host: no high availability, no horizontal scaling.

## 9. Research background (Stage 0)

The benchmark specification (IMedRecon-Bench v0.3.6 draft), the statistical design and review package, the evaluation protocol and the scorer fixtures are under `docs/stage0/`; baseline
and validation reports under `docs/benchmark/`. Start with [STAGE0-FOUNDATION.md](STAGE0-FOUNDATION.md).

| Document | Contents |
|---|---|
| [docs/stage0/01-benchmark-specification.md](docs/stage0/01-benchmark-specification.md) | benchmark v0.3.6 draft: schema, label taxonomy, generation, annotation, splits, evaluation, owner decisions |
| [docs/stage0/01b-statistical-design.md](docs/stage0/01b-statistical-design.md), [01c](docs/stage0/01c-statistical-addendum.md), [01d](docs/stage0/01d-statistical-review-package.md) | confidence bounds, power, assumptions and the open statistical questions |
| [docs/stage0/02-evaluation-protocol.md](docs/stage0/02-evaluation-protocol.md) | event matching, acceptance scores, field and relationship scoring |
| [docs/stage0/02b-scorer-fixtures.md](docs/stage0/02b-scorer-fixtures.md), [02d](docs/stage0/02d-scorer-contract.md) | adversarial scorer fixtures and the independent scorer contract |
| [docs/benchmark/](docs/benchmark/) | I-1 baseline, I-2 parser, I-3 Linux OCR, I-4 speech investigation and validation |

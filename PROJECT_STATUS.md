# PROJECT_STATUS: where IMedRecon (Clinix-MR) stands and how to continue

**Read this first if you are new to the project.** It tells you what exists, what has been verified, what has not, where every kind of thing lives, what you must not change, and what to work on next.
Last updated: 2026-11-30, release commit `2baa538` on `main` (`github.com/Adarsh6566/IMedRecon`, private). Maintainer: Adarsh Chakravarthy (`Adarsh6566`).

> **RESEARCH PROTOTYPE. Synthetic or de-identified data only. Not a medical device, not clinically validated, not production-ready.** Never put real patient data into it.

---

## 1. One-paragraph summary

IMedRecon reads medication information from prescriptions (images, PDFs), structured history files and, experimentally, spoken dictations; extracts statements with their evidence; aligns them across
encounters; reports where they **agree, change over time, contradict each other or cannot be established**; and lets a human reviewer confirm, correct or reject each finding with an append-only audit trail.
It is two things in one repository: (1) **`src/imedrecon`**, a standard-library-only intelligence package plus the **`imrbench`** benchmark tooling that measures it on synthetic data, and
(2) **`clinixmr`**, a Django web platform plus a separate worker, deployed as Docker Compose containers. It never diagnoses, prescribes or recommends treatment.

## 2. Where the project stands

| Track | State | Evidence |
|---|---|---|
| Benchmark and statistics (Stage 0) | **Draft, nothing frozen.** Specification v0.3.6, statistical design, evaluation protocol, scorer fixtures, owner-decision register. The primary hypothesis (less human verification than baselines at a fixed incorrect-acceptance rate) has **not been tested**. | `docs/stage0/`, `STAGE0-FOUNDATION.md` |
| Intelligence package (E1 event model, E2 timeline, E3 evaluator, ingestion, reconciliation) | **Pilot code, working, tested on synthetic data.** Not frozen. | `src/imedrecon/README.md`, `tests/` |
| Component baselines I-1 to I-4 (OCR, ASR, parser, Linux OCR, ASR validation) | **Done, reported, synthetic only.** | `docs/benchmark/I-*.md`, `imrbench/baselines/` |
| Web platform (accounts, MFA, cases, uploads, worker, findings, review, activity) | **Built and tested** (P-1 to P-5, Day 1 to Day 3). | `docs/platform/`, 458 web tests |
| Deployment (Compose: proxy, web, worker, PostgreSQL, migrate) | **Built and verified on CI runners and one workstation.** **No real host exists**; no domain, certificate or off-host backup destination was available. | `docs/platform/RUNBOOK.md`, `D3_RELEASE.md` |
| Experimental speech recognition | **Implemented, off by default**, review-only, validated on synthetic audio only. | `docs/benchmark/I-4_asr_validation.md`, `docs/platform/D1_END_TO_END.md` |
| Clinical readiness | **Not claimed, not close.** | everywhere |

### How much is done (judgement, not a measurement)

| Scope | Done | Missing |
|---|---|---|
| Research-prototype software that was scoped (platform, review, audit, deployment tooling, docs) | **about 85-90%** | a real host and certificate, second-reviewer approval, export, auditor view |
| Original research mission (STAGE0 objectives and evaluation) | **roughly half** | handwriting and Hindi/Telugu; a **calibrated** uncertainty model; GPU real-time processing; frozen benchmark; tested primary hypothesis; B1 baseline; literature audit |
| Clinical or production use | **not a goal, not claimed** | everything |

The per-objective table with estimates is in `interview.md` section 11 ("How complete is it?").

### Milestone history (newest last)

| Milestone | What it delivered |
|---|---|
| Stage 0 | benchmark specification, statistical design, scorer contract and fixtures |
| E1 / E2 / E3 | typed event model + pilot generator; longitudinal timeline builder; timeline evaluator |
| Ingestion | OCR/PDF/speech adapters behind one contract, rule-based English extraction, history files, reconciliation |
| I-1 | measured baseline on 30 synthetic patients (tag `i1-baseline`) |
| I-2 | 16 parser information-loss fixes (silent drops) |
| I-3 | Linux OCR comparison; **Tesseract 5 + straightening shipped** |
| I-4 | ASR investigation and validation; **faster-whisper `small` + VAD + per-case vocabulary prompt**, conditional go for reviewed research use only |
| P-1 to P-5 | Django platform, secure upload, separate worker, database-enforced immutability, MFA, decoder isolation (Landlock) |
| Day 1 | end-to-end audit; **human review layer**; ASR behind an experimental boundary; activity history |
| Day 2 | ASR deployment image with a pinned, verified model; duration limit; upload-500 stress tests; crash recovery; UI overhaul (dashboard, case navigation, findings filter) |
| Day 3 | hash-pinned builds, genuine worker-kill test, off-host backup, health monitor and alerts, secrets checks, crawl test, README/RUNBOOK/DEMO, release `88105cd` (history later rewritten to remove AI co-author trailers: same content, now `2baa538`) |

## 3. What is verified and what is not

**Verified (a run exists whose log you can read):** all five CI jobs green on the release (`test`, `web`, `postgres`, `sandbox-linux`, `deploy`); the deploy smoke test passes 194 checks on real containers (HTTPS, two-step sign-in,
upload, OCR, reconciliation, review, activity, database roles, log redaction, 20 parallel uploads, SIGKILL of the worker mid-job and recovery, speech on a real recording inside the Landlock container, off-host backup to a directory,
backup and restore into empty volumes, monitor and alerts); a clean-clone release check builds all five images with hash-pinned dependencies.

**Not verified / open (do not claim otherwise):**
1. No deployment on a real host, domain or CA certificate. The runbook's `[host]` steps have never been executed.
2. Off-host backup over ssh/rsync (only a directory destination was tested); no restore drill on a second machine.
3. The **upload-500** root cause (audit advisory lock versus deferred foreign-key checks) is **inferred**. It has a deterministic regression test, a repeated PostgreSQL stress test and a 20-parallel-upload container check, all green; that lowers the odds of recurrence, it does not prove absence.
4. Real speech has never been evaluated; spoken status words ("stop", "hold") are mis-recognised in 17.9% of the noisy synthetic test sentences. Everything from speech needs a human.
5. Everything measured is **synthetic**: invented brands, rendered printed text, text-to-speech audio. Nothing transfers to real records, handwriting, Hindi/Telugu, or real scanners without new validation on authorised, de-identified data.
6. The interface was reviewed structurally (a crawl test of every role's links) but not on physical phones or with a screen reader.
7. Four root-suite tests (Windows OCR, Ghostscript adapters, TTS corpus) need components some machines lack; they fail locally without Pillow/Windows components and pass in CI job `test`.

## 4. How to get running

```
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements\web.txt -r requirements\ci.txt        # Linux/macOS: bin/python
$env:PYTHONPATH = "src"; $env:CLINIXMR_SETTINGS = "clinixmr.settings.test"
.\.venv\Scripts\python manage.py test clinixmr                    # web platform tests (SQLite; PostgreSQL/Landlock ones are skipped off Linux)
.\.venv\Scripts\python -m unittest discover -s tests              # intelligence package, tooling, monitor
```

Full stack with Docker (Linux or Docker Desktop): see `README.md` section 4 and `docs/platform/RUNBOOK.md`; a guided synthetic walk-through is `docs/DEMO.md`. The deploy smoke test
(`python deploy/smoke_test.py`) is **destructive** to its own throw-away stack: never point it at a stack that holds data.

## 5. Where everything lives (what each file or folder contains)

### Documentation (read in this order)
| File | What it contains |
|---|---|
| `README.md` | overview, architecture and data-flow diagrams, quick start, configuration, testing, ASR boundary, limitations |
| **`PROJECT_STATUS.md`** (this file) | state of the project, file map, rules, next steps |
| **`CONTRIBUTING.md`** | how to work in this repo: branches, tests, commit and authorship rules, frozen areas |
| **`UNDERSTANDING_THE_PROJECT.md`** | a plain-language tour for complete newcomers: the problem, the restaurant analogy, glossary, repo map, the 11-step journey of one file with real function names, how the intelligence works, security, how to run it, exercises, a 7-day plan; **complements `interview.md`** (understand vs defend) |
| **`interview.md`** | a complete technical study guide for defending the project: pitches, architecture, every design decision and its alternative, numbers, war stories, hard questions |
| `docs/DEMO.md` | step-by-step synthetic demonstration (users, case, uploads, findings, review, activity, optional speech) |
| `docs/platform/RUNBOOK.md` | host provisioning, deployment, backups, off-host copy, monitoring and alerts, upgrades, recovery |
| `docs/platform/D3_RELEASE.md` | what Day 3 added, the verification record, the full known-limitations list |
| `docs/platform/D2_HOSTING.md`, `D1_END_TO_END.md` | hosting requirements and ASR decision; the end-to-end audit and review layer |
| `docs/platform/P1`..`P5`, `COMPREHENSIVE_ARCHITECTURE.md`, `REDESIGN_PROPOSAL.md` | setup, processing, security, deployment, decoder isolation; the architecture blueprint and its decisions |
| `docs/benchmark/I-1`..`I-4` | measured baselines and validations (synthetic) |
| `docs/stage0/` | benchmark specification, statistics, evaluation protocol, scorer contract, decision register |
| `STAGE0-FOUNDATION.md` | the original problem statement, hypothesis and deliverables |

### Code
| Path | What it contains |
|---|---|
| `src/imedrecon/schema.py`, `pilot/` | E1: typed model (`Mention`, `Event`, `Evidence`) and the deterministic synthetic generator |
| `src/imedrecon/timeline/`, `evaluation/` | E2 timeline builder; E3 evaluator (frozen-style; do not alter semantics) |
| `src/imedrecon/ingest/` | `contract.py` (extraction contract), `adapters/` (Windows OCR, Ghostscript PDF, Tesseract, whisper ASR, validated whisper, static), `parse.py` (rule-based extraction), `history.py`, `to_schema.py`, `assemble.py`, `pipeline.py` |
| `clinixmr/accounts/` | users, roles, two-step sign-in, TOTP (`totp.py`), AES-GCM secrets (`crypto.py`), MFA (`mfa.py`) |
| `clinixmr/cases/` | `Case`, membership, **`authz.py` (the single permission chokepoint)**, services |
| `clinixmr/documents/` | upload validation (`validation.py`), private storage, authorised download |
| `clinixmr/processing/` | `models.py`, `jobs.py` (queue, leases, retries), `runner.py` (worker orchestration), `review.py` (review state machine), `views.py`, management commands (`process_jobs`, `queue_status`, `verify_integrity`) |
| `clinixmr/clinical/` | **the only package that imports `imedrecon`**: `service.py`, `worker.py`, `isolated.py`/`sandbox*.py`/`landlock.py` (decoder isolation), `asr_model.py` (pinned model check), `testing.py` (test engines) |
| `clinixmr/audit/` | hash-chained append-only audit events (`services.py` holds the advisory-lock ordering) |
| `clinixmr/dbguards.py`, `dbroles.py` | database triggers and least-privilege role grants |
| `clinixmr/web/` | dashboard, `summary.py`, case navigation tag, templates, CSS, health endpoints, middleware (CSP, private by default) |
| `clinixmr/tests/` | web, security, PostgreSQL (`test_postgres.py`), Landlock, review, interface, crawl tests |
| `imrbench/` | benchmark generation, rendering, evaluation, ASR/OCR validation tooling; `baselines/` holds committed results; `corpus/` the synthetic corpora (38 MB zips) |
| `deploy/` | `Dockerfile`, `compose.yaml`, `compose.asr.yaml`, `nginx/`, `db/`, `make_secrets.sh`, `check_secrets.sh`, `backup*.sh`, `restore.sh`, `monitor.py`, `smoke_test.py`, `asr_check/model-pin.json` |
| `requirements/` | exact pins (`*.txt`) and hash-pinned `lock/*.lock`; `scripts/check_locks.py` keeps them consistent |
| `scripts/` | `verify_build.py`, `verify_release.sh` (clean-clone release check), `check_locks.py` |
| `tests/` | intelligence-package and tooling tests (incl. `test_monitor.py`) |
| `.github/workflows/` | `ci.yml` (five jobs), `asr-container.yml`, `ocr-eval.yml` |

## 6. Rules that must not be broken

1. **Frozen/validated parts:** do not change E1/E2/E3 semantics, the reference scorer, the committed baselines (`imrbench/baselines/`), the statistical methodology, split dates, label definitions or metric definitions. Parser changes need the I-2 style regression evidence.
2. **The web process never imports `imedrecon` and holds no decoder.** Tests enforce it (`PipelineBoundary`). New code that needs the pipeline goes through `clinixmr/clinical/`.
3. **No weakening of security or audit integrity:** the audit chain, review decisions and machine results are append-only (database triggers); web and worker use separate least-privilege roles; the decoder runs under Landlock (`FS_ISOLATION=required` in compose).
4. **Speech stays experimental and off by default.** Never show a speech-derived status as established; reviewer acknowledgement stays mandatory.
5. **No real patient data.** Synthetic or properly de-identified, authorised data only.
6. **No clinical or production-readiness claims** in code, docs or commit messages.
7. **Report measurements honestly:** state thresholds before measuring; record changes to them; never tune on the test split; say "synthetic" next to every number.
8. **Do not add services** (no Celery/Redis/Kafka/Kubernetes) without meeting a trigger listed in `COMPREHENSIVE_ARCHITECTURE.md` A.6.
9. **Secrets never go in the repository** (`deploy/secrets/` is git-ignored; `scripts/verify_release.sh` checks the tree).

## 7. What to work on next (prioritised)

1. **Real deployment.** Provision a Landlock-capable Linux VM, DNS and a CA certificate; follow `docs/platform/RUNBOOK.md`; run the restore drill on a second host; wire the monitor and backup timers to a real alert channel and off-host destination. Update `D3_RELEASE.md` with what actually happened.
2. **Real-data validation (needs authorisation).** Obtain a small, de-identified, consented sample; evaluate OCR, extraction and reconciliation on it before any claim; this is the largest gap between the prototype and any use.
3. **Close the Stage 0 loop.** Resolve the owner decisions in `docs/stage0/02e-owner-decision-register.md` (E17 and others), freeze the benchmark, complete the literature audit (Deliverable 2), then run the primary hypothesis comparison against the baselines (including B1 local VLM/LLM). Calibrated field-level uncertainty (objective 4) is **not yet built** as a model; today the interface shows evidence and review state, ASR calibration (ECE) was only measured.
4. **Languages and handwriting.** Hindi/Telugu code-switching and handwritten prescriptions are counted in the benchmark but out of scope for extraction today.
5. **Workflow features deliberately not built:** second-reviewer approval, export, an auditor view of the whole audit trail. Add only with a real need and with their own tests and audit events.
6. **Operations:** automatic certificate renewal, log shipping, image scanning/SBOM/signing, version-pinned Debian packages in the worker image, optional high availability.
7. **Speech:** only after real-speech evaluation; consider a larger model if CPU latency allows; the status-word failure ("stop" heard as "stock") is the blocking issue.

## 8. Open decisions and known issues

See `docs/stage0/02e-owner-decision-register.md` (statistical and scorer-policy decisions), `docs/platform/D3_RELEASE.md` section 5 (13 numbered limitations), and the "Not verified" list in section 3 above.

## 9. Glossary

| Term | Meaning |
|---|---|
| **Finding** | a machine statement about the case: agreement, change, contradiction, unresolved or missing information, with evidence |
| **Run** | one immutable analysis snapshot of a case; a new run is created only when inputs differ |
| **Review decision** | a reviewer's confirm/correct/reject, stored separately and bound to the finding key and fingerprint; superseded if the machine answer changes |
| **Lease** | the time a worker may hold a job before another worker takes it back (default 600 s) |
| **Silent drop** | a stated field lost by the parser with no flag: the most dangerous failure class in the benchmark |
| **IAR** | incorrect-acceptance rate: the share of auto-accepted fields that are wrong (primary endpoint) |
| **E1/E2/E3** | event model and generator; timeline builder; timeline evaluator |
| **Landlock** | Linux kernel filesystem sandbox applied to each decoder child |
| **VAD** | voice-activity detection gate in front of the speech model |

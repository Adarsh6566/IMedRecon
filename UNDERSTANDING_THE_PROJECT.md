# Understanding the project: a guided tour for complete newcomers

**Who this is for:** someone who has never seen this repository, maybe never built a web application or worked with medical text. After reading it (and doing the exercises) you should know **what the project is, where everything is, how a file travels through it, how to run and test it, and what is finished versus not**.

**How it fits with the other documents.** The three hand-over files do different jobs. Use them together:

| File | Job | Ask it... |
|---|---|---|
| **`UNDERSTANDING_THE_PROJECT.md`** (this file) | **Understand and navigate.** Plain-language *what*, *where* and *how*. | "What is this? Where do I look? What happens when...?" |
| **[`interview.md`](interview.md)** | **Explain and defend.** The *why*, the trade-offs, the numbers, the hard questions. | "Why was it built this way? What did it measure? How do I answer an expert?" |
| **[`PROJECT_STATUS.md`](PROJECT_STATUS.md)** | **State and next steps.** What is verified, what is open, the rules, the to-do list. | "Where does it stand? What may I change? What should I do next?" |

Read this file first, then `interview.md` to learn to talk about it with authority, and keep `PROJECT_STATUS.md` open while you work. Section numbers below say which `interview.md` section goes deeper (shown as *(interview §n)*).

> **Always remember:** this is a **research prototype**. It uses **synthetic (invented) data only**. It is **not** a medical device, has **not** been clinically validated, and must **never** be given real patient data.

---

## 1. The problem, in plain language

A patient takes several medicines. Information about them lives in different places, written at different times:

* a **prescription** (a scanned image or a PDF) from visit 1;
* a **doctor's dictation** (an audio recording) from visit 2;
* an old **history file** (a spreadsheet-like list) from visit 2;
* another **prescription** from visit 3.

Someone has to read all of them and answer: *what is the patient actually taking now, and where do the records disagree?* Done by hand it is slow and error-prone. Done by software it is risky, because the software can misread a scan ("50 mg" becomes "500 mg"), mishear a recording ("stop" becomes "stock"), or quietly skip something it did not understand.

### A worked example (invented)
| Visit | Source | Says |
|---|---|---|
| E1, 6 Jan | prescription image | Metformin 500 mg twice a day |
| E2, 7 Apr | prescription PDF | Metformin **1000 mg** twice a day |
| E2, 7 Apr | dictation | "Stop amlodipine" |
| E3, 14 Jul | prescription PDF | Amlodipine 5 mg once a day |

The project should report: **metformin strength changed from 500 mg to 1000 mg between E1 and E2** (a *temporal change*), and **amlodipine was stopped at E2 but appears again at E3** (something a person must look at). It must also show the *evidence* for each statement (which file, which words) and never invent anything.

### The project's three promises
1. **Never invent.** If it is not sure, it says "unresolved" and keeps the original words.
2. **Never drop silently.** Anything it could not use is flagged. (The most dangerous failure is a *silent drop*: a medicine detail that just disappears.)
3. **A person decides.** Every finding is "machine-generated, unreviewed" until a reviewer confirms, corrects or rejects it, and that decision is permanently recorded.

*(interview §0, §3)*

---

## 2. The system in one picture

Think of a **restaurant**:

| Restaurant | In this project | Why it is split |
|---|---|---|
| Front desk that takes orders and talks to guests | **web** (the Django website) | it faces the internet, so it must be the *least trusted* part: it never opens the uploaded files |
| Kitchen where the real work is done | **worker** (a separate program) | it reads files inside a tight sandbox |
| The order book and ledger | **PostgreSQL database** | stores users, cases, jobs, results, decisions and an audit log; also acts as the job queue |
| A locked storeroom | **private file store** | uploaded files, saved under random-looking names |
| The doorman | **proxy** (nginx) | HTTPS, rate limits, size limits |

```
Browser --HTTPS--> proxy --> web --> database <-- worker
                              \--> file store (worker reads it read-only)
```

The *intelligence* (reading text out of documents, understanding medication phrases, comparing across visits) lives in a separate Python package, `src/imedrecon`, which **only the worker** uses. The web part never imports it. *(interview §2, §8)*

---

## 3. Words you will meet (glossary for beginners)

| Word | Meaning |
|---|---|
| **Case** | one patient's folder of documents (invented patients only) |
| **Encounter** | one visit (label like `E1`, with a date) inside a case |
| **Document** | one uploaded file attached to an encounter |
| **OCR** | optical character recognition: turning a picture of text into text (here: Tesseract) |
| **ASR** | automatic speech recognition: turning audio into text (here: Whisper, experimental, off by default) |
| **VAD** | voice-activity detection: ignores silence and noise before ASR |
| **Parser** | rule-based code that finds drug, strength, frequency, duration, status in a sentence |
| **Mention / Event** | a medication statement found in one source / the same medication gathered across sources |
| **Evidence** | where a statement came from: file, position, recognised text, the engine used |
| **Unresolved** | the parser saw something it would not guess; it keeps the original words and flags them |
| **Reconciliation** | comparing events across encounters and sources |
| **Finding** | one reconciliation result: agreement, change over time, contradiction, unresolved, missing information, possible recognition error |
| **Run** | one frozen analysis of a case; if inputs change, a *new* run is made, the old one is kept |
| **Review decision** | a reviewer's confirm / correct / reject, stored separately and tied to the exact machine answer they saw |
| **Superseded** | a decision whose finding later changed; it goes back to the review queue |
| **Job / lease** | a unit of work for the worker / the time a worker may hold it before another may take it back (600 s) |
| **Audit event** | one line in a tamper-evident history (each line contains a hash of the previous one) |
| **Landlock** | a Linux feature that restricts which files a process can touch; used on the file readers |
| **CI** | the automatic checks GitHub runs on every push |
| **Synthetic** | invented data: brands, rendered text, text-to-speech audio. Every number in this project is synthetic. |

---

## 4. Map of the repository (what to open first)

```
ClinixMR/
├── README.md                    overview, diagrams, how to run
├── UNDERSTANDING_THE_PROJECT.md this file
├── interview.md                 how to explain and defend it
├── PROJECT_STATUS.md            state, rules, next steps
├── CONTRIBUTING.md              how to work here
├── STAGE0-FOUNDATION.md         the original research problem and plan
│
├── src/imedrecon/               THE INTELLIGENCE (standard-library Python only)
│   ├── schema.py                the data model: Mention, Event, Evidence
│   ├── pilot/                   makes invented patients and documents
│   ├── ingest/                  reading and understanding
│   │   ├── adapters/            OCR, PDF, speech readers behind one contract
│   │   ├── parse.py             the rule-based medication parser  <- start here
│   │   ├── history.py           reads CSV/JSON history files
│   │   └── pipeline.py          ties the stages together
│   ├── timeline/                E2: builds the medication timeline
│   └── evaluation/              E3: scores a timeline against the answer key
│
├── clinixmr/                    THE WEB PLATFORM (Django)
│   ├── accounts/                users, roles, passwords, two-step sign-in
│   ├── cases/                   cases, encounters, permissions (authz.py)
│   ├── documents/               upload checks and storage
│   ├── processing/              jobs, worker loop, findings, review
│   ├── clinical/                the ONLY bridge to src/imedrecon + the sandbox
│   ├── audit/                   the tamper-evident history
│   ├── web/                     dashboard, templates, CSS, health checks
│   ├── dbguards.py, dbroles.py  database triggers and least-privilege roles
│   └── tests/                   web, security and database tests
│
├── imrbench/                    THE MEASURING TOOLS (benchmark, scoring, validation)
│   ├── baselines/               saved results (do not edit)
│   └── corpus/                  invented test data (zip files)
├── deploy/                      Dockerfile, compose files, backup, monitor, smoke test
├── requirements/                pinned dependencies and hash-pinned lock files
├── scripts/                     helper scripts (release check, lock check)
├── tests/                       tests for the intelligence package and tooling
├── docs/
│   ├── DEMO.md                  guided walk-through with invented files
│   ├── platform/                architecture, security, runbook, release notes
│   ├── benchmark/               the I-1..I-4 measurement reports
│   └── stage0/                  benchmark specification and statistics
└── .github/workflows/           the automatic checks (CI)
```

**Rule of thumb:** *if it reads or understands text, it is in `src/imedrecon`; if it has a screen, a user or a database table, it is in `clinixmr`; if it measures, it is in `imrbench`; if it ships or runs containers, it is in `deploy`.*

---

## 5. Follow one file through the system (the most useful section)

You upload `rx_e1.png` to a case. Here is everything that happens, with the real file and function names so you can open each one.

**Step 1: the browser sends the file.** The nginx proxy (`deploy/nginx/nginx.conf`) accepts it over HTTPS, limits its size and passes it to the website.

**Step 2: the view.** `clinixmr/documents/views.py` → `document_upload`. Before anything else, `clinixmr/cases/authz.py` (`case_view("upload")`) checks that you are signed in, have completed two-step verification, belong to this case, and your role may upload.

**Step 3: the checks and storing.** `clinixmr/documents/services.py` → `store_upload`:
* looks at the first bytes of the file ("magic bytes") and the extension to decide the real type (`validation.sniff_type`); a `.png` that is not a PNG is refused;
* enforces size and image-dimension limits; refuses an exact duplicate (same SHA-256) in the same case; enforces the per-case quota;
* writes the file into the private store under an opaque name (`commit`), then, in **one database transaction**, creates the `Document`, the reading **Job**, and an **audit event**.
Nothing has been *decoded* yet; the web process never opens the image.

**Step 4: the worker wakes up.** `clinixmr/processing/runner.py` → `work` loops, calling `jobs.claim_next` (`clinixmr/processing/jobs.py`). It claims one job with `SELECT … FOR UPDATE SKIP LOCKED` so two workers can never take the same one, and sets a **lease**. Expired leases from dead workers are given back (`reclaim_expired`).

**Step 5: reading the file, safely.** `runner._recognise` stages the file and calls the engines in `clinixmr/clinical/`. `isolated.py` starts a **child process** for the decoder with a scrubbed environment, resource limits and a **Landlock** policy (it may read only this one file). The child calls Tesseract (for images), Ghostscript (for scanned PDFs) and so on through the adapters in `src/imedrecon/ingest/adapters/`. The result is a *recognition artefact*: the text, where each word was, and which engine produced it. It is stored write-once. If the image is unreadable, the document is marked **failed** with a reason: it never becomes an empty success.

**Step 6: more work is queued.** When a file finishes, the worker queues an **analysis** job for the case.

**Step 7: analysis waits until everything is read.** `runner._analyse`: if any file in the case is still being read, this job ends with outcome `deferred` (a partial answer would look final). Otherwise it collects all artefacts, computes a hash of the inputs, and skips the work if a run with the same hash already exists. It calls `clinical/worker.py` → `analyse`, which feeds the sources to the intelligence package: the **parser** (`ingest/parse.py`) turns sentences into statements, `to_schema.py`/`assemble.py` make Mentions and Events, and the **reconciliation and timeline** (E2) compare them across encounters.

**Step 8: saving the result.** Inside one transaction (under a per-case lock) it re-checks that the inputs did not change meanwhile, numbers the **AnalysisRun**, and writes the **Findings**. These rows are *write-once* (database triggers refuse updates and deletes). An audit event `analysis.run_created` is written.

**Step 9: you see findings.** `clinixmr/processing/views.py` → `finding_list` groups them (Contradictions, Possible recognition errors, Temporal changes, Unresolved, Missing information, Agreements). Opening one shows the machine statement, every piece of evidence, and its provenance.

**Step 10: review.** A reviewer chooses confirm / correct / reject with a note. `clinixmr/processing/review.py` → `record` validates it (a speech-derived finding needs an explicit acknowledgement) and stores an **append-only** `ReviewDecision` bound to the finding's key and *fingerprint* (what the machine answered). If a later run changes the answer, the decision shows as **superseded**.

**Step 11: history.** `clinixmr/audit/services.py` → `record` appended an audit event at every step above. Each event includes the previous event's hash, so editing history breaks the chain. `manage.py verify_integrity` re-checks the whole chain, the stored files and the decisions.

Draw this on paper once from memory; it is the backbone of the whole project. *(interview §2, §8, §10)*

### Document states you will see in the interface
`stored` → `queued` → `recognising` → `recognised` (good) or `failed` / `unsupported` / `engine_unavailable` / `no_encounter`. Each non-success state shows a plain-language reason and, when retrying can help, a retry button.

---

## 6. How the intelligence works, for beginners

### 6.1 From a sentence to fields
Input line: `Tab Metformin 500 mg BD x 30 days after food`

| Field | Value | Evidence (the words) |
|---|---|---|
| drug | metformin (looked up in a small drug list) | "Metformin" |
| form | tablet | "Tab" |
| strength | 500 mg | "500 mg" |
| frequency | twice daily | "BD" |
| duration | 30 days | "x 30 days" |
| food timing | after food | "after food" |

The parser is **rules, not a model**: predictable and explainable, with the cost that unusual phrasing is missed. That is exactly why the project measures *silent drops*.

### 6.2 "Don't guess" examples
| Text | What the parser does |
|---|---|
| `Metformin 500 BD` | `500` has no unit: reported as an **unresolved** "unitless strength", never as 500 mg |
| `1-2 tabs` | a range: **unresolved**, not "2 tablets" |
| `stopped two weeks ago` | a past time reference: **unresolved**; status stays "stopped"; not a "2-week duration" |
| `Do not stop aspirin` | never read as "stopped" |
| `Amlodipine 5 mg + Telmisartan 40 mg OD` | a combination: both flagged; shared schedule noted |

### 6.3 Comparing across visits (reconciliation)
After statements become events, the code lines up "the same medicine" across encounters and labels each relationship: **consistent**, **temporal change** (a legitimate change, e.g. dose up), **contradiction**, **duplicate**, **unresolved**. The timeline (E2) shows each medicine's history and status transitions.

### 6.4 What E1, E2, E3 mean
E1 = the data model and the invented-patient generator. E2 = the timeline builder. E3 = the scorer that grades a timeline against the answer key. These are **frozen in meaning**: do not change what they compute.

*(interview §4)*

---

## 7. How it was measured (and why you should be careful quoting it)

Because real patient data is unavailable, the project **invented** its test data: made-up drug brands, printed prescriptions rendered as images with controlled damage, and dictations made with text-to-speech. Then it measured each piece.

| Report | Question | Headline finding (synthetic) |
|---|---|---|
| `docs/benchmark/I-1_baseline_report.md` | how good are the first tools? | OCR errors 1.9-3.8% on clean/mild scans; speech WER 12.8-33.2%; speech tool invented text for **97.2%** of silence/noise clips; **8.75%** of authored attributes were dropped silently by the parser; damage is mostly *omission*, not wrong values |
| `I-2_parser_report.md` | can the parser's silent drops be fixed? | 16 concrete failures closed, by flagging instead of guessing |
| `I-3_linux_ocr_report.md` | which OCR to ship on Linux? | Tesseract + straightening (error 0.3% on clean), and on very noisy scans it **fails explicitly** rather than guessing |
| `I-4_asr_validation.md` | can speech be used at all? | with voice-activity filtering and a per-case vocabulary hint, errors fall a lot, but 10 of 56 noisy "status words" (e.g. "stop" → "stock") were still wrong, so speech is **review-only** |

**Safe way to say it:** "On invented data, the errors were mostly omissions and they were silent, so the design focuses on flagging and evidence." **Unsafe:** "The system is 95% accurate." (There is no such number and there is no real-data evidence.)

*(interview §5, §6)*

---

## 8. Security in plain words

Think in layers; an attacker must get through all of them.

1. **Upload checks:** true file type, size, dimensions, no duplicates, opaque storage names.
2. **The web process never opens uploads** and does not even contain the file-reading software.
3. **The reader runs in a cage** (child process, no secrets in its environment, resource limits, a Landlock file policy that allows only its one file, a container with no network).
4. **The database is the last guard:** triggers refuse edits and deletes of results and audit entries; the web and worker use different, minimal database roles.
5. **People:** password + authenticator-app code (TOTP), lockout, recovery codes; administrators can manage users but see **no case content** without an explicit grant.
6. **Evidence of tampering:** the audit log is a hash chain.
7. **Secrets** are files with strict permissions, never in the repository, logs or process environment (the smoke test proves it).

What is **not** done: no real server with a real certificate, no intrusion detection, no outside anchor for the audit chain. *(interview §9)*

---

## 9. Running it yourself, at three levels

### Level A: read only (no installs)
Read this file, `README.md` (diagrams), then open the files named in section 5 in order.

### Level B: run the tests (needs Python 3.11)
```
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements\web.txt -r requirements\ci.txt     # Linux/macOS: bin/python
$env:PYTHONPATH = "src"; $env:CLINIXMR_SETTINGS = "clinixmr.settings.test"
.\.venv\Scripts\python manage.py test clinixmr.tests.test_review         # one small test module first
.\.venv\Scripts\python -m unittest tests.test_monitor                    # a fast, self-contained test
```
Expect some tests to be **skipped** off Linux (PostgreSQL and Landlock tests) and a few root-suite tests to fail locally if Windows OCR/Pillow are missing; CI runs them properly.

### Level C: the full system with Docker (Docker Desktop or Linux)
Follow `docs/DEMO.md`. It starts the containers, creates users, uploads the invented files in `clinixmr/tests/fixtures/`, shows findings, and walks through review and activity history. Stop and delete everything with `docker compose -f deploy/compose.yaml down -v` (this deletes the data volumes, which is fine for a demo).

---

## 10. Ten hands-on exercises (each teaches one idea)

| # | Do this | You learn |
|---|---|---|
| 1 | Open `src/imedrecon/ingest/parse.py`; find where `unitless_strength` is produced | "unresolved instead of guess" |
| 2 | Open `tests/test_ingest_i2.py` (the 16-case regression); read three cases | how a failure becomes a test |
| 3 | In `clinixmr/processing/jobs.py` find `LEASE_SECONDS` and `claim_next` | queue and lease |
| 4 | Run `manage.py test clinixmr.tests.test_review` and read the test names | the review rules in plain English |
| 5 | In `clinixmr/cases/authz.py` read the role table | who may do what |
| 6 | In `clinixmr/web/templates/web/processing/findings.html` find the filter pills and the matching code in `processing/views.py` | how a screen is built |
| 7 | Run `python scripts/check_locks.py` | what hash-pinning checks |
| 8 | Read `deploy/monitor.py` function `eval_queue`; then `tests/test_monitor.py` | how alert decisions are tested |
| 9 | *Safe break-it:* in a scratch copy, change the lease to 1 second and run the queue tests; see which fail; `git checkout` to undo | tests really protect behaviour |
| 10 | Read `docs/platform/D3_RELEASE.md` section 5 aloud | the honest limits |

---

## 11. How the tests and checks are organised

| Where | Covers | Runs in CI job |
|---|---|---|
| `tests/` | intelligence package, benchmark tools, the monitor | `test` |
| `clinixmr/tests/` | web, permissions, review, interface, crawl of every role's links | `web` |
| `clinixmr/tests/test_postgres.py` | roles, triggers, lock order, upload stress | `postgres` |
| `clinixmr/tests/test_landlock.py` | the file sandbox against a real kernel | `sandbox-linux` |
| `deploy/smoke_test.py` | the real containers end to end (194 checks) | `deploy` |

If CI fails: open the failed job's log, find the first `FAIL`/`ERROR`, read the test name (they are written as sentences), and open that test.

---

## 12. Common confusions (FAQ)

**Is this a finished product?** No. It is a research prototype with a working platform. See section 13.

**Why is speech off by default?** Because it mishears the most important words (stop/hold/start) in noise and was only tested on synthetic audio. It exists as an experiment and every speech-based finding needs human acknowledgement.

**Why so many documents?** Each answers a different question: `README` (overview), this file (understand), `interview.md` (explain), `PROJECT_STATUS.md` (state/rules), `docs/platform/*` (how the platform was built), `docs/benchmark/*` (measurements), `docs/stage0/*` (research design).

**Why separate web and worker?** So the internet-facing part never touches uploaded files.

**Why PostgreSQL as the queue?** One database makes "save the document, queue the job and log it" a single all-or-nothing step. No extra service to run or secure.

**Can I change the parser?** Yes, with the I-2 style evidence (new regression cases, no regressions on the audit corpus). Do **not** change E1/E2/E3 meaning, the scorer or the saved baselines.

**Where are the secrets?** Only in `deploy/secrets/` on a host, ignored by git. Never commit them.

**Who may commit?** The maintainer's identity only, with no co-author lines. See `CONTRIBUTING.md`.

---

## 13. How much is actually done?

Short version (details and reasons in `PROJECT_STATUS.md` section 3):

| Part | Done | Notes |
|---|---|---|
| Web platform, review, audit, deployment tooling, documentation | **about 90%** of what was scoped | missing: a real host, second-reviewer approval, export |
| Reading and reconciling printed prescriptions, PDFs and history files (English, invented data) | **working** | handwriting and Hindi/Telugu not supported |
| Speech | **experimental**, off by default | never tested on real speech |
| Research programme (frozen benchmark, tested hypothesis, calibrated uncertainty, GPU real-time) | **roughly 35-50%** | benchmark is a draft; the main hypothesis has not been tested |
| Clinical use | **not a goal; not claimed** | |

**Overall:** about **85-90% of the research-prototype software** that was scoped; about **half of the original research mission** (my judgement from the checklist, not a measured figure). *(interview §11, "How complete is it?")*

---

## 14. A seven-day plan to know it inside out

| Day | Do | Then check yourself with |
|---|---|---|
| 1 | Sections 1-4 of this file; `README.md` | draw the restaurant picture and the repo tree from memory |
| 2 | Section 5; open each file named; `docs/DEMO.md` | retell the journey of one file in 11 steps |
| 3 | Section 6; `src/imedrecon/ingest/parse.py`; `docs/benchmark/I-2_parser_report.md` | `interview.md` §4 |
| 4 | Section 7; the four benchmark reports | `interview.md` §5-§7 and the numbers table §12 |
| 5 | Section 8; `docs/platform/P3_SECURITY.md`, `P5_DECODER_ISOLATION.md` | `interview.md` §9 |
| 6 | `jobs.py`, `runner.py`, `audit/services.py`; the upload-500 story | `interview.md` §10 |
| 7 | `PROJECT_STATUS.md`, `docs/platform/D3_RELEASE.md`; answer `interview.md` §14 self-test aloud | you can explain it to someone else |

---

## 15. Where each topic goes deeper

| Topic | This file | `interview.md` | Source documents |
|---|---|---|---|
| The problem and why reconciliation is hard | §1 | §0, §3 | `STAGE0-FOUNDATION.md` |
| Architecture and data flow | §2, §5 | §2, §8 | `docs/platform/COMPREHENSIVE_ARCHITECTURE.md` |
| Parser and reconciliation | §6 | §4 | `docs/benchmark/I-2_parser_report.md`, `src/imedrecon/README.md` |
| Measurements and statistics | §7 | §5, §6 | `docs/benchmark/*`, `docs/stage0/01b-statistical-design.md` |
| OCR and speech choices | §7 | §7 | `I-3`, `I-4` reports |
| Security | §8 | §9 | `docs/platform/P3_SECURITY.md`, `P5_DECODER_ISOLATION.md` |
| Queue, concurrency, crash recovery | §5 | §10 | `docs/platform/P2_PROCESSING.md`, `D2_HOSTING.md` |
| Running and deploying | §9 | §11 | `docs/DEMO.md`, `docs/platform/RUNBOOK.md` |
| What is done and open | §13 | §11, §13 | `PROJECT_STATUS.md`, `docs/platform/D3_RELEASE.md` |

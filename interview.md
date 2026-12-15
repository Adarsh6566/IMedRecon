# Interview Guide: IMedRecon (Clinix-MR), multimodal medication reconciliation

A study guide for defending this project in any technical interview: ML/NLP, backend, databases, security, DevOps, system design, testing, statistics and behavioural.
Everything here is **true to what was built and measured**, with the number and where it comes from. Where something was **not** done, the guide says so: an honest "not built, here is
why and what I would do" beats a confident guess, and this project gives you plenty of real material for it.

**Up to date with:** release `2baa538` plus the documentation commits after it (reviewed 2026-12-15). Companion files: **[`UNDERSTANDING_THE_PROJECT.md`](UNDERSTANDING_THE_PROJECT.md)** (a plain-language tour for newcomers: read it first if the project is new to you), [`PROJECT_STATUS.md`](PROJECT_STATUS.md) (state, rules, next steps), `README.md` (architecture), `docs/platform/*`, `docs/benchmark/*`.

---

## How to use this guide

| Pass | Read | Goal | Done when |
|---|---|---|---|
| **1. The story** | §0 pitches, §1 map, §2 whiteboard | tell the whole project in 2 minutes without notes | you can state each stage's question and finding in one sentence |
| **2. The depth** | §3 to §10 | answer "why?" for every decision, including the alternative you rejected | you can explain any decision and its trade-off |
| **3. The pressure** | §11 hard questions, §12 numbers, §13 don'ts, §14 self-test | survive follow-ups and traps | you score 80%+ on §14 out loud |

Before each interview re-read §0, §12 and §13 (15 minutes).

**The frame to carry into every answer:** *Medication errors across documents are mostly **omissions, not mis-statements**, and the dangerous ones are **silent**. So I built the system to
(1) never invent, (2) say what it could not establish, (3) keep every statement tied to its evidence, and (4) put a human in the loop with an immutable audit trail. Then I measured it on
synthetic data and was explicit that this is a research prototype, not a clinical system.*

---

## 0. The pitches

### 30 seconds
> Medication information for one patient is scattered across prescriptions, dictations and old records, and the sources disagree for different reasons: the OCR misread a digit, the doctor
> really changed the dose, or two notes are duplicates. IMedRecon extracts structured medication statements with their evidence, aligns them across encounters, and reports where they
> agree, change, contradict or cannot be established. A reviewer then confirms, corrects or rejects each finding, with an append-only audit trail. It's a Django platform with a separate,
> sandboxed worker, running as hardened containers, on top of a benchmark and measurement toolkit I built first. Everything is measured on synthetic data and explicitly not a clinical system.

### 2 minutes: add, in this order
1. **Problem:** reconciliation is hard because *why* two statements differ matters. A recognition error should be re-read; a dose change should be shown as a timeline; a contradiction needs a human.
2. **Measure first:** I built a synthetic benchmark (invented brands, rendered prescriptions, text-to-speech dictations) with controlled corruption, a scorer, and statistics for the primary endpoint
   (incorrect-acceptance rate with patient-clustered bounds). The benchmark is a *draft*; I did not freeze it, and the headline hypothesis is not yet tested.
3. **Baselines found real failures:** OCR/ASR/parser measured on 30 synthetic patients. Biggest finding: **silent drops**. 8.8% of authored attributes in the parser audit vanished with no flag;
   Whisper transcribed noise 97% of the time. I fixed 16 parser cases (I-2), chose Tesseract over Windows OCR/RapidOCR for Linux (I-3), and added VAD and a per-case vocabulary prompt for ASR (I-4).
4. **Platform:** upload → private storage → queue → separate worker (decoder in a Landlock sandbox) → immutable analysis run and findings → human review (append-only decisions bound to the exact machine
   answer) → activity history. Web process contains no decoder and no intelligence package.
5. **Hardening and ops:** PostgreSQL roles and triggers make results and audit append-only; MFA; hash-pinned builds; backups, restore and a monitor; a smoke test that kills the worker for real.
6. **Honest end:** nothing is deployed on a real host; speech is experimental and off by default; all numbers are synthetic.

### 5-minute version ("walk me through your project")
Problem and stakes (1 min) → benchmark and the idea of two independent label axes: *extraction validity* vs *event relationship* (1 min) → what the baselines revealed, with three numbers (1 min) →
platform architecture and the review layer (1.5 min) → how I verified it and what is still open (0.5 min).

### If they hand you a whiteboard
Draw §2 (the data flow) first, then the trust boundaries (§5.1). Say the network/permission boundary out loud: *the internet-facing process never opens an uploaded file.*

---

## 1. Project map: what was done, in order

| Step | Question | Result |
|---|---|---|
| Stage 0 | What must be frozen before code? How do we bound error with correlated fields? | specification v0.3.6 (draft), statistical design, evaluation protocol, scorer fixtures |
| E1 | typed representation | `Mention`/`Event`/`Evidence`, deterministic synthetic generator with symbolic corruption and pair labels |
| E2 | longitudinal view | `PatientTimeline`: per-medication lineage, status transitions, substitutions, issues |
| E3 | how to evaluate a timeline | evaluator: precision/recall/F1, BCubed clustering, mention registry |
| Ingestion | text from images/PDF/audio into the same contract | adapters behind one `RecognizedSource` contract; rule-based English parser; history CSV/JSON |
| I-1 | how bad are the baselines? | OCR CER 1.9 to 3.8% on clean/mild; ASR WER 12.8 to 33.2%; **ASR hallucination on non-speech 97.2%**; silent-drop audit 8.75% |
| I-2 | fix parser information loss | 16 cases closed; ranges, shorthand, relative dates, combinations never guessed |
| I-3 | which Linux OCR to ship? | Tesseract 5 + straightening (CER 0.3% on clean, 100% explicit failure on heavy noise) |
| I-4 | can ASR be used at all? | faster-whisper small + VAD + per-case vocabulary: conditional go for reviewed use; no-go unattended |
| P-1 to P-5 | the platform | Django modular monolith, secure uploads, separate worker, DB guards, MFA, Landlock |
| Day 1 | end-to-end audit, review layer | append-only review decisions; ASR behind an experimental boundary; activity history |
| Day 2 | deployable ASR, concurrency, UI | pinned verified model, duration limit, upload-500 stress tests, dashboard and navigation |
| Day 3 | release | hash-pinned images, worker-kill test, off-host backup, monitor/alerts, docs, 194-check smoke test |

---

## 2. Whiteboard: the data flow

```
 Browser --HTTPS--> proxy (nginx: TLS, rate limit, size limit)
                      |
                      v
                 web (Django/gunicorn)  -- no decoders, no imedrecon --
                  |   validate type/size/signature
                  |   store file under opaque SHA-256 name  ------------> private volume (worker mounts READ-ONLY)
                  |   one transaction: Document + Job(recognise) + audit event
                  v
              PostgreSQL <------------------------------ worker (internal network, no internet)
              (jobs = queue, SELECT ... FOR UPDATE SKIP LOCKED, leases)      claims job
                                                                              spawns decoder CHILD under Landlock
                                                                              (OCR / PDF / history / optional speech)
                                                                              writes RecognitionArtifact (write-once)
                                                                              when the last file settles: AnalysisRun + Findings (write-once)
 Reviewer --> web: confirm/correct/reject (append-only ReviewDecision bound to finding key + fingerprint)
 Everything above emits hash-chained AuditEvents (ids and non-content facts only)
```

Say in one breath: *PostgreSQL is the queue, the audit store and the result store; the worker is the only process that reads uploaded bytes; results are write-once; decisions are append-only and tied to the exact machine answer the reviewer saw.*

---

## 3. Domain and problem fundamentals

### What is medication reconciliation?
Building one accurate medication list for a patient from multiple sources (prescriptions, notes, dictations, past records). Errors happen at transitions of care; the harm is usually **wrong or missing
dose/status**, rarely a wildly wrong drug.

### Why not just run OCR + an LLM and ask for the final list?
Because you cannot tell, from a fluent answer, *which source supported which field*, or whether an omission was a missing input or a model drop. I keep **evidence per statement** (source, locator, recognised text,
engine), classify the *relationship* between statements, and flag what is unresolved. An end-to-end VLM/LLM is the *baseline to beat* in the research design (B1), not the architecture.

### Two independent label axes (a favourite design question)
* **Extraction validity** (per field): evidence state (clear/degraded/destroyed/absent) × output outcome (correct, misrecognised, unsupported, correct abstention, missed).
* **Event relationship** (per pair): consistent, contradiction, temporal change, duplicate, unresolved.

Why independent: a pair can be a *temporal change and* contain a misrecognised dose. Keeping them separate is how the system tells "the OCR misread it" from "the doctor changed it". The benchmark labels only the
**construction cause** (what the generator deliberately built); what a system *predicts* is scored against that, and a model's own mistake never changes the label.

### Medication status vocabulary
active, started, stopped, changed, held, historical, unknown. A status taken from speech ("stop", "hold") is the highest-risk field in the project, because the error is often a single word.

### Is it a medical device? Does it give advice?
No on both. It extracts, reconciles and flags. It does not diagnose, prescribe or alter instructions. Every output is "machine-generated, unreviewed until a person decides".

---

## 4. The intelligence pipeline (`src/imedrecon`)

### Package design
Standard library only; no runtime dependency. Sources → `RecognizedSource` (text units with locators and tokens) → rule-based parser → statements → `Mention` + `Evidence` (E1 schema) → events → reconciliation → timeline (E2).
Engines are replaceable adapters (Windows OCR, Ghostscript PDF text-or-rasterise, Tesseract, whisper, a static adapter for tests). **Each stage stores an artefact**, so a parser or lexicon change can be re-measured and
re-applied without re-running OCR/ASR.

### Why a rule-based parser and not a model?
Determinism, auditability and *no silent invention*: every extracted field is traceable to words, and anything not understood becomes an **unresolved item with the original text**. A model can be added behind the same
contract once there is real data to validate it. The cost: lower recall on unusual phrasings (that is exactly what the silent-drop audit measures).

### The principle: never guess, never drop silently
Examples from I-2 (the 16 cases): `1-2 tabs` used to be stated as 2 tabs, now an unresolved range; `3/12` means 3 months only after `for`/`x`/`over`; "stopped two weeks ago" is a past reference, not a duration;
`500 BD` (no unit) is `unitless_strength`, never a strength; `Do not stop X` is never read as stopped; combinations flag shared schedules; allergy clauses are excluded. If a rule cannot be certain it **flags**.

### What is a "silent drop" and why is it the headline metric?
A stated field that ends in no statement, no unresolved item and no flag. The user sees a clean answer that is missing something. Audit: 160 authored attribute expectations over 66 probes; **14/160 = 8.75%** dropped
silently (12 silent + 2 partial); 5 wrong values (3.1%). After I-2 the 16 known cases close; "zero silent drops" is an acceptance criterion **on the versioned audit corpus only**, not a claim about real text.

### Reconciliation outcome types
Consistent, contradiction, temporal change (legitimate change: e.g. `metformin - strength E1 -> E2` 500 mg to 1000 mg), duplicate, unresolved. Temporal reasoning uses encounter dates and an approved status-transition table
(E2/E3 semantics are frozen: not to be altered).

### E1 / E2 / E3 in one line each
E1: typed events + deterministic pilot generator. E2: timeline builder with lineage tracks and transitions. E3: evaluation of a timeline against gold (PRF, BCubed, registry). *Frozen-style: do not change semantics.*

---

## 5. Measurement and the benchmark (the part that makes the project credible)

### What is IMedRecon-Bench and what is it not?
Draft v0.3.6: schema, label taxonomy, generation rules, corruption procedures, annotation protocol, split rules, evaluation. It is **synthetic** (invented brands, rendered printed text, TTS audio). It measures
components against each other and against baselines under controlled conditions; it is **not** evidence of real-world accuracy. Nothing is frozen; the primary hypothesis (less human verification at a fixed incorrect-acceptance
rate than baselines) is **untested**.

### Why split by patient/template, and what is the leakage defence?
Fields within a patient are correlated, so patients are the sampling unit and are never split across train/test. Generation rules are fixed before system development; thresholds are screened on validation, locked, confirmed
once on test. The same discipline runs through the project: reports state thresholds before measuring, record any later change with old value, new value and reason, and never tune on the test split.

### The primary endpoint and why the statistics are non-trivial
Estimand: field-weighted population IAR θ(τ) = E[I]/E[A] (incorrect accepted / accepted). Fields cluster within patients, so a plain binomial bound is too optimistic. The earlier "take the larger of Clopper-Pearson and a
bootstrap percentile" rule was **withdrawn after simulation showed it is not conservative**. The design uses cluster-aware bounds, quantifies threshold-selection bias, and shows the planned 300 patients may be too small to
certify 2% IAR when errors cluster: *resolve by enlarging the cohort or changing the claim, not by loosening the rule silently.* All of this is Monte-Carlo evidence under stated assumptions, not benchmark data.

### Why a "ratio of means" and not the mean of patient rates?
The mean of patient rates gives a patient with 2 accepted fields the same weight as one with 100; the target is field-level, so each field must weigh equally.

### Why synthetic data at all, and what is the risk?
No public dataset pairs prescription images with dictations of the same encounter. Risk: **circularity** (same person designs generator and system). Mitigations: freeze generation rules and the test split first, an
independent semi-synthetic transfer set (decision D5), honest labelling of every number as synthetic.

### Self-check
1. Why can a pair be both a temporal change and a misrecognition? 2. Why is the 2% target at field level? 3. Why was the v0.2 bound withdrawn?

---

## 6. Results you must be able to quote (all SYNTHETIC)

| Result | Number | Source |
|---|---|---|
| Windows OCR printed clean/mild/moderate CER | 3.8% / 1.9% / 3.2% | I-1 |
| Windows OCR heavy noise | CER 70.7%, 57.1% severe, 10 of 49 unreadable | I-1 |
| Windows OCR confidence | **none**: downstream cannot tell good from bad | I-1 |
| Whisper small WER clean/telephone/noisy room | 12.8% / 14.9% / 33.2% | I-1 |
| Whisper on non-speech without a gate | **97.2% false transcription** (35/36) | I-1 |
| Silent-drop audit | 14/160 = 8.75%; wrong value 5 (3.1%) | I-1 |
| Damage is omission, not mis-statement | wrong-value rate ≤ 0.1% in nearly every condition | I-1 |
| Engine loss never flagged | "dropped, flagged" = 0.0% in every row | I-1 |
| Tesseract + straightening, P0 clean | CER 0.3%, drug name exact 100% | I-3 |
| Tesseract on heavy noise | 43 of 49 documents an **explicit failure** (not guesses) | I-3 |
| RapidOCR | only engine reading P3, but CER 10.4% on clean | I-3 |
| ASR with VAD + per-case vocabulary prompt | WER 3.9 / 5.1 / 6.6%, exact names 88.8 / 89.7 / 81.9% | I-4 run 4 |
| Non-speech clips with text: VAD vs no VAD | 0 of 72 vs **55 of 72** | I-4 runs 17/18 |
| Wrong-vocabulary prompt | exact names fall to 50.0% | I-4 run 5 |
| Noisy status-cue words misheard | **10 of 56 (17.9%)**, "stop"→"stock" in 7 of 8 | I-4 |
| Platform tests | 458 web, 625 root (4 need local components), 194 smoke checks | CI |

### How to talk about them
Always add "synthetic" and the profile. Never say "accuracy of the system". Say: *the errors are mostly omissions; the dangerous property is that they are silent; so the design priority is flagging and evidence, not a higher headline F1.*

### The most important negative result
ASR cannot be trusted for **status words** in noise, and prompting does not fix it. So speech output is review-only and every speech-derived finding needs an explicit acknowledgement before confirmation.

---

## 7. OCR and ASR engineering decisions

### Why Tesseract (I-3)?
Same pixels as the baseline, same scoring code, three rounds (engine grid, preprocessing variants, shipped adapter). Tesseract + straightening: CER 0.3 to 1.1% on clean/mild, drug names 99 to 100%, and on heavy noise it **fails explicitly** instead of guessing
(a property I value more than partial garbage). RapidOCR is the only one reading heavy noise but is far worse elsewhere. PaddlePaddle proper was not run (judgement, documented, not measured). The configuration was chosen on this synthetic set, so its numbers are optimistic by construction.

### Why deskew (straightening)?
Tilted pages break line segmentation; measured benefit on skewed cases; scored against tilted line polygons (an earlier bounding-box scoring mis-assigned words and was replaced).

### Why VAD + per-case vocabulary prompt (I-4)?
Without VAD the model emits text for non-speech (55/72 clips). The prompt biases spelling toward drug names that appear in *already recognised* documents of the same case; a **wrong** case's prompt hurts (names 50%), so the vocabulary is built per case from non-dictation documents only. No `hotwords` (an I-4 condition of the go).
**A prompt without VAD is dangerous**: it turned silence into drug lists in 8 of 72 non-speech clips, so VAD is always on and a prompt never runs without it. `condition_on_previous_text=False`, beam 5, temperature 0, int8 on CPU. Conditional go: reviewed research use. No-go: unattended.

### How is ASR kept from becoming a hidden risk?
(1) off by default; (2) separate `worker-asr` image with hash-pinned libraries; (3) model pinned by revision and per-file SHA-256, verified at build and again at worker start (worker refuses to start otherwise);
(4) duration limit checked from the WAV header before the model runs; (5) provenance (library versions, model digest, VAD, prompt) stored with each transcript; (6) UI marks speech findings and demands acknowledgement.

---

## 8. Platform architecture (`clinixmr`)

### Why a modular monolith + one worker, not microservices?
One team, one database, strong transactional needs (case, document, job, audit in one commit). Microservices would add network failure modes and ops cost with no benefit. `COMPREHENSIVE_ARCHITECTURE.md` A.6 lists the *triggers* for splitting (GPU ASR pool, separate OCR runtime,
AV sidecar, a real broker at ~10² jobs/min); none met. Not introduced: FastAPI, Celery, Redis, Kafka, Kubernetes.

### Why PostgreSQL as the queue?
`SELECT ... FOR UPDATE SKIP LOCKED` gives safe concurrent claiming; the job row commits in the same transaction as the document and audit event (no dual-write problem). Leases (600 s) let a dead worker's job be reclaimed; `finish` is **fenced** on the claim
(`locked_by`, `attempts`) so a worker that lost its lease cannot overwrite a newer result. Retry rules distinguish retryable failures (e.g. `recognition_failed`, `worker_lost`) from permanent ones (unsupported, corrupt, too long).

### Why a separate web image and worker image?
Attack surface. The web image has no Ghostscript/Tesseract/ffmpeg and no `imedrecon`; the worker has decoders and no HTTP server. An uploaded file is never opened by the internet-facing process. A test (`PipelineBoundary`) enforces that web code doesn't import the pipeline; `clinixmr/clinical/` is the single bridge.

### Data model highlights
`Case` ← `CaseAccess` (explicit membership) · `Encounter` · `Document` (SHA-256, opaque storage key, state machine) · `Job` · `RecognitionArtifact` (write-once) · `AnalysisRun` (immutable snapshot) · `Finding` (write-once, stable semantic key) · `ReviewDecision` (append-only) · `AuditEvent` (hash chain).

### Authorization: one chokepoint
`cases/authz.py` maps role → allowed actions; every view goes through `@case_view("action")`. Cases are visible only to members (`Case.objects.for_user`); **administrators see no case content** (they manage users and membership, case access needs an explicit grant). Roles: admin, coordinator,
reviewer, auditor, viewer. A route-enumeration test walks every URL.

### The review layer (Day 1), the design question you will get
* A finding has a **semantic key** (which question) and a **fingerprint** (what the machine answered). A decision is bound to both.
* States: machine (unreviewed) · confirmed · corrected · rejected · **superseded** (the machine answer changed since the decision; the old decision stays visible; the finding returns to the queue).
* Decisions are **append-only** (DB triggers; web role INSERT-only, worker SELECT-only; same-case trigger; CHECK constraints such as "correct needs a value").
* A speech-derived finding can only be confirmed with an explicit acknowledgement; the form records it.
* Activity page (coordinators/reviewers) reads the audit chain: ids and non-content facts, never file names, notes or clinical values.

### Audit integrity
Each `AuditEvent` stores SHA-256 over canonical JSON of its body including the previous hash (a chain). Writers are serialised by `pg_advisory_xact_lock`. `manage.py verify_integrity` re-walks the chain and also checks files vs recorded hashes, decisions vs findings, orphan stored files.

---

## 9. Security

### Threat model in one paragraph
Untrusted uploads (the main risk: malicious PDFs/images/audio exploiting decoders), credential attacks, insider/overreach (admin reading cases), tampering with results or audit, data leakage through logs/URLs, and secrets exposure.

### Decoder isolation (the strongest part)
Each decoder runs in a **child process**: scrubbed environment (no DB credentials or secret key), rlimits (CPU, memory, file size, processes), private scratch directory, hard timeouts and tree-kill, and a **Landlock** filesystem policy (kernel-enforced: the child can read only its assigned file and a few system paths; no other uploads, no secrets, no `/proc`
of others, no writes, no exec). A self-test at worker start probes forbidden operations and the worker **refuses to start** if the kernel allows any (`FS_ISOLATION=required`). The container adds read-only root, dropped capabilities, `no-new-privileges`, memory/CPU/PID limits, and an internal network with no route out.
Honest caveat: Landlock needs a recent kernel; hosts without it cannot run the worker (fail closed).

### Database as the last line of defence
Triggers make results/audit/findings write-once and block UPDATE, DELETE and TRUNCATE even for buggy application code; same-case rules prevent cross-case rows. Least-privilege roles: `clinixmr_web`, `clinixmr_worker`, and an owner role used only by migrations and backups. Tests go **around** the Python guards (raw SQL) and CI runs them on PostgreSQL 16
with real denied statements. Removing the install call fails 17 tests (mutation-checked). Honest limit: a role that **owns** the tables can drop a trigger, hence the separate roles.

### Authentication
Password + TOTP (RFC 6238, tested against RFC vectors, replay-protected by storing the last accepted step with a conditional update). Two-step sign-in: a correct password creates only a short pending state. TOTP secrets encrypted at rest with **AES-256-GCM**, per-key HKDF, authenticated metadata (key id, purpose, user id), key rotation tooling.
Recovery codes: 10, ~79 bits, shown once, stored as salted scrypt hashes, single use; using one forces re-enrolment and never grants sensitive approvals. Lockout on repeated failures with uniform messages (no account enumeration). MFA is mandatory in production settings (it refuses to start without it).
A bug the tests found: non-ASCII digits (`str.isdigit` accepts them) crashed comparison with a 500: fixed.

### Web hardening
CSP with no inline styles/scripts, secure cookies, HTTPS redirect and HSTS (one year, subdomains; preload is left to the deployment owner), private-by-default middleware (every route needs a session except health checks), upload validation (type allow-list, magic bytes, size caps, pixel limits, CSV/JSON limits), opaque storage names, downloads only as attachments, nginx rate limit on sign-in, request-size limits.

### Secrets and logs
Secrets are files read through `*_FILE` variables, mounted via compose secrets; `deploy/secrets` is mode 0700 and git-ignored; `check_secrets.sh` verifies modes, key/certificate match and git tracking. The smoke test proves no secret value appears in `docker inspect`, process environments or any log, and no uploaded file name appears in logs.

### What is **not** secure/verified (say it before they ask)
No real host/certificate; no WAF/IDS; no image scanning/SBOM/signing; the audit chain has no external anchor (someone who owns the DB could rewrite it entirely; a hash chain detects partial tampering); no admin-assisted MFA recovery with a second approver; no WebAuthn.

---

## 10. Concurrency, reliability and the upload-500 story

### The bug
After Day 1, uploads sometimes returned **HTTP 500** (`OperationalError` at commit) while the worker was busy. 

### The inferred cause (say "inferred")
Web transaction: wrote rows with foreign keys (checks **deferred to COMMIT**, taking `FOR KEY SHARE` on the case row), then took the audit **advisory lock** → lock order *advisory → row*. Worker transaction: `SELECT ... FOR UPDATE` on the case row, then audit advisory lock → lock order *row → advisory*. Opposite orders ⇒ deadlock; PostgreSQL aborts one.

### The fix and the evidence
`SET CONSTRAINTS ALL IMMEDIATE` before the advisory lock so FK checks run (and take their row locks) **before**, giving a single global order. Evidence: a deterministic two-connection interleaving test; a multi-round PostgreSQL stress test; a smoke phase firing 20 parallel uploads at the real container; SQLSTATE logging added. **I never claimed proof**: one green CI is not proof of absence, and the explanation is inferred from reproducing the interleaving.

### Crash recovery, tested two ways
(1) Simulated: fabricate an expired lease, start the worker, assert exactly one re-read. (2) **Genuine**: kill the worker container with SIGKILL when a job is observed running (lease shortened to 20 s via `CLINIXMR_JOB_LEASE_SECONDS` for this phase only); assert a claimed job was left behind, it is requeued once (audit event),
all 12 files end `recognised` once, `verify_integrity` clean, no orphan file. Consistency comes from doing the **result write and job completion in one transaction**, so a crash leaves either nothing or everything.

### Idempotency
`runner` writes results so that running the same job twice (or by a worker whose lease was reclaimed) changes nothing the second time; `finish` is fenced on the claim.

---

## 11. Hard questions (with model answers)

**Q: Your numbers look good. Why should I believe them?**
They are synthetic, they came from a harness I validated (same pixels checked by SHA-256, same scoring code unchanged, metrics recomputed by independent tests), engine settings were chosen on the same data so they're optimistic, and I say so in every report. The value is the *relative* findings (silent drops,
non-speech hallucination, explicit-failure behaviour), not the absolute accuracy.

**Q: What happens if OCR misreads "50 mg" as "500 mg"?**
The finding shows both pieces of evidence, the recognised text and source; a strength change across encounters is a *finding for a reviewer*, never an auto-correction. Possible recognition errors form their own group. The system can't know which is right; it makes the disagreement visible with evidence. In I-3 (Tesseract), digit sequences were exact in 95 to 97% of cases on clean/mild/moderate scans, so a 3 to 5% digit-sequence error rate is a real, measured risk.

**Q: Why not use an LLM/VLM to extract?**
Not excluded: it's the baseline (B1) the primary hypothesis compares against. I used rules first for determinism and traceability, and measured where they lose. A model can slot in behind the same extraction contract once validated; but it can't be trusted to flag its own omissions, which is the key failure class.

**Q: How do you know your parser isn't dropping things now?**
I don't, beyond the audit corpus. I-2 closed the 16 known cases and the audit says "zero silent drops on this corpus". I explicitly do not extrapolate; the corpus was authored from failures already found. The next step is a de-identified real sample and an independent annotator.

**Q: Why is the web role unable to insert findings?**
So that a compromise of the internet-facing process cannot fabricate machine results. Findings are inserted only by the worker role, and are write-once; the web role can only insert human decisions.

**Q: A reviewer confirms a finding; later the analysis changes. What does the user see?**
The earlier decision is kept but the finding shows "superseded: the machine answer changed since" and returns to the queue, because the decision is bound to the fingerprint of what the reviewer saw.

**Q: How do you prevent two workers from processing the same file?**
`FOR UPDATE SKIP LOCKED` claim with a lease; `finish` fenced on `(locked_by, attempts)`; reclaim is fenced on the claim it found; results idempotent.

**Q: What if the worker crashes mid-write?**
Result rows and job completion are one transaction: no partial result. Stored-file orphans (file written, row not) are detected by `verify_integrity` as `orphan_files`; they are reported, not auto-deleted.

**Q: How is the audit trail tamper-evident but not tamper-proof?**
Chain of SHA-256 hashes plus DB triggers blocking update/delete. A DB owner can rewrite the entire chain; mitigation would be periodic external anchoring (not built). `verify_integrity` catches partial edits and mismatches with backups (the backup manifest stores the audit head).

**Q: Explain Landlock vs seccomp vs containers.**
Containers limit resources and namespaces but share the kernel and the files mounted into them. Landlock is an unprivileged LSM that restricts a *process's* filesystem access by rule set, applied irreversibly to the decoder child so even code execution inside the decoder can't read other uploads or secrets. Seccomp restricts syscalls (not used here; a possible next layer).
Defence in depth: container + Landlock + rlimits + scrubbed env + separate DB roles.

**Q: Why hash-pinned dependencies and digest-pinned images?**
Reproducibility and supply-chain integrity: `pip --require-hashes --no-deps` refuses anything not in the lock; a tag can move, a digest cannot. Costs: you must update digests/locks deliberately (runbook section). Not pinned: Debian packages in the worker (documented).

**Q: Show me you tested the backup.**
`backup.sh` makes an AES-256 encrypted dump + files + manifest (checksums + integrity report). The smoke test destroys all volumes, restores, then compares `verify_integrity` (audit head, counts, file hashes, decisions) with the manifest, logs in with TOTP and checks the DB guards came back. Off-host copy script verifies checksums remotely and writes a marker the monitor reads. Gap: ssh branch untested, no restore drill on a second machine.

**Q: What would break first at 100× load?**
The single PostgreSQL queue/audit advisory lock (serialised audit writes) and single-host worker CPU. The runbook triggers: dedicated ASR pool, separate OCR service, a real broker beyond ~10² jobs/min. Audit hashing would need sharding per case (per-case chains) or batching.

**Q: Why does the UI show "next step"?**
Case-level `next_step()` turns queue/run/review state into one sentence ("3 files could not be read: open Processing…"), so coordinators don't need to understand the pipeline. Empty states say what to do.

**Q: How complete is it? (give a straight answer)**
Two honest numbers, both my judgement from a checklist, not a measurement. **The research-prototype software that was scoped (platform, review, audit, deployment tooling, documentation): about 85 to 90% done**; what is missing is a real host, second-reviewer approval and export. **The original research mission (STAGE0 objectives and hypothesis): roughly half**:

| STAGE0 objective | State | My estimate |
|---|---|---|
| 1. Extract events from printed/handwritten prescriptions, dictations (incl. Hindi/Telugu), history | printed prescriptions, PDFs, history files and English dictation (experimental) work on synthetic data; handwriting and Hindi/Telugu are not supported | ~50% |
| 2. Align across modalities with traceable evidence | done: evidence on every statement, timeline across encounters | ~85% |
| 3. Distinguish recognition errors from contradictions, temporal changes, duplicates | rule-based reconciliation implemented and measured on synthetic data only | ~70% |
| 4. Calibrated field-level uncertainty and prioritised verification | prioritisation by flags, unresolved items, review queue and speech marking exists; a **calibrated** model does not (ECE was only measured for ASR) | ~20% |
| 5. Real-time multimodal processing on one 8 GB GPU | not done; everything runs on CPU, GPU never used | ~5% |
| Evaluation: frozen benchmark, tested primary hypothesis, B1 baseline, literature audit | benchmark is a draft, nothing frozen, hypothesis untested, B1 not built, literature audit not started | ~35% |

Clinical use is not a goal and is not claimed. If pushed for one number: *"The engineering is nearly there; the science is about half there, and I can tell you exactly which half is missing."*

**Q: Why does the analysis wait, and how do you avoid a stale or duplicate result?**
`runner._analyse` first locks the case row and checks whether any file is still unsettled; if so it ends as `deferred` (a partial answer would look final) and each finishing file queues a new analysis. It hashes the inputs (`inputs_hash`) and skips if a run with that hash exists. After computing, it re-gathers the inputs **under the lock** and, if they changed meanwhile, ends as `inputs_changed` and queues another analysis rather than publishing an out-of-date run. A unique constraint plus `IntegrityError` handling covers two workers writing the same run. Result: runs are immutable, numbered per case, and never reflect a half-read case.

**Q: What did you get wrong?**
(1) The v0.2 statistical bound (withdrawn after simulation). (2) Assuming dead-simple upload code was safe (500s from lock ordering). (3) A pipe masked a failing backup's exit status in the off-host script, found while testing it. (4) My heredoc edit injected a NUL byte into a Python file once (fixed, learned to use file tools). Each is in the record.

**Q: What would you do with another month?**
Real host deployment and restore drill; validate on authorised de-identified real documents with an independent annotator; finish Stage 0 (freeze benchmark, literature audit, run the B1 comparison); calibrated field-level uncertainty; Hindi/Telugu and handwriting; external audit anchoring.

---

## 12. Numbers cheat sheet

| Item | Value |
|---|---|
| Synthetic patients in I-1 | 30 (644 mentions); 196 images, 186 audio clips |
| OCR (Windows) clean / noisy | CER 3.8% / 70.7% |
| OCR shipped (Tesseract+deskew) clean | CER 0.3%, line exact 90.3%, drug names 100% |
| ASR WER A0/A1/A2 (baseline) | 12.8 / 14.9 / 33.2% |
| ASR WER with VAD+per-case prompt | 3.9 / 5.1 / 6.6% |
| ASR non-speech with text | baseline 97.2% → 0 of 108 with VAD |
| Noisy status word lost | 10 of 56 = 17.9% |
| Silent-drop audit | 14 / 160 = 8.75% |
| Parser cases fixed in I-2 | 16 |
| Model | faster-whisper `small`, int8, CPU, beam 5; `Systran/faster-whisper-small@536b0662…`, model.bin sha256 `3e305921…` |
| Worker limits | 4 GB RAM, 2 CPU, 128 pids; lease 600 s; ASR max 900 s |
| DB | PostgreSQL 16, TLS verify-full, roles owner/web/worker |
| Tests | 458 web (59 skipped off-Linux), 625 root, 16 monitor, 194 smoke checks, 5 CI jobs |
| CI jobs | test (Windows), web, postgres, sandbox-linux, deploy |
| Images | web ≈ 293 MB, worker ≈ 518 MB, proxy ≈ 70 MB, db ≈ 631 MB, worker-asr ≈ 2.0 GB |
| Backup retention (local) | 14 days, newest two always kept |
| Monitor thresholds | cert warn 21 d / crit 7 d; backup warn 26 h / crit 50 h; disk warn 80% / crit 90% |
| Repo | every commit authored and committed by Adarsh6566; no AI co-author lines |
| Completion (judgement) | scoped platform ~85-90%; research mission ~half (objective table in §11) |

---

## 13. Don'ts (traps)

* Don't say "accuracy", "production-ready", "clinically validated" or "HIPAA/GDPR compliant". None is true or claimed.
* Don't say speech recognition "works". Say: experimental, review-only, synthetic validation, status words fail in noise.
* Don't say the upload bug is "proven fixed" or the deadlock is "proven". It's inferred with strong evidence.
* Don't claim a deployed system. It was verified on CI runners and a workstation; no real host exists.
* Don't claim calibrated uncertainty or that the primary hypothesis was tested. Neither is done.
* Don't extrapolate the audit's 8.75% or "zero silent drops" to real text.
* Don't say the audit trail is tamper-proof. It's tamper-evident against partial edits.
* Don't invent real-world numbers; if asked for real-data performance, say there is none.

---

## 14. Self-test (answer out loud)

1. State the problem and the two label axes in 30 seconds.
2. Why are most extraction errors dangerous even though the wrong-value rate is ≤ 0.1%?
3. What is a silent drop? Give three I-2 examples.
4. Why Tesseract and not RapidOCR or Windows OCR? What does "explicit failure" buy you?
5. What does VAD fix? What does it not fix?
6. Why is the vocabulary prompt per case, and what happens with a wrong one?
7. Draw the data flow and the trust boundaries.
8. Why does PostgreSQL work as the queue here, and what does fencing prevent?
9. Explain the upload-500 deadlock, the fix, and why you won't say "proven".
10. What guarantees does a review decision have? What is "superseded"?
11. Name four layers of decoder isolation.
12. Why can't the web role insert findings?
13. What makes the audit chain tamper-evident? What can still defeat it?
14. How was crash recovery tested, and why two ways?
15. What is hash-pinned and what isn't?
16. List five limitations before the interviewer does.
17. What are the first three things to do with more time?

If you hesitate on any, re-read the section and say it again out loud.

---

## 15. Behavioural angles (use real moments from this project)

* **Ownership under constraint:** shipped deliverables to a hard rule set (no changes to frozen scorers/baselines), documented every deviation.
* **Honesty over polish:** withdrew my own statistical bound; reported the negative ASR result; labelled everything synthetic.
* **Debugging depth:** deterministic reproduction of a lock-order deadlock rather than adding retries.
* **Trade-offs:** modular monolith vs services; rules vs models; explicit failure vs best guess.
* **Verification mindset:** tests that go around the application layer (raw SQL), mutation checks, a smoke test that kills the worker for real, clean-clone release check.
* **Collaboration:** `PROJECT_STATUS.md`, `CONTRIBUTING.md`, runbook, demo: written so someone else can continue without me.

---

## 16. The documentation set and how this guide fits it

You now have two companion hand-over documents and one status document. Use them as a pair:

| Need | Open |
|---|---|
| "I have never seen this project: what is it, where is everything, what happens to a file?" | [`UNDERSTANDING_THE_PROJECT.md`](UNDERSTANDING_THE_PROJECT.md) |
| "I must explain, defend and be questioned on it" | this file |
| "What is verified, what are the rules, what do I do next?" | [`PROJECT_STATUS.md`](PROJECT_STATUS.md) |

Suggested sequence for an interview: read `UNDERSTANDING_THE_PROJECT.md` once (concepts and the 11-step journey of a file), then this file §0, §11, §12, §13, then rehearse §14. Each section of the guide names the matching section here, and §15 of the guide is a topic-by-topic cross-reference. If the two ever disagree with `PROJECT_STATUS.md` or the code, **the code and `PROJECT_STATUS.md` win**: fix the guides.

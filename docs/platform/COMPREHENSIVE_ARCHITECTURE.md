# IMedRecon - architecture and deployment blueprint

Status: **architecture and plan only; nothing in this document has been implemented.** It supersedes the architecture parts of `REDESIGN_PROPOSAL.md` (which remains valid for wireframes, the design-system rules and the S1-S11 shortcoming list; they are referenced, not repeated). Repository state inspected: commit `5214d36` plus the uncommitted review application and proposal.

Purpose of the product: **applied NLP, OCR and speech intelligence for healthcare** - turning scanned prescriptions, dictations and history records into evidence-grounded, structured, reconciled medication data. It is a research platform. It does not diagnose, recommend or prescribe. The application layer exists to run that intelligence reproducibly, expose its evidence, and record human review safely; it must never become the centre of gravity of the project.

Approved and **not reopened here**: Django + PostgreSQL + HTMX; independent Python intelligence packages; self-hosted OCR/ASR by default; local accounts with TOTP; one organisation per deployment; second-reviewer approval for corrections that resolve contradictions; "research prototype, not for clinical use" banner; configurable retention; synthetic demo data off in production.

---------------------------------------------------------------------------------------------------

## 0. Findings that shape this blueprint

### 0.1 What exists (inspected)

| Capability | State | Evidence |
|---|---|---|
| Typed event/evidence schema (E1), timeline (E2), evaluator (E3), reference scorer, statistics | complete, frozen | 695 + 545 + 596 lines; `analysis/scorer_fixtures/ref_scorer.py`; `docs/stage0/*` (3,870 lines of specification) |
| Ingestion contract (`RecognizedSource/TextUnit/Token`, locators, confidence) and adapter protocols | complete | `ingest/contract.py` |
| OCR: Windows OCR (images), Ghostscript text layer + rasterise-then-OCR (PDF) | **works, Windows-only OCR, printed text only, no confidence** | `adapters/windows_ocr.py`, `ghostscript_pdf.py` |
| ASR: faster-whisper `small`, CPU int8, offline | works; word timestamps and probabilities kept; **no VAD, no audio normalisation, no vocabulary biasing** (`vad_filter=False`, no `hotwords`/`initial_prompt`) | `adapters/whisper_asr.py` |
| Clinical text extraction | rule-based, English only, 526 lines; **silent-drop gaps below** | `ingest/parse.py` |
| Medication identity | IMR-DrugLex 1.0.0: **21 generics, 19 brands**, exact aliases only | `ingest/data/imr_druglex_v1.json` |
| Event assembly, timeline, reconciliation (+ recognition-error / identity-link flags) | complete | `assemble.py`, `reconcile/` |
| Evaluation of the intelligence | **text-level only**: the pilot feeds *clean/corrupted text* to the parser; E3 and pair scoring run on that. There is **no image or audio benchmark, no CER/WER, no OCR/ASR calibration** | `ingest/pilot_bridge.py`, `reconcile/pilot.py` |
| Review application | prototype (stdlib server, single page); finding builder, review rules, demo are reusable | `app/` (1,165 lines, 32 tests) |
| Packaging, CI, remote, Docker, dependency declaration | **none**: no `pyproject.toml`/requirements, no Dockerfile, no CI config, no git remote, single branch `main` | repository listing |

439 tests pass; the core is deterministic and stdlib-only (enforced by an existing test).

### 0.2 Extraction gaps found by probing the parser (silent loss is the priority)

I ran 16 realistic sentences through the current parser with the lexicon active. Conservative behaviour (unresolved/negated) works. These cases **lose or misread information without any flag**, which breaks the "never silently drop" principle and must be closed before the intelligence is called reliable:

| Input | What happens | Class |
|---|---|---|
| `Take half a tablet of metformin 500 mg twice daily` | strength and frequency kept, **"half a tablet" dropped, no flag** | silent drop (dose) |
| `Tab Metformin 500mg 1-0-1 after breakfast and dinner` | food timing `after breakfast`; **"and dinner" dropped, no flag** | silent drop (food) |
| `metformin 500 BD and amlodipine 5 OD` | **unit-less strengths `500`, `5` dropped, no flag** | silent drop (strength) |
| `Rx metformin 500mg twice daily for 3/12` ; `... x 1/52` | **duration (3 months, 1 week) dropped, no flag** | silent drop (duration) |
| `Stopped metformin two weeks ago` | **"two weeks ago" stored as a treatment duration** (a past-time reference misread) | misread temporal |
| `Tab Amlodipine 5mg + Telmisartan 40mg OD` | read as two medications; frequency attached only to the second; **fixed-dose combination not recognised** | structure |
| `No history of aspirin allergy; continue aspirin 75 mg OD` | an extra, status-unresolved mention is created from the allergy clause | noise |
| `... amlodipine 5 mg since last year`, `... review in 2 weeks`, `... SOS for pain` | flagged as unparsed residual (conservative, correct) | OK |

These probes become the first regression corpus ("extraction audit corpus") in milestone I-1. The invariant to enforce: **every token inside a statement window is either consumed by a field, listed as a known-ignorable word, or reported as unparsed residual** (token accounting), tested as a property over generated sentences. **Scope of the guarantee:** "zero silent drops" is an **acceptance criterion measured on the versioned extraction audit corpus**, not a universal guarantee about arbitrary text; unseen phrasings can still be dropped, which is why the corpus is versioned, grows from every field failure found in review, and is re-run on every parser change.

### 0.2a Status of numeric figures (clarification)

All **latency, throughput and cloud-cost figures** in this document (real-time factors, job durations, queue capacity, monthly costs, VM and storage sizing, RPO/RTO targets) are **planning assumptions, not measurements or quotes**. Latency and throughput are validated by measurement on the intended worker hardware (starting with I-1, I-3, I-4 and the performance gate in I.1); costs are validated against the chosen provider's current pricing, region, support plan and compliance tier before any budget is committed (K1). Where a figure was measured on a development machine it says so, and it does not transfer to a deployment target.

### 0.3 Decisions of this blueprint that differ from or extend the proposal

1. The intelligence work is a **parallel track with equal priority to the platform track**; the first milestone is a measurement harness, not Django (section J).
2. The pipeline is explicitly staged with a **stored artefact per stage** (section B), so engine/lexicon/parser upgrades are measured, diffed and re-applied without re-running OCR/ASR.
3. Packages are split by **dependency weight and attack surface**: the web image contains no decoder, OCR or ASR library (section A.3).
4. Recognition provenance is extended with **preprocessing transforms and engine configuration**, so a stored locator can always be mapped to the stored page frame (section B.2).

---------------------------------------------------------------------------------------------------

## A. Overall system architecture

### A.1 Diagram

```
 Browser (HTMX pages + two small JS modules: evidence viewer, shortcuts)
        | HTTPS
 +------+-----------------------------------------------------------------------------+
 | Reverse proxy (TLS, HSTS, size/rate limits, hashed static files, protected media)   |
 +------+-----------------------------------------------------------------------------+
        |
 +------v-------------------------------+        +-------------------------------------+
 | WEB process group (Django, gunicorn) |        | WORKER process group (same repo)    |
 |  accounts  cases  documents          |  jobs  |  imedrecon-engines (OCR, PDF, audio |
 |  processing(api)  review  audit      +------->+  decode, ASR, preprocessing)        |
 |  dashboard                           | (DB    |  runs as restricted OS user:        |
 |  clinical = ANTI-CORRUPTION ADAPTER  | queue) |  no internet egress; private access |
 |                                      |        |  to DB + object store only; limits  |
 |  imedrecon core (analysis, builder)  |        |  imedrecon core                     |
 +------+-----------------+-------------+        +------+------------------+-----------+
        |                 |                             |                  |
 +------v------+   +------v-----------+         +-------v------+   +-------v---------+
 | PostgreSQL  |   | Private object   |         | model files  |   | scratch (tmpfs) |
 | (snapshots, |   | storage          |         | (read-only,  |   | per job, wiped  |
 | audit, jobs)|   | originals+deriv. |         |  versioned)  |   +-----------------+
 +-------------+   +------------------+         +--------------+
        offline, never in the request path:  analysis/ (reference scorer, statistics),
        benchmark corpus builder, evaluation harness  ->  consume the same imedrecon packages
```

### A.2 Responsibilities

| Part | Does | Does not |
|---|---|---|
| **Frontend** (templates, HTMX, 2 JS modules) | render pages and partials, evidence viewer (page image overlay, audio seek, history row), keyboard review flow, optimistic nothing: the server decides | hold state that matters; compute clinical logic; call any engine |
| **Web backend** (Django) | authentication, authorization, case/encounter/document management, upload validation, job enqueue, read of snapshots and findings, decision workflow (incl. second reviewer), audit | decode untrusted media; run OCR/ASR; contain clinical rules |
| **Workers** | recognise one document -> `RecognizedSource` artefact + derivatives; run whole-case analysis -> immutable snapshot; verification jobs (audit chain, retention) | serve users; hold credentials beyond DB queue/object-store scoped keys |
| **Intelligence packages** | all clinical NLP: extraction, identity, assembly, timeline, reconciliation, evaluation | know about HTTP, users or the database |

### A.3 Package and process boundaries (the "independent intelligence packages")

Three distributions in one repository, one version file, enforced by an import-boundary test:

| Distribution | Contents | Dependencies | Installed in |
|---|---|---|---|
| `imedrecon` (core) | `schema`, `compare`, `timeline`, `reconcile`, `evaluation`, `pilot`, `ingest` *without engine adapters*: `contract`, `parse`, `numbers`, `history`, `assemble`, `to_schema`, `druglex`, `pipeline` | **standard library only** (existing guard test) | web, worker, offline tools |
| `imedrecon-engines` | preprocessing, OCR adapters, audio decode, ASR adapter, PDF rendering, derivative generation | numpy, Pillow, chosen OCR/ASR runtimes, PDF library | **worker only** |
| `clinixmr` (platform) | Django project and apps | Django, psycopg, gunicorn | web, worker |

Rationale: (1) the web container ships **no image/PDF/audio decoder and no model runtime**, which removes the largest class of upload-exploit risk from the internet-facing process; (2) the core stays installable and testable anywhere (benchmarks, CI, a reviewer's laptop); (3) engines can be swapped or upgraded with their own version and benchmark gate. Today the adapters live inside `imedrecon/ingest/adapters/`; moving them is a mechanical relocation done in milestone P-0 behind the unchanged adapter protocols.

### A.4 Data flow, upload to reviewed output

```
 1 upload ---------> web: stream to temp, size cap, magic-byte allow-list, sha256, store original
                          (object store, random key), document row, access log
 2 enqueue ---------> web: job(recognize, document, engine+version+config hash)   [idempotent]
 3 recognize -------> worker: sandbox -> preprocess -> OCR | ASR -> RecognizedSource JSON
                          + derivatives (canonical page images, waveform, word-timed transcript)
                          -> recognition_artifact (write-once) ; job done / failed(reason)
 4 enqueue analyze -> when all documents of the encounter set are recognized (or user presses Analyze)
 5 analyze ---------> worker or web (milliseconds): ingest_recognized -> E1 record -> E2 timeline
                          -> reconcile -> findings builder -> analysis_run (write-once snapshot)
                          + finding rows (key, fingerprint, group, payload)
 6 decisions carry over by (key, fingerprint); changed fingerprints become "superseded"
 7 review ----------> reviewer decides in the Evidence Workspace -> review_decision (immutable)
                          contradiction-resolving correction -> requires approval -> the second reviewer's
                          approve/decline is a further immutable review_event (status = derived projection)
 8 output ----------> "reviewed view" = machine snapshot + decision overlay (never merged);
                          audit chain extended at every step; export (audited)
```

### A.5 How existing modules integrate

`clinixmr.clinical` is the **only** module importing `imedrecon`. It exposes four functions: `recognize(document_path, kind, engine_cfg) -> RecognizedSource` (worker; calls an adapter), `analyze(recognized_sources, encounters, lexicon) -> AnalysisSnapshot` (calls `IngestPipeline.ingest_recognized`, `build_timeline`, `reconcile`), `build_findings(snapshot) -> [Finding]` (today's `_View.build`, moved unchanged and golden-tested), and `manifest() -> PipelineManifest` (engine ids and versions, `INGEST_VERSION`, `RECONCILE_VERSION`, lexicon version, git sha, config hashes). A library change breaks one module and its parity tests, nowhere else.

### A.7 Network and trust boundaries (clarification)

Workers process untrusted media, so they get the **narrowest network reach that lets them work**:
- **Allowed:** private-network connections to PostgreSQL (job queue and result tables, through a dedicated least-privilege database role that reads its job/document metadata and writes only artefact and job results) and to the private object store (a dedicated credential scoped to read originals and write derivatives/artefacts under the case prefixes; no list or delete on other prefixes, no access to the audit-checkpoint store).
- **Denied:** all other outbound traffic, including the public internet, the cloud provider's metadata service, other private hosts, and any DNS beyond what the two endpoints need. No package installs, model downloads, telemetry or callbacks at runtime: models and wheels are baked into the image or mounted read-only and verified by hash.
- **Enforced in layers**, not by application code alone: security-group/firewall rules with default-deny egress and explicit allow rules to the two endpoints by address and port; no NAT or internet route in the worker subnet; container runtime network policy; the OS user and seccomp/AppArmor profile as a further barrier. Images are updated through the build pipeline, never from the worker.
- **Tested:** an automated network-policy test run from inside the worker image must fail to reach an external address, the metadata endpoint and an unrelated private host, and succeed only for the two allowed endpoints; the same assertions are part of the staging smoke.
- The **web tier** also makes no arbitrary outbound requests: egress is limited to the platform's own dependencies (database, object store, secret manager, log and metric endpoints) and nothing is fetched from user-supplied URLs.

### A.6 Are separate services necessary?

**No.** The deployable units are: one web process group, one worker process group (same codebase, different entrypoint; not a service with its own API), PostgreSQL, private object storage, reverse proxy. Concrete triggers for splitting later, none met today:

| Candidate | Trigger |
|---|---|
| Dedicated ASR worker pool on GPU nodes | measured `large`-class model needed for accuracy and CPU latency unacceptable |
| Separate OCR service | engine needs a different runtime/OS image that cannot coexist in the worker image |
| Antivirus daemon (ClamAV) sidecar | organisation policy requires AV scanning of uploads |
| Redis/SQS queue | sustained job rate beyond what a PostgreSQL `SKIP LOCKED` queue handles (order of 10^2 jobs/min) or need for delayed/scheduled fan-out |

Not introduced: FastAPI, Celery, Redis, Kafka, Elasticsearch, a model-serving framework, Kubernetes.

---------------------------------------------------------------------------------------------------

## B. Intelligence pipeline (highest priority)

### B.1 Stage map and artefacts

| # | Stage | Input -> output | Exists | Gap |
|---|---|---|---|---|
| 1 | Validate and normalise media | bytes -> checked, canonical file | no | magic-byte checks, decompression/duration caps, EXIF strip, orientation |
| 2 | Image/PDF preprocessing | page -> **canonical page image** + transform | partly (PDF rasterise at 200 dpi) | DPI normalisation, deskew, optional binarise/denoise as *candidate passes*, transform recorded |
| 3 | OCR / text layer | page -> `TextUnit`s with word boxes, confidence | Windows OCR (no confidence); PDF text layer (exact) | portable engine with confidence; table/column clustering |
| 4 | Audio preprocessing | audio -> 16 kHz mono PCM, segments | no (decoder inside Whisper) | resample, loudness normalise, VAD segmentation |
| 5 | ASR | segments -> `TextUnit`s with word times, probabilities, language | faster-whisper small | VAD, vocabulary biasing, model-size decision, language routing |
| 6 | Statement detection | `TextUnit` -> statements | rules + form/strength/cue/known-name anchors | silent-drop closure (token accounting) |
| 7 | Attribute extraction | statement -> strength, dose, frequency, duration, formulation, route, food | rules | fractions ("half"), unit-less strengths, `3/12`, `1/52`, meal lists, `+` combinations |
| 8 | Context: negation, uncertainty, historical, prohibition, allergy | statement -> flags/status cue/exclusion | rules | allergy-clause noise; curated trigger/terminator tables as versioned data |
| 9 | Temporal extraction | statement/header -> dated values | history dates, `for N days`; encounter dates are typed in | document-header dates, `ago`/`since`/`until`/relative expressions anchored to the encounter date |
| 10 | Identity resolution | name -> canonical ids / ambiguous / unknown | IMR-DrugLex exact aliases | **coverage (21 generics)**; terminology import with curation |
| 11 | Schema mapping, assembly, timeline, reconciliation | -> E1 events -> E2 -> findings | complete | none (frozen) |
| 12 | Findings and review overlay | -> findings, decisions | prototype | platform (section C/D) |

Persisted artefacts: **recognition artefact** per (document sha256, engine id, engine version, config hash) - stage 1-5 output; **analysis snapshot** per case run - stage 6-11 output. Stages 6-11 are fast and deterministic, so re-analysis costs milliseconds and any change in parser or lexicon can be re-applied to all stored recognition artefacts.

### B.2 Image and PDF path

1. **Validate/normalise** (worker): decode with a pixel cap; strip metadata; apply EXIF orientation.
2. **Canonical page frame.** Each page gets one stored canonical image (target about 300 dpi equivalent). All preprocessing (rotate, deskew, scale, crop) is expressed as an affine transform from the *original* frame to the canonical frame and stored with the artefact. **Locators (`box`) always refer to the canonical frame**, which is also what the Evidence Workspace displays, so a highlight is exact for scans and PDFs. This extends, and does not change, the existing locator contract (page + integer bbox).
3. **PDF:** text layer with character boxes when present (exact, `extras["exact"]=True`, as today); otherwise rasterise and OCR. Mixed pages are handled per page (existing behaviour).
4. **Preprocessing passes are candidates, not silent edits.** The default pass is minimal (orientation, scale, deskew). Binarisation/denoise run only if benchmarks show a gain for an engine; if run as an *additional* pass, disagreement between passes is surfaced (B.5), never resolved by picking silently.
5. **OCR adapter** returns the existing `RecognizedSource`: lines -> `TextUnit`, words -> `Token(span, box, confidence)`.
6. **Layout:** first-class need is line and column order for prescriptions and history tables. Initial approach: cluster word boxes into lines/columns geometrically (deterministic, testable, no model). Table-structure models are a later benchmark candidate, not a prerequisite.
7. **Handwriting:** out of scope for the first releases; detected cases (very low confidence, no printed structure) are reported as `unsupported_handwriting_suspected`, never extracted.

### B.3 Audio path

1. Decode in the worker to 16 kHz mono PCM; reject over a duration cap.
2. Loudness normalisation only; **no aggressive denoising by default** (it often degrades ASR; verified by benchmark, not assumed).
3. **VAD segmentation** (Silero VAD, bundled with faster-whisper) to avoid transcribing silence (hallucination control); segment times map back to original audio time.
4. **ASR** with word timestamps and probabilities (as today), plus **vocabulary biasing** from the active IMR-DrugLex names and the sig vocabulary through the engine's `hotwords`/`initial_prompt` facility. The biasing list and engine parameters are part of the recognition config hash and are stored, so results are reproducible and any improvement is measurable on drug-name error rate (B.7).
5. **Language ID per segment.** Non-English segments are marked unsupported and kept as evidence (visible to the reviewer), never parsed as English (existing behaviour, kept). Hindi/Telugu/code-switching recognition is a later track; the contract already carries language and probability.
6. Output keeps the existing token timing, so the viewer can seek and highlight words.

### B.4 Clinical text processing, extraction and identity

- **Statement detection and attributes** stay rule-based and conservative, extended to close the section 0.2 gaps. Every new rule ships with positive tests, negative tests and a **token-accounting assertion**.
- **Context (negation, uncertainty, historical, prohibition, allergy):** the current rules are kept; trigger and terminator phrase tables (in the style of the published ConText algorithm) are moved into **versioned data files** so they can be extended and audited without code changes. medspaCy/scispaCy are *references*, not dependencies (no new dependency without a measured need).
- **Temporal extraction:** add typed temporal expressions (`date`, `duration`, `relative_past` such as `two weeks ago`, `since <date/duration>`, `until`), each **anchored** to the encounter date only when the anchor is explicit; otherwise `unanchored` and reported. "X ago" must never populate treatment duration (section 0.2).
- **Identity resolution** keeps the IMR-DrugLex rules unchanged (exact aliases, ambiguity, unknown stays unresolved, no fuzzy merge). What must be introduced is **scale and curation**: a reproducible *terminology import* that builds `imr_druglex_vN.json` from an approved source plus curated additions (decision, section K), with per-entry provenance (`source`, `added_by`, `reviewed`), a held-out brand set for evaluation, and a regression test that identity false-merges stay at zero on the benchmark.
- **No learned NER/LLM extraction in the production path now.** Reasons: no training is allowed in this phase, hallucination and silent-value risk are incompatible with the provenance contract, and the rule+lexicon baseline is auditable. A learned model is admissible later only as a *proposer* whose output must pass the same evidence/locator contract, and only if it beats the baseline on the benchmark.

### B.5 Confidence, uncertainty, errors, version changes

**Confidence.** Per-token confidence is kept as delivered; a field's confidence is the minimum of its tokens (existing rule); evidence state is `clear` (exact text layer, or confidence at or above threshold), otherwise `degraded`; never `destroyed` for stated values. **Thresholds are calibrated per engine on the benchmark** (reliability of confidence vs correctness), stored in the pipeline manifest, not guessed. Engines without confidence (Windows OCR today) remain `degraded` always.

**Uncertainty beyond one score** (no training needed):
- *cross-pass / cross-engine disagreement*: when a second OCR pass or engine reads a digit sequence differently, the token gets a `recognition_disagreement` flag that feeds the existing `possible_recognition_error` mechanism; neither reading is chosen silently, both are stored as alternatives on the artefact;
- *hedging, negation and residual words* continue to block implied status (existing);
- the *unresolved rate* is a first-class output: a system that abstains on 20% of fields at 99% precision is reported as exactly that (risk-coverage curve), not collapsed into accuracy.

**Processing errors.** A document ends in exactly one state: `ready`, `ready_with_warnings` (e.g. some pages unreadable), `failed` (reason code: `unsupported_type`, `corrupt`, `too_large`, `timeout`, `engine_error`, `language_unsupported`, ...), or `quarantined` (validation failed; original retained, not processed). Page- and unit-level failures are explicit unresolved items; the rest of the case proceeds (as in the current app).

**Model, lexicon and code changes.** Every artefact and run stores the manifest: engine id and version, model file hash, config hash, biasing list hash, preprocessing parameters, `INGEST_VERSION`, `RECONCILE_VERSION`, lexicon version, git sha. Rules:
1. A new engine/model is enabled only after the **regression benchmark** shows no loss on the guarded metrics (B.6) - a CI-run quality gate.
2. New versions run first in **shadow** (recognition and analysis stored, not shown), and the system produces a **run diff** (findings added/removed/changed per case) for inspection.
3. Decisions follow the fingerprint rule: unchanged machine result -> decision carries over; changed -> `superseded`, back in the queue.
4. Recognition artefacts are immutable; re-recognition creates a new artefact keyed by the new manifest; old ones are retained for the retention period for audit.

### B.6 Candidate technologies (self-hosted, no training)

Licences below are as I understand them and **must be re-checked at adoption**.

**OCR and document understanding**

| Candidate | For | Against | Role |
|---|---|---|---|
| Windows OCR (current) | zero install on Windows | Windows-only, no confidence | baseline for benchmarks; dev only |
| **Tesseract 5** (Apache-2.0) | mature, Linux, word boxes + confidence (TSV/hOCR), orientation detection, many languages incl. Hindi/Telugu, light | weaker on noisy scans/small fonts, no handwriting | **initial candidate A** |
| **RapidOCR / PaddleOCR PP-OCR models via ONNX Runtime** (Apache-2.0) | strong printed-text accuracy, word boxes, confidence, CPU-capable; ONNX Runtime is already a transitive dependency of faster-whisper | heavier models, text-line oriented, model-file provenance to manage | **initial candidate B** |
| docTR (Apache-2.0) | modern detection+recognition, boxes, confidence | PyTorch/TensorFlow weight | benchmark if A/B insufficient |
| TrOCR / handwriting models | only route to handwriting | needs line detection, heavy, accuracy unproven on prescriptions | later track |
| Cloud OCR APIs | accuracy | PHI leaves the boundary; excluded by the self-hosted decision | not used |

**PDF:** text layer + char boxes + page rendering. Ghostscript (AGPL) works today; pypdfium2 (permissive) is the licensing-safe candidate to benchmark for text, boxes and render fidelity.

**ASR**

| Candidate | Notes | Role |
|---|---|---|
| **faster-whisper** (MIT; CTranslate2) sizes `small`, `medium`, `large-v3(-turbo)` | already integrated; CPU int8 or GPU; word timestamps, probabilities, VAD, hotwords/prompt | **initial candidate; size is a benchmark decision** |
| distil-whisper (English-only) | faster, English only | benchmark if latency dominates |
| Vosk/Kaldi (Apache-2.0) | small, offline, grammar/hotword biasing | accuracy usually lower; fallback/comparison only |
| NeMo (Parakeet/Canary) | strong accuracy | heavy stack and licence/runtime questions | later, if justified |

**Clinical NLP:** rules + versioned trigger tables (current, extended); scispaCy/medspaCy for reference and, only if measured useful, as candidate generators (adds a dependency and model-terms review); fine-tuned clinical models and LLM extraction excluded now (training and hallucination risk).

**Terminology for IMR-DrugLex scale-up:** RxNorm (US; licence terms to confirm), UK dm+d (open licence, registration), WHO ATC (licensed), national drug lists. A *decision* (section K), because it drives jurisdiction, licence and brand coverage.

**Decisions that require benchmarking (not opinion):** OCR engine and whether preprocessing passes help; second-engine agreement as an error signal; Whisper size, VAD on/off, hotword list design; confidence thresholds per engine; PDF library; effect of lexicon scale on false merges/unresolved rate.

### B.7 Benchmark and metrics per stage

**Evidence-labelling rule (mandatory).** Every metric, table, report and slide produced from a synthetic corpus carries the label **"SYNTHETIC - not evidence of clinical or real-world performance"** and names the corpus id and version. Synthetic results measure *regression, engine comparison and failure-mode discovery under controlled conditions*; they must **never** be cited as evidence of clinical accuracy, safety, or generalisation to real documents, real speakers, real handwriting, real scanners or real patients. Only an authorised, de-identified real sample (decision K7) can support a claim about real-world performance, and then only for the population and conditions it represents, with its own confidence intervals. The benchmark tooling enforces the label: it is part of every generated report header and JSON baseline.

**Corpus** (all built reproducibly, seeded, versioned; no model training):
1. **Synthetic multimodal renders from the E1 generator**: each pilot mention is *rendered* to a prescription image (varied fonts, layouts, rotation, blur, noise, JPEG artefacts, scans) and to speech (self-hosted TTS plus recorded noise/room augmentation), keeping the gold (intended text, locators, events, pair labels). This turns the existing text-level benchmark into a pixels-and-audio benchmark with gold for free. TTS tooling is dev-only; its licences need review.
2. **Extraction audit corpus**: the section 0.2 probes plus adversarial cases (silent-drop, negation scope, abbreviations, fractions, combinations).
3. **Authorised real sample** (small, de-identified, ethics/consent as required) for external validity, if obtainable. Without it, all claims stay "synthetic".

| Stage | Metrics (primary first) | Safety guard |
|---|---|---|
| Preprocessing / OCR | CER, WER, **digit-sequence exact-match rate** (strengths), **drug-name token accuracy**, box IoU / locator validity, confidence calibration (ECE, reliability curve), failure rate, pages/s | digit errors reported separately from letter errors |
| ASR | WER, **drug-name error rate**, **number+unit error rate**, word-timestamp error, language-ID accuracy, hallucination rate on silence/noise, real-time factor | number/unit errors guarded |
| Statement/attribute extraction | per-field span P/R/F1 (exact and relaxed), **silent-drop rate on the versioned audit corpus (acceptance target 0; not a universal guarantee)**, residual-flag precision, selective accuracy (precision at coverage), unresolved rate | silent-drop = 0 on the audit corpus (corpus-scoped gate) |
| Context | negation/uncertainty/historical P/R, **negation recall** (a missed negation is the dangerous error) | negation recall floor |
| Temporal | typed-expression F1, anchoring correctness, false-duration rate ("ago" as duration = 0) | |
| Identity | correct / **false-merge (target 0)** / unresolved, coverage on held-out brands, ambiguity handling | false-merge = 0 gate |
| Events, timeline, reconciliation | existing E3 metrics; pair-relation P/R/F1; provenance validity 1.0; invented status 0 | unchanged gates |
| End to end (pixels/audio -> reconciled output) | field accuracy vs gold, finding agreement vs gold, recognition-error-flag precision/recall (does the flag fire on injected recognition errors and stay silent on genuine changes), latency per document | |
| Reproducibility | identical snapshot hash across runs/hosts; manifest completeness | determinism gate |
| Human review (once live) | override rate per finding type, time per finding, second-reviewer disagreement | feeds rule improvement, not model training |

Gate rule: a change to any engine, model, lexicon or rule set must not worsen the guarded metrics on the regression benchmark; improvements are accepted only with the benchmark run attached to the pull request.

---------------------------------------------------------------------------------------------------

## C. Backend and API architecture

### C.1 Django structure

```
clinixmr/
  settings/{base,dev,staging,prod}.py     fail-closed production checks (section F)
  accounts/    User (custom), TOTP device, recovery codes, session, role, login throttle
  cases/       Case, CaseAccess, Encounter ; authorize(user, case, action) ; scoped managers
  documents/   Document, upload pipeline (stream, validate, hash, store), retention
  processing/  Job (DB queue), RecognitionArtifact, AnalysisRun, worker loop, retry policy
  clinical/    adapter to imedrecon: recognize(), analyze(), build_findings(), manifest()
  review/      Finding (derived, materialised), Decision, approval state machine, queue ordering
  audit/       AuditEvent (append-only, chained), AccessLog, checkpoints, verify command
  dashboard/   read models
  web/         templates, template components, static (css tokens, htmx.min.js, viewer.js)
  api/         JSON v1 views (thin; call the same services as the HTML views)
```
Rules: views are thin; services hold logic; only `clinical` imports `imedrecon`; only `cases.authorize` decides permissions; `audit` has an append API and nothing else; no raw SQL outside migrations/repositories.

### C.2 Background processing

DB-backed queue in `processing_job` (state, kind, payload, `run_after`, `attempts`, `locked_by`, `lease_until`, `idempotency_key`). Workers claim with `SELECT ... FOR UPDATE SKIP LOCKED`, renew a lease by heartbeat, complete in one transaction with the result row. Queues by kind (`recognize_image`, `recognize_audio`, `derive`, `analyze`, `maintenance`) with per-kind concurrency limits so long ASR jobs do not starve OCR.

| Concern | Policy |
|---|---|
| Delivery | at-least-once; handlers are idempotent (artefact insert `ON CONFLICT DO NOTHING` on the natural key) |
| Retries | transient only (worker crash, lease expiry, OOM, timeout): up to 3 attempts, exponential backoff with jitter; deterministic failures (`corrupt`, `unsupported_type`, `language_unsupported`) fail immediately |
| Poison files | after max attempts -> `failed` with reason; a manual "retry" creates a new job, audited |
| Idempotency | `recognize`: unique (document, engine, engine_version, config_hash); `analyze`: unique (case, inputs_hash, manifest_hash); decisions: `Idempotency-Key` header, unique per user |
| Cancellation | queued jobs cancelable; running jobs finish or time out; results of a cancelled/obsolete input are stored but not promoted |
| Visibility | per-document stage (`queued` -> `recognizing` -> `ready`/`failed`) and per-case "analysis ready/stale" flag; staleness set when an input changes |

### C.3 Endpoint inventory

Two surfaces over one service layer. **HTML/HTMX routes** serve the UI; a small **JSON API `/api/v1/`** exists for the viewer, polling and future clients. No FastAPI.

| Area | Method and path | Notes |
|---|---|---|
| Auth | `GET/POST /login`, `/mfa/verify`, `/logout`, `/account/mfa/*`, `/account/sessions` | throttled; session rotation |
| Cases | `GET /cases`, `POST /cases`, `GET /cases/{id}`, `PATCH /cases/{id}` | membership-scoped |
| Encounters | `POST /cases/{id}/encounters`, `PATCH .../{eid}` | date validated, ordinal |
| Documents | `POST /cases/{id}/encounters/{eid}/documents` (multipart, streamed), `GET /documents/{id}`, `GET /documents/{id}/media` (authorised, ranged), `POST /documents/{id}/retry`, `DELETE` (soft) | `201` with `Location`; dedupe by sha256 |
| Processing | `GET /api/v1/cases/{id}/status`, `POST /cases/{id}/analyses`, `GET /api/v1/analyses/{run}` | analyse is idempotent |
| Findings | `GET /cases/{id}/findings` (filters), `GET /cases/{id}/findings/{key}`, `GET /api/v1/findings/{key}/evidence` | evidence = existing view-model plus media descriptors |
| Timeline | `GET /cases/{id}/timeline` | from snapshot |
| Review | `POST /api/v1/findings/{key}/decisions`, `POST /api/v1/decisions/{id}/approve`, `.../decline`, `GET /queue` | state machine below |
| Audit | `GET /audit` (filters), `GET /audit/verify`, `GET /audit/export` | read-only; export audited |
| Admin/settings | `/settings/users`, `/settings/org`, `/settings/retention` | admin only |
| Ops | `GET /healthz`, `/readyz` (no PHI) | unauthenticated, minimal |

### C.4 Contracts that matter

*Evidence descriptor* (extends the existing evidence item; the viewer renders from this only):
```json
{"mention_id": "...", "source": {"document_id": "uuid", "name": "e3_scan.pdf", "modality": "document|speech|history", "engine": "tesseract 5.x", "manifest": "rec-manifest-hash"},
 "field": "strength", "value": "40mg", "recognized_text": "Cap. Omeprazole 40 mg OD", "char_span": [14, 19],
 "locator": {"kind": "box", "page": 1, "bbox": [324,250,70,48], "frame": {"w": 2480, "h": 3508, "units": "canonical_px"}},
 "media": {"kind": "page_image", "url": "/documents/uuid/media?page=1", "ttl": 60},
 "evidence_state": "degraded", "confidence": 0.71, "alternatives": [{"text": "4O mg", "engine": "..."}], "flags": ["recognition_disagreement"]}
```
*Decision request:* `{"expected_run": 12, "fingerprint": "sha256:...", "action": "confirm|correct|reject|defer", "corrected_value": null, "note": "...", "idempotency_key": "..."}`.
*Decision responses:* `201 {"decision": {...}, "state": "recorded|pending_approval"}`; `409 problem+json {"type": ".../fingerprint-mismatch", "detail": "machine result changed since you opened this finding", "current_fingerprint": "..."}`; `403` role/case; `422` field errors (e.g. status not in the defined set, missing reason); `400` malformed.
*Errors:* RFC 7807 `application/problem+json` with `correlation_id`; no stack traces, no PHI in messages.
*Validation:* Django forms/serializers with explicit field types, length limits, allow-lists (status values, actions); unknown fields rejected.
*Versioning:* URL major version `/api/v1/`; additive changes within v1; every stored JSON snapshot carries `schema_version` and is read through an upcaster, so old runs stay readable after code changes.

### C.5 Review state machine (second reviewer)

```
 machine (no decision)
   |-- confirm | reject | defer(escalate) ------------------------------> recorded   (single reviewer)
   |-- correct (does NOT resolve a contradiction) ----------------------> recorded   (single reviewer, reason required)
   '-- correct (supplies a value for a contradicted field) --> pending_approval
                         |-- approve by a DIFFERENT reviewer with approve capability --> approved (effective)
                         |-- decline by that reviewer ------------------------------> declined (finding stays unresolved)
                         '-- no action in N days -------------------------------------> expired
 any state: machine fingerprint changes -> superseded -> back to the queue (old decision stays visible)
```
The states above are the **derived projection** of immutable decisions and events (D.2a), not stored mutations. The author cannot approve; both steps check the fingerprint; the machine result is never edited; pending and declined corrections are **not** displayed as effective values.

---------------------------------------------------------------------------------------------------

## D. Database and storage

### D.1 ER diagram

```mermaid
erDiagram
  ORGANIZATION ||--o{ USER : has
  USER ||--o{ CASE_ACCESS : granted
  CASE ||--o{ CASE_ACCESS : restricts
  ORGANIZATION ||--o{ CASE : owns
  CASE ||--o{ ENCOUNTER : contains
  ENCOUNTER ||--o{ DOCUMENT : holds
  DOCUMENT ||--o{ RECOGNITION_ARTIFACT : produces
  DOCUMENT ||--o{ JOB : processed_by
  CASE ||--o{ ANALYSIS_RUN : analysed_in
  ANALYSIS_RUN }o--o{ RECOGNITION_ARTIFACT : uses
  ANALYSIS_RUN ||--o{ FINDING : yields
  CASE ||--o{ REVIEW_DECISION : reviewed
  FINDING ||--o{ REVIEW_DECISION : "bound by key+fingerprint"
  REVIEW_DECISION ||--o{ REVIEW_EVENT : "followed by"
  USER ||--o{ REVIEW_EVENT : actor
  USER ||--o{ REVIEW_DECISION : authors
  CASE ||--o{ AUDIT_EVENT : chain
  USER ||--o{ AUDIT_EVENT : actor
  USER ||--o{ ACCESS_LOG : actor
  USER ||--o{ MFA_DEVICE : owns
  USER ||--o{ SESSION : holds
  AUDIT_EVENT }o--|| AUDIT_CHECKPOINT : "sealed by"
```

### D.2 Core entities (columns that matter), constraints, indexes

| Entity | Key columns | Constraints | Indexes |
|---|---|---|---|
| `user` | id uuid, org, username, password_hash, role, can_approve, is_active, mfa_enrolled | unique(org, username); role in (...) | username |
| `case` | id uuid, org, label, status, retention_until, created_by | unique(org, label) | (org, status) |
| `case_access` | case, user, access_role | unique(case, user) | (user, case) |
| `encounter` | id, case, label, date, ordinal | unique(case, label); **composite FK basis** (id, case) | (case, ordinal) |
| `document` | id uuid, **case**, encounter, kind, sha256, size, storage_key, original_name, state, failure_reason, uploaded_by | FK (encounter, case) -> encounter(id, case) so a document cannot point to another case's encounter; unique(case, sha256); kind in (document, dictation, history) | (case, state), (encounter) |
| `recognition_artifact` | id, document, engine, engine_version, config_hash, manifest jsonb, source_json jsonb, derivative_keys, state | unique(document, engine, engine_version, config_hash); **write-once** | (document) |
| `analysis_run` | id, case, number, inputs_hash, manifest_hash, schema_version, snapshot jsonb (record, timeline, reconciliation, report), state | unique(case, number); unique(case, inputs_hash, manifest_hash); **write-once** | (case, number desc) |
| `finding` | id, run, case, key, fingerprint, group, kind, payload jsonb, routine | unique(run, key); key = semantic key (identity key, encounter label, field, kind) | (run, group), (case, key), GIN on payload (selective) |
| `review_decision` | id, case, finding_key, fingerprint, run, author, action, corrected_value, note, previous_value, machine_snapshot jsonb, requires_approval, idempotency_key, created_at | unique(author, idempotency_key); **immutable after insert** (no UPDATE/DELETE; trigger-enforced) | (case, finding_key, created_at desc) |
| `review_event` | id, decision, case, type (approved, declined, expired, superseded, withdrawn), actor (null for system events), reason, fingerprint_at_event, created_at | actor != decision.author for `approved`; **immutable, insert-only** | (decision, created_at), (case, created_at) |
| `job` | id, kind, payload, state, run_after, attempts, locked_by, lease_until, idempotency_key | unique(kind, idempotency_key) | (state, run_after, kind) partial where state='queued' |
| `audit_event` | seq bigserial, case nullable, actor, type, payload jsonb, prev_hash, hash, created_at | **INSERT-only for the application role**; trigger rejects UPDATE/DELETE | (case, seq), (actor, created_at), BRIN(created_at) |
| `audit_checkpoint` | seq_upto, head_hash, hmac, created_at, stored_at | external copy in write-once storage | |
| `access_log` | id, actor, case, object_type, object_id, action, created_at | insert-only | (actor, created_at), (case, created_at) |

Integrity beyond foreign keys: immutability triggers on `analysis_run.snapshot`, `recognition_artifact.source_json` and `audit_event`; a `CHECK` that `finding.case` equals the run's case (composite FK); all case-scoped tables carry `case_id` so isolation can be enforced by scoped managers and, if adopted later, PostgreSQL row-level security.

Sizing (measured on the 3-visit demo): snapshot ≈ 65 KB record + 44 KB timeline + 111 KB reconciliation + 26 KB report ≈ 250 KB JSON; a 20-document case is expected to stay under a few MB as JSONB. This is why snapshots are stored whole and findings are materialised only for querying.

### D.2a Audit and decision immutability model (clarification)

1. **Machine snapshots are immutable**: `analysis_run.snapshot` and `recognition_artifact.source_json` are written once; a new analysis is a new row, never an edit.
2. **Original review decisions are immutable**: a `review_decision` row is never updated or deleted. It records what the reviewer saw (machine snapshot and fingerprint) and what they decided.
3. **Approvals, rejections, expiries and supersessions are additional immutable events** in `review_event`, each pointing at the decision; an approval is *not* a mutation of the decision. A correction that needs a second reviewer is a decision with `requires_approval = true` and no effect until an `approved` event by a different user exists.
4. **Current workflow status is a derived projection**, never stored as authoritative truth: it is computed from (current machine fingerprint for the finding key) x (decisions bound to that fingerprint) x (their events) into one of `unreviewed`, `recorded`, `pending_approval`, `approved`, `declined`, `expired`, `superseded`. It may be cached in a materialised view or table for queue performance, but the cache is rebuildable from the immutable rows and a scheduled job asserts equality.
5. Every insert into these tables also appends an `audit_event` (hash-chained, signed checkpoints, F.7), so the audit stream records the same facts independently.

### D.3 Object storage

Private bucket/container, no public access, versioning on, server-side encryption with a managed key. Layout: `cases/{case}/documents/{document}/original` (immutable) and `cases/{case}/documents/{document}/derived/{artifact}/{page-001.png | waveform.json | transcript.json}`. Keys are random uuids; original names never appear in keys. Browser access is only through authorised application URLs (streamed, or short-lived presigned URLs minted after `authorize` and logged). Separate bucket with object-lock (retention mode) for **audit checkpoints**.

### D.4 Lifecycle, retention, deletion, backup

| Item | Policy |
|---|---|
| Originals | kept for the case retention period (configurable per org); soft delete -> grace period -> purge job (object + derivatives + artefacts + snapshots + findings); audit events keep hashes and metadata, never content |
| Derivatives | regenerable; shorter lifecycle; purge with the original |
| Snapshots, artefacts, decisions | same retention as the case; legal hold flag blocks purge |
| Audit and access logs | retention **longer** than data retention (configurable, default 7 years proposed; owner decision) |
| Backups | PostgreSQL continuous WAL archiving (PITR) plus daily snapshot, encrypted; object-store versioning; restore drill each quarter into staging; backups age out by the same retention (documented lag); crypto-shredding option with per-document keys for deletion-vs-backup conflicts |
| Demo data | seeded only when `ENABLE_DEMO=1`; production start-up check fails if set |

---------------------------------------------------------------------------------------------------

## E. Frontend and UI/UX (deltas only; layouts in `REDESIGN_PROPOSAL.md` sections 3-5)

- **Navigation and pages:** unchanged from the proposal (global: Dashboard, Cases, Review Queue, Audit Logs, Settings; case tabs: Overview, Encounters, Documents, Timeline, Reconciliation; Evidence Workspace as a route). Additions: a **Pipeline status** strip on Case Overview and Documents (per-stage counts, failures with reason and retry), and a **Run history** drawer (analysis runs, manifest, diff against the previous run, superseded findings).
- **Evidence Workspace additions:** (1) *alternatives* from cross-pass/engine disagreement shown as small secondary values under the primary reading, never pre-selected; (2) *pending approval* banner and approve/decline controls for a second reviewer, who sees the first reviewer's correction and note but cannot approve their own; (3) *superseded* banner comparing old and new machine result.
- **Review queue:** attention order and reasons as in the proposal; **no bulk actions on contradictions**; approvals appear as a separate tab ("Awaiting my approval").
- **Component architecture:** server-side Django template components (inclusion tags) for Button, StatusPill, DataTable, FilterBar, FormField, ConfirmDialog, Drawer, Tabs, Breadcrumbs, Toast, Skeleton, EmptyState, ErrorState, EvidenceCard, ValueComparison, ProvenanceList; one `base.html` shell; HTMX for partial updates (`hx-get`/`hx-post`, CSRF token via header, `hx-boost` for navigation); two ES modules without a bundler: `evidence-viewer.js` (canvas/overlay for the canonical page image, audio element with word-timed transcript, history table highlighting) and `shortcuts.js`. All assets self-hosted, versioned and content-hashed; CSP with nonces; no inline scripts; data is placed in the DOM with `textContent`.
- **States:** every list/detail defines loading (skeleton), empty (next action), error (correlation id, retry), and **processing** (stage per file). Long jobs use polling at 2 s, backing off, with server-sent events as a later option.
- **Responsive and accessible:** as in the proposal (three panes >= 1280, two panes with docked decision drawer 768-1279, stacked below 768; WCAG 2.2 AA, keyboard-complete workspace, transcript alongside audio, text equivalents for images = recognised text). CI runs axe-core and Playwright keyboard flows.
- **Banner:** "Research prototype - not for clinical use. Machine output is unverified." on every page, configurable text, not removable by a normal admin setting.

---------------------------------------------------------------------------------------------------

## F. Authentication, permissions and security

### F.1 Accounts, MFA, sessions
- Django custom user; scrypt (or argon2id) hashing; length-based password policy; breached-password check optional; lockout with exponential back-off and uniform error messages; **secure account recovery** as specified below (no self-service email reset in v1).
- **TOTP (RFC 6238)**: 30 s, 6 digits, +-1 step window, last-used step stored to block replay; secret encrypted at rest; enrolment requires password re-entry; 10 single-use recovery codes stored hashed; **mandatory for every role** (internet-facing). Sensitive actions (role change, export, deletion, approving a correction) require a fresh MFA step.
- **Account recovery (password or lost authenticator):** by a **recovery code** (self-service) or an **admin-assisted reset** (no email link in v1). Admin-assisted reset: the user's identity is verified out of band by a procedure the organisation defines; the reset needs a **second admin's approval** (an admin cannot reset their own account alone); it issues a one-time, 15-minute, single-use token delivered out of band, **forces a password change and TOTP re-enrolment**, revokes all sessions and recovery codes, notifies the user through the registered channel, and is an audit event and an alert. Recovery never reveals whether an account exists and is rate-limited per account and per source.
- **Recovery codes:** generated at enrolment (10, high-entropy), shown once, stored only as salted hashes, each **single-use**; compared in constant time, rate-limited, audited, and each use triggers a notification; regenerating a set invalidates all earlier codes; signing in with a code requires choosing a new authenticator within the session; the remaining count is visible, and zero remaining forces admin-assisted recovery. Recovery codes grant sign-in only, **not** the fresh-MFA step needed for approvals or exports.
- Sessions in the database; random 256-bit id; cookie `HttpOnly; Secure; SameSite=Lax`; rotation on login and role change; idle timeout 30 min, absolute 12 h; "sign out other sessions"; concurrent-session limit configurable.

### F.2 Roles and permissions
Roles: **Admin**, **Coordinator**, **Reviewer**, **Auditor**, **Viewer**. `can_approve` is a capability on Reviewer (the **second reviewer**). Case data requires explicit `case_access`.

| Capability | Admin | Coordinator | Reviewer | Reviewer + approve | Auditor | Viewer |
|---|---|---|---|---|---|---|
| Users, roles, org settings, retention | yes | - | - | - | - | - |
| Create case, encounters, upload, retry | - | assigned | - | - | - | - |
| View case, timeline, findings, evidence | grant required | assigned | assigned | assigned | assigned (read) | assigned (read) |
| Download original | - | assigned | assigned | assigned | - | - |
| Record decisions (confirm, reject, defer, non-resolving correct) | - | - | assigned | assigned | - | - |
| Propose correction resolving a contradiction | - | - | assigned | assigned | - | - |
| **Approve/decline** such a correction | - | - | - | assigned, **never own** | - | - |
| Audit logs, verify chain | org-level read | case activity | own + finding history | same | all, read-only | - |
| Export | - | assigned | - | - | audit only | - |

Admin has no case data by default (separation of duties); access is granted as audited membership. Four-eyes cannot be disabled per case; the org setting only chooses *which* corrections need approval, defaulting to "all that resolve a contradiction".

### F.3 Case-level isolation
All case data is reached through `cases.authorize(user, case, action)` and scoped managers that require the acting user. Tests: route-enumeration (every URL that touches case data must call the chokepoint, build fails otherwise) and a cross-case IDOR suite per endpoint and media URL. UUIDs are not treated as secrets. PostgreSQL RLS keyed on a session variable is the hardening option.

### F.4 The rule "a decision applies only to the machine result it reviewed"
Mechanically: `finding.fingerprint = SHA-256(canonical JSON of machine result: outcome, values with sources and locators, flags, evidence states)`; `review_decision` stores `(finding_key, fingerprint, run)`; the POST must send the fingerprint the reviewer saw and gets `409` if the current one differs; effective review state is computed by joining on **both key and fingerprint**; a changed fingerprint renders the old decision as `superseded`. Verified need: the demo test where an added dictation changed a finding's machine result while its id stayed the same.

### F.5 Web-layer controls
CSRF tokens on every state-changing request plus `Origin` check and `SameSite`; strict `Content-Type` and JSON parsing; CSP without `unsafe-inline`, `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy: same-origin`, `Permissions-Policy`, HSTS; auto-escaped templates, no `innerHTML` with data; ORM/parameterised queries only; no user-controlled filesystem paths; no outbound requests from the web tier (no SSRF); per-endpoint size limits and validation; rate limits at the proxy and in-app (login, MFA, uploads, decisions); generic errors with correlation id.

### F.6 Secure uploads
Stream to temp with hard per-type size caps and per-user/case quotas -> **magic-byte allow-list** (PNG, JPEG, PDF, WAV, MP3, M4A, FLAC, OGG, CSV, JSON; extension and declared type are advisory) -> sha256 -> store under a random key -> structural checks in the **worker sandbox** (PDF: no encryption/JavaScript/launch/embedded files; image: pixel cap; audio: duration cap; CSV/JSON: row/depth caps, strict parse) -> optional AV hook -> quarantine on failure. Decoders exist only in the worker image; the worker runs as an unprivileged user with the network policy of A.7, cgroup limits, private scratch, and a seccomp/AppArmor profile where available; Ghostscript with `-dSAFER`. Exports neutralise CSV formula injection.

### F.7 Encryption, secrets, audit protection
- TLS 1.2+ at the proxy, HSTS; private network between tiers; database and object encryption at rest with provider-managed keys; field-level encryption for optional direct identifiers and TOTP secrets using an application key held in the secret manager; optional per-document envelope keys (also enables crypto-shredding).
- Secrets only from environment/secret manager; separate per environment; **start-up checks fail closed** (DEBUG off, secure cookies, allowed hosts, non-superuser DB role, admin site disabled, demo off, storage private, signing key present).
- **Audit protection:** `audit_event` is INSERT-only for the app role; global and per-case hash chains; **HMAC-signed checkpoints** (key outside the app database) written to an object-locked store on a schedule; `audit verify` and the UI banner recompute against checkpoints; verification failure raises an alert. Every decision stores reviewer id/role from the session (never typed), server UTC time, previous value, corrected value, reason, machine snapshot, fingerprint, run id.

### F.8 Main threats
Detailed table in `REDESIGN_PROPOSAL.md` 7.8 stands; additions specific to this architecture:

| Threat | Mitigation |
|---|---|
| Malicious media exploiting a decoder | decoders only in sandboxed worker; web image has none; patched engines; time/memory limits; quarantine |
| Model/engine supply-chain (weights, wheels) | pinned and hash-verified wheels; model files by SHA-256 in the manifest; offline, no runtime downloads; SBOM |
| Prompt/text injection into the intelligence | none: no LLM in the path; recognised text is data, rendered escaped |
| A second reviewer rubber-stamping | approver sees evidence plus first reviewer's note; approval requires fresh MFA; override and agreement rates monitored |
| Stale review after reprocessing | fingerprint binding; superseded state |
| Insider alters history | append-only role, signed external checkpoints |
| Misuse as clinical decision support | banner; no recommendation features; review records evidence only |

---------------------------------------------------------------------------------------------------

## G. Hosting and deployment

### G.1 Requirement-driven choices
The workload is small and bursty: tens of cases per month, a few concurrent reviewers, CPU-bound OCR/ASR in short jobs, strict confidentiality. It needs reliable managed PostgreSQL with PITR, private object storage, a managed TLS endpoint, a restricted worker, and cheap staging. It does **not** need Kubernetes, multi-region, autoscaling fleets or a CDN.

| Component | Recommended | Alternatives and trade-off |
|---|---|---|
| Django web | container on a small VM (or the provider's managed container service) behind the reverse proxy | managed containers reduce patching but add per-vCPU cost and make local-disk model caches awkward; VMs are cheaper and simpler for one app |
| Workers | container on a **separate VM** (CPU, 4 vCPU / 16 GB), read-only model volume, network policy A.7 (private PostgreSQL and object-storage access only; no internet egress) | GPU VM only if the ASR benchmark requires a large model; spot/scheduled instances viable because the queue tolerates delay |
| PostgreSQL | **managed PostgreSQL** (single node, PITR enabled; HA when a service-level target requires it) | self-managed saves money, costs backup/patching risk: not for PHI |
| Object storage | provider private object storage, versioning, SSE, a second object-locked bucket for checkpoints | any S3-compatible store works through one storage interface |
| Networking | private network; only the load balancer/proxy is public; DB and workers private; **worker egress denied** except the two private endpoints of A.7; web egress limited to what the platform needs (no arbitrary outbound requests) | |
| TLS | managed certificate on the load balancer (or Caddy/ACME at the proxy), HSTS | |
| Secrets | provider secret manager injected at start; no secrets in images or repo | |
| Environments | dev = local compose (Postgres, MinIO-style store, replay engines); staging = production topology scaled down, **synthetic data only**; production | |

Provider choice follows **data residency and the contractual position** (DPA/BAA) of whoever hosts real data; any of AWS, Azure, GCP or a European provider can host this topology with equivalent components (VM, managed PostgreSQL, object storage, load balancer, secret manager). The blueprint is provider-neutral on purpose; naming one before the legal decision would be arbitrary.

### G.2 Recommended topology (production)

```
 Internet --> [managed LB + WAF rules, TLS]
                  |
          public subnet:  proxy/web VM  (nginx or Caddy + gunicorn container)
                  |  (private subnet, no inbound from internet)
        +---------+-----------+------------------+---------------------+
        |                     |                  |                     |
 managed PostgreSQL     object storage      worker VM            monitoring/log
 (PITR, encrypted)      (originals, deriv.) (OCR/ASR; private DB+store only) (PHI-scrubbed)
                        + object-locked
                          checkpoint store
 secret manager --> injected into web and worker at start;  CI/CD deploys by image digest
```

### G.3 Indicative resources and cost (assumptions to validate by measurement and provider-specific pricing; order of magnitude, not a quote)

Assumptions: <= 50 new cases/month, <= 20 documents/case, average dictation 3 min, <= 10 concurrent users, storage growth <= 20 GB/month, on-demand list prices in a mid-priced region, no committed-use discounts. Throughput basis: on this development laptop (CPU, int8) the demo's roughly 60 s of speech plus three OCR/PDF documents finished in about 16 s including model load; real-time factor on a 4 vCPU worker is **assumed 0.3-0.6 for `small`, higher for `medium`** and must be measured in milestone I-1. 1,000 documents/month is far below one worker's capacity.

| Item | Sizing | USD/month (indicative) |
|---|---|---|
| Web VM | 2 vCPU, 4-8 GB | 35-60 |
| Worker VM | 4 vCPU, 16 GB, 100 GB disk | 120-180 |
| Managed PostgreSQL | 2 vCPU, 8 GB, 100 GB, PITR; HA adds roughly the same again | 90-130 (180-260 with HA) |
| Object storage | 200 GB + requests + versioning | 5-15 |
| Load balancer + WAF rules | | 20-40 |
| Network egress/NAT, patch mirror | | 10-40 |
| Logs, metrics, error tracking (scrubbed) | | 20-50 |
| Backups/snapshots beyond the above | | 10-30 |
| Secrets, DNS, certificates | | 5-10 |
| **Production total** | | **about 320-550; with DB HA about 410-710** |
| **Staging** (same topology, smaller, worker scheduled off outside tests) | | **about 100-200** |
| Dev | local | 0 |
| Optional GPU worker (only if justified by benchmark), on demand/spot | 1x T4-class | 100-400 depending on hours |

Cost levers: stop staging when idle; scheduled/spot worker; smaller Whisper model; no HA until an availability target exists; European providers are typically cheaper. Unknowns to verify with the chosen provider's calculator: real prices, egress, support plan, any compliance-tier premium.

---------------------------------------------------------------------------------------------------

## H. DevOps and operations

- **Git:** create a remote (none exists today) with `main` protected; **trunk-based** development with short-lived branches and pull requests; required checks and at least one review (two for changes under `clinical/`, `imedrecon/` or `review/`); squash merge; conventional commit messages; signed release tags `vX.Y.Z` with a changelog; the three distributions share one version.
- **CI (on every PR):** lint and format (ruff), type-check the platform (mypy on `clinixmr`), unit tests of the core (existing 439, stdlib only), platform tests with PostgreSQL service, migration checks (`makemigrations --check`, forward migration of the previous release's schema), security scans (`pip-audit`, `bandit`, secret scan), license check, container build and image scan, SBOM (CycloneDX), **intelligence regression benchmark** (fast subset) with metric thresholds as pass/fail, accessibility (axe) and Playwright smoke on the review flow.
- **CD:** build once, deploy by image digest; auto-deploy to staging after green main; production by manual approval after a staging smoke and the full benchmark; migrations run as a separate pre-deploy step.
- **Migrations and rollback:** expand/contract; each release's migration is backward-compatible with the previous app version so rollback is "redeploy previous image"; destructive steps ship one release later; data-destroying migrations require a verified backup; rollback of data is **point-in-time restore**, not reverse migrations; JSON snapshots versioned by `schema_version` upcasters.
- **Dependencies:** pinned with hashes (`pip-tools`/`uv`), a single approved list per distribution, automated update PRs (Renovate/Dependabot) reviewed weekly, vulnerabilities triaged by severity SLA; engines and models are pinned by hash and updated only through the benchmark gate.
- **Logging and monitoring:** structured JSON logs with request id, user id, case id, event type - **no document content, no recognised text, no PHI**; error tracking with PHI scrubbing (self-hosted or with strict scrub rules); metrics (request rate/latency/5xx, queue depth and age by kind, job duration and failure rate by engine, worker heartbeat, DB connections, disk, certificate expiry, backup age); audit-chain verification as a scheduled job.
- **Alerts:** oldest queued job > threshold, failure rate by engine, worker silent, 5xx rate, login anomalies/lockouts, audit-verification failure, failed backup or restore drill, disk > 80%, certificate < 14 days, dependency vulnerability above threshold.
- **Caching and CDN:** hashed static assets served by the proxy with long cache lifetimes; **no CDN needed** at this scale and none for PHI; no Redis cache initially (page latency is dominated by a few indexed queries); derived page images are cached as stored derivatives, not by a cache layer; `Cache-Control: no-store` on all PHI responses.
- **Backup and recovery:** targets proposed RPO <= 15 min, RTO <= 4 h (owner to confirm); quarterly restore into staging with automated integrity check (snapshot hashes, audit chain, document hashes); runbooks for worker failure, DB failover, key rotation, audit-verification failure.

---------------------------------------------------------------------------------------------------

## I. Testing, quality gates and scaling

### I.1 Gates

| Area | Tests and gates |
|---|---|
| Existing clinical logic | the 439 current tests unchanged; determinism hash tests; reference-scorer fixtures and statistics scripts untouched (CI asserts they are not modified without owner approval) |
| Safety invariants (carry over) | contradiction never resolved by the system; omission never a stop; no invented values; machine result never edited; flags advisory; every value has source/locator/text/state; no treatment advice - each as an automated test on the new platform too |
| OCR | per-engine regression on the multimodal benchmark: CER/WER, digit exact-match, drug-name accuracy, locator validity, calibration; **gate:** no regression beyond tolerance vs the recorded baseline |
| ASR | WER, drug-name and number/unit error rates, timestamp error, hallucination on silence; same gate rule |
| NLP / extraction | extraction audit corpus (silent-drop = 0 **on that versioned corpus**; not a universal guarantee), per-field F1, negation recall floor, temporal false-duration = 0, identity false-merge = 0, token-accounting property tests |
| APIs and database | request/response contract tests (incl. 409 fingerprint, 403, 422, problem+json), idempotency tests (double POST, retry), migration forward test on prior schema, constraint tests (composite FK, write-once, append-only triggers), job-queue tests (lease expiry, retry, poison) |
| Frontend workflows | Playwright: upload -> processing -> findings -> workspace -> decision -> second reviewer -> audit; keyboard-only run; axe: zero serious violations; responsive screenshots at 3 widths |
| Authentication and security | login throttle, MFA enrol/verify/replay, **recovery-code tests (single use, hashed storage, regeneration invalidates old codes, rate limiting, constant-time compare, audit and notification, no approval or export from a recovery-only session)**, **account-recovery tests (second-admin approval required, token single-use and expiry, forced re-enrolment, session and code revocation, no account-existence leak)**, session fixation/rotation, idle/absolute timeout, CSRF (cross-origin POST must fail - the measured weakness of the current app), CSP/header assertions, **route-enumeration and IDOR suite**, upload malice suite (polyglots, zip-bombs-as-images, giant audio, malformed PDFs, path-traversal names), rate-limit tests, error-handling leakage tests, audit append-only and chain-tamper tests, startup fail-closed tests |
| End to end | demo case (synthetic) through the full platform yields the same five demo findings (strength change, stop, genuine contradiction, recognition error, unresolved) as the current prototype |
| Performance | worker throughput per engine on benchmark; p95 page latency under a defined load (e.g. 20 concurrent users); queue drain time for a 20-document case; upload of the maximum file size under memory limit |
| Deployment | staging smoke after deploy, backup-restore drill, rollback rehearsal, secrets-missing start-up failure test |

### I.2 Independent scaling
Web is stateless: add processes/VMs behind the load balancer (sessions in the database). Workers scale by **queue depth per kind**: more worker processes per VM, then more VMs; ASR and OCR have separate queues and concurrency limits, so an ASR-heavy day does not stall OCR. The analyze stage is milliseconds and runs wherever convenient. PostgreSQL scales vertically first; add a connection pooler before replicas; the read model is small. Object storage scales without action. Moving a queue to Redis/SQS or a worker pool to GPU nodes are interface-level swaps (`JobQueue`, engine adapter) that need no change to callers, and are triggered only by the conditions in A.6.

---------------------------------------------------------------------------------------------------

## J. Implementation roadmap

Two tracks, because the intelligence is the contribution and must not wait on the platform:
**Track I (intelligence, library work, no Django needed)** and **Track P (platform)**. Track P needs Track I's portable OCR baseline at milestone P-2.

### Track I - intelligence

| Milestone | Implement | Depends on | Deliverables | Acceptance | Required tests | Gates |
|---|---|---|---|---|---|---|
| **I-1 Measure first** | multimodal benchmark builder (render E1 pilot mentions to images and TTS audio with seeded degradations), stage-metric harness (CER/WER, digit accuracy, drug-name accuracy, field F1, calibration, silent-drop), extraction audit corpus (the section 0.2 probes), baseline report for the **current** pipeline (Windows OCR + Whisper small + parser) | none | `benchmark/` tool + corpus manifest (seeded, reproducible), baseline numbers per stage, list of ranked failure modes | numbers reproducible bit-for-bit from a seed; baseline report committed | corpus determinism, metric unit tests with hand-computed cases | no change to frozen modules; synthetic-only claims labelled |
| **I-2 Close silent drops** | token-accounting invariant; fixes for half/fractions, unit-less strengths (flag, never guess), `3/12` `1/52` durations, meal lists, `ago` vs duration, `+` combinations, allergy-clause noise; trigger/terminator tables as versioned data | I-1 corpus | parser v2 (rules + data), updated audit corpus | silent-drop rate = 0 **on the versioned audit corpus** (a corpus-scoped acceptance criterion, not a universal guarantee); all 439 tests unchanged; E3/pair metrics not worse | property tests (token accounting), per-rule positive/negative tests | negation recall floor; false-duration = 0 |
| **I-3 Portable OCR + preprocessing** | `imedrecon-engines` split; Tesseract and RapidOCR/ONNX adapters; canonical page frame + transform provenance; geometric line/column clustering; PDF library benchmark | I-1 | adapters behind existing protocol; benchmark comparison table; engine decision memo | chosen engine meets recorded thresholds (digit exact-match, drug-name accuracy) vs baseline; locators valid in canonical frame | adapter contract tests, locator round-trip tests, malformed-input tests | licence review done; model hashes pinned |
| **I-4 Speech improvements** | audio normalisation, VAD, lexicon-driven hotwords/prompt, model-size comparison, per-engine confidence calibration | I-1 | ASR configuration with stored hash; calibration table | drug-name error rate and hallucination-on-silence improve vs baseline; thresholds calibrated | ASR benchmark regression, hotword-list determinism | calibration stored in manifest |
| **I-5 Temporal extraction** | typed temporal expressions with explicit anchoring; header-date extraction | I-2 | temporal module + corpus | typed-expression F1, anchoring correctness, no false durations | temporal unit/property tests | unanchored never promoted to dated |
| **I-6 DrugLex scale-up** | terminology import + curation tooling, held-out evaluation set, curated misspelling/ASR/OCR alias workflow with provenance | decision K3 | `imr_druglex_v2` (same resolution rules), import script, report | false-merge = 0 on benchmark; coverage on held-out brands reported | alias-collision and ambiguity tests, regression of v1 behaviour | rules of IMR-DrugLex unchanged |
| **I-7 Disagreement signal** | second-pass / second-engine agreement feeding `possible_recognition_error` | I-3 | alternatives on artefacts, flag provenance | flag precision/recall measured on injected errors; no silent choice | disagreement unit tests, end-to-end on benchmark | advisory semantics preserved |
| I-8 Multilingual (later) | Hindi/Telugu/code-switch recognition | I-3, I-4 | | per decision | | |

### Track P - platform

| Milestone | Implement | Depends on | Deliverables | Acceptance | Required tests | Gates |
|---|---|---|---|---|---|---|
| **P-0 Seams** | move finding builder and review rules out of `app/service.py` into framework-free modules with identical behaviour; add semantic key + fingerprint; relocate engine adapters toward `imedrecon-engines`; make current app refuse non-loopback binding; packaging metadata (`pyproject`), pinned requirements, git remote + CI skeleton | none | modules + parity tests; CI running the 439 + 32 tests | findings identical to the prototype on demo and pilot seeds; fingerprint test reproduces the measured supersession | golden parity tests, fingerprint tests | no clinical semantic change |
| **P-1 Security spine** | Django project; accounts, TOTP, sessions, roles; cases, membership, `authorize()`; documents upload pipeline; storage abstraction; append-only audit with chain; CSRF/CSP/headers; throttles; fail-closed settings | P-0 | running skeleton with login, case list, upload | route-enumeration and IDOR suites green; upload malice suite green; CSRF cross-origin POST rejected | full auth/security test set (section I), including account recovery and recovery codes | **no deployment beyond localhost until green** |
| **P-2 Processing** | job queue, worker, restricted sandbox, recognition artefacts, analysis snapshots, per-file status, retry; worker image with chosen OCR (from I-3) | P-1, I-3 (at least baseline OCR) | upload -> recognized -> analysed on the demo | same demo findings from stored artefacts; re-analysis without re-OCR; retry/poison tests | job-queue, idempotency, sandbox tests | sandbox verified (A.7 network policy enforced and tested, limits) |
| **P-3 Shell and case management** | design tokens, components, Dashboard, Cases, Overview, Encounters, Documents, states, accessibility | P-1, P-2 | journey "new case -> analysis ready" | journey passes Playwright; axe clean | UI workflow + a11y tests | |
| **P-4 Reconciliation and Timeline** | tables, filters, matrix, deep links, run history and diff | P-2 | pages + run diff | carry-over/superseded correct across re-runs | integration tests | |
| **P-5 Evidence Workspace, Queue, Decisions** | three-pane workspace with canonical page viewer, audio seek, history rows; decision workflow, second-reviewer approval, review queue, audit views, chain verification | P-4, I-3 (canonical frame) | the complete review journey | five demo cases reviewable end to end; four-eyes enforced; all safety invariants as tests | e2e review flow, state-machine tests, 409 tests | |
| **P-6 Hardening** | rate-limit tuning, external security review/pen-test, backup/restore drill, observability, retention jobs, performance test | P-5 | security report, runbooks | exit gate: section F controls verified; RPO/RTO met in drill | security, performance, restore tests | **gate for any non-localhost exposure** |
| **P-7 Staging then production** | infrastructure as code, staging with synthetic data, production per G.2, alerting | P-6, provider decision | running staging, then production | smoke + rollback rehearsal pass | deployment tests | owner sign-off, banner confirmed |

Critical path: P-0 -> P-1 -> (I-3) -> P-2 -> P-5 -> P-6 -> P-7. Track I runs in parallel from day one; I-1 is the only milestone that blocks decisions on the OCR engine and ASR settings.

---------------------------------------------------------------------------------------------------

## K. Unresolved decisions

| # | Decision | Needed by | Note |
|---|---|---|---|
| K1 | Cloud provider and region (data residency, DPA/BAA) | P-7 (affects P-2 sizing) | topology is provider-neutral |
| K2 | Whether real patient data will be processed, and under which ethics/legal basis | before any real data; before P-7 | synthetic-only until decided |
| K3 | Terminology source for IMR-DrugLex scale-up (RxNorm, dm+d, WHO ATC, national list) and its licence | I-6 | drives jurisdiction and brand coverage |
| K4 | Final OCR engine(s), preprocessing passes and ASR model size | after I-1/I-3/I-4 benchmarks | not opinion |
| K5 | PDF library (Ghostscript AGPL vs permissive alternative) and legal view on a network-service use | I-3 | |
| K6 | Retention periods (data and audit), legal-hold rules, RPO/RTO targets | P-1 (config), P-6 | proposals in D.4 and H |
| K7 | Authorised real-sample access for external-validity evaluation | I-1 (optional) | otherwise all claims remain synthetic |
| K8 | Git hosting and CI provider | P-0 | none exists today |
| K9 | Whether benchmark TTS/render tooling licences are acceptable (dev-only) | I-1 | |
| K10 | Organisation policy on antivirus scanning of uploads | P-1 | sidecar if required |

---------------------------------------------------------------------------------------------------

## Appendix - what must stay unchanged

As in `REDESIGN_PROPOSAL.md` section 9, restated for this blueprint: E1 `schema.py` and validators, `compare.py`, E2 `timeline/*`, E3 `evaluation/*`, `analysis/scorer_fixtures/ref_scorer.py` and the statistics audit, the pilot generator and labeller, the ingestion contract and adapter protocols, IMR-DrugLex resolution rules and data format, `reconcile()` semantics and its advisory flags, and the eight safety invariants. New work **adds** adapters, data files, passes and tests behind those interfaces; where an extension changes parser output (Track I-2/I-5), it is gated by the regression benchmark, keeps token accounting, and leaves the E1 schema and reconciliation semantics untouched.

# IMedRecon platform redesign - proposal for review

Status: **proposal only, nothing implemented.** Author: Claude, for owner review. Basis: inspection of the repository at commit `5214d36` plus the uncommitted review application (`src/imedrecon/app/`, 1,165 lines) and measurements run for this document.

Scope: product/UX, information architecture, system architecture, security, technology choice, phased plan. Out of scope: cloud deployment, any change to clinical logic.

---------------------------------------------------------------------------------------------------

## 0. Summary and decisions requested

**Recommendation in one paragraph.** Build the platform as a **modular monolith in Django (LTS) with PostgreSQL, server-rendered pages enhanced with HTMX, a self-hosted pinned asset set, and a separate worker process for OCR/ASR**, keeping `imedrecon` (E1-E3, ingestion, IMR-DrugLex, timeline, reconciliation) as an untouched, framework-free library behind a thin adapter. Replace the current stdlib server and single page; keep their logic (finding builder, review rules, demo) as the seed of the new `clinical` and `review` modules, protected by the existing 32 app tests as a characterization suite. The security work (authentication, case-level authorization, upload pipeline, append-only audit) is the **first** phase, before any UI polish, because the current app has verified weaknesses (section 1.2) that make it unsafe for anything beyond localhost.

**Two things I found that change the plan** (both verified, not assumed):

1. **A review is not bound to the machine result it reviewed.** Finding ids are content-derived but do not include the values. I re-ran the demo with one extra E3 dictation: the finding `omeprazole - strength (E3)` kept the *same id* while its machine result changed (a third source, `40mg`, appeared). Any earlier "confirmed" review would now silently apply to different evidence. The redesign binds every decision to a **machine-result fingerprint** and re-queues the finding when it changes.
2. **The image OCR engine is Windows-only.** Windows OCR (`Windows.Media.Ocr`, via PowerShell) cannot run in a Linux container (System.Speech is used only to synthesise demo audio). Ghostscript is found via `gs` on any platform and faster-whisper is cross-platform, so the OCR adapter is the one blocking piece. A deployable platform needs a cross-platform OCR adapter. The adapter protocol already makes this a swap, but it is a prerequisite for Phase 2 and needs your decision (section 10).

**Decisions I need from you before implementation** are listed in section 10 (stack confirmation, OCR engine, PDF library licensing, identity provider/MFA, tenancy model, four-eyes policy).

---------------------------------------------------------------------------------------------------

## 1. Current architecture assessment

### 1.1 What exists

```
Browser: one HTML page (289 lines, hand-written DOM helper, 5 tabs, no routing)
   |  JSON over HTTP, localhost only
stdlib ThreadingHTTPServer (server.py, 208 lines): 9 routes, Host-header check
   |
service.py (551 lines): engines + analysis + finding builder (_View) + review store + Case
   |  in-memory Case (one at a time) + files under artifacts/app/<case>/ + audit.jsonl
imedrecon library: ingest -> DrugLex -> E1 record -> E2 timeline -> reconcile      (2,563 + 709 + 545 lines)
```

**Genuinely good and to be kept:** the clinical pipeline and its safety semantics; the evidence model (every value has source, locator, span, state); the finding/evidence view-model; the review rules (no silent resolution, omission is not a stop, status correction limited to defined statuses, machine result preserved); 439 passing tests; deterministic output.

### 1.2 Shortcomings (verified unless marked)

| # | Area | Finding | Evidence |
|---|---|---|---|
| S1 | Security | **No authentication or authorization.** Any local process or page can act as the reviewer. | code |
| S2 | Security | **CSRF is open on localhost.** A cross-origin `text/plain` POST to `/api/review` with `Origin: http://evil.example` returned 200 and wrote an audit entry with reviewer `attacker`. The Host check does not stop this; the JSON body is parsed whatever the Content-Type. | measured |
| S3 | Security | **Reviewer identity is a typed string.** The audit trail attributes decisions to whatever name was typed. | code |
| S4 | Security | **Audit integrity is weak.** `audit.jsonl` is a plain file the app's own account can rewrite; the hash chain can be recomputed end to end by anyone with write access. No external anchor. | code |
| S5 | Security | **Uploads:** type decided by file extension only; whole body read into memory (limit 200 MB per request, no per-user quota); no magic-byte check; PDFs go to Ghostscript and audio to the `av` decoder in the web process, unsandboxed. | code |
| S6 | Security | One process, one user, one case at a time: no case-level isolation exists to be enforced. | code |
| S7 | Safety | **Review not bound to the machine result** (Summary, item 1). | measured |
| S8 | Architecture | `service.py` mixes five concerns (recognition engines, analysis orchestration, finding builder, review/audit, case persistence). State is in memory; the analysis result is not persisted, so a restart loses every finding while the audit log survives, referencing findings that no longer exist. | code |
| S9 | Architecture | Recognition is repeated on every run (Whisper model reloaded per run, 16-60 s for the demo) and its output is not stored, so a lexicon update cannot be re-applied without re-running OCR/ASR. | code |
| S10 | Architecture | Analysis runs in a thread inside the web process; no queue, retry, progress per file, or cancellation. | code |
| S11 | Deployability | Image OCR is Windows-only (section 0); PDF text layer (Ghostscript) and ASR (faster-whisper) are portable. | code |
| U1 | UX | No application shell, breadcrumbs, deep links or browser history (every view is client state; reload loses the selected finding). | code |
| U2 | UX | Findings list has no search, sort, filter by medication/encounter, or pagination; 46 findings for a 3-visit demo already need scrolling. Review Queue concept (what needs me now) does not exist. | code |
| U3 | UX | Clickable `div`s are not keyboard-focusable; no ARIA; colour is the only carrier of group meaning in places; raw JSON is shown in the detail pane. | code |
| U4 | UX | Evidence is a vertical list of cards; conflicting values are not shown side by side; the original document is not shown beside the extraction (only audio/PNG when present; PDFs by link). | code |
| U5 | UX | No empty/error/loading designs beyond a status line; no confirmation dialog; no account/role/session concept. | code |

### 1.3 Consequence

The app is a valid **prototype of the review logic**. It is not a base for deployment: the problems S1-S6 are structural (they come from having no identity, storage or process model), not fixable by adding checks to the current server.

---------------------------------------------------------------------------------------------------

## 2. Proposed system architecture

### 2.1 Diagram

```
                         Internet / hospital network
                                    |
                      TLS reverse proxy (nginx / Caddy)
        TLS, HSTS, request-size + rate limits, static files, protected media (internal redirect)
                                    |
 +----------------------------------------------------------------------------------+
 |  clinixmr (Django project)  --  modular monolith, one deployable, one codebase   |
 |                                                                                  |
 |  web/        templates + HTMX + small JS modules (evidence viewer)  [presentation]|
 |  ----------------------------------------------------------------------------   |
 |  accounts/   users, MFA, sessions, roles                         [authN / authZ] |
 |  cases/      organisations, cases, membership, encounters         [case mgmt]    |
 |  documents/  upload validation, storage, derivatives, retention   [doc storage]  |
 |  processing/ job queue, recognition jobs, analysis runs, status   [orchestration]|
 |  clinical/   ANTI-CORRUPTION ADAPTER to imedrecon + finding builder  [intelligence]
 |  review/     findings, decisions, queue, fingerprints, rules      [workflow]     |
 |  audit/      append-only audit + access log, integrity checks     [audit]        |
 |  dashboard/  read models only                                                    |
 +----------------+------------------------------------+----------------------------+
                  |                                    |
         PostgreSQL (JSONB snapshots,          Document store (encrypted volume;
         append-only audit role)               S3-compatible later) - random keys
                  |
            DB-backed job queue  <------  Worker process(es)  (same repo, own entrypoint)
                                          OCR / PDF / ASR in a restricted OS account:
                                          no network, CPU/RAM/time limits, scratch dir
                                          reads original, writes recognition artifact
 +----------------------------------------------------------------------------------+
 |  imedrecon  (library, UNCHANGED, no web/DB imports):                              |
 |  ingest (contract, adapters, parse, DrugLex, assemble) -> E1 schema -> E2 timeline |
 |  -> reconcile ;  E3 evaluation + reference scorer stay offline research tooling   |
 +----------------------------------------------------------------------------------+
```

### 2.2 Module responsibilities and boundaries

| Module | Owns | May import | Must not |
|---|---|---|---|
| `accounts` | users, password hashes, MFA, sessions, role definitions | - | know about cases |
| `cases` | org, case, membership, encounter; **the single authorization chokepoint** `authorize(user, case, action)` | accounts | be bypassed: every query goes through case-scoped managers |
| `documents` | upload pipeline, validation, storage keys, derivative pages/waveforms, retention | cases | serve a file without `authorize` |
| `processing` | job table, worker loop, recognition artifacts, analysis runs | documents, clinical | run engines in the web process |
| `clinical` | adapter functions `recognize(document) -> RecognizedSource JSON`, `analyze(recognized sources, encounters) -> AnalysisSnapshot`; finding builder (today's `_View`) | **imedrecon only** | contain clinical rules itself |
| `review` | findings (derived), decisions, queue, fingerprint binding, review rules (today's `ReviewStore.add` checks) | cases, clinical | modify a snapshot |
| `audit` | append-only event table, chain, checkpoints, access log | - | be writable except by `append` |
| `dashboard` | counts and lists as read models | all (read) | write |

`imedrecon` stays a pure library: the platform depends on it, never the reverse. `clinical` is the only place that imports it, so a library change breaks one module and its parity tests.

### 2.3 Two structural improvements to the data flow

**(a) Two-stage processing with stored artifacts.**
`Document --recognize (worker, slow, per file, cached by sha256+engine+version)--> RecognizedSource JSON` and `all RecognizedSources of a case --analyze (fast, deterministic, whole case)--> AnalysisRun snapshot`.
Benefits: re-analysis after a lexicon/parser update or after one extra file costs milliseconds, not minutes; reproducibility (a run records inputs hash, lexicon version, code version); retries per file; progress per file. The existing `IngestPipeline.ingest_recognized` is exactly the second stage's entry point, so no library change is needed.

**(b) Snapshots are immutable; reviews bind to fingerprints.**
An `AnalysisRun` stores the E1 record, E2 timeline, reconciliation and ingest report as JSON, never edited. Findings are derived from it by the existing builder (golden-tested for parity). Each finding has:
- a **semantic key** (identity key, encounter, field, kind) that survives re-analysis, and
- a **machine fingerprint** = SHA-256 of its machine result (values, sources, locators, outcome, flags).
A decision stores the fingerprint it reviewed. After re-analysis: same key + same fingerprint -> the decision carries over and is shown as reviewed; same key + different fingerprint -> the decision is shown as **"superseded - evidence changed since review"** and the finding returns to the queue with the previous decision visible. This closes S7.

### 2.4 Data model (core tables)

`organization`, `user`, `membership(user, org, role)`, `case(id uuid, org, label, status, created_by)`, `case_access(case, user, role)`, `encounter(case, label, date, ordinal)`, `document(id uuid, case, encounter, kind, sha256, size, storage_key, original_name, status, uploaded_by)`, `recognition_artifact(document, engine, engine_version, json, status, error)`, `analysis_run(case, number, inputs_hash, lexicon_version, code_version, status, snapshot jsonb)`, `finding(run, key, fingerprint, group, kind, payload jsonb)` (materialised for query speed), `review_decision(case, key, fingerprint, run, user, action, corrected_value, note, previous_value, machine_snapshot jsonb, created_at)`, `audit_event(seq, case, actor, type, payload, prev_hash, hash)`, `access_log(user, case, object, action, time)`, `job(kind, payload, state, attempts, locked_by, ...)`.

### 2.5 What stays a monolith, what may split later

| Component | Now | Split when |
|---|---|---|
| Web, API, auth, cases, review, audit | one Django process group | never needed at expected scale |
| OCR/PDF/ASR | **separate worker process** from day one (same codebase, same image) | a separate service only if (i) GPU nodes are needed for ASR, (ii) independent scaling, or (iii) an isolation requirement (PHI-free sandbox network). The `JobQueue` interface (`enqueue`, `claim`, `complete`) lets the DB queue be replaced by Redis/SQS without touching callers |
| Clinical intelligence | in-process library calls inside the worker (analysis is milliseconds) | not a service candidate |
| Media derivative generation | worker job | with OCR |

No microservices, no message broker, no Kubernetes requirement in this phase.

---------------------------------------------------------------------------------------------------

## 3. Information architecture and navigation

### 3.1 The ten areas, organised

The ten requested areas are kept, but not all as peers: five are **global** (across cases) and five are **inside a case**. The Evidence Workspace is a full-screen *mode*, entered from many places, not a sidebar item.

```
GLOBAL SIDEBAR                               CASE CONTEXT (tabs under the case header)
 1  Dashboard                                 Overview (case details)
 2  Cases  (directory)  ----- opens --------> Encounters   (chronological; their source documents)
 3  Review Queue (all my cases)               Documents    (library: all files, status, upload)
 4  Audit Logs   (role-gated)                 Timeline     (medication x encounter matrix)
 5  Settings     (account + org config)       Reconciliation (all findings, filterable)

Evidence Workspace:  /cases/{case}/findings/{finding}   <- from Review Queue, Reconciliation or a Timeline cell
```

Why this is not redundant:
- **Reconciliation vs Review Queue** are two lenses on the *same* finding objects. Reconciliation = the complete analytical record of one case (agreements included, grouped, filterable). Review Queue = a work list across cases (only open items needing a human; ordered; assignable). Different question, different default filter.
- **Encounters vs Documents** share data but not task. Encounters = "what happened when" (chronological, each expands to its sources, add an encounter). Documents = "what files are in the system and in what state" (type/status filters, upload, failures, retries). One upload dialog serves both; there is no second upload implementation.
- **Case Overview** is the only place for case metadata; Dashboard never duplicates it.
- **Audit Logs**: global view for auditors; the same component embedded read-only as a case "Activity" panel on Overview and in the Evidence Workspace (decision history of that finding). One component.

Breadcrumb pattern: `Cases > DEMO1 > Reconciliation > Finding: omeprazole strength (E3)`. Every page has a stable URL (deep links, back button, shareable between authorised users).

### 3.2 Primary user journeys

1. **Reviewer, daily:** Dashboard ("12 findings need review, 3 contradictions") -> Review Queue -> first item -> Evidence Workspace -> decide -> *next finding* (keyboard `j`/`k`) -> queue empty state.
2. **Coordinator, new case:** Cases -> New case -> add encounter(s) -> upload documents (drag and drop) -> see per-file processing progress -> "Analysis ready, 14 findings" -> hand to reviewers.
3. **Clinician/auditor, reading:** Cases -> case -> Timeline -> click a cell ("amlodipine E2: stopped") -> Evidence Workspace read-only (or editable by role) -> source and provenance.
4. **Auditor:** Audit Logs -> filter by case/reviewer/action/date -> entry -> linked finding at the machine result as it was reviewed -> "chain verified" status.

### 3.3 Roles (full matrix in section 7.2)

Admin, Coordinator, Reviewer, Auditor, Viewer. The sidebar shows only what a role may use; direct URLs are authorised server-side regardless.

---------------------------------------------------------------------------------------------------

## 4. Page layouts and wireframes

### 4.1 Application shell (all pages)

```
+--------------------------------------------------------------------------------------------+
| [=] IMedRecon          Cases > DEMO1 > Reconciliation            [search cases/findings] [bell(2)] [DR Test v] |
+---------------+----------------------------------------------------------------------------+
| Dashboard     |  Page title                                          [primary action]      |
| Cases         |  ------------------------------------------------------------------------  |
| Review Queue 9|  filters / tabs                                                             |
| Audit Logs    |  content (tables, cards)                                                    |
| Settings      |                                                                             |
|               |  empty / loading / error states live here (section 5)                       |
| (collapse <)  |                                                                             |
+---------------+----------------------------------------------------------------------------+
| Research prototype - not for clinical use. Machine output is unverified.   session 28 min  |
+--------------------------------------------------------------------------------------------+
```
Top bar: global search (cases by label; findings by medication), job notifications (processing finished/failed), account menu (role, session expiry, sign out, MFA). Sidebar collapses to icons under 1280 px, becomes a drawer under 768 px. The non-clinical-use banner stays until the product has a clinical-use determination (owner decision).

### 4.2 Dashboard
```
 [Needs review: 12]  [Contradictions: 3]  [Possible recognition errors: 2]  [Unresolved: 7]
 +---- My review workload ----------+  +---- Processing activity (last 7 days) ----+
 | Case DEMO1   9 open   oldest 2d  |  | 14 documents  12 ready  1 running  1 failed|  [View failures]
 | Case A-204   3 open   oldest 5d  |  | bar chart: documents per day               |
 +----------------------------------+  +--------------------------------------------+
 +---- Recent cases ----------------------------------------------------------------+
 | label | encounters | documents | open findings | last activity | status            |
```
Read-only read models. Every number is a link to the filtered list behind it. No chart without an accessible table equivalent.

### 4.3 Cases (directory)
Table: search box, filters (status, my cases, has open contradictions), sortable columns (label, encounters, documents, open findings, last activity), pagination, `New case` button. Row click -> Case Overview. Empty state: "No cases yet - create one or load the demonstration case" (demo is a seeded case, admin-controlled).

### 4.4 Case Overview
Header: case label, status pill, created by/date, membership. Cards: *Pipeline status* (documents by state), *Findings* (counts by group, links), *Activity* (last 10 audit events), *Next step* (a single prompt: "3 documents failed - retry" or "9 findings need review").

### 4.5 Encounters and Documents
Encounters: vertical chronological list; each encounter card = date, label, its documents (type icon, name, state, recognized-lines count), `Add documents`. Documents: data table (name, type, encounter, size, state, uploaded by, date), filters, row actions (open in workspace viewer, retry recognition, download original [permissioned, audited]). Upload dialog: drag and drop, client-side pre-check of type and size (server decides), per-file progress and result, never blocks other files.

### 4.6 Medication Timeline
```
              | E1 2025-01-06  | E2 2025-04-07   | E3 2025-07-14        |
 metformin    | started 500mg  | changed 1000mg  | -- history only: unknown ! |
 amlodipine   | started 5mg    | stopped         | -- history only: historical|
 omeprazole   | status ?   !   | active 20mg     | active  strength: 40|20 (!)|
 aspirin      |      -         | started  150|75 (X) |   no evidence          |
```
Matrix: rows = medications (lineages), columns = encounters. Cell = standing pill + key values; badges for open findings (!, X). Blank cell text is **"no evidence"** with a tooltip "not a stop". Click cell -> side panel (sources, findings) -> "Open in workspace". Transition arrows between columns carry the E2 transition kind. Filters: medication search, only-with-findings.

### 4.7 Reconciliation (case)
Filter chips with counts (Agreements, Contradictions, Possible recognition errors, Temporal changes, Unresolved, Missing) + medication/encounter/field filters + search + "show routine omissions". Table: group icon+text pill, medication, field, encounter, machine summary, review state (machine / confirmed / corrected / rejected / superseded), evidence quality. Row -> Evidence Workspace. Agreements collapsed by default.

### 4.8 Review Queue (cross-case)
Table sorted by **attention order** (explainable, deterministic, not a clinical risk score): group weight (contradiction > flagged recognition error > unresolved status/omission > unevidenced difference > unresolved identity > consequential missing) then medication currently active, then age in queue. The "why this is here" reason is a column. Filters: case, group, assigned to me / unassigned, age. Actions: open, assign, defer-with-reason. **No bulk confirm and no bulk resolve** (a contradiction needs an explicit per-finding value and reason).

### 4.9 Evidence Workspace (central screen)

```
+--------------------------------------------------------------------------------------------+
| Cases > DEMO1 > Reconciliation > omeprazole strength (E3)            < prev  3 of 9  next >   |
| [Possible recognition error]  [MACHINE - not reviewed]   key F-0xA3  run #4                    |
+--------------------------+-------------------------------------------+---------------------+
| 1 FINDING & CONTEXT      | 2 SOURCE VIEWER                           | 3 DECISION          |
|                          |  [e3_scanned_prescription.pdf p1] [dictation] [history]            |
| Omeprazole - strength    |  +-----------------------------------+    | Compare values:     |
| Encounter E3, 2025-07-14 |  |  page image of the original        |    | +-----+ +-----+     |
| Status: active (machine) |  |  with the evidence box highlighted |    | |40 mg| |20 mg| x2  |
|                          |  |  "Cap. Omeprazole [40 mg] OD..."   |    | |PDF  | |audio|     |
| Values side by side      |  +-----------------------------------+    | |p1   | |2-3s |     |
| +---------+ +----------+ |  Recognized text (editable? no):           | |degr.| |degr.|     |
| | 40 mg   | | 20 mg    | |  "Cap. Omeprazole [40 mg] OD before food"  | +-----+ +-----+     |
| | PDF p1  | | audio    | |  location: page 1 box x=324 y=250 w=70     | (+ history 20 mg)   |
| | degraded| | 2.0-2.8s | |  quality: degraded, no confidence reported | ! Possible OCR/ASR  |
| +---------+ +----------+ |                                            |   slip: 40 vs 20.   |
| + history 20 mg (clear)  |  audio:  |>  ---o-------  2.0s-2.8s        |   Both values kept. |
|                          |  words: Omeprazole [twenty milligram] once |   Nothing chosen.   |
| Encounter strip:         |         daily  (click a word to seek)      |                     |
| E1 -- E2 -- [E3]         |                                            | ( ) Confirm finding |
|  20mg  20mg  40|20       |                                            | ( ) Enter correction|
|                          |                                            |     value [______]  |
| > Details (flags, raw)   |                                            | ( ) Reject finding  |
|                          |                                            | ( ) Defer / escalate|
|                          |                                            | reason [__________] |
| Previous decisions       |                                            | [ Submit decision ] |
| (none)                   |                                            | j/k next  e confirm |
+--------------------------+-------------------------------------------+---------------------+
```

Design rules for the workspace:
- **Three panes, progressive disclosure.** Left: what the machine found and where it sits in time. Centre: the original material. Right: the decision. Raw JSON, flags, per-token confidence are behind one *Details* drawer.
- **Original beside extraction.** Documents are shown as **page images rendered by the worker** in the same coordinate frame as the stored locators (so the highlight box is exact for PDFs too, which the current app cannot do). Audio shows the waveform and the transcript with word timings; clicking a value card seeks and highlights. History records show the table with the cell highlighted.
- **Conflicting values side by side as equal-weight cards**, none pre-selected, ordered neutrally (by source order, not by "likelihood"). Selecting a card only moves the viewer to its source. A value is chosen only through "Enter correction", with value and reason.
- **Recognition-error warning** is an amber callout with the plain reason ("one-character difference in degraded evidence"), always paired with "the disagreement is unchanged; nothing was chosen".
- **Omission findings** show a fixed notice: "Absence from a source is not evidence the medication was stopped." The correction field for these is a status dropdown (defined statuses only), reason mandatory.
- **Machine vs human is structural, not decorative:** machine blocks have a grey rule and a `MACHINE` pill; reviewer blocks have a purple rule, the reviewer's name, role and time, and the pill `HUMAN: corrected`. A corrected finding shows both, side by side, always.
- **Confirmation dialog** on Submit restates the consequence in one sentence ("Record that the 40 mg / 20 mg disagreement stays unresolved and you confirm the finding is accurate") with the reason; an optional four-eyes policy (setting) requires a second reviewer for corrections that resolve contradictions.
- **Superseded state:** if the machine result changed since a prior decision, a banner shows the old and new machine results and the old decision; the finding is open again.
- Review queue ergonomics: `j`/`k` next/previous, `e` confirm, `c` correct, `r` reject, `?` shortcuts; focus returns predictably after submit; unsaved note is protected.

### 4.10 Audit Logs
Two tabs: *Review decisions* (time, reviewer, role, case, finding, action, previous value, corrected value, machine fingerprint) and *Access & security events* (logins, failed logins, document downloads, role changes, exports). Filters by case/user/action/date; export (itself audited). Header shows **integrity status**: chain verified through checkpoint N at time T, or a failure with the first broken entry. Read-only for everyone including admins.

### 4.11 Settings
*Account* (profile, password, MFA devices, active sessions with revoke). *Organisation* (admin: users and roles, case access, four-eyes policy, session lifetime, retention periods, allowed upload types/limits, lexicon version in use, engines in use). Danger-zone actions need re-authentication and are audited.

---------------------------------------------------------------------------------------------------

## 5. Design system

- **Tokens, not ad-hoc CSS:** colour, spacing (4 px scale), radius, elevation, type scale defined once as CSS custom properties; dark theme deferred.
- **Typography:** one self-hosted variable sans (e.g. Inter) plus a monospace for recognised text and values (so digits and `O`/`0` are unambiguous). No external fonts or CDNs (privacy, CSP).
- **Palette (restrained):** neutral slate surfaces; one clinical blue for primary actions and focus; semantic categories with fixed meaning and **icon + text, never colour alone**: agreement = green check, contradiction = red, possible recognition error = amber, temporal change = blue, unresolved = violet, missing = grey. Machine = grey, human-reviewed = purple. All text/background pairs meet WCAG AA (4.5:1), focus rings meet 3:1.
- **Components (one implementation each):** Button, StatusPill, DataTable (sort, filter bar, search, pagination, row focus, empty/loading/error rows), FilterBar, FormField with inline validation, ConfirmDialog (with required reason), Drawer, Tabs, Breadcrumbs, Toast, Skeleton, EmptyState, ErrorState, EvidenceCard, ValueComparison, SourceViewer (document / audio / history), ProvenanceList.
- **States:** every list and detail has loading skeleton, empty state with next action, and error state with correlation id and retry; processing shows per-file stages (queued, recognizing, analysing, ready, failed with reason) and updates by polling (server-sent events later).
- **Accessibility:** semantic HTML first; all interactive elements are real buttons/links; keyboard-complete workspace; ARIA only where semantics are missing; audio has transcript and controls; images have text equivalents (the recognised text); `prefers-reduced-motion` honoured; target WCAG 2.2 AA.
- **Responsive:** >=1280 px three panes; 768-1279 two panes with the decision panel as a docked drawer; <768 stacked, review enabled, tables reflow to cards.

---------------------------------------------------------------------------------------------------

## 6. Technology evaluation and recommendation

### 6.1 Options

| Option | Summary |
|---|---|
| A. Keep stdlib server + single page | what exists |
| B. FastAPI + Jinja/HTMX + SQLAlchemy/Alembic + own auth/session/CSRF | API-first Python stack, assemble the rest |
| C. **Django (LTS) + PostgreSQL + HTMX** | batteries-included, server-rendered, modular apps |
| D. FastAPI + React/TypeScript SPA | decoupled API and SPA |

### 6.2 Scoring against your criteria (my judgement; weights reflect "internet-facing clinical tool, small team")

| Criterion (weight) | A | B | **C** | D |
|---|---|---|---|---|
| Security out of the box: sessions, CSRF, auth, permissions, password hashing, escaping (25) | 1 | 3 | **5** | 3 |
| Development speed for this scope (20) | 2 | 3 | **5** | 2 |
| Maintainability of 10 areas / many forms and tables (15) | 1 | 3 | **4** | 3 |
| Fit with existing Python codebase, no heavy front-end toolchain (15) | 5 | 4 | **4** | 2 |
| Long-term extensibility (API, integrations, FHIR later) (15) | 1 | 5 | **3** | 5 |
| Deployment simplicity (10) | 4 | 4 | **4** | 3 |
| **Weighted (out of 5)** | 2.1 | 3.6 | **4.3** | 3.0 |

### 6.3 Reasoning and trade-offs

- **Why not stay on A:** every security feature required in section 7 (sessions, CSRF, multipart streaming, rate limiting, auth, permission checks, templating with escaping) would be hand-written. In a healthcare product the biggest risk is custom security code; the stdlib server is the right tool for a localhost prototype and the wrong base for exposure.
- **Why C over B:** for this product most of the risk sits in authentication, authorization, forms, migrations and audit - exactly what Django ships and has the longest security track record for. FastAPI would make us assemble and keep consistent: a session layer, CSRF protection, a password hasher policy, RBAC, an ORM plus migration tool, form handling and an admin/ops surface - each a place to get something subtly wrong.
- **Why not D:** a SPA adds a second language and toolchain (npm, bundler, supply-chain surface, token handling, CORS) for a product whose heaviest interactive element is one viewer. Server-rendered HTML with HTMX gives partial updates with far less code and lets Django's auto-escaping and CSRF cover XSS/CSRF by default. The Evidence Workspace's viewer is a small, isolated JavaScript module (audio seeking, highlight overlay), not a framework.
- **What C costs:** (i) Django's ORM is not needed by `imedrecon`, so JSON snapshots live in JSONB and only platform entities use models (fine, intended); (ii) extensibility to a public API is lower than FastAPI - mitigated by an internal service layer that views call, so a REST/FHIR surface (Django REST framework or a small ASGI sub-app) can be added without moving logic; (iii) Django's `FileResponse` does not do HTTP Range natively, so protected audio needs a small view in development and the reverse proxy's internal redirect in production; (iv) the default admin site must stay disabled or internal-only because it would expose PHI outside our authorization model.
- **Deliberately not adding:** Celery/Redis (a DB-backed queue with `SELECT ... FOR UPDATE SKIP LOCKED` is enough at this scale), an SPA framework, a CSS framework requiring a build, microservices, Kubernetes, an external identity provider *as a hard dependency* (OIDC is an option, section 7.1).
- **What would change my recommendation:** a requirement for a public integration API or partner-built clients from day one, or an existing front-end team -> choose D (or B + HTMX). A requirement for async-heavy streaming features -> B. I recommend C for this product as scoped, with moderate confidence in the ranking C > B (the scores are judgement, not measurement).
- **Note on this machine:** `fastapi`, `starlette`, `uvicorn`, `pydantic`, `Jinja2` happen to be installed in the global interpreter (from another project). That is not a reason to choose them and they are not declared dependencies of this repo; Django and psycopg are not installed and would be added through a pinned, hash-locked requirements file you approve.

### 6.4 New dependencies the plan would introduce (all pinned, hash-locked, audited with `pip-audit` in CI)

Runtime: Django (LTS line), psycopg (PostgreSQL driver), gunicorn (WSGI server), HTMX (single vendored JS file, self-hosted). Optional/decision-dependent: an MFA library (or OIDC), a PDF rendering library for page images (see section 10), an OCR engine, `clamd` client if antivirus scanning is required. Hashing uses Django's built-in scrypt/PBKDF2 hashers (argon2 optional). No dependency is needed for rate limiting at the proxy; an in-app counter table covers login throttling.

---------------------------------------------------------------------------------------------------

## 7. Security architecture and threat considerations

Principle: **the localhost app never becomes reachable from a network until the Phase 1 controls below pass their tests.** Interim safeguard to add now (tiny, reversible): make `python -m imedrecon.app` refuse to bind to any non-loopback address, and say so in its output. The current server already binds `127.0.0.1` only; this makes it fail closed.

### 7.1 Authentication and sessions
- Local accounts: passwords hashed with scrypt/argon2id via the framework's hasher; NIST 800-63B-style policy (length over composition, breached-password check optional), lockout with exponential back-off and generic error messages, admin-assisted recovery in v1 (no self-service email reset until a mail channel is secured).
- **MFA (TOTP) mandatory for Reviewer, Coordinator, Admin and Auditor** before internet exposure; OIDC single sign-on supported as the preferred alternative when an organisation has an IdP (decision, section 10). Reviewer identity always comes from the session, never from a typed field (closes S3).
- Server-side sessions in the database: random 256-bit id, `HttpOnly; Secure; SameSite=Lax` cookie (Strict for the review POSTs), rotation on login and privilege change, idle timeout 30 min, absolute 12 h, explicit logout and "sign out other sessions", re-authentication for sensitive actions (role change, export, deletion).

### 7.2 Authorization (RBAC) and case-level isolation

| Capability | Admin | Coordinator | Reviewer | Auditor | Viewer |
|---|---|---|---|---|---|
| Manage users, roles, org settings | yes | - | - | - | - |
| Create case, add encounters, upload | - | yes | - | - | - |
| View case, timeline, findings, evidence | assigned only* | assigned | assigned | assigned (read) | assigned (read) |
| Download original document | - | assigned | assigned | - | - |
| Record review decisions | - | - | assigned | - | - |
| View audit logs | org-level, read-only | case activity | own + finding history | all (read-only) | - |
| Export | - | assigned | - | audit only | - |
\*Admin administers the platform but does not get case data by default (separation of duties); access is granted as an explicit, audited case membership.

- **Case-level isolation:** every query goes through case-scoped managers that require the acting user and filter by `case_access`; **one** function `authorize(user, case, action)` is the only place permissions are decided; object ids are UUIDs but never relied on for secrecy. A route-enumeration test fails the build if any route that touches case data does not call the chokepoint; a cross-tenant IDOR test suite runs for every endpoint and media URL. Defence in depth to evaluate in Phase 6: PostgreSQL row-level security keyed on the session user.

### 7.3 Secure uploads and processing
Pipeline (each step logs to the audit/access log):
1. Stream to a temp file with a hard size cap per type (never buffer in memory), per-user and per-case quotas, per-request limits at the proxy.
2. Validate by **magic bytes** against an allow-list (PNG, JPEG, PDF, WAV, MP3, M4A/MP4 audio, FLAC, OGG, CSV, JSON); the extension and client Content-Type are advisory only; reject mismatches and polyglots.
3. Compute SHA-256; store under a random key outside the web root; the original filename is metadata only and never forms a path (closes path traversal by construction).
4. Structural checks: PDFs - reject encrypted, JavaScript/launch actions and embedded files; images - pixel cap against decompression bombs; audio - duration cap; CSV/JSON - size, row and depth caps, strict parsing.
5. Optional antivirus scan hook.
6. Decoding happens **only in the worker**, in a restricted OS account with no network, cgroup/ulimit CPU, memory and wall-clock limits, a private scratch directory, and a seccomp/AppArmor profile when available. Ghostscript runs with `-dSAFER` (default in current versions). Output is data (recognition artifact, derivative page images), never executed.
7. Originals are immutable; derivatives are regenerable.

### 7.4 Protection of sensitive clinical information
- TLS 1.2+ end to end to the proxy, HSTS, modern ciphers; internal traffic on a private network.
- Encryption at rest: encrypted database and storage volumes at minimum; optional application-level envelope encryption for documents (per-document data key wrapped by a master key held outside the database) and for any direct identifiers.
- **Data minimisation and pseudonymisation:** a case is addressed by a label; direct identifiers (name, MRN, DOB) are optional, separately stored, field-encrypted, and never in URLs, logs or the audit payload.
- `Cache-Control: no-store` on PHI responses; no PHI in logs (structured logs carry ids and event types only; payload logging is a build-time-disabled feature); error pages show a correlation id only.
- Retention and deletion policy per organisation, executed as audited jobs; backups encrypted, restore-tested, covered by the same retention rules.
- Development and demos use synthetic data only; the demo case is clearly labelled and disabled by default in production.
- No claim of regulatory compliance is made by this design; HIPAA/GDPR/medical-device applicability, a DPIA and a clinical-safety case are owner/legal work that this architecture is meant to support.

### 7.5 Secrets and configuration
Secrets only from the environment or a secret manager, never the repository or images; separate configs per environment; `DEBUG` off and checked at start-up; fail-closed start-up checks (secure cookies on, allowed hosts set, database role is non-superuser, admin site off, storage path permissions); dependency pinning with hashes, `pip-audit` and SBOM in CI; minimal container image running as non-root with a read-only root filesystem.

### 7.6 Audit integrity
- Two streams: **decision audit** (every review action, finding state change, supersession) and **access log** (view of case/document, download, login, failed login, export, role change).
- Append-only table: the application's database role has `INSERT` and `SELECT` only on `audit_event`; no `UPDATE`/`DELETE`; triggers reject them for all roles except a break-glass role that itself logs.
- Hash chain per case and a global chain; **periodic signed checkpoints** (chain head HMAC-signed with a key held outside the application database) written to separate write-once storage; a verification command and the UI integrity banner recompute and compare against the checkpoints. This closes S4: rewriting history now requires the database, the checkpoint store and the signing key.
- Each decision stores reviewer id and role from the session, UTC time from the server, previous value, corrected value, reason, the **machine result snapshot and fingerprint**, and the analysis run id.

### 7.7 Web-layer protections
CSRF tokens on every state-changing request plus `Origin`/`Referer` verification and `SameSite` cookies (closes S2); strict `Content-Type` handling; CSP without `unsafe-inline` (scripts and styles from self-hosted files, nonces where needed), `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `Permissions-Policy`; auto-escaped templates, **no `innerHTML` with data** (the viewer builds DOM with `textContent`); parameterised queries only (ORM); no user-controlled filesystem paths; no outbound requests from the web tier (no SSRF surface); strict input validation (forms with explicit field types, allow-lists for enumerations such as status); per-endpoint size limits; **rate limits** at the proxy (global, login, upload) and in-app (login attempts, review posts per user); generic error responses with a correlation id and server-side detail only.

### 7.8 Threat considerations

| Threat | Today | Mitigation in design | Residual risk |
|---|---|---|---|
| Cross-site request forging a review | open (measured) | CSRF token + Origin check + SameSite | low |
| Unauthorised access to another case's data (IDOR) | n/a (single case) | single authorization chokepoint, scoped managers, route-enumeration and IDOR tests, UUIDs, optional RLS | low-medium; depends on test discipline |
| Malicious upload (malformed PDF/image/audio) exploiting a decoder | possible in web process | magic-byte allow-list, size/structure caps, decoding in a sandboxed worker, no network from worker, patched engines | medium (native decoders); accepted with sandbox and update policy |
| Decompression/resource exhaustion (DoS) | whole upload in memory | streaming caps, quotas, pixel/duration caps, job time limits, rate limits | low-medium |
| Stolen or guessed credentials | n/a | MFA, lockout, scrypt/argon2, session rotation, short idle timeout | low with MFA |
| Insider altering history | file rewritable | append-only DB role, chained and signed checkpoints, access log | low-medium (DBA + key holder collusion) |
| Review applied to changed evidence | open (measured) | fingerprint binding, supersession state | low |
| Data leakage via logs/errors/URLs | prints exceptions to client | no PHI in logs/URLs, correlation-id errors, no-store | low |
| XSS in recognised text (attacker-controlled document text) | text set via `textContent` (good) | auto-escaping, CSP, no `innerHTML` | low |
| Supply-chain compromise | few deps | pinned and hashed, pip-audit, vendored JS, SBOM | medium (inherent) |
| Misuse as clinical decision support | banner | non-clinical-use banner, no recommendation features, review is evidence-only | policy risk, owner decision |

### 7.9 Gate for any non-localhost exposure
Not before: auth+MFA, authorization chokepoint with isolation tests, upload pipeline with worker sandbox, CSRF/CSP/headers, append-only audit with checkpoints, rate limits, secure config checks, dependency audit, backup/restore test, and an external security review. This list becomes the Phase 6 exit criteria.

---------------------------------------------------------------------------------------------------

## 8. Incremental implementation plan

Order is by **risk retired first**, then by user value. Each phase ends with a demonstrable slice and its own tests. Sizes are relative (S = days, M = 1-2 weeks, L = 3+ weeks for one developer), not commitments.

| Phase | Content | Exit criteria | Size |
|---|---|---|---|
| **0. Seams and safety net** | Extract finding builder and review rules from `app/service.py` into a framework-free `clinical.findings` and `review.rules` module with identical behaviour; add fingerprint and semantic key; add golden parity tests (demo, pilot seeds) comparing old and new findings; make the current app fail closed on non-loopback bind. | parity tests green; 439 tests unchanged; fingerprint test reproduces the measured supersession case | S |
| **1. Security spine** | Django project; accounts, sessions, MFA, roles; organisations, cases, membership, `authorize()` chokepoint; case-scoped managers; document upload pipeline (validation, streaming, storage); append-only audit with chain; CSRF/CSP/headers; rate limits; settings checks. No clinical UI yet beyond case list and upload. | IDOR and route-enumeration tests, upload malicious-file tests, CSRF test, audit append-only test all green | L |
| **2. Processing** | Job queue and worker process; recognition artifacts cached by hash+engine; analysis runs as immutable snapshots; per-file status; retry/cancel; cross-platform OCR adapter (decision); derivative page renders and word-timed transcripts for the viewer. | Same demo findings from stored artifacts; re-analysis without re-OCR; worker sandbox test | L |
| **3. Shell and case management** | App shell, design tokens and components, Dashboard, Cases directory, Case Overview, Encounters, Documents, empty/loading/error states, accessibility pass on these. | Journey 2 (new case to analysis ready) end to end; axe/keyboard checks | M |
| **4. Reconciliation and Timeline** | Case-level Reconciliation table with filters, Timeline matrix, deep links, finding identity across re-analysis. | Findings carry over or are marked superseded correctly across re-runs | M |
| **5. Evidence Workspace, Review Queue, Audit Logs** | Three-pane workspace, side-by-side values, viewer (page image, audio, history), decision panel with confirmation and optional four-eyes, review queue with attention order, audit log views and integrity verification. | Journeys 1, 3 and 4; the five demo cases (strength change, stop, genuine contradiction, recognition error, unresolved) reviewable end to end; safeguards preserved by tests | L |
| **6. Hardening** | Rate-limit tuning, security review and threat-model update, penetration test, dependency audit, backup/restore, observability (metrics, structured logs without PHI), WCAG audit, load test, retention jobs. | Gate in 7.9 satisfied | M |
| 7. Deployment (out of scope here) | Environments, infrastructure as code, monitoring, DR. | - | - |

Thin vertical slice first: after Phase 2 a hidden developer page lists findings from stored artifacts, so Phase 5's value is tested early with real reviewers before the shell is polished.

---------------------------------------------------------------------------------------------------

## 9. Existing modules and interfaces that must remain unchanged

**Code (no edits; only called):**
- `imedrecon/schema.py` (E1 typed model, validators, `to_jsonable`), `imedrecon/compare.py`, `imedrecon/pilot/*` (generator, labels), `imedrecon/timeline/*` (E2 `build_timeline`, model), `imedrecon/evaluation/*` (E3), `analysis/scorer_fixtures/ref_scorer.py` and the statistics audit scripts - none are touched by the platform.
- `imedrecon/ingest/*`: `contract` (`RecognizedSource`, `TextUnit`, `Token`, locator rules), adapter protocols (`DocumentReader.read(path, source_id)`, `SpeechTranscriber.transcribe(path, source_id)`), `IngestPipeline.ingest_recognized`, `parse`, `assemble`, `to_schema`, `druglex` (`DrugLex.load/lookup/knows`, data file `imr_druglex_v1.json`).
- `imedrecon/reconcile/*`: `reconcile(record, timeline)`, model, outcomes, flags (`possible_recognition_error`, `possible_identity_link`), routine-missing rule.
- `imedrecon/app/*` current behaviour: kept running during migration; its tests become the characterization suite for `clinical.findings` and `review.rules`.

**New code may only add:** a worker adapter around the existing `DocumentReader`/`SpeechTranscriber` protocols (a new OCR engine is a new adapter, not a library change), and the `clinical` adapter functions.

**Safety semantics that become tested invariants of the platform** (each already has a test today; they migrate, they are not redesigned):
1. A contradiction is never resolved by the system; confirm does not resolve; a human value requires an explicit correction with reason, and the machine values stay displayed.
2. An omission or silent encounter is never turned into a stop; human status entry only through noted correction, limited to defined statuses.
3. No missing value is invented; fields not stated stay empty; unreadable text becomes an unresolved item.
4. The machine result is never edited; reviews are separate records; the original machine snapshot is stored with every decision.
5. `possible_recognition_error` and `possible_identity_link` are advisory: they never change outcome, values or relation, and review does not remove them.
6. Every displayed value has source, locator, recognised text, evidence state.
7. No function suggests or prescribes treatment.
8. New: a decision applies only to the machine result it reviewed (fingerprint binding).

---------------------------------------------------------------------------------------------------

## 10. Decisions requested from the owner

1. **Stack:** approve Django (LTS) + PostgreSQL + HTMX modular monolith, or choose B/D (section 6). This gates Phase 1.
2. **OCR engine for deployment:** Windows OCR cannot ship in a Linux deployment. Options to evaluate on your own data: Tesseract (Apache-2.0, printed text, no handwriting), docTR/PaddleOCR-class models (heavier, better layouts, GPU optional), or a managed OCR service (PHI leaves the boundary - needs a legal decision). Handwriting is unsupported today and stays out of scope unless you prioritise it.
3. **PDF/image libraries and licences:** Ghostscript is AGPL; PyMuPDF is AGPL; pypdfium2 and poppler-based options differ. Running Ghostscript as a separate process is generally treated differently from linking, but this needs legal confirmation for a network service. I suggest evaluating pypdfium2 (permissive) for text layer, character boxes and page rendering.
4. **Identity:** local accounts with TOTP, or OIDC/SAML with your organisation's IdP (preferred if available).
5. **Tenancy:** single organisation per deployment, or multi-organisation from the start (affects isolation tests and RLS).
6. **Four-eyes policy:** require a second reviewer to accept a correction that resolves a contradiction? (Recommended, configurable.)
7. **Clinical-use status:** the "research prototype, not for clinical use" banner stays until a clinical-safety and regulatory determination exists; confirm.
8. **Retention and deletion periods** for documents, derivatives and audit data (audit retention normally exceeds data retention).
9. **Scope of the demonstration case** in production builds (default: disabled).

Nothing beyond this document has been implemented. On approval I would start with Phase 0 (seams and safety net) because it is small, reversible, and fixes the one safety defect (review/evidence binding) independently of the stack decision.

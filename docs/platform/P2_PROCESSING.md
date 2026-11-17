# Document processing workflow (first end-to-end slice)

Status: **works on localhost; partly isolated (see P3_SECURITY.md); not deployment-ready.** Synthetic or de-identified data only.

## What happens

1. A coordinator uploads a file to a case and picks (or creates) the **encounter** it belongs to. The web process validates and stores the file privately (see `P1_SETUP.md`), creates a `Job` (`recognise`) and sets the document to **queued**. It decodes nothing.
2. A **separate worker process** (`python manage.py process_jobs`) claims the job, verifies the stored file against its SHA-256, copies it to a private scratch directory with a safe extension taken from the *detected* type, and reads it with the existing readers:
   * PNG / JPEG: Windows OCR; PDF: Ghostscript text layer, with the OCR fallback the reader already has; CSV / JSON history: the existing history reader; audio: faster-whisper.
3. The reading is stored as an immutable **`RecognitionArtifact`** (text units, token spans, locators, confidences, engine and version). The document becomes **recognised**.
4. The worker queues an **`analyse`** job for the case. It loads the stored artefacts (not the files), and calls the existing `IngestPipeline.ingest_recognized` -> timeline -> `reconcile` and the application's finding builder (IMR-DrugLex, event generation, E2 timeline and reconciliation are the unchanged `imedrecon` modules). The result is an immutable **`AnalysisRun`** (versions, engines per document, events, timeline, excluded documents, inputs hash) with its **`Finding`** rows (semantic key, fingerprint, group, evidence).
5. The case pages show the document statuses, the latest run, the findings grouped as in the review prototype, and for each finding its values, uncertainty and every supporting evidence item (document, encounter, page box / audio span / history cell, recognised text with the evidence marked, evidence state, confidence or "none reported by the reader", flags, reader and version) plus run provenance.

Same inputs give the same run (inputs hash), so repeating a job creates nothing. New or changed inputs create run N+1 and leave run N untouched.

## Orchestration (several files, failures, retries, crashes)

**Settled before analysed.** Every file read (or not read) queues an analysis, but an analysis only runs when no file of the case is queued or being read; otherwise the job ends as `deferred` and creates nothing. The last file to finish queues the analysis that runs, so uploading several files together gives one run that includes all of them, not a series of partial ones. A partly failed case is still analysed once everything has settled, and the run says so.

**Runs name their inputs.** Each run stores the exact input documents (name, encounter, type, SHA-256, reader and version, number of text units), the documents that were not used with their state, whether every file of the case was read (`complete`), and how many files the case had. The findings page shows these, a notice while files are still being read, files that are not in the shown run yet, and the list of earlier runs (kept unchanged).

**Processing status** (`/cases/<id>/processing/`, all members): counts of queued / processing / completed / failed files, each file with its status, attempts, last job and outcome and whether it is in the latest run, the state of the last analysis job, and a page that refreshes itself while work is pending (a `meta refresh`, no script). A file counts as *Processing* from the moment a worker claims it.

**Retry** (coordinators, POST, CSRF): per file or for all retryable files, and "Analyse what has been read". Retryable: reader not installed (`engine_unavailable`), reader failure, internal error, worker lost. Refused with an explanation: unsupported type, altered or missing stored file (upload again), a file that is already queued, running or read. A retry creates one new job that points at the failed one (`retry_of`; history is never deleted); a partial unique index allows one active reading job per file, so a double click or two coordinators cannot queue it twice. Re-reading a file that already has an artefact is skipped, and an analysis of unchanged inputs is `run_exists`.

**Crashes and repeats.** A job belongs to one worker for one attempt (`locked_by` + `attempts`). Everything a job writes (artefact, document state, outcome, run and findings, audit event) is written in one transaction that first checks the worker still holds that claim, so:
* a worker that is slow or presumed dead (lease over, job requeued) cannot change a document, store an artefact or overwrite the outcome of the newer claim, whether it finishes before or after the newer one;
* running the same claimed job twice, or a duplicate queued job for a file that is already read, changes nothing and reads nothing;
* a crash after the artefact was stored resumes as `already_recognised` without reading again and without replacing the artefact;
* a crash while writing a run leaves no run and no findings (one transaction); the readings survive and the analysis can be queued again;
* an abandoned job is requeued, and after three attempts it fails visibly (`worker_lost`) and the file can be retried;
* run numbers are allocated under a lock on the case row and the (case, inputs) uniqueness backs it, so two workers cannot create two runs for the same inputs.

Tests: `clinixmr/tests/test_orchestration.py` (29 tests) and `clinixmr/tests/test_races.py` (8 tests). PostgreSQL-only tests that have not run: concurrent claims, parallel workers over nine files, a reclaim blocked by a settling worker, partial index definitions.

### The settled-check race, and what closes it

Facts the design relies on (each has a test that fails when the fix is removed; see `test_races.py`):

1. **Lock order.** Every decision about a case takes the case row lock first (`jobs.lock_case`), then job rows: a file settling, an analysis deciding "settled?" or writing a run, a lease reclaim. One order means no deadlock between them.
2. **A file never finishes without an analysis being queued.** The result (artefact, document state, job outcome) and the queueing of the analysis are one transaction. A crash at any point rolls the whole result back, the lease expires and the file is read again; there is no state "read, but nothing will analyse it".
3. **An analysis that defers is never the last word.** "Is the case settled?" and the `deferred` outcome are decided under the case lock, and a file that finishes afterwards inserts its analysis after that decision, even if an analysis existed before (only a *queued* analysis absorbs a new request).
4. **A stale result is never written.** After computing, the analysis re-gathers the inputs under the case lock; if a file was read meanwhile (the inputs hash differs) it ends as `inputs_changed`, writes nothing and makes sure an analysis is queued. An older analysis therefore cannot become the latest run after a newer one. A file that is only queued (not yet read) does not change the inputs and is picked up by its own analysis later.
5. **A file that is lost still counts.** When a reading job exhausts its attempts the document becomes `failed` / `worker_lost` and an analysis is queued, so a deferral caused by that file does not leave the case without a run.
6. **No poison from requeueing.** Only one analysis may be queued per case. An abandoned analysis whose case already has a queued one is closed as `superseded` instead of being requeued (requeueing it broke the index and made `claim_next` raise for every worker; found by the seeded simulation).
7. **One run per input set.** (case, inputs hash) and (case, number) are unique, numbering happens under the case lock, and the commit re-checks existence.

Invariant tested after every step of a seeded simulation (14 seeds, 3 workers, uploads, claims, crashes, reclaims): no read file is missing from the latest run while nothing is queued or running; at the end the latest run holds exactly the read files, run numbers are consecutive, no two runs share inputs, and every read file has exactly one artefact.

What SQLite cannot show: the simulation and the race tests run steps in order on one connection, so statement-level interleavings between real processes and the row locks themselves are only exercised by the PostgreSQL job (`ConcurrentWorkersOnPostgres`, `QueueClaimsOnPostgres`, `AuditWritersOnPostgres`), which has not run.

## Explicit non-results

| Situation | Document status | Result |
|---|---|---|
| File type with no reading route | `unsupported` / `unsupported_format` | nothing stored |
| Engine not installed on the worker (`ocr_unavailable`, `pdf_engine_unavailable`, `asr_unavailable`) | `engine_unavailable` | nothing stored |
| Audio while speech recognition is off (the default, `CLINIXMR_ASR_MODE=off`) | `engine_unavailable` / `asr_disabled` | the recording is stored, never opened, nothing stored from it (see D1_END_TO_END.md) |
| Reader raises on this file | `failed` / `recognition_failed` or `unreadable_input` | nothing stored; message is not persisted |
| Stored file altered or missing | `failed` / `integrity_mismatch` or `file_missing` | never read |
| Unexpected error | `failed` / `internal_error` | job failed, class name recorded |
| Reader found no text | `recognised` / `no_text_found` | artefact with zero units, no findings |
| Worker died | requeued up to 3 attempts, then `failed` / `worker_lost` | |

An analysis over a partly-read case runs on what was read and says which files were not (`excluded_documents`, shown as "This run is incomplete"). Nothing is guessed, filled in or copied from another source.

## Running it

```
.\.venv\Scripts\python manage.py runserver 127.0.0.1:8000          # web
.\.venv\Scripts\python manage.py process_jobs                       # worker, polls until stopped
.\.venv\Scripts\python manage.py process_jobs --once                # drain the queue and exit
```

The worker process needs the readers: Windows OCR and Ghostscript are operating-system components; speech recognition needs `faster-whisper` and a cached model in the worker's environment (`requirements/engines.txt`), which the web requirements deliberately do not include. Several workers can run at once (jobs are claimed with `SKIP LOCKED` on PostgreSQL).

## Boundaries that are tested

* The web process never imports the pipeline, a reader or the runner (fresh-interpreter test over settings, URL table and every view module).
* Only `clinixmr/clinical` imports `imedrecon`; `imedrecon` imports nothing from the platform.
* Machine results are write-once in Python (`ImmutableError` on save-after-create, delete, queryset update/delete). Human review does not exist yet and is a separate record bound to (finding key, fingerprint).
* Findings are scoped by case on every view; a non-member, an administrator without a grant and a user of another case get 404, indistinguishable from a missing finding.

## Verified, and not

Verified on this machine: the web suite (including a run with the **real** Windows OCR and Ghostscript readers on synthetic PNG and PDF files), and a live run over real HTTP with the web server and a separate worker process: 3 files queued by the web process, read by the worker in under 2 s, 4 jobs, findings with box locators and recognised text shown to the case members and 404 to others.

Not verified or not built:

* **Audio with a real speech engine**: faster-whisper is not installed in the web/worker environment here. Audio is verified with the package's static transcriber (a test double) and the "engine unavailable" status with the real adapter check; no real speech was recognised in this slice.
* **Scanned PDFs** (the Ghostscript -> OCR fallback) and handwriting, other languages, multi-page layouts: not tested.
* **Isolation is partial.** Since Day 3 the reader of each file runs in a restricted child process (see `P3_SECURITY.md`: scrubbed environment, limits, process-tree kill; network and file-read isolation are NOT enforced on Windows and need an operating-system sandbox).
* **PostgreSQL**: the queue's `SKIP LOCKED` claim, the partial unique indexes and everything else here have only run on SQLite. Hosted CI has not run.
* The immutability of machine results is enforced in Python only (no database triggers); `Document.encounter` belonging to the same case is enforced in the service, not by a composite foreign key.
* No retry button, no job/queue administration page, no re-analysis trigger other than uploading, no deletion of documents, no human review, no export.
* An analysis that has used all its attempts (the worker died on it three times) fails visibly and is NOT requeued automatically, to avoid an endless crash loop; the status page shows it and "Analyse what has been read" queues a new one.
* An orphan file is possible if the process dies between storing a file and saving its row; there is no reconciliation job.

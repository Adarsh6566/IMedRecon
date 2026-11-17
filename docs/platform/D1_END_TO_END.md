# Day 1: end-to-end application completion

Status: **every step of the workflow from sign-in to a recorded human decision now exists in code and is tested; speech recognition is integrated behind an experimental boundary that is OFF by default and has not been deployed in a container. Not production-ready; no clinical claim.**
Scope kept: modular monolith, no new service, no new dependency, no change to the parser, scorer, E1/E2/E3 contracts, benchmarks or baselines.

## 1. The workflow, audited against the code (not the documents)

Workflow: authentication/MFA → case creation → document/audio upload → background processing → OCR/ASR → ingestion → DrugLex → E2 timeline → reconciliation → evidence review → human decisions → audit history.

| step | before Day 1 | now | evidence |
|---|---|---|---|
| Sign-in, forced password change, mandatory TOTP, recovery codes, lockout, session limits | **complete** | unchanged | `accounts/`, `test_auth`, `test_mfa`, deploy smoke test |
| Roles, case membership, one authorisation chokepoint (404 for non-members, 403 for the wrong role, both audited) | **complete** | unchanged; two role actions (`decide`, `view_activity`) that had been reserved are now used | `cases/authz.py`, `test_routes` (route enumeration) |
| Case creation, encounters | **complete** | unchanged | `cases/` |
| Upload of images, PDFs, audio, CSV/JSON (magic-byte detection, size limits, quarantine, SHA-256, private storage) | **complete** | unchanged | `documents/`, `test_documents` |
| Background processing (database queue, leases, retries, explicit non-results, partial-read flag, analysis only when the case is settled) | **complete** | one new explicit non-result (`asr_disabled`) | `processing/runner.py`, `jobs.py` |
| OCR (Windows OCR / Tesseract) and PDF text layer | **complete** (Day 6) | unchanged | `docs/benchmark/I-3_linux_ocr_report.md` |
| **ASR** | **partial**: the baseline configuration (no speech gate, 97% false transcription of silence), no model in the worker image, no provenance | **integrated behind an experimental boundary, off by default** (section 2); **not in the container** | `whisper_validated.py`, `worker.py` |
| Ingestion, DrugLex, E2 timeline, reconciliation | **complete** (frozen) | unchanged | `worker.analyse`, `imedrecon` |
| Findings display, evidence with locators, confidence and original download | **complete**, read-only | adds review state, speech notice, ASR provenance | `processing/views.py`, templates |
| **Human decisions** | **missing**: roles named `decide` and `approve` but no model, view or URL; the pages said "human review is not available yet" | **implemented**: confirm / correct / reject, append-only, bound to (key, fingerprint), supersession (section 3) | `processing/review.py`, `ReviewDecision`, `test_review` |
| **Audit history** | recording and a CLI integrity check **complete**; **no way to see the history** | per-case **activity page** (reviewers, coordinators) | `cases/views.py:case_activity`, `test_review.ActivityHistory` |
| Second-reviewer approval (`approve`, `can_approve`) | missing | **still missing** (reserved for a later milestone) | |
| Export (`export` action) | missing | **still missing** | |
| Global audit browsing for auditors (`audit_read`) | missing | **still missing** (an auditor can verify the chain by CLI only) | |
| Case archive behaviour beyond a status field, retention enforcement | partial (fields only) | unchanged | |

## 2. Speech recognition behind an explicit experimental boundary

* **Setting** `CLINIXMR_ASR_MODE`: `off` (default) or `experimental`. `off`: a recording is stored but never opened by any decoder (not even a child process is started); the document shows `engine_unavailable / asr_disabled` with an explanation and can be retried once the mode is changed. `experimental`: the configuration validated in I-4. The unvalidated baseline configuration is no longer reachable from the worker.
* **Configuration** (`imedrecon.ingest.adapters.whisper_validated`; the baseline adapter and the frozen I-1 numbers are untouched): faster-whisper `small` int8; voice-activity gate; `condition_on_previous_text` off; no hotwords; a medication-name prompt from the case's own earlier documents; audio with no speech is `no_text_found`; speech that yields no words is a failure.
* **Vocabulary rule** (the worker, `runner._speech_vocabulary`): only medication names the unchanged parser finds in the **non-dictation documents of the same case that are already recognised when the job runs**; sanitised (lower-case letters and hyphens, 4-31 characters, at most 40); otherwise **no prompt** (never a catalogue, never a later document, never another case, never a dictation's own transcript). Free text can not reach the prompt.
* **Provenance** (artefact `engine_version` ≤ 64 characters and `notes`): library versions, model name and revision, decoding options, prompt hash and size, audio duration and the speech the gate kept, and the standing limitation. Word times (time spans on the original recording) and word probabilities are preserved as before.
* **Sandbox**: for audio and only when the mode is `experimental` the Landlock policy gets two read-only additions found by the I-4 container check: the model cache directory and `/proc/cpuinfo`. No other file type gets them.
* **Reviewer-facing limits**: every finding with speech evidence carries a visible badge in the list and a standing notice on its page (experimental, synthetic validation only, "stop" can be heard as "stock", "hold" as "whole", "start" as "stark"); a finding that concerns a status says never to treat the status, or its absence, as definitive; the provenance notes are shown; evidence below confidence 0.85 or without confidence is called out.
* **No unattended status**: nothing in the pipeline or the web layer creates a decision. A speech-derived finding can be confirmed only with an explicit, stored statement that the audio at the shown time span and the transcript were checked; a reviewer's own correction or rejection needs no such statement.

## 3. Human review (new)

* `ReviewDecision` (append-only): case, run, finding key and fingerprint, action, corrected value, reason, what the machine said, the decision it follows, `asr_derived`, `asr_acknowledged`, reviewer, time. The machine rows (`Finding`, `AnalysisRun`, `RecognitionArtifact`) are never touched.
* Rules (those of the research application, equality tested): `confirm` takes no value; `correct` needs a value and a reason of at least 10 characters (a status finding accepts only the schema's status words); `reject` needs a reason; actions only by a reviewer who is a member of the case; the audit event carries identifiers and non-content facts only (never the reason or the value).
* **Supersession**: a decision is effective only while the finding's current fingerprint equals the one decided; after a re-analysis that changes the machine answer the finding returns to the queue and the old decision stays visible.
* **Database**: write-once triggers (PostgreSQL and SQLite), a same-case trigger, CHECK constraints for the rules above (including "a speech-derived confirmation is acknowledged"), and least-privilege grants: the web role may INSERT only, the worker role has no write access to decisions.

## 4. Verification

Local (Windows, SQLite): web suite **431 tests OK** (58 skipped: PostgreSQL, Landlock and real-engine tests; 50 new), intelligence suite **602 tests OK** (14 skipped; 17 new), the real faster-whisper `small` model through the Django workflow once with the system Python packages visible to the test environment (1 test, passed). PostgreSQL, Landlock and the deployed-stack checks run in CI only (see the commit's CI results). Covered: reviewer / coordinator / viewer / auditor / non-member / anonymous access; validation of every rule; constraints without the service; supersession; append-only through the application and through raw SQL; audit payload; ASR boundary off/on; vocabulary timing; failed, partial and silent recordings; the narrow Landlock additions; the real faster-whisper model through upload → worker → analysis → finding page (where the model is installed); upload → read → analyse → review → activity history in the deployed stack (smoke test, CI only).

### Defects the end-to-end checks found, and what was done

| defect | how it showed | cause | change | verified |
|---|---|---|---|---|
| **The case page answered HTTP 500 in the deployed web container** (since the Day 4 image split) | the new smoke phase opened `/cases/<id>/` for the first time | the view imported the intelligence package at request time (`clinical.service.pipeline_info`); the web image deliberately has no such package, the test process always does | the page now shows the data contract stored with the latest run; no web view imports the package | `test_web_without_pipeline`: every reader page and the decision endpoint render with the package made un-importable (CI web job and deploy smoke) |
| **An upload intermittently answered HTTP 500 while the worker was busy** (the "S11 incident" of the Day 6 report: it recurred in this run, now with the web error record: `OperationalError` raised at COMMIT in `store_upload`) | deploy smoke, fourth upload of the OCR phase | consistent with a lock-order deadlock: the web transaction takes the audit advisory lock and only at COMMIT the foreign-key lock on the case row; the worker holds the case row `FOR UPDATE` and then wants the advisory lock | `audit.record` runs `SET CONSTRAINTS ALL IMMEDIATE` before taking the advisory lock, so every writer locks the case first and the advisory lock second; the failing request's SQLSTATE is now logged; the smoke test prints web error records in full | `LockOrderOnPostgres` builds that interleaving with two connections (PostgreSQL only; would deadlock without the change). **Status: the cause is inferred from the commit-time error and the interleaving, the SQLSTATE of the original failure was not captured; the fix is confirmed only if CI stops reproducing it** |
| Review guards could not be removed in the right order on PostgreSQL | CI `postgres` job: 20 tests errored (`cannot drop function cmx_write_once()`) | the new triggers use the function the old removal dropped first | review guards come off first | CI `postgres` job |

## 5. Remaining blockers for Day 2 (deployment)

1. **The worker image has no faster-whisper, CTranslate2, PyAV, ONNX Runtime and no model.** Needed: a pinned dependency layer for the worker target only, the pinned model supplied read-only in the Hugging Face cache layout (`HF_HOME`), referenced by name; a compose volume and environment; the model's file hashes verified at start. The I-4 container check (`deploy/asr_check`) has shown the pieces work under Landlock; the integrated path (`IsolatedEngines` with `asr_mode=experimental` in the real stack, then through the deploy smoke test with a real recording) is **not yet exercised in a container**.
2. `engine_version`/notes carry the provenance; the model **file hashes** are not recorded in the artefact (only the revision): record them at deployment and verify at worker start.
3. A maximum audio duration and a per-recording time budget (the sandbox default for audio is 5× the document limits; a 10-minute dictation took about 2 minutes on 2 CPUs).
4. Second-reviewer approval, export and an auditor's view of the whole audit trail are unimplemented (not needed for the research workflow; needed before any wider use).
5. Everything the earlier deployment notes list as open (real certificates, secret manager, monitoring, off-host backups, image scanning).
6. Real speech has never been evaluated; the status-word failures of the validation (10 of 56 noisy sentences) are unresolved and are the reason the output is review-only.

# Demonstration workflow (synthetic data only)

Everything below uses the synthetic files committed in `clinixmr/tests/fixtures/`. They contain invented patients and medicines. **Never upload real patient records to this prototype.**
The same sequence is run automatically by `deploy/smoke_test.py` against the real containers (HTTPS, two-step sign-in, upload, OCR, reconciliation, review, activity history).

## 0. Start the stack

```
sh deploy/make_secrets.sh deploy/secrets localhost
docker compose -f deploy/compose.yaml up -d --build
sh deploy/wait_healthy.sh
docker compose -f deploy/compose.yaml exec -e CLINIXMR_BOOTSTRAP_PASSWORD="<long passphrase>" web python manage.py bootstrap_admin demoadmin
```

Open `https://localhost:8443` (the certificate is self-signed: your browser will warn; this is expected for the test certificate). For the experimental speech step use
`-f deploy/compose.asr.yaml` as well (section 6).

## 1. People and roles

1. Sign in as `demoadmin`. The first sign-in forces a new password, then a second factor: scan the QR code with any authenticator app and enter the six-digit code. **Save the recovery codes.**
2. **Manage users** -> create `democoord` (role *Coordinator*) and `demorev` (role *Reviewer*) with temporary passwords. Each of them changes the password and enrols a second factor at first sign-in.
3. Sign out. Sign in as `democoord`.

An administrator never sees case content: signed in as `demoadmin` the case you create next is not visible until access is granted, and even then administrators only manage membership.

## 2. A case with three encounters

1. As `democoord`: **Cases -> New case**, label `DEMO-001`. You can upload and read the results straight away; the reviewer needs the grant in step 3 before the case appears for them.
2. **Documents -> Upload**, in this order, creating encounters as you go:

| File | Encounter | Date |
|---|---|---|
| `rx_e1.png` | new: `E1` | 2025-01-06 |
| `rx_e2.pdf` | new: `E2` | 2025-04-07 |
| `history_e2.csv` | existing: `E2` | |
| `rx_e3.pdf` | new: `E3` | 2025-07-14 |

3. Open **Processing**. Each file moves *queued -> being read -> read*; the page refreshes by itself while work is pending. When the last file is read the worker runs one analysis; **Findings** then lists the run.

The worker is a separate container: stop it (`docker compose -f deploy/compose.yaml stop worker`) and uploads are still accepted and wait in the queue; start it and they are processed. Kill it mid-job and the abandoned
job is taken back after its lease (default ten minutes) and read exactly once.

## 3. Membership

As `demoadmin`: **Case access** -> grant `demorev` access to `DEMO-001`. (Reviewers and coordinators see only cases they are members of.)

## 4. Findings and evidence

As `democoord` or `demorev`, open **Findings**. Findings are grouped: *Contradictions*, *Possible recognition errors*, *Temporal changes*, *Unresolved*, *Missing information*, *Agreements*. For the first two prescriptions the automated
tests assert a dose change finding titled `metformin - strength E1 -> E2`; the four-file case adds the later encounter and the history record. Open one finding to see what the machine says, each piece of evidence with the
recognised text, the source file, its encounter and how it was read, and the uncertainty. Use the **All / Waiting for review / Reviewed** filter; the queue count at the top does not change with the filter.

## 5. Review and activity history

As `demorev` open a finding and **confirm**, **correct** or **reject** it with a note. A decision never edits the machine result: it is stored as a separate, append-only record bound to that exact machine answer. Re-running the
analysis with a different answer shows the earlier decision as *superseded*. Then open **Activity** (coordinators and reviewers): every upload, read, analysis and decision, who and when, without file names or clinical values.

On a host with shell access, `docker compose -f deploy/compose.yaml exec web python manage.py verify_integrity` checks the audit chain, the stored files and the decisions against each other.

## 6. Experimental speech (optional, off by default)

```
docker compose -f deploy/compose.yaml -f deploy/compose.asr.yaml up -d --build
sh deploy/wait_healthy.sh
```

Upload a WAV recording of a short dictation to an encounter (the smoke test uses a synthetic one: *"Stop tablet Amlodipine five milligram, once a day."*). Findings that rest on speech carry the badge
*speech recognition, experimental: needs human review*, the page explains the limitation, and a reviewer cannot confirm one without ticking an explicit acknowledgement. Without the override the same upload is stored and reported as
*not read*. Do not rely on a medication status from speech: see the benchmark limits in the [README](../README.md#6-experimental-speech-recognition-asr-the-boundary).

## 7. Reset

`docker compose -f deploy/compose.yaml down -v` removes the containers **and all data volumes** (database and files). Take a backup first if you need the data: `sh deploy/backup.sh <dir>`.

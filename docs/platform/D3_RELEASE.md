# Day 3: release notes, verification record and known limitations

Research prototype. Synthetic or de-identified data only. **Nothing here claims clinical readiness, production readiness or a real deployment.**

## 1. Deployment status

| Item | Status |
|---|---|
| Hosting credentials, Linux VM, DNS name, TLS certificate | **none available** to this work; none were invented |
| Deployment on a real host | **not done.** No URL exists. The complete provisioning and deployment procedure is [RUNBOOK.md](RUNBOOK.md) |
| What *was* verified on real containers | the Compose stack (proxy with TLS, web, PostgreSQL 16 with TLS and three roles, worker with Landlock, one-shot migrate) built from the repository and exercised end to end by `deploy/smoke_test.py` on a Linux GitHub Actions runner (job `deploy`) and, for the parts that do not need a Linux host, on the developer workstation (Docker Desktop, WSL2 kernel 6.18 with Landlock) |
| Self-signed certificate, generated secrets | test material only |

## 2. What Day 3 added

| Area | Change | Verified by |
|---|---|---|
| Reproducible builds | hash-pinned lock files `requirements/lock/{web,worker,asr}.lock`, installed with `pip --require-hashes --no-deps`; base images pinned by digest; `scripts/check_locks.py` keeps locks and the human-maintained pins consistent; existing `requirements/*.txt` and developers' environments unchanged | image builds in the `deploy` job and `scripts/verify_release.sh`; `check_locks.py` in job `test` |
| Genuine worker termination | the worker container is killed with SIGKILL while a job is observed running; the abandoned claim is taken back after its (for this phase shortened) lease and every file is read once; no orphan file, no half-written result, audit chain intact. `CLINIXMR_JOB_LEASE_SECONDS` (default 600) is the only code change | `phase_worker_kill` in the smoke test: passed on the workstation containers; CI result in section 4 |
| Off-host backup | `deploy/backup_offsite.sh`: encrypted backup, copy by rsync/ssh or to a directory, byte comparison, marker, local pruning; refuses plaintext; a failed backup is never reported as copied (a pipe that masked the backup's exit status was found and fixed while testing it) | `phase_ops`: directory destination (no remote host was available) |
| Monitoring and alerts | `deploy/monitor.py`: containers, `/readyz/` over TLS, certificate expiry, queue, backup and off-host age, disk, optional integrity; every problem carries its action; alerts by webhook or command, on change and on recovery, repeated while critical, retried if undelivered | 16 unit tests; `phase_ops` against the real stack (healthy, worker stopped -> critical + alert, recovered) |
| Secrets | `deploy/check_secrets.sh` (directory mode, writable files, git tracking, key/certificate match and validity, database CA chain); `make_secrets.sh` now creates the directory mode 0700 (was 0755) | smoke test on the Linux runner |
| Interface review | crawl test: every link a role sees, for each of the five roles, resolves; each page has one `h1`, a title, `lang`, a viewport and no inline style; empty cases show a next step | `clinixmr/tests/test_crawl.py` |
| Documentation | README rewritten (architecture and data-flow diagrams, configuration, testing, ASR boundary, limitations), [RUNBOOK.md](RUNBOOK.md), [DEMO.md](../DEMO.md), this file | review |
| Release check | `scripts/verify_release.sh`: clean clone of HEAD, no tracked secrets or artefacts, locks, compose configs, every image, wheel into a fresh virtual environment | section 4 |

Not changed: E1/E2/E3, the scorer, frozen baselines, the statistical methodology, the parser, the ASR validation configuration, the review and audit design.

## 3. Verification record

See section 4 (filled in from the final runs). Verified means: observed in a run whose log exists. Where something could not be run it is listed in section 5.

## 4. Results

*(final CI run, commit and counts are recorded in the release report below.)*

## 5. Known limitations and open items

**Infrastructure**
1. No real host, domain or certificate; the runbook is unexecuted on one **[host]** steps are marked.
2. Off-host backup was tested against a directory destination only; the ssh/rsync branch is not exercised by any test.
3. No automatic certificate renewal, no central log shipping, no external anchoring of the audit chain, no intrusion detection, no WAF.
4. Debian packages in the worker image (Ghostscript, Tesseract) are not version-pinned (their versions are recorded per run by the CI OCR step); Python packages and base images are hash/digest-pinned.
5. Single host, single database: no high availability. A restore drill on a second host is recommended and has not been done.
6. The Landlock requirement means hosts with older kernels or without the Landlock LSM cannot run the worker.

**Application**
7. Second-reviewer approval, export, and an auditor view of the whole audit trail are **not implemented** (deliberately: not needed for the research workflow; needed before any wider use).
8. English-only extraction; handwriting and Indic scripts unsupported; OCR quality depends on scan quality; tables and heavy noise are weak spots (I-3 report).
9. Experimental speech recognition: validated only on synthetic text-to-speech audio (I-4); a spoken status word is mis-recognised in 17.9% of noisy test sentences; no real speech was ever evaluated; kept **off by default**, reviewer acknowledgement required.
10. The upload-500 explanation (audit advisory lock vs deferred foreign-key checks) is **inferred**. It has a deterministic regression test, a repeated PostgreSQL stress test and a 20-parallel-upload check on the real containers, all passing; that lowers the likelihood of a recurrence, it does not prove its absence.
11. The interface was reviewed structurally (crawl of every role's links, template checks) and by reading the CSS for narrow screens; it was **not** inspected on physical mobile devices or with a screen reader.
12. Four root-suite tests (Windows OCR/Ghostscript adapters and TTS corpus rendering) need components that are not on every machine and fail in the local environment (missing Pillow in the developer's virtual environment); they pass in CI job `test`.

**Repository**
13. The repository intentionally contains two benchmark corpora (`imrbench/corpus/*.zip`, 38 MB, synthetic, checksum-verified by the benchmark tooling). No secrets, keys, databases or generated artefacts are tracked (checked over the whole history, 84 commits at the time of the check).

## 6. Operational requirements

See [RUNBOOK.md](RUNBOOK.md) sections 1, 7 and 8: a Landlock-capable Linux VM, a certificate, a backup destination and passphrase kept off the host, an alert channel, a daily backup timer, a five-minute monitor timer and a daily deep check.

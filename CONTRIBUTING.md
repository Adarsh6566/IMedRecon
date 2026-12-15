# Contributing to IMedRecon

New here? Read [UNDERSTANDING_THE_PROJECT.md](UNDERSTANDING_THE_PROJECT.md) first, then [PROJECT_STATUS.md](PROJECT_STATUS.md) (state, file map, rules, next steps). This file is the working agreement.

## Ground rules
* Research prototype; **synthetic or de-identified data only**; no clinical or production-readiness claims.
* Do not change the frozen/validated parts (E1/E2/E3 semantics, reference scorer, committed baselines, statistical methodology, split dates, label and metric definitions). See PROJECT_STATUS section 6.
* Do not weaken security or audit integrity. Do not add services or dependencies without a recorded reason.
* Never commit secrets, keys, certificates, databases, `private_storage/` or generated `artifacts/` (the release check `sh scripts/verify_release.sh` fails if any are tracked).

## Workflow
1. Branch from `main`: `git switch -c <short-topic>`.
2. Make the change with its tests. Behaviour-preserving refactors must not change any measured number.
3. Run what CI runs (the matching row of the README testing table):
   * `python -m unittest discover -s tests` (intelligence package, tooling, monitor)
   * `CLINIXMR_SETTINGS=clinixmr.settings.test python manage.py test clinixmr` (web platform)
   * `python scripts/check_locks.py` if you touched `requirements/`
   * PostgreSQL, Landlock and container checks run in CI only (Linux); push the branch and read the jobs.
4. Dependencies: edit `requirements/*.txt` (exact pins), regenerate the hash-pinned locks (RUNBOOK section 9), run `check_locks.py`. Never loosen to ranges.
5. Documentation travels with the code: update the doc that describes what you changed, and `PROJECT_STATUS.md` if the state, a limitation or the next-steps list changes.
6. Open a pull request into `main`; all five CI jobs (`test`, `web`, `postgres`, `sandbox-linux`, `deploy`) must be green before merge.

## Commits and authorship
* Commits in this repository are authored and committed by the maintainer, **Adarsh Chakravarthy (`Adarsh6566`)**, with the identity
  `Adarsh Chakravarthy <186059875+Adarsh6566@users.noreply.github.com>`. Check before committing: `git config user.name && git config user.email`.
* **No `Co-Authored-By` trailers and no tool or AI attribution lines** in commit messages or PR descriptions. The history was rewritten once to remove them; do not reintroduce them.
* Other collaborators contribute through pull requests from their own forks or branches; the maintainer merges (squash or rebase) so that the resulting commits on `main` carry the maintainer's identity.
* Message style: `Area: what and why` in the first line (imperative, under about 72 characters), then a short body of what changed and how it was verified. Say "synthetic" next to numbers.
* Never rewrite or force-push `main`. (The one exception, the authorship clean-up, is recorded in PROJECT_STATUS.)

## Reporting results
State thresholds before measuring; record every change to them with old value, new value and reason; never tune on the test split; report failures as measured. A result without its commit hash and command is not a result.

## Where things go
Code and tests next to the module they cover (`clinixmr/<app>/`, `clinixmr/tests/`, `tests/`); operational scripts in `deploy/`; helper scripts in `scripts/`; reports in `docs/benchmark/` or `docs/platform/`.

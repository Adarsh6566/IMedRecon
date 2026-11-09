# Clinix-MR: Indian Multimodal Medication Reconciliation System

A system that extracts medication events from handwritten and printed prescriptions, streaming clinical dictations and
historical records, aligns them across sources, tells recognition errors apart from genuine contradictions, duplicates
and legitimate changes over time, and uses calibrated uncertainty to decide what a human must verify.

**Current stage: Stage 0 (foundation).** No implementation. Benchmark specification is Draft v0.3.6 with a statistical design and addendum, an evaluation protocol and scorer fixtures (D1, D4, D5 decided; nothing frozen).

## Start here

- **[STAGE0-FOUNDATION.md](STAGE0-FOUNDATION.md)** — problem, objective, hypothesis, evaluation, scope, what must be
  frozen before code, deliverables and risks.

## Stage 0 — foundation

| Document | Contents |
|---|---|
| [docs/stage0/01-benchmark-specification.md](docs/stage0/01-benchmark-specification.md) | IMedRecon-Bench v0.3.6 draft: schema, label taxonomy, generation, annotation, splits, evaluation, owner decisions (§14) |
| [docs/stage0/01b-statistical-design.md](docs/stage0/01b-statistical-design.md) | Confidence bounds for incorrect-acceptance risk, threshold-selection bias, sample size and power, with simulation evidence (`analysis/stats_audit/`) |
| [docs/stage0/01c-statistical-addendum.md](docs/stage0/01c-statistical-addendum.md) | Fixed versus random source factors, ratio-of-totals assumptions of the bound, the paired review-rate interval |
| [docs/stage0/02-evaluation-protocol.md](docs/stage0/02-evaluation-protocol.md) | Event matching, acceptance scores for every system, field and relationship scoring, reporting tables |
| [docs/stage0/01d-statistical-review-package.md](docs/stage0/01d-statistical-review-package.md) | Open statistical questions S1, S2, S11, S12, S13 for external review: methods, assumptions, evidence, limits |
| [docs/stage0/02d-scorer-contract.md](docs/stage0/02d-scorer-contract.md) | Contract for an independent scorer: inputs, outputs, algorithm, edge cases, silent points, E17 |
| [docs/stage0/02e-owner-decision-register.md](docs/stage0/02e-owner-decision-register.md) | Decisions that need the owner (E17, C13, ...), with consequences of leaving them open |
| [docs/stage0/02f-scorer-policy-resolutions.md](docs/stage0/02f-scorer-policy-resolutions.md) | Proposed (undecided) resolutions for scorer-policy findings TR-01, TR-04, TR-06, TR-16, TR-24 |
| [docs/stage0/02c-e17-decision-note.md](docs/stage0/02c-e17-decision-note.md) | Decision note on evidence locators and primary matching (E17, undecided) |
| [docs/stage0/02b-scorer-fixtures.md](docs/stage0/02b-scorer-fixtures.md) | Adversarial test cases for the scorer, gaming requirements, defects found (`analysis/scorer_fixtures/`) |
| `docs/stage0/03-literature-baseline-audit.md` | *Not started.* 25–35 verified publications and implementations |
| `docs/stage0/04-architecture-blueprint.md` | *Not started.* Services, models, GPU scheduling, APIs, schema, milestones |

## Code (pilot, not frozen)

| Path | Contents |
|---|---|
| [src/imedrecon/](src/imedrecon/README.md) | E1: typed `Mention` / `Event` / `Evidence` model, deterministic text-level pilot generator for 20 synthetic patients, symbolic corruption, pair labels; tests in `tests/` (`python -m unittest discover -s tests`) |

## Scope

Extracts, reconciles, tracks and flags medication information. Does not diagnose, recommend treatment, prescribe or
alter medication instructions.

## Development and CI

Python 3.11+. The core package `imedrecon` (in `src/`) is standard library only; `pyproject.toml` declares no runtime dependency. Test-only requirement (exact version): `requirements/ci.txt` (Pillow). Optional recognition engines
with the versions measured in the I-1 baseline: `requirements/engines.txt`.

```
python -m pip install -r requirements/ci.txt
python -m unittest discover -s tests -q          # from the repository root
python scripts/verify_build.py                   # clean clone -> wheel -> fresh venv -> import smoke test -> tests (no downloads)
```

`.github/workflows/ci.yml` runs the same two steps; it has not run on a hosted runner yet (no git remote). The benchmark harness `imrbench/` is repository tooling, not part of the wheel.

The web platform (Django, milestone P-1; localhost only, not deployable yet): see [docs/platform/P1_SETUP.md](docs/platform/P1_SETUP.md). Its dependencies are pinned in `requirements/web.txt`.
The document workflow (upload -> separate worker -> findings with evidence): [docs/platform/P2_PROCESSING.md](docs/platform/P2_PROCESSING.md).

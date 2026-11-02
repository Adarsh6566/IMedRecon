# Clinix-MR: Indian Multimodal Medication Reconciliation System

A system that extracts medication events from handwritten and printed prescriptions, streaming clinical dictations and
historical records, aligns them across sources, tells recognition errors apart from genuine contradictions, duplicates
and legitimate changes over time, and uses calibrated uncertainty to decide what a human must verify.

**Current stage: Stage 0 (foundation).** No implementation. Benchmark specification is Draft v0.2 (D1, D4, D5 decided; nothing frozen).

## Start here

- **[STAGE0-FOUNDATION.md](STAGE0-FOUNDATION.md)** — problem, objective, hypothesis, evaluation, scope, what must be
  frozen before code, deliverables and risks.

## Stage 0 — foundation

| Document | Contents |
|---|---|
| [docs/stage0/01-benchmark-specification.md](docs/stage0/01-benchmark-specification.md) | IMedRecon-Bench v0.2 draft: schema, label taxonomy, generation, annotation, splits, evaluation, owner decisions (§14) |
| `docs/stage0/02-literature-baseline-audit.md` | *Not started.* 25–35 verified publications and implementations |
| `docs/stage0/03-architecture-blueprint.md` | *Not started.* Services, models, GPU scheduling, APIs, schema, milestones |

## Scope

Extracts, reconciles, tracks and flags medication information. Does not diagnose, recommend treatment, prescribe or
alter medication instructions.

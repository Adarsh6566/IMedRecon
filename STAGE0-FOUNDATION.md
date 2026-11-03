# Stage 0 — Project Foundation Document

**Status:** Stage 0 in progress. No implementation. No benchmark frozen. No architecture chosen.
**Date:** 2026-11-02

---

## 1. Project name

**Clinix-MR: Indian Multimodal Medication Reconciliation System**

## 2. Problem

Medication information in Indian healthcare workflows is distributed across handwritten and printed prescriptions,
clinical dictations and historical medication records. These sources frequently contain incomplete, ambiguous or
inconsistent information due to handwriting variability, regional language usage, medication brand-name variations,
transcription errors and changes in treatment over time.

Processing these sources independently makes it difficult to establish a consistent medication history or distinguish
genuine discrepancies from recognition errors, duplicate mentions and legitimate temporal changes.

## 3. Objective

Design and implement Clinix-MR, a resource-efficient multimodal medication reconciliation platform that:

1. **Extracts** structured medication events — drug identity, generic mapping, dosage, frequency, duration and status —
   from handwritten and printed prescriptions, streaming clinical dictations in Indian English and Hindi/Telugu–English
   code-switched speech, and historical medication records.
2. **Aligns** extracted medication events across modalities while retaining traceable supporting evidence.
3. **Distinguishes** extraction errors from semantic medication relationships: genuine contradictions, legitimate
   temporal changes, duplicates and consistent medication information.
4. **Estimates** calibrated, field-level uncertainty and prioritises medication information requiring human verification.
5. **Runs** real-time multimodal processing under a single-GPU, 8 GB VRAM deployment constraint.

## 4. Primary hypothesis

> At a fixed incorrect-acceptance rate, evidence-aware multimodal medication reconciliation with propagated uncertainty
> will require less human verification than (a) independent per-modality extraction with fixed confidence thresholds and
> (b) an end-to-end VLM/LLM reconciliation baseline.

The operating point is a field-level incorrect-acceptance rate of ≤ 2% (decision D1), with each system's acceptance
threshold screened on validation, locked, and confirmed once on test. The end-to-end baseline is B1-local, the VLM/LLM that
fits the 8 GB GPU. An optional hosted model (B1-hosted, decision D4) is a separate reference on synthetic data only and
never replaces the local comparison. Details and the decision rule: benchmark specification §10.4–§10.8.

## 5. Evaluation

Evaluate against the baselines above using **IMedRecon-Bench**:

- generation rules fixed before system development;
- held-out test set, split at patient/template level;
- controlled OCR/ASR corruption;
- public component-level datasets;
- a small transfer set of independently authored semi-synthetic cases (decision D5). It measures generalisation beyond
  the benchmark generator, not real-world clinical performance, and is never used for training, model selection,
  calibration or threshold tuning.

## 6. Scope

The system extracts, reconciles, tracks and flags medication information. It does **not** diagnose conditions, recommend
treatments, prescribe medicines or autonomously alter medication instructions.

## 7. What is frozen before any code

| Specification | Decision required |
|---|---|
| Medication schema | Exact fields and allowed values |
| Medication status | active, started, stopped, changed, held, historical, unknown |
| Identity normalisation | Brand, generic, strength, formulation |
| Extraction validity | Evidence state (clear, degraded, destroyed, absent) and output outcome (correct, misrecognised, unsupported, correct abstention, missed extraction) |
| Event relationship | consistent, contradiction, temporal change, duplicate, unresolved |
| Temporal rules | Event timestamps, encounter ordering, source precedence |
| Synthetic generation | Templates, variations, corruption procedures |
| Annotation protocol | Ground-truth definitions and adjudication |
| Data splitting | Patient/template-level separation |
| Evaluation | Metrics, baselines, acceptance criteria |
| Transfer validation | Independently authored semi-synthetic cases (Option B, decided) |

Extraction validity and event relationship are two **independent label axes**: a pair of mentions can be a temporal
change *and* contain a misrecognised dose. Keeping them separate is what lets the system tell "the OCR misread it" apart
from "the doctor changed it".

The benchmark labels only what the generator deliberately built (the *construction cause*, e.g. injected corruption or a
seeded contradiction). What an evaluated system explains (its *predicted cause*, e.g. recognition error) is scored
against that, and a model's own extraction error never changes the benchmark label (specification §5).

## 8. Deliverables (Stage 0)

| # | Deliverable | Document | Status |
|---|---|---|---|
| 1 | IMedRecon-Bench Specification | [docs/stage0/01-benchmark-specification.md](docs/stage0/01-benchmark-specification.md) | Draft v0.3.6 |
| 1b | Statistical design for the primary endpoint (supports Deliverable 1) | [docs/stage0/01b-statistical-design.md](docs/stage0/01b-statistical-design.md) | Draft v0.1 (amended by 1d) |
| 1c | Evaluation protocol (supports Deliverable 1) | [docs/stage0/02-evaluation-protocol.md](docs/stage0/02-evaluation-protocol.md) | Draft v0.2 |
| 1d | Statistical design addendum (source factors, ratio assumptions, paired interval) | [docs/stage0/01c-statistical-addendum.md](docs/stage0/01c-statistical-addendum.md) | Draft v0.2 |
| 1e | Adversarial scorer fixtures | [docs/stage0/02b-scorer-fixtures.md](docs/stage0/02b-scorer-fixtures.md) | Draft v0.2 |
| 1f | E17 decision note (evidence locators and matching; undecided) | [docs/stage0/02c-e17-decision-note.md](docs/stage0/02c-e17-decision-note.md) | Draft v0.1 |
| 1g | Statistical review package (S1, S2, S11, S12, S13; for external review) | [docs/stage0/01d-statistical-review-package.md](docs/stage0/01d-statistical-review-package.md) | Draft v0.1 |
| 1h | Scorer contract for independent implementation | [docs/stage0/02d-scorer-contract.md](docs/stage0/02d-scorer-contract.md) | Draft v0.1 |
| 1i | Owner decision register | [docs/stage0/02e-owner-decision-register.md](docs/stage0/02e-owner-decision-register.md) | Draft v0.1 |
| 1j | Scorer-policy resolutions (proposed, undecided) | [docs/stage0/02f-scorer-policy-resolutions.md](docs/stage0/02f-scorer-policy-resolutions.md) | Draft v0.1 |
| 2 | Literature and Baseline Audit | `docs/stage0/03-literature-baseline-audit.md` | Not started |
| 3 | Technical Architecture and Experimental Blueprint | `docs/stage0/04-architecture-blueprint.md` | Not started |

Deliverable 1 comes first. Deliverable 2 can run in parallel where it informs benchmark choices (n2c2 medication
schemas, existing Indian prescription benchmarks). Deliverable 3 starts only once the benchmark is frozen.

## 9. Known risks

- **Benchmark circularity.** The same person designs the generator and the system. Mitigated by freezing generation
  rules and the test split first, and by the independent transfer set.
- **Data access.** No public dataset pairs prescription images with dictations of the same encounter; the paired set
  will be synthetic. Real data, if any, must be de-identified and used with consent.
- **Statistical power.** The planned 300-patient split may be too small to certify an incorrect-acceptance rate of 2%
  when errors cluster within patients. This is quantified in `01b-statistical-design.md` and must be resolved before
  freeze (by enlarging the evaluation cohort or by changing what is claimed), not by loosening the rule silently.
- **VRAM.** OCR, ASR, VLM and NER models cannot all stay resident in 8 GB; GPU scheduling is a design problem, not a
  footnote.
- **Citations.** Every reference in the literature audit is verified against the primary source before use.

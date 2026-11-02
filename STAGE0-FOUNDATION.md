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

The operating point (the incorrect-acceptance rate) is fixed in the benchmark specification before any system is built.

## 5. Evaluation

Evaluate against the baselines above using **IMedRecon-Bench**:

- generation rules fixed before system development;
- held-out test set, split at encounter/template level;
- controlled OCR/ASR corruption;
- public component-level datasets;
- a small, independently validated transfer set (real or semi-synthetic).

## 6. Scope

The system extracts, reconciles, tracks and flags medication information. It does **not** diagnose conditions, recommend
treatments, prescribe medicines or autonomously alter medication instructions.

## 7. What is frozen before any code

| Specification | Decision required |
|---|---|
| Medication schema | Exact fields and allowed values |
| Medication status | active, started, stopped, changed, held, historical, unknown |
| Identity normalisation | Brand, generic, strength, formulation |
| Extraction validity | correct, misrecognised, unsupported, insufficient evidence |
| Event relationship | consistent, contradiction, temporal change, duplicate, unresolved |
| Temporal rules | Event timestamps, encounter ordering, source precedence |
| Synthetic generation | Templates, variations, corruption procedures |
| Annotation protocol | Ground-truth definitions and adjudication |
| Data splitting | Encounter/template-level separation |
| Evaluation | Metrics, baselines, acceptance criteria |
| Transfer validation | Independent real or semi-synthetic cases |

Extraction validity and event relationship are two **independent label axes**: a pair of mentions can be a temporal
change *and* contain a misrecognised dose. Keeping them separate is what lets the system tell "the OCR misread it" apart
from "the doctor changed it".

## 8. Deliverables (Stage 0)

| # | Deliverable | Document | Status |
|---|---|---|---|
| 1 | IMedRecon-Bench Specification | [docs/stage0/01-benchmark-specification.md](docs/stage0/01-benchmark-specification.md) | Draft v0.1 |
| 2 | Literature and Baseline Audit | `docs/stage0/02-literature-baseline-audit.md` | Not started |
| 3 | Technical Architecture and Experimental Blueprint | `docs/stage0/03-architecture-blueprint.md` | Not started |

Deliverable 1 comes first. Deliverable 2 can run in parallel where it informs benchmark choices (n2c2 medication
schemas, existing Indian prescription benchmarks). Deliverable 3 starts only once the benchmark is frozen.

## 9. Known risks

- **Benchmark circularity.** The same person designs the generator and the system. Mitigated by freezing generation
  rules and the test split first, and by the independent transfer set.
- **Data access.** No public dataset pairs prescription images with dictations of the same encounter; the paired set
  will be synthetic. Real data, if any, must be de-identified and used with consent.
- **VRAM.** OCR, ASR, VLM and NER models cannot all stay resident in 8 GB; GPU scheduling is a design problem, not a
  footnote.
- **Citations.** Every reference in the literature audit is verified against the primary source before use.

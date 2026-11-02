# Deliverable 1 — IMedRecon-Bench Specification

**Status:** Skeleton. Every section below must reach "Frozen" before reconciliation-engine development starts.
**Version:** 0.0 (2026-11-02)

Each section records the decision, the alternatives considered and why they were rejected.

---

## 1. Medication schema
*Status: Open.* Exact fields, types and allowed values for one medication event.

## 2. Medication status
*Status: Proposed.* active, started, stopped, changed, held, historical, unknown — with a definition and a worked
example for each, and rules for status that is implied rather than stated.

## 3. Identity normalisation
*Status: Open.* Brand → generic mapping, strength, formulation, combination products. Choice of reference drug list
and how unmapped brands are handled.

## 4. Extraction validity (axis A)
*Status: Proposed.* correct, misrecognised, unsupported, insufficient evidence.

## 5. Event relationship (axis B)
*Status: Proposed.* consistent, contradiction, temporal change, duplicate, unresolved.

## 6. Temporal rules
*Status: Open.* Event timestamps, encounter ordering, source precedence when sources disagree.

## 7. Synthetic generation
*Status: Open.* Patient/encounter templates, medication scenario distribution, handwriting and print rendering, speech
synthesis or recording, code-switching, OCR/ASR corruption procedures and severity levels.

## 8. Annotation protocol
*Status: Open.* Ground-truth definitions, annotation guidelines, adjudication of disagreements.

## 9. Data splitting
*Status: Open.* Encounter- and template-level separation; held-out test set sealed at freeze.

## 10. Evaluation
*Status: Open.* Metrics per component and end-to-end, the fixed incorrect-acceptance operating point, baselines, and
acceptance criteria.

## 11. Transfer validation
*Status: Open.* Independent real or semi-synthetic cases, who validates them, and consent/de-identification rules.

## 12. Data sources and licences
*Status: Open.* Every external dataset, its licence, access restrictions, and what it is used for.

# Deliverable 1 — IMedRecon-Bench Specification

**Status:** Draft v0.1. Nothing is frozen. Every section must reach **Frozen** before reconciliation-engine development
starts (see §13).
**Date:** 2026-11-02

Each section gives the decision, the alternatives considered and why they were rejected. Items marked **[DECIDE]**
need the project owner's call; items marked **[VERIFY]** are facts (licences, access terms, dataset contents) that must
be checked against the primary source before freezing.

---

## 0. What the benchmark has to make measurable

The primary hypothesis (STAGE0-FOUNDATION §4) compares human review burden at a fixed incorrect-acceptance rate. For
that to be testable, the benchmark must provide, for every medication mention in every source:

1. the **intended** value of every field (what the prescriber meant);
2. the **observable** state of the evidence for that field after rendering and corruption;
3. the **true relationship** between every pair of mentions that could plausibly be linked;
4. the **true cause** of every apparent discrepancy (recognition error, contradiction, temporal change, duplicate).

Item 4 is the core of the project. A real-world dataset cannot provide it, which is why the paired set is synthetic and
why the generator must record causes, not only final labels.

---

## 1. Medication schema

*Status: Proposed.*

Two levels. A **mention** is what one source says. An **event** is the reconciled medication fact for a patient at a
point in time. Mentions are labelled; events are derived from labelled mentions plus relationships.

### 1.1 Mention

| Field | Type | Allowed values / format | Notes |
|---|---|---|---|
| `mention_id` | string | `M-<patient>-<enc>-<src>-<n>` | Stable, unique |
| `patient_id` | string | `P0001`… | Synthetic only |
| `encounter_id` | string | `E<patient>-<k>` | |
| `source_id` | string | | One document page, one dictation, or one history record set |
| `source_type` | enum | `rx_handwritten`, `rx_printed`, `dictation`, `history_record` | |
| `evidence` | object | see §1.3 | Required for every non-null field |
| `surface_text` | string | verbatim as written/spoken | Ground truth uses the intended text, not the corrupted text |
| `brand` | string \| null | lexicon brand id or `UNMAPPED` | §3 |
| `ingredients` | list | `[{generic_id, strength_value, strength_unit}]` | One entry per active ingredient |
| `formulation` | enum | `tablet`, `capsule`, `syrup`, `suspension`, `injection`, `drops`, `ointment`, `cream`, `inhaler`, `sachet`, `other` | |
| `route` | enum \| null | `oral`, `topical`, `inhaled`, `iv`, `im`, `sc`, `ophthalmic`, `otic`, `nasal`, `other` | Often implied by formulation |
| `dose_quantity` | object \| null | `{value, unit}`, unit ∈ `tab`, `cap`, `ml`, `drop`, `puff`, `unit`, `application` | "1 tab", "5 ml" |
| `frequency` | object \| null | §1.2 | |
| `food_timing` | enum \| null | `before_food`, `after_food`, `with_food`, `empty_stomach`, `unspecified` | |
| `duration` | object \| null | `{value, unit}` unit ∈ `day`, `week`, `month`; or `{ongoing: true}` | |
| `status` | enum | §2 | |
| `stated_date` | date \| null | ISO 8601 | Date written or spoken in the source, if any |
| `field_state` | map | field → `stated`, `not_stated` | Distinguishes "not mentioned" from "mentioned but unreadable" (§4) |

Strength units: `mg`, `mcg`, `g`, `ml`, `IU`, `%`, `mg/ml`, `mg/5ml`. Anything else is out of scope for v1.

**Rejected:** a single flat mention-equals-event model. It cannot represent the same order seen in a prescription and a
dictation, which is the whole point of the benchmark.

### 1.2 Frequency

Indian prescriptions use several notations for the same schedule. All are normalised to one structure:

| Field | Type | Example |
|---|---|---|
| `slots` | bitmask over `morning`, `afternoon`, `evening`, `night` | `1-0-1` → morning + night |
| `times_per_day` | int \| null | `BD` → 2 |
| `interval_hours` | int \| null | `q8h` → 8 |
| `prn` | bool | `SOS` → true |
| `stat` | bool | `STAT` → true |
| `days_of_week` | list \| null | "Mon/Thu" for weekly drugs |
| `raw_notation` | string | as written |

Equivalences the generator uses and the scorer accepts: `OD` = once daily; `BD`/`BID` = 2/day; `TDS`/`TID` = 3/day;
`QID` = 4/day; `HS` = night slot; `1-0-1` = morning + night; `1-1-1` = three slots; spoken Hindi "subah-shaam" =
morning + evening; "raat ko" = night. A `BD` with no slot information matches any two-slot schedule.

**[VERIFY]** Hindi and Telugu frequency and food-timing phrases are reviewed by native speakers before freeze.

### 1.3 Evidence

| Source type | Evidence locator |
|---|---|
| `rx_handwritten`, `rx_printed` | `{page, bbox: [x, y, w, h]}` in pixel coordinates of the stored image, one per field |
| `dictation` | `{t_start, t_end}` in seconds from the start of the audio, one per field |
| `history_record` | `{record_id, column}` |

A field value counts as **supported** only if its evidence locator overlaps the ground-truth locator (IoU ≥ 0.5 for
boxes; ≥ 0.5 s overlap or containment for audio). This is what the "unsupported" label (§4) is computed against.

---

## 2. Medication status

*Status: Proposed.*

Status is a property of a medication **at an encounter**, from the point of view of that encounter.

| Status | Definition | Example cue |
|---|---|---|
| `started` | First appears at this encounter; not on any earlier active list | New prescription line; "start Tab Amlodipine 5" |
| `active` | Was active before this encounter and continues unchanged | "Continue Telma 40"; repeated on the new prescription |
| `changed` | Was active before; dose, frequency, formulation or route changes at this encounter | "Increase Glycomet to 1 g"; "500 BD instead of OD" |
| `stopped` | Was active before; discontinued at this encounter | "Stop Pan-D"; "band kar do" |
| `held` | Temporarily paused with an explicit or implied resume condition | "Hold metformin till the scan" |
| `historical` | Reported as taken in the past, not part of the current regimen | "Was on atorvastatin last year" |
| `unknown` | Source does not allow a status to be determined | Undated history entry with no cue |

Rules for **implied** status:

1. A drug on the current prescription that was not on the previous encounter's active list → `started`.
2. On both, with identical fields → `active`.
3. On both, any of strength / dose / frequency / formulation / route differ → `changed`, and the event records the
   previous values.
4. On the previous active list, absent from the current prescription, no cue anywhere → **not** `stopped`; it is
   `unknown`. Omission is not discontinuation. This rule exists to generate the hard "silent omission" cases.
5. A drug switch within a class ("change amlodipine to cilnidipine") is two events: `stopped` + `started`, linked by a
   `substitution` flag.

**Rejected:** inferring `stopped` from omission. It is clinically common but unsafe, and a system that learns it would
silently drop medications.

---

## 3. Identity normalisation

*Status: Proposed. Lexicon source [DECIDE] + [VERIFY].*

### 3.1 Canonical identity

A medication's canonical key is:

```
sorted[(generic_id, strength_value, strength_unit) for each ingredient] + formulation
```

Brand is metadata, not identity. "Glycomet 500" and "Metformin 500 mg tablet" have the same key. A combination product
has one key containing all its ingredients; it is **not** the same identity as either ingredient alone (telmisartan 40
≠ telmisartan 40 + hydrochlorothiazide 12.5).

### 3.2 Lexicon: IMR-DrugLex

A benchmark-specific lexicon, built once and frozen with the benchmark:

- **Scope:** about 150 generics and 600 brands that dominate Indian outpatient prescribing (diabetes, hypertension,
  lipids, acid-peptic, analgesics, antibiotics, antihistamines, thyroid, vitamins).
- **Sources (candidates, [VERIFY] each):** National List of Essential Medicines (NLEM) 2022 for generics; Jan Aushadhi
  product list for generic strengths and formulations; a public Indian brand–composition list for brands (see §12).
- **Every brand entry stores its composition from a cited source.** No composition is written from memory.
- **Hard-case tags:** look-alike/sound-alike brand pairs, brands differing only by a suffix (e.g. "-D", "-H", "-M",
  "-XR"), and strengths that differ by a factor of 10.

### 3.3 Held-out brands

15% of brands (with their compositions present in the lexicon) never appear in training or validation sources. The test
set measures whether normalisation generalises to brands the extractor has not seen in context.

### 3.4 Unmapped brands

The test set also contains a small number of brand-like strings **absent** from the lexicon. The correct output is
`brand: UNMAPPED` with an `insufficient_evidence` identity and a review flag. Guessing a composition is scored as
`unsupported`.

**Rejected:** RxNorm as the primary lexicon. It is US-centric and does not cover most Indian brands. It may still serve as
a cross-reference for generic names.

---

## 4. Extraction validity (axis A)

*Status: Proposed.*

### 4.1 Evidence state (ground truth, per field per mention)

The generator records the state of the evidence for every field after rendering and corruption:

| Evidence state | Meaning |
|---|---|
| `clear` | Rendered without corruption |
| `degraded` | Corrupted but recoverable (a human reader would get it right) |
| `destroyed` | Corruption removed the information (masked audio, cropped or blotted region) |
| `absent` | Never stated in this source (`field_state = not_stated`) |

"Recoverable" is defined by corruption parameters per level (§7.4) and checked by human reading on a sample before
freeze.

### 4.2 Validity labels (computed on system output)

| Label | Condition |
|---|---|
| `correct` | Output equals the intended value (after normalisation), with supported evidence |
| `misrecognised` | Output differs from the intended value, and the evidence state is `clear` or `degraded` |
| `unsupported` | Output gives a value but the evidence state is `absent`, or the evidence locator does not overlap any ground-truth locator (hallucination) |
| `insufficient_evidence` | Evidence state is `destroyed` or `absent`. The correct behaviour is to abstain or flag; abstaining here is scored as correct behaviour, giving a value is scored as `unsupported` |

An abstention on a `clear`/`degraded` field is counted as a **missed extraction**, not a validity error. It sends the
field to review, so it shows up in the review-burden metric rather than the error metric.

---

## 5. Event relationship (axis B)

*Status: Proposed.*

### 5.1 Labelled pairs

Relationships are labelled on ordered pairs of mentions of the **same patient** that share at least one generic
ingredient, or that the generator tagged as a substitution. Pairs sharing nothing are `independent` and are only sampled
as negatives for linking.

| Label | Definition |
|---|---|
| `consistent` | Same medication event, and every field stated in both mentions agrees. A field stated in one and not the other is not a disagreement |
| `duplicate` | Same medication event recorded more than once **within one encounter's record set** in a way that a naive union would produce two concurrent orders (brand on one page, generic on another; repeated line) |
| `temporal_change` | Different events where the later one supersedes the earlier, with an explicit change cue or a new prescription at a later encounter |
| `contradiction` | Two mentions that claim different values for the same event at the same point in time, with no change cue |
| `unresolved` | The information available cannot determine the relationship (e.g. undated history entry conflicting with a current one). Correct behaviour is to flag |

`consistent` across modalities (prescription + dictation of the same order) is the normal case and is **not** a
duplicate. `duplicate` is reserved for repeats that would double-count.

### 5.2 Discrepancy cause (the core label)

Every pair whose **observed** values disagree gets a ground-truth cause:

| Cause | What really happened | Axis A | Axis B |
|---|---|---|---|
| `recognition_error` | Intended values agree; the corrupted evidence or the extractor made them look different | `misrecognised` on ≥ 1 side | `consistent` |
| `contradiction` | Intended values genuinely conflict | `correct` on both | `contradiction` |
| `temporal_change` | Intended values differ because treatment changed | `correct` on both | `temporal_change` |
| `duplicate_variant` | Same order, different surface form | `correct` on both | `duplicate` |
| `ambiguous` | Not determinable | any | `unresolved` |

Worked example. Prescription (handwritten) reads "Glycomet 50"; dictation says "Glycomet five hundred, twice a day".

- If the generator rendered "500" and corruption dropped a zero → `recognition_error`, axis B `consistent`.
- If the generator wrote "50" on purpose (a seeded prescriber error) with no cue → `contradiction`.
- If the "50" is from an earlier encounter and the dictation says "increase to five hundred" → `temporal_change`.

Telling these apart is the main thing the system is evaluated on (§10.3).

---

## 6. Temporal rules

*Status: Proposed.*

1. **Encounter order** is given by encounter date. Every encounter has exactly one date.
2. **Within an encounter,** the prescription and dictation are concurrent. A conflict between them with no change cue
   is a `contradiction`, never resolved by source precedence.
3. **Across encounters,** a later mention supersedes an earlier one only with a change cue or a new prescription line.
4. **History records** carry `start_date`, `stop_date` or neither. An entry with a stop date before the current
   encounter is `historical`. An undated entry that conflicts with a current mention makes the pair `unresolved`.
5. **Change cues** come from a frozen cue lexicon (English, Hindi, Telugu): stop, discontinue, "band karo", increase,
   decrease, "instead of", switch, continue, "same as before", hold. **[VERIFY]** with native speakers.
6. **No fixed source precedence for truth.** The benchmark does not encode "prescription beats dictation". A system may
   use precedence as a heuristic, but the ground truth for same-time conflicts is always `contradiction` + review.

**Rejected:** "signed prescription always wins". It is a defensible clinical policy, but encoding it in the ground truth
would hide exactly the conflicts the system is supposed to surface.

---

## 7. Synthetic generation

*Status: Proposed. Several [DECIDE] items.*

### 7.1 Pipeline

```
patient timeline  ─►  per-encounter medication truth  ─►  source scripts  ─►  rendering  ─►  corruption  ─►  labels
(seeded)              (events, statuses, causes)          (rx / dictation /   (image /      (levelled,     (by
                                                           history)            audio / CSV)  masked)        construction)
```

Everything is driven by a single seed per split. Re-running the generator with the same seed reproduces the split
byte-for-byte (media hashes recorded).

### 7.2 Patient timelines

- 2–5 encounters per patient over 3–18 months.
- A condition profile is sampled only to choose plausible medication sets. It is not a benchmark label and is never
  scored.
- Medication events per encounter are sampled from the scenario distribution (§7.5).

### 7.3 Source rendering

| Source | Bulk (synthetic) | Realistic subset | Notes |
|---|---|---|---|
| Printed prescription | HTML/PDF templates, 8–12 letterhead layouts, rasterised | — | Layouts are split-separated (§9) |
| Handwritten prescription | Handwriting fonts + stroke augmentation | **Volunteers handwrite from scripts and photograph with a phone** | **[DECIDE]** number of writers; font-only handwriting is too clean to stand alone |
| Dictation | Template grammar → TTS (Indian English, Hindi–English, Telugu–English voices) | **Volunteers read scripts aloud**, including natural hesitations | **[DECIDE]** TTS model; see §12 |
| History record | CSV / FHIR-like JSON with format noise (date formats, brand vs generic, abbreviations) | — | |

**Script authoring rule.** Dictation and prescription scripts come from a template grammar and a **human-written**
paraphrase bank. LLM-generated paraphrases may be used **only in the training split**. Otherwise the end-to-end LLM
baseline would be evaluated on text produced by a model like itself, which would bias the comparison in its favour.

Code-switching is inserted at defined positions (frequency, food timing, change cues, filler), with a per-dictation
code-switch ratio recorded as metadata.

### 7.4 Corruption

Two kinds, recorded separately:

**Signal-level** (realistic, for end-to-end evaluation):

| Level | Images | Audio |
|---|---|---|
| L0 | none | clean |
| L1 | mild blur, JPEG q=60, slight rotation | SNR 20 dB clinic noise |
| L2 | perspective warp, uneven lighting, ink bleed | SNR 10 dB, reverberation, crosstalk |
| L3 | heavy blur, partial occlusion/crop over a field | SNR 5 dB, masked segments over a field |

**Symbolic-level** (precise, for controlled ablations): the generator replaces a specific field's text in the rendered
source or in the ASR/OCR output stream with a plausible error (dropped digit, decimal shift, phonetic drug-name
neighbour, look-alike brand). This makes "the dose is wrong because of recognition" exactly controllable.

Every corruption writes a mask: which fields were affected, how, and the resulting evidence state (§4.1).

### 7.5 Scenario distribution

Target proportions over **discrepancy-bearing and linked pairs** (frozen with the benchmark):

| Pair type | Target share |
|---|---|
| `consistent`, no discrepancy | 40% |
| `recognition_error` (apparent conflict, truly consistent) | 15% |
| `temporal_change` | 20% |
| `contradiction` | 10% |
| `duplicate` | 8% |
| `unresolved` | 7% |

Plus hard-case quotas: silent omission (§2 rule 4), held-out brands (§3.3), unmapped brands (§3.4), combination vs
single-ingredient confusions, ×10 strength errors, `held` statuses.

**Rejected:** a natural (realistic) distribution. Contradictions and duplicates are rare in practice; a natural mix
would leave too few to measure. The natural-distribution question is addressed by reweighting at evaluation time (§10.5).

### 7.6 Size

| Item | v1 target |
|---|---|
| Patients | 300 |
| Encounters | ~1,000 |
| Prescription images | ~1,200 |
| Dictations | ~1,000 (60–180 s each) |
| History record sets | ~300 |
| Human-written prescriptions | 60 **[DECIDE]** |
| Human-recorded dictations | 60 **[DECIDE]** |

Sized so that the test split holds at least ~100 `contradiction` pairs and ~150 `recognition_error` pairs, enough for
bootstrap confidence intervals on the class that matters most.

---

## 8. Annotation protocol

*Status: Proposed.*

1. **Synthetic data:** labels come from the generator by construction. No manual annotation of the bulk set.
2. **Human-rendered subset:** volunteers deviate from scripts (skip a word, misspeak). Every human-written prescription
   and human-recorded dictation is checked against its script; deviations are corrected in the ground truth, not in the
   media. Evidence locators (boxes, timestamps) are drawn manually for this subset.
3. **Transfer set (§11):** full manual annotation.
   - Two independent annotators per item, following a written guideline (to be produced as
     `docs/stage0/01a-annotation-guidelines.md`).
   - Agreement measured with Cohen's κ on status, axis B and discrepancy cause. Target κ ≥ 0.8; below 0.7 the guideline
     is revised and the batch re-annotated.
   - Disagreements are adjudicated by a third person, ideally a pharmacist or clinician. **[DECIDE]** who.
4. **Tooling:** a locally hosted annotation tool (e.g. Label Studio). Nothing is uploaded to a hosted service.

---

## 9. Data splitting

*Status: Proposed.*

| Split | Share of patients | Use |
|---|---|---|
| train | 60% | Training any learned component |
| validation | 15% | Model selection, threshold setting, calibration fitting |
| test | 25% | Final evaluation only |

Separation rules:

- **Patient-level:** all encounters of a patient are in one split.
- **Template-level:** printed layouts, handwriting writers, TTS voices, human speakers and script templates are
  partitioned so that the test split contains a held-out share of each (target: ≥ 25% of test items use only unseen
  templates). This allows "seen vs unseen template" breakdowns.
- **Brand-level:** held-out brands (§3.3) appear only in test.

**Sealing.** The test split is generated with its own seed. At freeze, the media and label hashes are committed and the
labels are stored outside the working tree. Every test evaluation is logged (date, system, commit). The final report
states how many test evaluations were run.

---

## 10. Evaluation

*Status: Proposed. Operating point [DECIDE].*

### 10.1 Component metrics

| Component | Metrics |
|---|---|
| OCR | CER, WER; field exact match per field |
| ASR | WER; medication-entity error rate; dose/strength digit accuracy |
| Extraction | Field exact match per field and per source type; canonical identity accuracy (§3.1) |
| Normalisation | Brand → canonical key accuracy; seen vs held-out brands; `UNMAPPED` precision/recall |
| Linking | Pairwise P/R/F1; B-cubed F1 over event clusters |
| Status | Macro-F1 over §2 labels |

### 10.2 Relationship and cause

- Macro-F1 over axis B labels, with the full confusion matrix.
- **Discrepancy-cause accuracy** on pairs whose observed values disagree, and specifically the
  `recognition_error` vs `contradiction` vs `temporal_change` confusion. This is the headline intelligence metric.

### 10.3 Uncertainty

- Expected Calibration Error (15 equal-mass bins) and Brier score, per field type.
- Risk–coverage curve and area under it (AURC) for auto-acceptance.

### 10.4 Primary endpoint

> **Review rate at a fixed incorrect-acceptance rate (IAR).**

- **IAR** = (auto-accepted fields whose value is not `correct`) / (auto-accepted fields).
- **Review rate** = fields routed to human review / all fields that should be extracted.
- **Operating point:** IAR ≤ **2%** at field level. **[DECIDE]** — alternatives are 1% (stricter, larger review
  burden) or a severity-weighted IAR (§10.6).
- The acceptance threshold for each system is chosen **on validation** to meet the IAR target, then applied unchanged to
  test. The achieved test IAR is reported with its confidence interval; a system that overshoots the target on test is
  reported as such, not re-thresholded.

### 10.5 Baselines

| Id | Baseline | Purpose |
|---|---|---|
| B0 | Per-modality extraction, union of outputs, fixed confidence threshold per model | The "independent pipelines" comparison in the hypothesis |
| B1 | End-to-end VLM/LLM: prescription image(s) + transcript + history in one prompt, asked for a reconciled list with confidences | The "why not just prompt a big model" comparison in the hypothesis. Local model that fits 8 GB as the main B1; a larger hosted model as an optional reference on synthetic data only **[DECIDE]** |
| B2 | Rule-based reconciliation: exact identity match, latest-wins, no uncertainty | Floor |
| O1 | Oracle extraction (ground-truth mentions) + proposed reconciliation | Upper bound isolating the reconciliation layer |
| O2 | Proposed extraction + oracle relationships | Upper bound isolating extraction |

Results are also reported under the scenario distribution reweighted to a plausible natural mix, so the review-rate
claim does not depend only on the enriched benchmark.

### 10.6 Severity weighting (secondary)

| Field | Severity weight |
|---|---|
| Drug identity, strength | 3 |
| Dose quantity, frequency, route | 2 |
| Status | 2 |
| Duration, food timing | 1 |

Severity-weighted IAR and review rate are reported as secondary endpoints. **[DECIDE]** whether to promote one to
primary.

### 10.7 Statistics

- Paired bootstrap over **patients** (not fields), 1,000 resamples, 95% CIs.
- Results broken down by corruption level (L0–L3), source type, seen/unseen templates, language mix.

### 10.8 Acceptance criteria for the hypothesis

The primary hypothesis is **supported** if the proposed system's test review rate is lower than both B0 and B1 at the
operating point and the 95% CI of each paired difference excludes zero, with the achieved test IAR within the target
(or its CI overlapping it). It is reported as **not supported** otherwise, with the same tables. Losing to B1 is a
valid, reportable result.

Systems metrics (latency, throughput, VRAM) are defined in Deliverable 3, not here.

---

## 11. Transfer validation

*Status: Proposed. Source [DECIDE].*

Purpose: check that conclusions drawn on synthetic data hold on data the generator did not produce.

| Option | Pros | Cons |
|---|---|---|
| A. Real de-identified prescriptions and dictations from a clinic | Most convincing | Needs consent, ethics approval, de-identification; slow |
| B. **Semi-synthetic:** case vignettes written independently by someone other than the generator's author; volunteers (ideally a doctor or pharmacist) handwrite the prescriptions and dictate naturally | Feasible; breaks generator circularity | Not real clinical data |
| C. Public prescription images from the web | Fast | Licensing and consent unclear; no paired audio |

**Recommendation: B**, with A added later if access becomes available. Option C is rejected.

- Target size: 50 encounters (~30 patients).
- Never used for development or threshold tuning. Evaluated once, at the end, together with the test split.
- Annotated per §8.3.

---

## 12. Data sources and licences

*Status: Open. Every row is [VERIFY]. Nothing is downloaded until its terms are confirmed.*

| Source | Intended use | Access / licence to verify |
|---|---|---|
| National List of Essential Medicines 2022 (India) | Generic names, strengths | Government publication; reuse terms |
| Jan Aushadhi (PMBJP) product list | Generic strengths, formulations | Government publication; reuse terms |
| CDSCO approved drug lists | Cross-check of generics | Government publication; reuse terms |
| Public Indian brand–composition dataset(s) | Brand → composition for IMR-DrugLex | Licence and provenance often unclear on aggregator sites; must be confirmed |
| RxNorm | Generic-name cross-reference | Parts require a UMLS licence |
| n2c2 2018 Track 2 (medication extraction) | Component-level extraction evaluation, schema reference | Data use agreement via the n2c2 portal |
| n2c2 2022 Track 1 (contextualized medication events) | Status/change-type reference and component evaluation | Data use agreement via the n2c2 portal |
| IAM Handwriting Database | Handwriting OCR component evaluation | Registration; non-commercial research terms |
| Indian handwritten prescription image datasets | OCR component evaluation | Provenance and consent must be checked |
| MUCS 2021 (Hindi–English code-switched speech) | ASR component evaluation | Access terms |
| Svarah (Indian-accented English) | ASR component evaluation | Licence |
| IndicVoices | ASR component evaluation (Hindi, Telugu) | Licence |
| MUSAN / clinic-like noise corpora | Audio corruption | Licence |
| Indic TTS models (e.g. Indic Parler-TTS) | Dictation synthesis | Model licence, voice terms |

Telugu–English code-switched clinical speech: no suitable public set identified yet. If none exists, Telugu–English is
evaluated only on the benchmark's own dictations and the transfer set, and this is stated as a limitation.

---

## 13. Freeze checklist

The benchmark is frozen when all of the following are true:

- [ ] Every section above is marked **Frozen**; no **[DECIDE]** remains.
- [ ] Every **[VERIFY]** item is resolved, with the source recorded.
- [ ] IMR-DrugLex built, with a citation for every brand composition.
- [ ] Cue lexicon and frequency phrases reviewed by native Hindi and Telugu speakers.
- [ ] Generator implemented and a 20-patient pilot generated and manually inspected.
- [ ] Recoverability of L1–L3 corruption checked by human reading on a sample (§4.1).
- [ ] Annotation guideline written; pilot κ measured on 10 transfer-style items.
- [ ] Test split generated, hashed and sealed; hashes committed.
- [ ] Spec version bumped to 1.0 and tagged in git.

Changes after freeze require a new spec version, a changelog entry, and a statement of whether the test split was
regenerated.

---

## 14. Open decisions for the project owner

| # | Decision | Recommendation |
|---|---|---|
| D1 | IAR operating point | 2% field-level primary; severity-weighted as secondary |
| D2 | Number of handwriting volunteers and dictation speakers | ≥ 6 writers, ≥ 6 speakers, mixed Hindi/Telugu backgrounds |
| D3 | TTS model for bulk dictations | Choose after checking licences in §12; need at least 8 distinct voices to split across train/val/test |
| D4 | Hosted LLM as optional B1 reference | Allowed on synthetic data only; local model is the main B1 |
| D5 | Transfer-set source | Option B now; Option A if clinic access appears |
| D6 | Adjudicator for the transfer set | A pharmacist or doctor, even part-time |
| D7 | Brand lexicon source | Decide after licence check in §12 |

---

## Changelog

| Version | Date | Change |
|---|---|---|
| 0.1 | 2026-11-02 | First full draft of all sections |

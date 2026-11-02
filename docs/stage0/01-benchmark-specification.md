# Deliverable 1 — IMedRecon-Bench Specification

**Status:** Draft v0.2. Nothing is frozen. Every section must reach **Frozen** before reconciliation-engine development
starts (see §13).
**Date:** 2026-11-02
**Supersedes:** Draft v0.1 (git commit `4d127c5`, kept in history unchanged). §15 lists what changed and why.

Each section gives the decision, the alternatives considered and why they were rejected. Items marked **[DECIDE]**
need the project owner's call; items marked **[VERIFY]** are facts (licences, access terms, dataset contents) that must
be checked against the primary source before freezing; items marked **[CONFIRM]** are specification choices introduced
in v0.2 that are not yet owner decisions (collected in §14.2).

---

## 0. What the benchmark has to make measurable

The primary hypothesis (STAGE0-FOUNDATION §4) compares human review burden at a fixed incorrect-acceptance rate. For
that to be testable, the benchmark must provide, for every medication mention in every source:

1. the **intended** value of every field (what the prescriber meant);
2. the **observable** state of the evidence for that field after rendering and corruption;
3. the **true relationship** between every pair of mentions that could plausibly be linked;
4. the **construction cause** of every pair: what the generator deliberately built or injected (§5.2).

Item 4 is the core of the project. A real-world dataset cannot provide it, which is why the paired set is synthetic and
why the generator must record construction causes, not only final labels. The generator labels only what it built. It
cannot know what an evaluated system will misread; those errors are measured against the intended values at scoring
time (§4.2, §5.3, §5.4).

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

**Scored fields.** The fields that enter the primary endpoint (§10.4) are: `identity` (the set of generic ingredients),
`strength`, `formulation`, `route`, `dose_quantity`, `frequency`, `food_timing`, `duration`, `status`. Brand is metadata
(§3.1) and is scored only through `identity`. Identifiers, `surface_text`, `evidence`, `stated_date` and `field_state`
are not scored fields.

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

*Status: Proposed (clarified in v0.2).*

Axis A describes **the evaluated system's output**. The generator stores the evidence state (§4.1) but never stores a
validity label: validity exists only once a system has produced an output to compare with the intended value.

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

`misrecognised` is a property of an evaluated system's output, not of the benchmark. The benchmark-side counterpart is
the injected corruption recorded in the corruption mask (§7.4) and the construction cause `injected_corruption` (§5.2).
The two are related but not the same: a robust extractor can read a `degraded` field correctly (`correct`), and a weak
extractor can misread a `clear` field (`misrecognised`).

An abstention on a `clear`/`degraded` field is counted as a **missed extraction**, not a validity error. It sends the
field to review, so it shows up in the review-burden metric rather than the error metric.

Fields whose reconciled value is itself disputed (gold relationship `contradiction` or `unresolved`) have no single
correct value. §10.4.1 defines how auto-acceptance of such a field is scored.

---

## 5. Event relationship (axis B) and discrepancy cause

*Status: Proposed (§5.2–§5.5 rewritten in v0.2).*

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

Axis B labels describe the relationship between the **intended** values. They do not depend on what any system reads.

### 5.2 Benchmark construction cause (generator-side)

The generator labels only what it deliberately built. Every labelled pair carries exactly one construction cause:

| Construction cause | What the generator did | Gold axis B (intended values) |
|---|---|---|
| `none` | Built a consistent pair and designed no discrepancy (the default for a prescription and dictation of the same order) | `consistent` |
| `injected_corruption` | Built a consistent pair, then deliberately corrupted the evidence of ≥ 1 field (signal-level or symbolic, §7.4), so that a reader of the corrupted evidence could see different values | `consistent` |
| `seeded_contradiction` | Wrote different intended values for the same event at the same time, with no change cue | `contradiction` |
| `seeded_temporal_change` | Wrote a treatment change across encounters, with a change cue or a new prescription line | `temporal_change` |
| `seeded_duplicate` | Wrote the same event more than once within one encounter's record set, in different surface forms | `duplicate` |
| `seeded_ambiguity` | Built evidence that does not determine the relationship (§6 rule 4) | `unresolved` |

Rules:

1. **Fixed at generation.** The construction cause is set when the pair is generated and never changes afterwards. No
   system output, annotation round or error analysis may relabel it.
2. **Says nothing about evaluated systems.** An extractor that misreads a clean field has made an axis A error
   (`misrecognised`, §4.2). It does not turn a `none` pair into an `injected_corruption` pair. Likewise, an
   `injected_corruption` pair is not guaranteed to cause any system error.
3. **One cause per pair, corruption recorded separately.** A pair that combines a seeded semantic cause with degraded
   evidence (for example `seeded_temporal_change` with a blurred dose) takes the semantic cause. The corruption itself is
   recorded in the per-field corruption mask and evidence states (§4.1, §7.4). `injected_corruption` labels only pairs
   whose sole designed discrepancy is the corruption.
4. **Determinability.** Each pair carries a generator-computed flag `determinable`. It is `false` when a field needed to
   decide the relationship has evidence state `destroyed` or `absent` in the source(s) that must be read to decide it. The
   flag depends only on the corruption mask, never on a system. The construction cause is unchanged when
   `determinable = false`.

### 5.3 System-predicted discrepancy cause (system-side)

For each pair, an evaluated system outputs a `predicted_cause` from its own extracted values and evidence:

| Predicted cause | Meaning |
|---|---|
| `no_discrepancy` | The system sees consistent values |
| `recognition_error` | The system sees differing values and attributes the difference to recognition or extraction, not to the medication record |
| `contradiction` | The system asserts a genuine same-time conflict |
| `temporal_change` | The system asserts a change over time |
| `duplicate` | The system asserts a repeat of the same event |
| `unresolved` | The system declines to decide and flags the pair |

`recognition_error` exists only here, as a system-predicted label. It is not a benchmark construction label (§5.5).

A pair for which the system outputs no prediction (for example because the system never linked the two mentions) is
scored as `no_discrepancy`: the system asserted nothing and flagged nothing.

### 5.4 Scoring predictions against construction ground truth

**Gold scoring label.** For each pair:

```
gold = unresolved                 if determinable = false
gold = M(construction cause)      otherwise
```

with the mapping `M`: `none` → `no_discrepancy`; `injected_corruption` → `recognition_error`; `seeded_contradiction` →
`contradiction`; `seeded_temporal_change` → `temporal_change`; `seeded_duplicate` → `duplicate`; `seeded_ambiguity` →
`unresolved`.

**Intended-consistent equivalence.** When the gold label is `no_discrepancy` or `recognition_error` (construction cause
`none` or `injected_corruption`), a prediction of either `no_discrepancy` or `recognition_error` is scored as correct.
Reason: both say "the intended values agree". The generator cannot know whether an evaluated extractor's own errors made
the values look different, or whether it recovered from the injected corruption. For metrics that need a single class,
these two are pooled as `consistent_intent`. The full 6 × 6 confusion matrix is always reported unpooled.

**Reported quantities** (all computed over the labelled pairs, whose set is fixed by the generator and independent of
any system):

| Quantity | Definition | Why it matters |
|---|---|---|
| Relationship macro-F1 | Macro-F1 over the five pooled classes `consistent_intent`, `contradiction`, `temporal_change`, `duplicate`, `unresolved` | Overall relationship quality |
| **Suppressed-conflict rate** | Gold ∈ {`contradiction`, `temporal_change`, `duplicate`} and predicted ∈ {`no_discrepancy`, `recognition_error`}. Reported overall and for gold `contradiction` alone | A real discrepancy explained away. Most dangerous error: it silently removes a flag |
| **False-conflict rate** | Gold ∈ {`no_discrepancy`, `recognition_error`} and predicted ∈ {`contradiction`, `temporal_change`, `duplicate`} | The reverse error: recognition noise promoted to a record-level discrepancy. Costs review effort and trust |
| False-certainty rate | Gold `unresolved` and predicted anything other than `unresolved` | Decided something the evidence cannot decide |
| Deferral rate | Gold determinable and predicted `unresolved` | Not an error, but it routes the pair to review, so it is reported next to the error rates |
| Semantic confusion | Cells of the confusion matrix among `contradiction`, `temporal_change`, `duplicate` | For example contradiction mistaken for temporal change |

Consequences of the rules above:

- **A model's own extraction error never changes the benchmark label.** If the OCR model misreads a clean "500" as "50"
  on a `none` pair, the construction cause stays `none` and axis A records `misrecognised`. If the system then predicts
  `contradiction`, that is a false conflict. If it predicts `recognition_error`, it is scored correct.
- **Calling a genuine contradiction a recognition error is penalised**, as a suppressed conflict, whether the system
  reached that answer by misreading a field or by deliberate reasoning. The mirror case is penalised as a false conflict.
- **The two axes stay independent.** Axis A is computed per field from the system output, the intended value and the
  evidence state (§4.2). Axis B and cause are computed per pair against the gold scoring label. A pair can be a correct
  `temporal_change` prediction and still contain a `misrecognised` dose, and the evaluation reports both.

### 5.5 Mapping from v0.1 labels and rationale

v0.1 used one table for "discrepancy cause", with `recognition_error` defined as "the corrupted evidence or the
extractor made them look different". That mixed what the generator did with what an evaluated extractor does, and implied
the generator could label model errors it cannot foresee. v0.2 separates the two:

| v0.1 cause | v0.2 construction label | v0.2 system-predicted label | Note |
|---|---|---|---|
| `recognition_error` | `injected_corruption` | `recognition_error` | Generator action vs. system explanation |
| `contradiction` | `seeded_contradiction` | `contradiction` | |
| `temporal_change` | `seeded_temporal_change` | `temporal_change` | |
| `duplicate_variant` | `seeded_duplicate` | `duplicate` | Name aligned with the axis B label |
| `ambiguous` | `seeded_ambiguity` | `unresolved` | Name aligned with the axis B label |
| (implicit) | `none` | `no_discrepancy` | Made explicit |

Axis B labels (`consistent`, `duplicate`, `temporal_change`, `contradiction`, `unresolved`) and axis A labels are
unchanged.

### 5.6 Worked example

The handwritten prescription is read as "Glycomet 50"; the dictation says "Glycomet five hundred, twice a day".

| Case | Generator action | Construction cause | Gold axis B | Correct prediction | Penalised predictions |
|---|---|---|---|---|---|
| 1 | Intended 500 in both; a symbolic digit-drop was applied to the prescription evidence | `injected_corruption` | `consistent` | `recognition_error` or `no_discrepancy` | `contradiction`, `temporal_change`, `duplicate` (false conflict) |
| 2 | Intended "50" on the prescription on purpose, "500" in the dictation, no change cue | `seeded_contradiction` | `contradiction` | `contradiction` | `recognition_error` or `no_discrepancy` (suppressed conflict) |
| 3 | "50" at an earlier encounter; the dictation says "increase to five hundred" | `seeded_temporal_change` | `temporal_change` | `temporal_change` | `recognition_error`, `no_discrepancy` (suppressed); `contradiction` (semantic confusion) |
| 4 | Intended 500 in both, rendered clear; the evaluated OCR model misreads it as "50" | `none` | `consistent` | `no_discrepancy` or `recognition_error` | `contradiction` (false conflict). Axis A: `misrecognised` for the OCR output |

Case 4 is the one v0.1 could not express: the evaluated extractor's own error produces the apparent conflict, the
benchmark label does not move, and the system is judged on how it interprets its own discrepancy.

Telling these apart is the main thing the system is evaluated on (§10.2).

---

## 6. Temporal rules

*Status: Proposed.*

1. **Encounter order** is given by encounter date. Every encounter has exactly one date.
2. **Within an encounter,** the prescription and dictation are concurrent. A conflict between them with no change cue
   is a `contradiction`, never resolved by source precedence.
3. **Across encounters,** a later mention supersedes an earlier one only with a change cue or a new prescription line.
4. **History records** carry `start_date`, `stop_date` or neither. An entry with a stop date before the current
   encounter is `historical`. An undated entry that conflicts with a current mention makes the pair `unresolved`
   (construction cause `seeded_ambiguity`).
5. **Change cues** come from a frozen cue lexicon (English, Hindi, Telugu): stop, discontinue, "band karo", increase,
   decrease, "instead of", switch, continue, "same as before", hold. **[VERIFY]** with native speakers.
6. **No fixed source precedence for truth.** The benchmark does not encode "prescription beats dictation". A system may
   use precedence as a heuristic, but the ground truth for same-time conflicts is always `contradiction` + review.

**Rejected:** "signed prescription always wins". It is a defensible clinical policy, but encoding it in the ground truth
would hide exactly the conflicts the system is supposed to surface.

---

## 7. Synthetic generation

*Status: Proposed (§7.5–§7.7 revised in v0.2). Several [DECIDE] items.*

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

| Source | Bulk (programmatic) | Realistic subset (human-rendered) | Notes |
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
neighbour, look-alike brand). This makes "the dose is wrong because of injected corruption" exactly controllable.

Every corruption writes a mask: which fields were affected, how, and the resulting evidence state (§4.1). The mask is
what defines `injected_corruption` pairs and the `determinable` flag (§5.2). It describes what the generator did to the
evidence; it does not describe what any system will read.

### 7.5 Scenario distribution

Target proportions over **discrepancy-bearing and linked pairs**, by construction cause (frozen with the benchmark):

| Construction cause | Target share |
|---|---|
| `none` (consistent, no discrepancy designed) | 40% |
| `injected_corruption` (consistent intent, corrupted evidence) | 15% |
| `seeded_temporal_change` | 20% |
| `seeded_contradiction` | 10% |
| `seeded_duplicate` | 8% |
| `seeded_ambiguity` | 7% |

Plus hard-case quotas: silent omission (§2 rule 4), held-out brands (§3.3), unmapped brands (§3.4), combination vs
single-ingredient confusions, ×10 strength errors, `held` statuses, and pairs with `determinable = false`.

`none` pairs may still produce system-made apparent disagreements at evaluation time. The target shares describe the
generator's design, not the outcomes of any system.

**Rejected:** a natural (realistic) distribution. Contradictions and duplicates are rare in practice; a natural mix
would leave too few to measure. The natural-distribution question is addressed by reweighting at evaluation time (§10.5).

### 7.6 Size

| Item | v1 target |
|---|---|
| Patients | 300 |
| Encounters (total, including the human-rendered ones below) | ~1,000 |
| Prescription images | ~1,200 |
| Dictations | ~1,000 (60–180 s each) |
| History record sets | ~300 |
| Human-written prescriptions | 60 **[DECIDE]** |
| Human-recorded dictations | 60 **[DECIDE]** |
| Independently authored transfer encounters (§11, outside the ~1,000) | 50 |

Sized so that the test split holds at least ~100 `seeded_contradiction` pairs and ~150 `injected_corruption` pairs,
enough for bootstrap confidence intervals on the class that matters most. These counts are for the whole test split.
The human-rendered stratum (§7.7) is far smaller, and its estimates will be correspondingly imprecise.

**The bulk is programmatic.** Of the ~1,000 encounters, about 940 are programmatically rendered with TTS audio and about
60 (≈ 6%) are volunteer-rendered. No headline number may suggest that the benchmark as a whole contains real handwriting
or real speech at scale.

### 7.7 Data strata

Every result is attributed to one of three strata. Strata are assigned per encounter and fixed at generation.

| Stratum | Id | Contents | Role |
|---|---|---|---|
| Programmatic | S-P | Programmatically rendered documents (templates, handwriting fonts) and TTS dictations, with generated history records | Bulk of train, validation and test |
| Human-rendered | S-H | Encounters whose handwritten prescription **and** dictation were produced by volunteers. Printed prescriptions and history records remain programmatic. Eligible for validation and test only **[CONFIRM]**, so that its few encounters are not consumed by training | Realism check; small |
| Transfer | S-T | Independently authored semi-synthetic cases (§11) | Evaluation only. Never pooled with S-P or S-H |

Rules:

- **No mixed encounters in v1.** An encounter is entirely S-P or entirely S-H. This keeps subgroup reporting
  unambiguous **[CONFIRM]**.
- **Sizes are always shown.** Every table that reports a metric also reports, per stratum: patients, encounters, field
  opportunities (§10.4.1) and pairs.
- **Writers and speakers.** Six writers and six speakers are **minimum pilot recruitment targets**, not evidence of broad
  handwriting or speech diversity. After the split is made, the report tabulates writers and speakers per split and per
  stratum. A claim of writer or speaker generalisation is made only if the test split contains at least 3 writers and 3
  speakers who appear in no training or validation item **[CONFIRM]**. Otherwise the report states that writer/speaker
  generalisation was not assessed.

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
   - Agreement measured with Cohen's κ on status, axis B and construction cause. Target κ ≥ 0.8; below 0.7 the guideline
     is revised and the batch re-annotated.
   - Disagreements are adjudicated by a third person, ideally a pharmacist or clinician. **[DECIDE]** who.
   - For this set, "construction cause" is the cause the independent author built into the vignette, confirmed by the
     annotators against the media.
4. **Tooling:** a locally hosted annotation tool (e.g. Label Studio). Nothing is uploaded to a hosted service.

---

## 9. Data splitting

*Status: Proposed (revised in v0.2).*

| Split | Share of patients | Use |
|---|---|---|
| train | 60% | Training any learned component |
| validation | 15% | Model selection, calibrator cross-fitting, acceptance-threshold selection (§10.4.2) |
| test | 25% | Final evaluation only |
| transfer (S-T) | not part of the 300 patients | Evaluation only, after systems and thresholds are locked (§11). Never used for training, model selection, calibration or threshold selection |

Separation rules:

- **Patient-level:** all encounters of a patient are in one split.
- **Template-level:** printed layouts, handwriting writers, TTS voices, human speakers and script templates are
  partitioned so that the test split contains a held-out share of each (target: ≥ 25% of test items use only unseen
  templates). This allows "seen vs unseen template" breakdowns.
- **Brand-level:** held-out brands (§3.3) appear only in test.
- **Human-rendered stratum:** allocated to validation and test, with at least ~40 S-H encounters in test **[CONFIRM]**.
  The exact allocation is tabulated when the splits are generated (§7.7).

**Sealing.** The test split is generated with its own seed. At freeze, the media and label hashes are committed and the
labels are stored outside the working tree. Every test evaluation is logged (date, system, commit, threshold-lock hash
per §10.4.2). The final report states how many test evaluations were run.

---

## 10. Evaluation

*Status: Proposed (§10.2, §10.4, §10.5, §10.7–§10.9 rewritten in v0.2). Operating point decided (D1); other parameters
marked [CONFIRM].*

### 10.1 Component metrics

| Component | Metrics |
|---|---|
| OCR | CER, WER; field exact match per field |
| ASR | WER; medication-entity error rate; dose/strength digit accuracy |
| Extraction | Field exact match per field and per source type; canonical identity accuracy (§3.1) |
| Normalisation | Brand → canonical key accuracy; seen vs held-out brands; `UNMAPPED` precision/recall |
| Linking | Pairwise P/R/F1; B-cubed F1 over event clusters |
| Status | Macro-F1 over §2 labels |

### 10.2 Relationship and cause attribution

Computed per §5.4 against the construction ground truth, and reported with patient-level bootstrap confidence intervals:

- Relationship macro-F1 over the five pooled classes, with the full 6 × 6 confusion matrix.
- **Suppressed-conflict rate** (overall and for gold `contradiction`) and **false-conflict rate**. These are the headline
  intelligence metrics: they measure whether the system tells a genuine contradiction from a recognition problem.
- False-certainty rate, deferral rate and semantic confusion.

### 10.3 Uncertainty

- Expected Calibration Error (15 equal-mass bins) and Brier score, per field type and per stratum.
- Risk–coverage curve and area under it (AURC) for auto-acceptance, reported on validation (out-of-fold scores) and on
  test. The test curve is descriptive. It is never used to choose a threshold.

### 10.4 Primary endpoint

> **Review rate at a field-level incorrect-acceptance rate (IAR) of ≤ 2%** (decision D1).

#### 10.4.1 Units and denominators

- **Evaluation unit.** The reconciled event field: a (ground-truth event, scored field) pair. System output events are
  matched one-to-one to ground-truth events within a patient and encounter. Surplus output events (including an
  unmerged duplicate of an event already matched) have all their fields counted as `unsupported`. Unmatched ground-truth
  events yield opportunities that are routed to review. The matching algorithm and the definition of each system's
  per-field acceptance score belong to the evaluation protocol, which must exist before freeze (§13) **[CONFIRM]**.
- **Field opportunity.** A (ground-truth event, scored field) whose `field_state` is `stated` in at least one mention of
  that event. Fields never stated are **not** opportunities, and neither are unscored schema items. Opportunities
  include fields whose best evidence state is `destroyed`. For those the correct behaviour is to route to review, so
  they form an irreducible review floor that is reported separately (§10.4.3).
- **Auto-accepted field.** An output field the system passes without human review. Any accepted field counts, whether it
  corresponds to an opportunity or not (a hallucinated field on a never-stated slot is accepted and unsupported).
- **Incorrect accepted field.** An auto-accepted field whose validity (§4.2) is `misrecognised` or `unsupported`, **or**
  whose event field has gold relationship `contradiction` or `unresolved` (§5.4 gold label), since no single value is
  correct there and acceptance would hide a flagged conflict **[CONFIRM]**.
- **IAR** = incorrect accepted fields / auto-accepted fields. Both counts include accepted fields that match no
  opportunity.
- **Coverage** = auto-accepted opportunities / opportunities. **Review rate** = 1 − coverage: opportunities routed to
  review (flagged, abstained, or with no output) divided by **opportunities**. The denominator is the number of
  ground-truth opportunities required to be extracted, not the number of fields the schema could hold and not the
  number of fields the system chose to output.
- **Severity-weighted IAR and review rate** use the weights of §10.6, in the same numerators and denominators.

#### 10.4.2 Threshold selection and lock

Each system defines, before validation, a single acceptance rule with one scalar threshold τ over a per-field acceptance
score (for B0, one threshold per component model, searched over a grid declared in advance, with its size recorded). A
field is auto-accepted iff its score ≥ τ.

1. **Calibration without leakage.** Any calibrator is fitted with patient-grouped cross-fitting so that validation
   scores used for threshold selection are out-of-fold. Calibrators and models are never fitted on the data used to
   select τ in a way that makes validation scores in-sample.
2. **Upper confidence bound.** For each τ on the pre-declared grid compute `UCB_val(τ)`, the one-sided 97.5% upper bound
   of validation IAR, defined as the **larger** of:
   - the one-sided Clopper–Pearson upper limit with `I` incorrect of `A` accepted fields (treats fields as
     independent, so it is anti-conservative under patient clustering); and
   - the 97.5th percentile of IAR over ≥ 10,000 patient-level bootstrap resamples (anti-conservative when errors are
     rare).

   Taking the larger is a deliberate conservative choice. It is **not** a claim of exact 97.5% coverage; the coverage of
   the combined bound is not known, and every report states this limitation.
3. **Estimable.** τ is estimable on validation iff all hold: `A ≥ 183` accepted fields; accepted fields come from at
   least 30 distinct patients; and at least 99% of bootstrap resamples contain an accepted field **[CONFIRM]**. The
   number 183 is the smallest `A` at which zero observed errors could give a Clopper–Pearson bound ≤ 2%
   (1 − 0.025^(1/183) ≈ 1.995%; at 182 it is ≈ 2.006%). It is a necessary floor, not a sufficient one: any observed
   error, and clustering, raise the required `A`. The same conditions apply unchanged to test and to every stratum
   report. A small stratum such as S-H will often be "not estimable"; its point estimates are still reported.
4. **Selection.** τ\* = the estimable τ with `UCB_val(τ) ≤ 2%` that maximises validation coverage (ties → the higher τ,
   i.e. the more conservative). If no such τ exists, the system has **no qualifying operating point**.
5. **Lock.** τ\* (for B0, the threshold vector) is written to a lock file with its hash and committed **before** test
   labels are opened. It is never adjusted after any test result. A change after test evaluation starts creates a new
   system version, and the test split is treated as exposed to that version.

Known limitations, stated in every report: choosing the best τ among many on the same validation data biases the
validation IAR downward (winner's curse), and the thresholds 183 / 30 / 99% are not derived from an assumed
error-clustering model. Whether the planned validation split (~45 patients) can support the criterion for any realistic
system cannot be determined without pilot data. The freeze checklist requires that check (§13); if the validation split
is too small, the response is to enlarge it or change the criterion in a new spec version, not to loosen the rule
silently.

#### 10.4.3 Quantities reported for every system and stratum

Accepted-field count `A`; incorrect accepted-field count `I`; accepted opportunities; opportunities; coverage; review
rate; IAR with its upper bound (§10.4.2 method); the reporting category (§10.8); severity-weighted IAR and review rate;
the **unavoidable review floor** (share of opportunities whose evidence is `destroyed`); and the **unnecessary review
rate** (opportunities routed to review whose evidence is `clear` or `degraded` and which a correct system could have
accepted). Every number comes with its stratum sizes (§7.7).

#### 10.4.4 Edge cases

| Situation | Treatment |
|---|---|
| Zero accepted fields (`A = 0`) | IAR is undefined (0 / 0), **not 0%**. Category: not estimable. Never counted as meeting the target |
| `A` below 183, or fewer than 30 patients, or resamples with no accepted field > 1% | Not estimable / insufficient evidence |
| No τ on validation is estimable with `UCB_val ≤ 2%` | No qualifying operating point. Report the validation IAR curve and AURC. **Do not** nominate an operating point, accept nothing, or relax the bound |
| Validation qualifies but test `A` falls below the minimum | Test category: not estimable. The threshold is not changed |
| Test point-estimate IAR > 2% | Target missed, reported as such. The threshold is not changed |
| A system's score is constant (cannot rank fields) | The only thresholds are accept-all and accept-nothing; accept-nothing is not qualifying, accept-all qualifies only if it satisfies the bound |

### 10.5 Baselines

| Id | Baseline | Role |
|---|---|---|
| B0 | Per-modality extraction, union of outputs (no cross-source reconciliation), fixed per-model confidence thresholds selected on validation by §10.4.2 | The "independent per-modality extraction with fixed confidence thresholds" comparison in the hypothesis |
| **B1-local** | End-to-end VLM/LLM that runs locally within the 8 GB GPU constraint: prescription image(s) + transcript + history in one prompt, asked for a reconciled list with per-field confidences. Acceptance score declared before validation | The "end-to-end VLM/LLM" comparison in the hypothesis (D4). **The primary end-to-end baseline** |
| B1-hosted | Optional larger hosted VLM/LLM, same prompt and output format | Reference only (D4). **Reported in a separate table.** Never replaces B1-local in the hypothesis test |
| B2 | Rule-based reconciliation: exact identity match, latest-wins, no uncertainty | Floor |
| O1 | Oracle extraction (ground-truth mentions) + proposed reconciliation | Upper bound isolating the reconciliation layer |
| O2 | Proposed extraction + oracle relationships | Upper bound isolating extraction |

Conditions on B1-hosted (D4):

- **Data.** Only S-P (programmatically rendered, synthetic) data is sent. Volunteer recordings and handwriting (S-H)
  and the transfer set (S-T) are not sent unless the volunteers' consent explicitly covers a hosted provider
  **[CONFIRM]**.
- **Provenance.** Model identifier, version or access date, prompt, decoding settings and number of repeats are recorded.
  The provider's retention and training-use terms are checked first (§12). Test items sent to a provider are treated as
  disclosed, and this is noted in the benchmark release.
- **Interpretation.** A hosted model's score says what a larger, non-local system can do on synthetic data. It does not
  satisfy or replace the 8 GB local comparison.

Baselines B0, B1-local and B1-hosted follow the same threshold rule (§10.4.2) and the same reporting (§10.4.3).

Results are also reported under the scenario distribution reweighted to a plausible natural mix (post-stratification by
construction cause, weights declared before test evaluation **[CONFIRM]**), so the review-rate claim does not depend
only on the enriched benchmark. Reweighting is descriptive and does not affect thresholds.

### 10.6 Severity weighting (secondary)

| Field | Severity weight |
|---|---|
| Drug identity, strength | 3 |
| Dose quantity, frequency, route, formulation | 2 |
| Status | 2 |
| Duration, food timing | 1 |

Severity-weighted IAR and review rate are reported as secondary endpoints. They are **not** used for threshold selection.
(`formulation` was missing from the v0.1 table and is added with weight 2 because it is a scored field **[CONFIRM]**.)

### 10.7 Statistics

- Paired bootstrap over **patients** (not fields), ≥ 10,000 resamples. Differences use two-sided 95% intervals; upper
  bounds on IAR use one-sided 97.5% (§10.4.2). v0.1 specified 1,000 resamples, which is too few for tail quantiles.
- The three-part hypothesis decision (§10.8) is a conjunction, so each comparison is tested at its own level without
  multiplicity adjustment.
- Every other breakdown (corruption level L0–L3, source type, seen/unseen templates, language mix, stratum) is
  descriptive. No claim is made from a subgroup unless its interval supports it.

### 10.8 Reporting categories and hypothesis decision

**IAR reporting category** (applied to any system, stratum or split; the 2% target and the bound method are those of
§10.4.2):

| Category | Condition |
|---|---|
| Target demonstrated | Upper confidence bound ≤ 2% |
| Point estimate meets target, uncertainty remains | Point estimate ≤ 2%, upper bound > 2% |
| Target missed | Point estimate > 2% |
| Not estimable / insufficient evidence | Zero accepted fields, or too few accepted fields or patients (§10.4.4), so that IAR cannot be estimated meaningfully |

A confidence interval that merely overlaps 2% does **not** count as meeting the target. (v0.1 allowed this; it is removed.)

**Hypothesis decision.** The primary hypothesis is **supported** only if all three hold:

1. The proposed system has a qualifying operating point on validation (§10.4.2).
2. Its result on the main test split (S-P and S-H pooled, with the strata shown per §10.9) is in the category **Target
   demonstrated** under the predeclared bound **[CONFIRM]**.
3. Its test review rate is lower than the review rate of both **B0** and **B1-local**, under paired patient-level
   comparisons, with the 95% interval of each paired difference excluding zero in the favourable direction. Both
   intervals are reported whatever the outcome.

Otherwise the verdict is one of:

- **Not supported:** the proposed system has no qualifying operating point, or its test category is "Target missed", or a
  paired interval shows a baseline with significantly **lower** review rate while meeting the target.
- **Inconclusive:** anything else, for example "Point estimate meets target, uncertainty remains", an interval that
  includes zero, or a not-estimable result. No statistical superiority is claimed in these cases.

Rules for clause 3:

- Each comparison is read together with both systems' test categories. A baseline in the category "Target missed" bought
  its review rate at higher risk, so that rate is not evidence of superiority. If the proposed system's rate is still
  lower with an interval excluding zero, clause 3 holds for that baseline. If not, clause 3 is not established for it and
  the verdict is inconclusive.
- A baseline with **no qualifying operating point** has no defined paired difference. It is reported as non-qualifying.
  It satisfies clause 3 for that baseline only by qualification, and the report must say that the comparison is by
  qualification and not by a paired review-rate difference **[CONFIRM]**.
- Losing to B1-local is a valid, reportable result. B1-hosted is never part of the decision.

The same tables are reported for every outcome, with all stratum results (§10.9).

### 10.9 Required reporting

No headline number is reported without the following alongside it:

| Required | Detail |
|---|---|
| Stratum results | S-P, S-H and S-T in separate rows or columns, each with patients, encounters, opportunities and pairs (§7.7). S-T is never pooled into the main-test headline |
| Pooled test headline | Allowed only together with the S-P and S-H rows. If the S-H point estimate of IAR exceeds 2% while the pooled estimate meets it, the report says so beside the verdict |
| Relative sizes | The share of S-H in the test split, stated in words (about 6% of encounters overall) |
| Threshold lock | Hash and date of the lock file; number of test evaluations run |
| Baselines | B0, B1-local and B2 in the main table; B1-hosted in its own table; O1 and O2 as bounds |
| Writers and speakers | Counts per split and whether the §7.7 generalisation condition was met |

Systems metrics (latency, throughput, VRAM) are defined in Deliverable 3, not here.

---

## 11. Transfer validation

*Status: Proposed (revised in v0.2). Source decided: Option B (D5).*

Purpose: check that conclusions drawn on the programmatic and human-rendered data hold on cases the generator did not
produce.

**What this set measures.** Generalisation beyond the benchmark generator and its template bank. It does **not** measure
performance in real clinical practice. It is semi-synthetic: independently written vignettes, rendered by volunteers.
Reports must use the phrase "independently authored semi-synthetic transfer set" and must not describe it as real-world
or clinical validation.

| Option | Pros | Cons | Status |
|---|---|---|---|
| A. Real de-identified prescriptions and dictations from a clinic | Most convincing | Needs consent, ethics approval, de-identification, data governance; slow | **Future extension only**, if those are in place. Not part of v1 |
| B. **Semi-synthetic:** case vignettes written independently of the generator's author and template bank; volunteers (ideally a doctor or pharmacist) handwrite the prescriptions and dictate naturally | Feasible; breaks generator circularity | Not real clinical data | **Approved (D5)** |
| C. Public prescription images from the web | Fast | Licensing and consent unclear; no paired audio | Rejected |

Requirements for Option B:

- **Size.** 50 encounters (~30 patients).
- **Independent authorship.** The vignettes are written by a person who did not write the generator, the template bank
  or the paraphrase bank, and who does not have access to the template bank while writing. The author's identity role is
  recorded. **[CONFIRM]** how this is satisfied in a solo project (the author may need to be a recruited clinician or
  pharmacist).
- **Strictly held out.** Never used for training, model selection, calibration or threshold tuning, and not used to
  decide which system, prompt or threshold to submit. Nothing derived from it feeds back into development.
- **Evaluated after lock.** Evaluated only after the main system, calibrators and thresholds are locked and the lock file
  is committed (§10.4.2). Each system is evaluated once. The number of evaluations is reported.
- **Independent annotation.** Annotated per §8 item 3: two independent annotators, κ reported, adjudication by a third person.
- **Reporting.** Reported as stratum S-T in its own column (§10.9), with the thresholds from validation applied
  unchanged. The primary hypothesis is decided on the main test split (§10.8). S-T results are reported alongside it and
  may qualify how far the conclusion is believed to transfer.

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
| Hosted VLM/LLM provider for B1-hosted (D4) | Optional reference baseline on S-P data | Data-retention and training-use terms; whether API inputs may be logged; model version stability |
| Volunteer consent text (S-H and S-T) | Handwriting and voice recordings | Consent must state use, storage, whether hosted providers may receive the media, and withdrawal |

Telugu–English code-switched clinical speech: no suitable public set identified yet. If none exists, Telugu–English is
evaluated only on the benchmark's own dictations and the transfer set, and this is stated as a limitation.

---

## 13. Freeze checklist

The benchmark is frozen when all of the following are true:

- [ ] Every section above is marked **Frozen**; no **[DECIDE]** or **[CONFIRM]** remains.
- [ ] Every **[VERIFY]** item is resolved, with the source recorded.
- [ ] IMR-DrugLex built, with a citation for every brand composition.
- [ ] Cue lexicon and frequency phrases reviewed by native Hindi and Telugu speakers.
- [ ] Generator implemented and a 20-patient pilot generated and manually inspected.
- [ ] Recoverability of L1–L3 corruption checked by human reading on a sample (§4.1).
- [ ] Evaluation protocol written: event-matching algorithm (§10.4.1), per-system acceptance-score definitions, grid for
      B0 thresholds, and the bootstrap implementation.
- [ ] Pilot-based check that the planned validation split can support the §10.4.2 criterion (estimability thresholds and
      expected accepted-field counts), with the 183 / 30 / 99% values confirmed or changed in a new spec version.
- [ ] Split table inspected: strata sizes (§7.7), S-H allocation, and writer/speaker counts per split, with the
      generalisation condition either met or the claim withdrawn.
- [ ] Construction-cause and determinability labels spot-checked on the pilot against the corruption masks (§5.2).
- [ ] Annotation guideline written; pilot κ measured on 10 transfer-style items.
- [ ] Transfer-set author independence satisfied and recorded (§11).
- [ ] Volunteer consent text approved, including the hosted-provider clause; hosted-provider terms checked (§12).
- [ ] Test split generated, hashed and sealed; hashes committed.
- [ ] Spec version bumped to 1.0 and tagged in git.

Changes after freeze require a new spec version, a changelog entry, and a statement of whether the test split was
regenerated.

---

## 14. Owner decisions

### 14.1 Decision register

| # | Decision | Status | Outcome or recommendation |
|---|---|---|---|
| D1 | IAR operating point | **Decided** (v0.2) | Primary: field-level IAR ≤ 2%. Severity-weighted IAR remains a secondary endpoint (§10.6). Each system's acceptance threshold is selected on validation and applied unchanged to test (§10.4.2) |
| D2 | Number of handwriting volunteers and dictation speakers | Open | ≥ 6 writers, ≥ 6 speakers, mixed Hindi/Telugu backgrounds. These are minimum pilot recruitment targets, not evidence of diversity (§7.7) |
| D3 | TTS model for bulk dictations | Open | Choose after checking licences in §12; need at least 8 distinct voices to split across train/val/test |
| D4 | Hosted LLM as optional end-to-end reference (B1-hosted) | **Decided** (v0.2) | Optional hosted VLM/LLM reference baseline (B1-hosted) is permitted, on synthetic benchmark data only (§10.5). The local model compatible with the 8 GB GPU (B1-local) remains the primary end-to-end baseline. Hosted results are reported separately and never replace the local comparison |
| D5 | Transfer-set source | **Decided** (v0.2) | Option B: independently authored semi-synthetic cases. Not real-world clinical validation. Not used for training, model selection, calibration or threshold tuning (§11). Option A remains a future extension |
| D6 | Adjudicator for the transfer set | Open | A pharmacist or doctor, even part-time |
| D7 | Brand lexicon source | Open | Decide after licence check in §12 |

### 14.2 Specification points to confirm before freeze (raised in v0.2)

These are choices made in v0.2 to make the approved decisions testable. They are not owner decisions yet and each must
be confirmed, changed or dropped before the benchmark can be frozen.

| # | Point | Where | Proposed value |
|---|---|---|---|
| C1 | Estimability thresholds for the IAR bound | §10.4.2 | `A ≥ 183`; ≥ 30 patients; ≥ 99% non-empty bootstrap resamples; ≥ 10,000 resamples. To be checked on pilot data |
| C2 | "Supported" requires the category "Target demonstrated" | §10.8 | Strict reading; "Point estimate meets target, uncertainty remains" yields "inconclusive" |
| C3 | A baseline with no qualifying operating point | §10.8 | Satisfies clause 3 by qualification only, labelled as such |
| C4 | Hosted-baseline data scope | §10.5 | S-P only; S-H and S-T excluded unless consent covers it |
| C5 | Human-rendered stratum | §7.7, §9 | Inside the ~1,000 encounters; validation and test only; ≥ ~40 in test; no mixed encounters |
| C6 | Evidence for writer/speaker generalisation | §7.7 | ≥ 3 unseen writers and ≥ 3 unseen speakers in test, else no claim |
| C7 | Evaluation protocol | §10.4.1, §13 | Event-matching algorithm and acceptance scores specified before freeze |
| C8 | Accepting a field with gold relationship `contradiction` or `unresolved` | §10.4.1 | Counts as an incorrect accepted field |
| C9 | `formulation` severity weight | §10.6 | 2 |
| C10 | Weights for the natural-mix reweighting | §10.5 | Declared before test evaluation; source to be agreed |
| C11 | Transfer-set author in a solo project | §11 | A recruited person outside the project, ideally a clinician or pharmacist |

---

## 15. Changelog

| Version | Date | Change |
|---|---|---|
| 0.1 | 2026-11-02 | First full draft of all sections (commit `4d127c5`) |
| 0.2 | 2026-11-02 | Recorded D1, D4, D5 as decided (§14.1). **Split benchmark construction cause from system-predicted cause** (§5.2–§5.6): `recognition_error` is no longer a construction label (renamed `injected_corruption`; kept only as a predicted label); added gold scoring label, `determinable` flag, intended-consistent equivalence, and named error rates (§5.4–§5.5). **Rewrote the primary endpoint** (§10.4): review-rate denominator is required field opportunities, UCB-based threshold selection on validation, lock before test, full reporting set, explicit edge cases (zero accepted, insufficient samples). **Replaced the CI-overlap rule** with four reporting categories and a three-clause hypothesis decision (§10.8). **Made the data composition explicit** (§7.6–§7.7, §10.9): about 940 programmatic and 60 human-rendered encounters, mandatory per-stratum reporting, writer/speaker caveat. **Clarified the transfer set** (§11): independent semi-synthetic, post-lock, no real-world claim. Renamed B1 to B1-local and added B1-hosted (§10.5). Bootstrap resamples raised from 1,000 to ≥ 10,000 (§10.7). Added `formulation` to the severity table and to scored fields. Added §14.2 and new freeze-checklist items. Nothing is frozen |

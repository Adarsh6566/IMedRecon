# Deliverable 1 — IMedRecon-Bench Specification

**Status:** Draft v0.3.6. Nothing is frozen. Every section must reach **Frozen** before reconciliation-engine development
starts (see §13).
**Date:** 2026-11-06
**Supersedes:** Draft v0.3.4 (git commit `de900e3`; v0.3.5 `72480bb` is an audit record, not a specification version), Draft v0.3.3 (git commit `2de37be`), Draft v0.3.2 (`d958123`), Draft v0.3.1 (`5bfa8a8`), Draft v0.3 (`b0d4378`), Draft v0.2 (`a0ff0e6`) and Draft v0.1 (`4d127c5`), all kept in history unchanged. §15 lists
what changed and why.
**Companion documents:** `01b-statistical-design.md` (confidence bounds, threshold selection, sample size),
`01c-statistical-addendum.md` (source factors, ratio-of-totals assumptions, paired interval), `02-evaluation-protocol.md`
(event matching, acceptance scores, scoring) `02b-scorer-fixtures.md` (adversarial test cases for the scorer) `02c-e17-decision-note.md` (options for evidence locators and matching, undecided), `01d-statistical-review-package.md` (the open statistical questions, for external review), `02d-scorer-contract.md` (contract for an independent scorer) `02e-owner-decision-register.md` (decisions that need the owner) and `02f-scorer-policy-resolutions.md` (proposed resolutions for five scorer-policy findings, undecided).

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
| `intended_text` | string | the medication instruction as the prescriber meant it, clean text | The generator's design intent. For volunteer media it is the **script** order (§1.4). Never changed by rendering or corruption |
| `rendered_text` | string | the text or script given to the renderer or volunteer, before any corruption (handwriting-font string, TTS script, history cell, volunteer script) | Differs from `intended_text` only by the rendering style (abbreviation, word order, code-switching) |
| `observed_text` | string | `rendered_text` after symbolic corruption (§7.4), the text that is actually rendered into `media_observed_ref` or stored in a reference stream | Equals `rendered_text` when no symbolic corruption was applied. Not defined for volunteer media |
| `produced_text` | string \| null | **volunteer media only:** the adjudicated transcription of what the volunteer actually wrote or said (§1.4) | `null` for programmatic media |
| `deviation_record` | list | **volunteer media only:** each place where `produced_text` differs from `rendered_text`: field, script value, produced value, type (omitted, substituted, added, reordered) | Empty list if none |
| `media_clean_ref` | ref \| null | the source media as rendered, before any corruption (hash recorded) | `null` for volunteer-produced media (§1.4) |
| `media_observed_ref` | ref | the media a system receives, after corruption (hash recorded) | Equals `media_clean_ref` at level L0 |
| `corruption_mask_ref` | ref | per-field corruption record: operation, parameters, resulting evidence state | §7.4 |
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
(§3.1) and is scored only through `identity`. Identifiers, the text and media representations of §1.4, `evidence`, `stated_date` and `field_state`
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
morning + evening; "raat ko" = night. Frequency granularity is **directional** in scoring (evaluation protocol §4.8): a prediction without slots (`BD`) for a
source that states slots (`1-0-1`) is supported; a prediction that adds slots the source does not state is `unsupported`.

**[VERIFY]** Hindi and Telugu frequency and food-timing phrases are reviewed by native speakers before freeze.

### 1.3 Evidence

| Source type | Evidence locator |
|---|---|
| `rx_handwritten`, `rx_printed` | `{page, bbox: [x, y, w, h]}` in pixel coordinates of the stored image, one per field |
| `dictation` | `{t_start, t_end}` in seconds from the start of the audio, one per field |
| `history_record` | `{record_id, column}` |

A field value counts as **supported** only if its evidence locator overlaps the ground-truth locator (IoU ≥ 0.5 for
boxes; ≥ 0.5 s overlap or containment for audio). This is what the "unsupported" label (§4) is computed against.

### 1.4 Representations of a source

A source exists in several forms. They are stored separately and none replaces another. The forms differ for
programmatically rendered media and for volunteer-produced media (S-H, and the transfer set S-T).

**Programmatic media (S-P, history records).**

| Representation | Fields | Produced by | Used for |
|---|---|---|---|
| **Intended** | `intended_text` and the structured field values | The generator's medication truth | The reference for `correct` / `misrecognised` (§4.2) |
| **Rendered source** | `rendered_text`, `media_clean_ref` | Rendering of the intended values in a source style | Checking that corruption, not rendering style, caused a difference |
| **Observed evidence** | `observed_text`, `media_observed_ref`, `corruption_mask_ref` | Corruption of the rendered source (§7.4): symbolic corruption changes `observed_text`; signal corruption changes the media | The only form a system sees. The evidence state (§4.1) is derived from the mask |

**Volunteer media (S-H, S-T).** Here the volunteer, not the generator, produces the source, and may deviate from the script.
Three things must be kept apart and the v0.3 text blurred them:

| Representation | Fields | What it is | Used for |
|---|---|---|---|
| **Script** | `intended_text`, `rendered_text` | The order the generator or vignette author designed, and the script given to the volunteer | Audit of deviations; the design-intent construction cause (§5.2). **Not** the scoring truth for a mention field |
| **Produced content** | `produced_text`, `deviation_record` | What the volunteer actually wrote or said, transcribed and adjudicated by two annotators (§8 item 2) | **The truth for scoring the mention's fields**: a system is asked what the source states, not what the script intended |
| **Observed evidence** | `media_observed_ref` | The volunteer's handwriting or recording as captured | What the system sees. No clean rendering exists and no corruption mask is applied |

Rules for volunteer media:

1. **Field values** of a volunteer mention are taken from `produced_text`, after adjudication. A field the volunteer omitted
   has `field_state = not_stated` (not an opportunity); a substituted or added value is the produced value.
2. **Evidence state** (§4.1) has no corruption mask. It is assigned by the two annotators from the media: `clear`,
   `degraded` or `destroyed` by human readability, with the same definitions. Disagreements are adjudicated (§8).
3. **Relationships** are labelled on the produced values. If a deviation makes two mentions of one script order differ
   (the volunteer said "five hundred" for a scripted "fifty"), the pair has gold axis B `contradiction` and the
   construction cause is **`volunteer_deviation`**, a cause added to the table of §5.2. It is not `injected_corruption`,
   because the generator did not corrupt anything, and it is not a seeded cause, because nobody designed it. Its mapping `M`
   is the gold axis B label of the produced values.
4. **Reporting.** Deviation pairs are counted and reported separately for each S-H and S-T table. Cause-attribution
   metrics are reported with and without them.
5. **Corrections.** A deviation is recorded and the produced value becomes the scoring truth. The media is never edited and
   the script is never overwritten (§8 item 2).
6. The scorer never reads `media_clean_ref`, `corruption_mask_ref` or `produced_text` on behalf of a system.

**Rejected:** treating the script as the scoring truth of a volunteer mention. A system that correctly reads what the
volunteer wrote would be scored `misrecognised`, which is the wrong judgement of the system.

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
   `substitution` flag. The link is explicit: a reference `substitution_of` from the `started` event to the `stopped` event,
   written when the switch is built (by the generator, or by the annotators of a human-authored case). It is never inferred
   from drug names, ingredients or drug classes: the lexicon defines no classes while D7 is open, and a pair of different
   drugs without the link is not a substitution. Substitution pairs (§5.1) are (a) a mention of the `stopped` event and a
   mention of the `started` event of one encounter; (b) a history-record row of the `stopped` drug and a mention of the
   `started` drug, in the run of the switch; and (c) the same history row, by then a history-only event, and a mention of the
   `started` drug in each later run in which that drug is present. Each such pair has relation `temporal_change`,
   `substitution = true` and construction cause `seeded_temporal_change`; it is an evaluation pair (protocol §6.1), and the
   field needed to decide it is the identity.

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
`brand: UNMAPPED` and a review flag. The intended identity of such a mention is `UNMAPPED`: the source is legible, but the
composition cannot be established from the lexicon. Guessing a composition is scored as `unsupported`, and auto-accepting
the field, even as `UNMAPPED`, counts as an incorrect acceptance (S§10.4.1, review-required field).

**Rejected:** RxNorm as the primary lexicon. It is US-centric and does not cover most Indian brands. It may still serve as
a cross-reference for generic names.

---

## 4. Extraction validity (axis A)

*Status: Proposed (restructured in v0.3).*

Axis A has two parts that must not be confused:

- an **evidence state**, which is ground truth recorded by the generator and says what the source still contains (§4.1);
- an **output outcome**, which is computed from an evaluated system's output against that ground truth (§4.2).

"Insufficient evidence" is an evidence *condition* (the states `destroyed` and `absent`). It is not an output label. What a
system does when the evidence is insufficient is scored with the outcomes `correct_abstention` or `unsupported`.

### 4.1 Evidence state (ground truth, per field per mention)

The generator records the state of the evidence for every field after rendering and corruption, from the corruption mask
(§7.4). It does not depend on any system.

| Evidence state | Meaning | Recoverable? |
|---|---|---|
| `clear` | Rendered without corruption | yes |
| `degraded` | Corrupted but recoverable (a human reader would get it right) | yes |
| `destroyed` | Corruption removed the information (masked audio, cropped or blotted region) | no |
| `absent` | Never stated in this source (`field_state = not_stated`) | no (nothing to recover) |

"Recoverable" is defined by corruption parameters per level (§7.4) and checked by human reading on a sample before
freeze. For a reconciled event field the evidence state is the **best** state among the mentions that state it, in the
order `clear` > `degraded` > `destroyed`.

### 4.2 Output outcome (computed on system output)

For a field of a matched event (matching: evaluation protocol §4), the outcome is determined by the evidence state and what
the system output. The "intended value" of a volunteer mention is its produced value (§1.4). Whether the system supplied an
evidence locator does not change the outcome (evaluation protocol §2.2); support is a separate, secondary measure:

| Evidence state | System output | Outcome |
|---|---|---|
| recoverable (`clear`, `degraded`) | value equal to the intended value | `correct` |
| recoverable | value different from the intended value | `misrecognised` |
| recoverable | abstains or gives no value | `missed_extraction` |
| `destroyed` | gives a value (whether or not it happens to equal the intended value) | `unsupported` |
| `destroyed` | abstains or gives no value | `correct_abstention` |
| `absent` | gives a value | `unsupported` |
| `absent` | gives no value | not scored (no opportunity, S§10.4.1) |

An output field with no matched gold field (a surplus event, evaluation protocol §4.6) is `unsupported`.

The five outcomes are: **correct extraction** (`correct`), **misrecognition** (`misrecognised`), **unsupported
extraction** (`unsupported`), **correct abstention due to insufficient evidence** (`correct_abstention`), and **missed
extraction when the evidence is recoverable** (`missed_extraction`).

Notes:

- `misrecognised` is a property of an evaluated system's output, not of the benchmark. The benchmark-side counterpart is
  the injected corruption in the corruption mask (§7.4) and the construction cause `injected_corruption` (§5.2). A robust
  extractor can read a `degraded` field correctly (`correct`), and a weak extractor can misread a `clear` field
  (`misrecognised`).
- `unsupported` does not depend on whether a value is plausible or even equal to the intended value: if the surviving
  evidence cannot support it, it is a guess.
- A frequency with the right count that adds schedule details the source does not state (a prediction `1-0-1` for a source that
  says `BD`) is `unsupported` although the evidence is recoverable; a coarser prediction (`BD` for `1-0-1`) is `correct`
  (evaluation protocol §4.8, **[CONFIRM E4]**).
- `missed_extraction` is not an error in the incorrect-acceptance sense: it sends the field to review, so it appears in the
  review rate and in the missed-extraction rate, not in IAR. `correct_abstention` is correct behaviour and is also routed to
  review, as an unavoidable review (S§10.4.3).
- A value that is routed to review because its score is below the acceptance threshold, or because it is flagged, is not an
  abstention. It is scored on its value (`correct`, `misrecognised` or `unsupported`) and, if `correct`, counted as an
  unnecessary review when the evidence was recoverable (evaluation protocol §7.3).

Fields whose reconciled value is itself disputed (the fields on which the mentions of a gold `contradiction` differ, or the
fields an `unresolved` pair cannot determine) and identities that are `UNMAPPED` have no single value that may be
auto-accepted. They carry no `correct` or `misrecognised` outcome. Their outcomes are `accepted_disputed` and
`routed_disputed`, defined in evaluation protocol §5.3, and §10.4.1 defines how they enter the endpoint. Every other field
of the same events is scored as above. A field of an event whose identity is `misrecognised` or `unsupported` is counted as
incorrect if accepted, whatever its own value (identity dominance, evaluation protocol §4.4, **[CONFIRM E15]**).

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
| `temporal_change` | Different events where the later one supersedes the earlier, with an explicit change cue or a new prescription at a later encounter. The same medication at two encounters also qualifies when its status moves by a listed transition (§6 rule 7), even if strength, dose and frequency are unchanged, or when a compared value differs and the later encounter gives evidence of change (§6 rule 8) |
| `contradiction` | Two mentions **of one encounter's record set** that claim different values for the same event at the same point in time, with no change cue. A history row is an earlier time point and is never half of a `contradiction` pair (§6 rule 8) |
| `unresolved` | The information available cannot determine the relationship (e.g. undated history entry conflicting with a current one; a value that differs across encounters with no evidence of change, §6 rule 8; a status pair that matches no listed transition, or a listed transition without evidence of the later status, §6 rule 7). Correct behaviour is to flag |

`consistent` across modalities (prescription + dictation of the same order) is the normal case and is **not** a
duplicate. `duplicate` is reserved for repeats that would double-count. When the two mentions come from different
encounters, `status` agrees if both are on the active list (`started`, `active`, `changed`), or both `held`, or both
`stopped` (§6 rule 7).

Axis B labels describe the relationship between the **intended** values. They do not depend on what any system reads.

### 5.2 Benchmark construction cause (generator-side)

The generator labels only what it deliberately built. Every labelled pair carries exactly one construction cause:

| Construction cause | What the generator did | Gold axis B (intended values) |
|---|---|---|
| `none` | Built a consistent pair and designed no discrepancy (the default for a prescription and dictation of the same order) | `consistent` |
| `injected_corruption` | Built a consistent pair, then deliberately corrupted the evidence of ≥ 1 field relevant to the pair (rule 3; signal-level or symbolic, §7.4), so that a reader of the corrupted evidence could see different values | `consistent` |
| `seeded_contradiction` | Wrote different intended values for the same event at the same time, with no change cue | `contradiction` |
| `seeded_temporal_change` | Wrote a treatment change across encounters, with a change cue or a new prescription line | `temporal_change` |
| `seeded_duplicate` | Wrote the same event more than once within one encounter's record set, in different surface forms | `duplicate` |
| `seeded_ambiguity` | Built evidence that does not determine the relationship (§6 rule 4). This includes a cross-encounter difference that is deliberately underdetermined: a value that differs with no evidence of change (§6 rule 8), or a status pair that the listed transitions and their evidence do not establish (§6 rule 7). Such a pair is `unresolved`, not `temporal_change` and not `contradiction` | `unresolved` |
| `volunteer_deviation` | **Volunteer media only (§1.4).** Nobody designed the discrepancy: the volunteer's produced content differs from the script, so that mentions of one script order differ | The axis B label of the produced values (normally `contradiction`) |

Rules:

1. **Fixed at generation.** The construction cause is set when the pair is generated (for volunteer media: when the
   produced content is adjudicated, before any system is run) and never changes afterwards. No
   system output, annotation round or error analysis may relabel it.
2. **Says nothing about evaluated systems.** An extractor that misreads a clean field has made an axis A error
   (`misrecognised`, §4.2). It does not turn a `none` pair into an `injected_corruption` pair. Likewise, an
   `injected_corruption` pair is not guaranteed to cause any system error.
3. **One cause per pair, corruption recorded separately.** A pair that combines a seeded semantic cause with degraded
   evidence (for example `seeded_temporal_change` with a blurred dose) takes the semantic cause. The corruption itself is
   recorded in the per-field corruption mask and evidence states (§4.1, §7.4). `injected_corruption` labels only pairs
   whose sole designed discrepancy is the corruption, and only when the corruption touches a field **relevant to the pair**:
   the identity, or a field that both mentions state and that the pair compares (`status` included where it is compared;
   across time points status is compared by phase, §6 rule 7). A corruption record on any other field, for example a field
   the other mention does not state, stays in the mask and leaves the construction cause unchanged (`none` for a
   consistent pair).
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

A pair for which a system that does emit pair predictions outputs none (for example because it never linked the two
mentions) is scored as `no_discrepancy`: the system asserted nothing and flagged nothing. A system that declares at
registration that it emits no pair predictions at all (B0) is reported as **not applicable** for the cause-attribution
metrics instead, so that its rate is not 100% by construction (evaluation protocol §6.3, **[CONFIRM E11]**).

### 5.4 Scoring predictions against construction ground truth

**Gold scoring label.** For each pair:

```
gold = unresolved                 if determinable = false
gold = M(construction cause)      otherwise
```

with the mapping `M`: `volunteer_deviation` → the axis B label of the produced values (§1.4); `none` → `no_discrepancy`; `injected_corruption` → `recognition_error`; `seeded_contradiction` →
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
7. **Status transitions.** Across encounters, `active → stopped`, `active → held` and `held → active` are status
   transitions, *active* meaning `started`, `active` or `changed` at the earlier encounter. A pair of an earlier and a later
   mention of one medication that spans a status transition is `temporal_change`, even when strength, dose, frequency,
   formulation and route are unchanged. The later status is evidenced by a status cue in a mention of the later
   encounter, or by the medication's presence on that encounter's own prescription (a new prescription line, rule 3).
   Presence in dictation or in the history record alone is not evidence, and without evidence the pair is `unresolved`.
   Silent omission (§2 rule 4) is not a status transition. A pair whose statuses differ in phase but match no listed
   transition (for example `held → stopped`, or any later status after `stopped`) is `unresolved`; the generator never
   builds one and checks that it does not.
8. **Cross-encounter value differences.** Two mentions of different encounters (a history row and a mention of the
   current encounter) that state different values for a compared field are `temporal_change` when the later encounter
   gives evidence of change: a prescription mention, or a mention with an explicit change cue (status `changed`), that
   states every differing field with the value of the mention being compared. Otherwise the pair is `unresolved`. A
   cross-encounter pair is never `contradiction`, which is reserved for one encounter (rule 2). When several outcomes
   apply to one cross-encounter pair, the first of these holds: `unresolved` for an unlisted status pair; `unresolved`
   for a transition without evidence; `unresolved` for a value difference without evidence; `temporal_change` for a
   transition or an evidenced difference; otherwise `consistent`. Construction causes follow §5.2.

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

**Symbolic-level** (precise, for controlled ablations): the generator replaces a specific field's text with a plausible
error (dropped digit, decimal shift, phonetic drug-name neighbour, look-alike brand), either in the text before rendering
(the result is `observed_text`; `rendered_text` is never modified), or in a stored **reference OCR/ASR stream** derived from the gold text through a fixed degradation model. It is
never applied to a live system's own output, so that the corrupted evidence is identical for every system **[CONFIRM E12]**.
This makes "the dose is wrong because of injected corruption" exactly controllable.

Every corruption writes a mask: which fields were affected, how, and the resulting evidence state (§4.1), and it keeps the
clean rendering (§1.4). The mask is what defines `injected_corruption` pairs and the `determinable` flag (§5.2). It describes what the generator did to the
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
   and human-recorded dictation is transcribed by two annotators into `produced_text` and compared with its script. The
   differences are written to `deviation_record`, the produced values become the scoring truth for the mention (§1.4), and
   the script is kept unchanged. The media is not edited. Evidence states are assigned by the annotators from the media
   (§1.4 rule 2). Evidence locators (boxes, timestamps) are drawn manually for this subset.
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
| validation | 15% | Acceptance-threshold screening only (§10.4.2). Model selection and calibrator fitting use patient-grouped cross-validation on the training split (evaluation protocol §1.2, **[CONFIRM E9]**) |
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
  per-field acceptance score are specified in the evaluation protocol (`02-evaluation-protocol.md` §4–§5 and §3). Its open
  items are E1–E17 (§14.2, C7). The primary matching uses only the ingredient set and independent evidence-locator anchors, never the correctness of scored
  fields, and leaves an output unmatched when no anchor settles it (protocol §4, **[CONFIRM E17]**); the scorer's
  behaviour under splitting, merging, duplicating and hedging is tested by fixtures (`02b-scorer-fixtures.md`).
- **Field opportunity.** A (ground-truth event, scored field) whose `field_state` is `stated` in at least one mention of
  that event. Fields never stated are **not** opportunities, and neither are unscored schema items. Opportunities
  include fields whose best evidence state is `destroyed`. For those the correct behaviour is to route to review, so
  they form an irreducible review floor that is reported separately (§10.4.3).
- **Auto-accepted field.** An output field the system passes without human review. Any accepted field counts, whether it
  corresponds to an opportunity or not (a hallucinated field on a never-stated slot is accepted and unsupported).
- **Incorrect accepted field.** An auto-accepted field whose outcome (§4.2) is `misrecognised` or `unsupported`, **or** that
  is a disputed field (outcome `accepted_disputed`: a field on which the mentions of a gold `contradiction` differ, or a
  field an `unresolved` pair cannot determine, evaluation protocol §5.3), **or** whose identity is `UNMAPPED` (§3.4), **or**
  that belongs to an entirely unobservable event, since no single value is correct there and acceptance would hide a
  flagged conflict or an unknown drug **[CONFIRM C8, E14]**; **or** any field of an event whose identity outcome is
  `misrecognised` or `unsupported` (identity dominance, **[CONFIRM E15]**). Only the *differing* fields of a contradiction
  are disputed; the other fields of the same events are scored normally.
- **IAR** = incorrect accepted fields / auto-accepted fields. Both counts include accepted fields that match no
  opportunity.
- **Coverage** = auto-accepted opportunities / opportunities. **Review rate** = 1 − coverage: opportunities routed to
  review (flagged, abstained, or with no output) divided by **opportunities**. The denominator is the number of
  ground-truth opportunities required to be extracted, not the number of fields the schema could hold and not the
  number of fields the system chose to output.
- **Severity-weighted IAR and review rate** use the weights of §10.6, in the same numerators and denominators.

#### 10.4.2 Screening, confirmation and lock

Two roles, kept apart. The reasons and the simulation evidence are in `01b-statistical-design.md`.

- **Screening** picks a candidate threshold on the validation split. It searches a grid and keeps the best-looking
  threshold, so any bound computed on it is optimistically biased. It is a **heuristic, and no claim rests on it**.
- **Confirmation** tests the locked threshold once on the test split. The IAR category and the hypothesis decision come from
  confirmation alone. Selection bias cannot enter it, because the threshold was fixed before the test labels were opened.

Each system defines, before validation, a single acceptance rule with one scalar threshold τ over a per-field acceptance
score. The definitions for every system, including how B0's threshold vector is reduced to one scalar, are in the evaluation
protocol §3. A field is auto-accepted iff its score ≥ τ (and it is not flagged or abstained, protocol §2).

1. **Estimand.** The field-weighted population IAR, θ(τ) = E[incorrect accepted fields per patient] / E[accepted fields per
   patient]. Patients are the independent units; fields within a patient are correlated. The estimand is **conditional on the benchmark's fixed templates, voices, writers and letterheads**: it is the IAR for
   these rendering conditions, averaged over the patients drawn, and every verdict is worded that way. Simulation supports
   the patient-clustered bound for this fixed-factor estimand and not for a random-factor one when voice effects are strong
   (`01c` §1). Correlation across patients that share a voice, layout or writer is **not modelled** (C14), and nothing is
   claimed about other voices, layouts or writers.
2. **Primary bound (confirmation).** A design-effect-adjusted one-sided 97.5% beta-quantile upper bound (Clopper–Pearson form; with fractional effective counts it is an approximation without an exact coverage guarantee). With `m_i` the
   accepted fields of patient *i*, `A = Σ m_i`, `X` incorrect accepted fields, `m_eff = Σ m_i² / Σ m_i`:

   ```
   DEFF = max( DEFF_hat , 1 + (m_eff − 1) · ρ_max )        n_eff = A / DEFF        x_eff = X / DEFF
   UCB  = one-sided 97.5% beta-quantile upper limit for x_eff events in n_eff trials
   ```

   `DEFF_hat` is computed from the per-patient counts. With P patients, `m_i` accepted and `x_i` incorrect accepted fields,
   `A = Σ m_i`, `X = Σ x_i`, `p̂ = X / A`:

   ```
   e_i      = x_i − p̂ · m_i                                  (residual of the ratio estimator)
   V_cl     = P/(P − 1) · Σ e_i² / A²                         (cluster-robust variance of p̂)
   V_bin    = p̂ (1 − p̂) / A                                   (variance if fields were independent)
   DEFF_hat = max(1, V_cl / V_bin)    if X > 0 ;   DEFF_hat = 1   if X = 0
   ```

   The upper limit is the Beta form of the Clopper–Pearson limit with non-integer effective counts allowed (a continuous approximation; no exact coverage is claimed):
   `UCB = Beta⁻¹(0.975; x_eff + 1, n_eff − x_eff)`, and `UCB = 1` if `n_eff ≤ x_eff`. Behaviour at the edges:
   **zero accepted fields** (`A = 0`) or **fewer than two patients**: not estimable, an explicit status and no bound (never 0, never certifying). **Zero errors**
   (`X = 0`): `DEFF_hat = 1`, the assumed term alone sets the design effect, and the bound is
   `1 − 0.025^(1/n_eff)`; the cluster-robust Wald and percentile-bootstrap constructions are **undefined** when no error is observed and never certify. **Sparse errors**: `DEFF_hat` is computed as above but is noisy; the assumed floor
   `1 + (m_eff − 1) ρ_max` usually dominates, and neither term is validated for fewer than a few errors per cluster (S13).
   `p̂ = 1` gives `e_i = 0` and `DEFF_hat = 1`. **Estimability** (step 3) uses the assumed term only, `A / (1 + (m_eff − 1)
   ρ_max) ≥ 183`, so it can be checked from the accepted counts alone; the bound uses the maximum. Reference implementation
   and tests: `analysis/stats_audit/deff_reference.py`, `tests_deff.py` (agrees with the simulation code to 1e-6 on
   thousands of random datasets). The v0.3 text omitted the `DEFF_hat` term although the simulations included it.

   `ρ_max` is declared in advance from a pilot (C12). The bound can be relied on only if (i) the patient-level correlation of the
   incorrect-acceptance indicators, **pooled across the benchmark's own voices, with the actual allocation** (`01c` §1), does not
   exceed `ρ_max`, **and** (ii) a patient's accepted count is not positively associated with that patient's error propensity.
   Condition (ii) is **not testable from sparse errors and not guaranteed**: in simulation M6 held its level when accepted
   counts were unrelated or negatively related to propensity and failed (up to 16.7% false certification at a true 2%) when error-prone
   patients contributed more accepted fields, because the relevant heterogeneity is size-weighted (`01c` §2). No alternative method
   was established. **S11 is unresolved**, so a category "Target demonstrated" is conditional on (ii). What the simulations show (`01b` §2): a system whose true IAR is
   exactly 2% was certified at most 0.8% of the time when the true correlation was at or below `ρ_max`, between 0.1% and 4.2%
   when it was twice `ρ_max`, and 10.5–11.7% when it was four times `ρ_max` (tested for `ρ_max` = 0.10 only). **Not claimed:** exact coverage;
   validity under cross-classified clustering (C14); validity under heavier-tailed heterogeneity than the scenarios tried.
   Power is low (`01b` §5, §7).
   *The v0.2 bound, the larger of the independent-field Clopper–Pearson limit and a patient-bootstrap percentile, is
   withdrawn. It is not conservative: it certified a truly-2% system up to 25% of the time under clustering.*
3. **Estimable.** A threshold is estimable iff `A / DEFF ≥ 183` (the smallest effective sample at which zero errors could
   give a bound ≤ 2%; 1 − 0.025^(1/183) = 1.995%). This replaces the v0.2 values 183 accepted fields, 30 patients and 99%
   non-empty resamples, which were not derived for clustered data. Otherwise: not estimable.
4. **Sensitivity and diagnostics.** `m_eff`, the largest accepted count of any patient and the rank correlation between
   accepted count and per-patient error rate (descriptive; they cannot reliably detect a violation of (ii) when errors are few) are reported, with a flag if `m_eff` exceeds twice its pilot value
   **[CONFIRM C15]**. The IAR, accepted fields and incorrect accepted fields **per voice, per layout and per writer** are
   tabulated, and the category is recomputed leaving out each level once (`01c` §1.3). The category is also reported for `ρ_max` ∈ {0.02, 0.05, 0.10, 0.20}, together with the
   estimated-design-effect bound, the hierarchical beta-binomial bound and the cluster-robust Wald interval as descriptive
   diagnostics (`01b` §3). If the category depends on which is used, the report says so. The category and the verdict use the
   primary bound only.
5. **Screening procedure.** Over a pre-declared grid of 20 coverage levels (5% to 100%), walk upward from a declared starting
   coverage `c_start`, using the **same bound as step 2** against a target of 2% minus a declared safety margin, stop at the
   first failure, and keep the last threshold passed (a fixed-sequence procedure). Out-of-fold training-split scores may be
   added to the validation scores where the protocol allows (§1.2 of the protocol). `c_start`, the margin and the grid are
   **[CONFIRM C12]**; the simulations used 25%, 1.5% and the 20-point grid. A threshold that passes is a *candidate*, not a
   demonstration.
6. **Qualification result on validation.** *Qualifying operating point*, or one of two different non-qualifying states:
   *infeasible on validation* (at least one grid point is estimable and none passes) or *not estimable on validation* (no
   grid point is estimable). They are reported separately (§10.8).
7. **Lock.** The threshold (for B0, the scalar along the shape of protocol §3.3) is written to a lock file with its hash and
   committed **before** test labels are opened. It is never adjusted after any test result. A change after test evaluation
   starts creates a new system version, and the test split is treated as exposed to that version.
8. **Confirmation.** Once, on the test split, with the bound of step 2.

Known limitations, stated in every report: screening bias is not corrected, so the gap between validation IAR and test IAR
at the locked threshold is reported for every system as the empirical size of the winner's curse; the thresholds and
margin are not optimal in any proved sense; and `ρ_max` cannot be tested from sparse errors. **Sample size:** with 75 test
patients, 80% probability of reaching "Target demonstrated" (**oracle bound** with `ρ` known and no `DEFF_hat` term; M6 as specified is lower, `01b` §7.2(c) note) needs a true IAR near 0.5% for `ρ` up to 0.10,
and about 1% only if `ρ` ≤ 0.02. With 45 validation patients certification-grade inference is not possible. The planned
300-patient split is therefore **not** declared adequate; the options are in `01b` §8 and recorded as C13.

#### 10.4.3 Quantities reported for every system and stratum

Accepted-field count `A`; incorrect accepted-field count `I`; accepted opportunities; opportunities; coverage; review
rate; IAR with its upper bound (§10.4.2 method); the reporting category (§10.8); severity-weighted IAR and review rate;
the **unavoidable review floor** (share of opportunities whose evidence is `destroyed`); the **necessary dispute review**
(routed disputed or unresolved fields, `R_dispute`); and the **unnecessary review rate** (opportunities routed to review
whose evidence is `clear` or `degraded`, which are not disputed, and which a correct system could have accepted). Every number comes with its stratum sizes (§7.7).

#### 10.4.4 Edge cases

| Situation | Treatment |
|---|---|
| Zero accepted fields (`A = 0`) | IAR is undefined (0 / 0), **not 0%**. Category: not estimable. Never counted as meeting the target |
| `A / DEFF(ρ_max) < 183` | Not estimable / insufficient evidence |
| No grid point estimable on validation | **Not estimable on validation**: no qualifying point. This says nothing about whether the system could meet the target |
| Some grid point estimable, none passes | **Infeasible on validation** under the predeclared procedure and cohort: no qualifying point. Report the validation IAR curve and AURC. **Do not** nominate an operating point, accept nothing, or relax the bound |
| Validation qualifies but test `A / DEFF < 183` | Test category: not estimable. The threshold is not changed |
| Test point-estimate IAR > 2% | Target missed, reported as such. The threshold is not changed |
| The category changes across the `ρ_max` sensitivity range | The primary bound decides; the report states the dependence |
| A system's score is constant (cannot rank fields) | The only thresholds are accept-all and accept-nothing; accept-nothing is not qualifying, accept-all qualifies only if it satisfies the bound |

### 10.5 Baselines

| Id | Baseline | Role |
|---|---|---|
| B0 | Per-modality extraction, union of outputs (no cross-source reconciliation), fixed per-model confidence thresholds selected on validation by §10.4.2 | The "independent per-modality extraction with fixed confidence thresholds" comparison in the hypothesis |
| **B1-local** | End-to-end VLM/LLM that runs locally within the 8 GB GPU constraint: prescription image(s) + transcript + history in one prompt, asked for a reconciled list. Acceptance score (agreement fraction over five samples, with the edge-case rules of protocol §3.4) declared before validation; conflicts reported through the common `conflict` object (protocol §2.1) | The "end-to-end VLM/LLM" comparison in the hypothesis (D4). **The primary end-to-end baseline** |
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

Baselines B0, B1-local and B1-hosted follow the same threshold rule (§10.4.2) and the same reporting (§10.4.3). Each
system's acceptance score, B0's merge rule, B2's single fixed operating point and the oracle conditions are defined in the
evaluation protocol §3. All systems are matched and scored by the same code (protocol §4–§6).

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

- **IAR bounds** follow §10.4.2 and `01b-statistical-design.md`. They do **not** use a bootstrap.
- **Paired differences in review rate** (ratio of totals: opportunities routed ÷ opportunities, same test patients for
  both systems). The estimand is the **superpopulation** difference (patients are independent draws from the generator); it is
  not a conditional statement about the realised patients, for which patient-level intervals are conservative (`01c` §3).
  **Primary interval:** the cluster-robust linearised Wald-t interval (patients as clusters, t with P − 1 degrees of freedom), two-sided
  95%. **Cross-check:** bootstrap-t over patients with ≥ 10,000 resamples, reported with its Monte-Carlo error; if the two disagree on
  whether the interval contains zero, the verdict is "Inconclusive". The percentile bootstrap is descriptive only (90–93% coverage at 15
  patients in simulation, ±0.9). Intervals for S-H and S-T are descriptive. Simulated coverage is consistent with nominal for Wald-t and
  bootstrap-t from 15 patients up, within about two Monte-Carlo standard errors; no exactness is claimed. The intervals are conditional on
  the locked operating points; threshold-selection variability is not included (S12). The screening-versus-test gap is reported with a
  patient-level percentile bootstrap, descriptive. The patients needed for a given difference are in `01b` §7.2(d) and depend on a
  pilot estimate of the per-patient variability.
- The hypothesis decision (§10.8) is a conjunction of conditions, so each comparison is tested at its own level without
  multiplicity adjustment.
- Every other breakdown (corruption level L0–L3, source type, seen/unseen templates, language mix, stratum) is descriptive.
  No claim is made from a subgroup unless its interval supports it.
- The operating characteristics of the bounds are known only from simulation under assumed correlation structures
  (`01b` §4, §10). They are not exact, and items S1–S5 of `01b` §10 need external statistical review.

### 10.8 Reporting categories and hypothesis decision

**IAR reporting category** (applied to any system, stratum or split, with the target of 2% and the primary bound of
§10.4.2):

| Category | Condition |
|---|---|
| Target demonstrated | Upper confidence bound ≤ 2% |
| Point estimate meets target, uncertainty remains | Point estimate ≤ 2%, upper bound > 2% |
| Target missed | Point estimate > 2% |
| Not estimable / insufficient evidence | Zero accepted fields, or effective sample below 183 (§10.4.2 step 3), so that IAR cannot be estimated meaningfully |

A confidence interval that merely overlaps 2% does **not** count as meeting the target.

**Qualification status of a system on validation** (§10.4.2 step 6): *qualifying*, *infeasible on validation*, or *not
estimable on validation*. A system that does not qualify is not run at a locked threshold; its test risk–coverage curve is
reported descriptively.

**Two claims, kept apart** (reasoning in `01b` §9):

- **Claim A, operating-point feasibility.** A system has a qualifying operating point on validation and, at the locked
  threshold, a test category. It is evaluated for every system separately.
- **Claim B, review-burden superiority.** The proposed system needs less review than a comparator that **also**
  demonstrably meets the target. It is a **primary** comparison only if **both** systems qualify on validation **and both**
  have the test category "Target demonstrated". The statistic is the paired patient-level difference in review rate with
  its 95% interval (§10.7). If either system's category is "Point estimate meets target, uncertainty remains" (point
  estimate at or below 2% but upper bound above 2%), the comparison is **descriptive only**: the difference and interval
  are reported, labelled "descriptive: not both systems demonstrated the target", and play no part in the verdict. For a
  comparator that does not qualify (infeasible or not estimable), or whose category is "Target missed" or "Not estimable",
  Claim B is **undefined**: no paired review-rate comparison enters the verdict, no review rate is invented for it (for
  example by accepting nothing), and an unavailable comparison is never reported as measured superiority. The report states
  which of the three situations (primary, descriptive only, undefined) applies to each comparator and why.

**Hypothesis verdict.**

| Verdict | Condition |
|---|---|
| **Supported (feasibility and superiority)** | The proposed system qualifies and its main-test category (S-P and S-H pooled, strata shown per §10.9) is "Target demonstrated" **[CONFIRM C2]**; and for B0 and for B1-local, Claim B is a primary comparison and the paired interval (§10.7) for the review-rate difference lies entirely below zero |
| **Partially supported: feasibility only** | As above for the proposed system; for at least one of B0 and B1-local Claim B is not a primary comparison (undefined, or descriptive only); and for each comparator for which it is a primary comparison, the interval lies entirely below zero. The report names the comparators that were not compared at primary level, says why, and gives the validation and test numbers of both systems |
| **Inconclusive** | The proposed system's category is "Point estimate meets target, uncertainty remains" or "Not estimable"; or a paired interval includes zero |
| **Not supported** | The proposed system has no qualifying operating point; or its test category is "Target missed"; or a comparator for which Claim B is a primary comparison has a significantly lower review rate. A descriptive-only comparison never decides this row, in either direction |

The result "the proposed system has a qualifying operating point and B0 (or B1-local) does not" is always reportable as a
feasibility finding in its own right. It is **not** a claim that the proposed system needs less review than that comparator.
Losing to B1-local is a valid, reportable result. B1-hosted is never part of the decision. The same tables are reported for
every outcome, with all stratum results (§10.9).

### 10.9 Required reporting

No headline number is reported without the following alongside it:

| Required | Detail |
|---|---|
| Stratum results | S-P, S-H and S-T in separate rows or columns, each with patients, encounters, opportunities and pairs (§7.7). S-T is never pooled into the main-test headline |
| Pooled test headline | Allowed only together with the S-P and S-H rows. If the S-H point estimate of IAR exceeds 2% while the pooled estimate meets it, the report says so beside the verdict |
| Relative sizes | The share of S-H in the test split, stated in words (about 6% of encounters overall) |
| Threshold lock | Hash and date of the lock file; number of test evaluations run |
| Qualification and claims | For each system: validation qualification status, test category, the `ρ_max` sensitivity table, the screening-versus-test gap; for each comparator: Claim B defined or undefined, with the reason |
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
- [ ] Evaluation protocol (`02-evaluation-protocol.md`) reviewed, and its items E1–E17 resolved or changed in a new version.
- [ ] **E17 decided** by the owner (`02c-e17-decision-note.md`): evidence locators required of every system, or another matching rule.
- [ ] **Scorer fixtures** (`02b-scorer-fixtures.md`) pass under an independently written scorer, and the gaming requirements
      G1–G9 of protocol §4.9 hold.
- [ ] **Statistical design reviewed by a statistician** (`01b` items S1–S5, S7 and `01c` items S1, S11–S13), including the choice of bound,
      the fixed-factor estimand, the treatment of cross-classified clustering, the ratio-of-totals assumptions, the paired
      interval, and the decision on the cohort size (C13).
- [ ] **Pilot estimate of the intrapatient correlation** on error-rich data, `ρ_max` set from it with its margin recorded
      before the validation split is opened (C12), and the simulation of `01b` rerun at the pilot values.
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

### 14.2 Specification points to confirm before freeze

These are choices made to make the approved decisions testable. They are not owner decisions yet and each must be
confirmed, changed or dropped before the benchmark can be frozen. Points C1–C11 were raised in v0.2; C12–C14 in v0.3; C15 in v0.3.1; E4 and E17 of the protocol were changed in v0.3.2.

| # | Point | Where | Status and proposed value |
|---|---|---|---|
| C1 | Estimability and sample-size rule for the IAR bound | §10.4.2, `01b` §7 | **Revised in v0.3.** The v0.2 values (183 fields, 30 patients, 99% resamples) are withdrawn. Rule: `A / DEFF(ρ_max) ≥ 183`. The planned cohort is **not** shown to be adequate (C13) |
| C2 | "Supported" requires the category "Target demonstrated" | §10.8 | Unchanged: strict reading. With 75 test patients this is attainable only for a true IAR of about 0.5% (`01b` §7.4; oracle bound, M6 as specified is lower), so "inconclusive" is the expected verdict for a system near 1% |
| C3 | A comparator with no qualifying operating point | §10.8, `01b` §9 | **Replaced in v0.3.** No paired comparison is invented; reported as a feasibility finding; verdict "Partially supported: feasibility only" |
| C4 | Hosted-baseline data scope | §10.5 | S-P only; S-H and S-T excluded unless consent covers it |
| C5 | Human-rendered stratum | §7.7, §9 | Inside the ~1,000 encounters; validation and test only; ≥ ~40 in test; no mixed encounters |
| C6 | Evidence for writer/speaker generalisation | §7.7 | ≥ 3 unseen writers and ≥ 3 unseen speakers in test, else no claim |
| C7 | Evaluation protocol | `02-evaluation-protocol.md` | **Drafted in v0.3, corrected in v0.3.1** (matching no longer depends on field outcomes; disputed values defined; evidence scored the same for every system; B1 conflict field and agreement-fraction edge cases defined). Open items E1–E17 listed in its §10 |
| C8 | Accepting a field with gold relationship `contradiction` or `unresolved` | §10.4.1 | Counts as an incorrect accepted field. Extended in v0.3 to `UNMAPPED` identity and unobservable events (protocol E14) |
| C9 | `formulation` severity weight | §10.6 | 2 |
| C10 | Weights for the natural-mix reweighting | §10.5 | Declared before test evaluation; source to be agreed |
| C11 | Transfer-set author in a solo project | §11 | A recruited person outside the project, ideally a clinician or pharmacist |
| C12 | Parameters of the bound and the screening step | §10.4.2 | `ρ_max` (from the pilot, with a margin); `c_start` = 25%; margin = 1.5% against 2%; 20-point grid. **Needs a statistician** |
| C13 | Cohort size for the primary endpoint | §10.4.2, `01b` §8 | Open. Options O1–O7 in `01b` §8.3 (its power figures are for an oracle bound; M6 as specified is lower, v0.3.6); recommendation O2 + O4 (enlarge the programmatic cohort and screen on 225 patients). **Not adopted.** Interacts with D3 (number of voices) |
| C14 | Inference population and cross-classified clustering | §10.4.2, `01b` §1, §10 S1, `01c` §1 | **Sharpened in v0.3.1 and v0.3.3** (`ρ_max` must be the pooled correlation over the benchmark's own voices; the one-factor analysis does not cover crossed factors): the estimand is conditional on the benchmark's fixed voices, layouts and writers (a fixed-factor estimand). Evidence: valid for it, not for a random-factor estimand when voice effects are strong. Whether to model crossed clustering, or to enlarge the number of levels, is open. **Needs a statistician** |
| C15 | Reporting flag for the accepted-count structure | §10.4.2 step 4, `01c` §2.5 | Flag if `m_eff` exceeds twice its pilot value. A reporting convention with no statistical derivation |

**Items that need external statistical expertise** (not resolved here): the choice of bound under cross-classified
clustering, the estimation and transfer of `ρ_max`, the Bayesian prior if M7 is used, heavy-tailed heterogeneity, the
confidence level (`01b` §10, S1–S5, S7), and, added in v0.3.1, the ratio-of-totals bound, the paired interval under
threshold-selection variability, and the maximum-of-two design effect (`01c` §4, S11–S13).

---

## 15. Changelog

| Version | Date | Change |
|---|---|---|
| 0.1 | 2026-11-02 | First full draft of all sections (commit `4d127c5`) |
| 0.2 | 2026-11-02 | Recorded D1, D4, D5 as decided (§14.1). **Split benchmark construction cause from system-predicted cause** (§5.2–§5.6): `recognition_error` is no longer a construction label (renamed `injected_corruption`; kept only as a predicted label); added gold scoring label, `determinable` flag, intended-consistent equivalence, and named error rates (§5.4–§5.5). **Rewrote the primary endpoint** (§10.4): review-rate denominator is required field opportunities, UCB-based threshold selection on validation, lock before test, full reporting set, explicit edge cases (zero accepted, insufficient samples). **Replaced the CI-overlap rule** with four reporting categories and a three-clause hypothesis decision (§10.8). **Made the data composition explicit** (§7.6–§7.7, §10.9): about 940 programmatic and 60 human-rendered encounters, mandatory per-stratum reporting, writer/speaker caveat. **Clarified the transfer set** (§11): independent semi-synthetic, post-lock, no real-world claim. Renamed B1 to B1-local and added B1-hosted (§10.5). Bootstrap resamples raised from 1,000 to ≥ 10,000 (§10.7). Added `formulation` to the severity table and to scored fields. Added §14.2 and new freeze-checklist items. Nothing is frozen |
| 0.3 | 2026-11-02 | **Statistical and evaluation audit.** Withdrew the v0.2 IAR bound (the larger of an independent-field Clopper–Pearson limit and a patient-bootstrap percentile): simulation shows it certifies a truly-2% system 5–25% of the time under clustering (`01b-statistical-design.md`). Replaced §10.4.2 with a screening/confirmation structure, a design-effect Clopper–Pearson bound with a pre-declared `ρ_max`, and a derived estimability rule; withdrew the 30-patient and 99%-resample values. Quantified that the planned cohort is probably too small to certify a true IAR near 1% (C13) without choosing a remedy. Replaced the single non-qualifying-baseline rule with Claims A and B and a four-way verdict (§10.8). **Restructured §4:** evidence state (ground truth) separated from output outcome, with `correct_abstention` and `missed_extraction`; `insufficient_evidence` is no longer an output label. **§1.1/§1.4:** `surface_text` replaced by intended, rendered and observed representations, clean media never discarded. **§3.4/§10.4.1:** `UNMAPPED` identities are review-required. Symbolic corruption applies to stored reference streams only (§7.4). Validation is used for threshold screening only (§9). Added `02-evaluation-protocol.md` and `01b-statistical-design.md`. Added C12–C14; revised C1, C3, C7, C8. Nothing is frozen |
| 0.3.1 | 2026-11-03 | **Targeted correction pass after an external review of v0.3** (no new design, no freeze). **Statistics (`01c-statistical-addendum.md`):** estimand declared fixed-factor with evidence (valid for fixed voices, not for random when voice effects are strong); the ratio-of-totals assumptions of the design-effect bound listed and tested (one adverse case falls to 90–95% coverage); the bound's text corrected to the maximum of the estimated and assumed design effects, as simulated; paired review-rate interval changed to a cluster-robust Wald-t with a bootstrap-t cross-check (the percentile bootstrap under-covers at 15 patients). Added S11–S13 and C15. **Scoring protocol (`02-evaluation-protocol.md` v0.2):** matching no longer maximises agreeing fields (it uses ingredient set, locators, strength agreement only, and a claim order from the system's own scores); identity dominance; disputed values defined (`accepted_disputed`, `routed_disputed`, only differing fields of a contradiction); evidence locators no longer affect `correct` for any system, support is a separate measure with a strict variant; a common `conflict` object replaces B1's private field; the B1 agreement fraction is fully defined; gaming requirements G1–G9. **Schema:** volunteer media now has script, produced content and observed evidence, with the produced content as scoring truth and a `volunteer_deviation` cause; `observed_text` added so that `rendered_text` is never modified by corruption; §1.4 moved after §1.3. **Fixtures:** `02b-scorer-fixtures.md` and `analysis/scorer_fixtures/`. Nothing is frozen |
| 0.3.2 | 2026-11-03 | **Targeted corrections to v0.3.1; nothing else changed.** (1) **Claim B** is a primary comparison only if both systems qualify and both have the test category "Target demonstrated"; if either has only a point estimate at or below 2%, the comparison is descriptive and does not enter the verdict (§10.8, `01b` §9). (2) **Event matching:** scored-field agreement removed from the primary matching; matching uses the ingredient set and evidence-locator anchors and leaves unanchored ambiguous outputs unmatched; the v0.2 value-assisted rules are a sensitivity variant (protocol 4.3, 4.4, 4.10). (3) **Frequency scoring** is directional: coarser predictions are correct, finer ones are unsupported (protocol 4.8, §4.2). (4) **`DEFF_hat`** has an exact formula, inputs and edge-case behaviour (§10.4.2 step 2), with a reference implementation and tests that agree with the simulation code. (5) **T2 simulation** rerun with every row at a 2.00% population IAR; the v0.3.1 adverse rows (2.24%) are corrected from 90.1% and 95.0% to 88.3% and 94.5% coverage (`01c` §2). (6) **Fixture reporting:** a machine-readable run record; the v0.3.1 suite re-counts at 60 checks (the v0.3.1 hand-over message said 65), the v0.3.2 suite has 101. Nothing is frozen |
| 0.3.3 | 2026-11-04 | **Focused statistical and scorer audit; nothing frozen.** `01c` rewritten: T1 voice effects verified under clipping, the induced pooled correlation exceeds the base correlation and `ρ_max` must bound it; T2 informative accepted counts investigated: the M6 failure is explained by size-weighted heterogeneity, no alternative method held across cluster-size relationships, the claim is restricted and **S11 stays unresolved**; T3 paired intervals regenerated with a corrected pairing, a superpopulation versus conditional distinction, B = 10,000 and Monte-Carlo errors. Zero accepted fields and fewer than two patients are explicit non-estimable states; zero-error Wald and percentile-bootstrap results are undefined and never certify; the fractional beta-quantile limit is described as an approximation. `01b` tables regenerated. Fuzz audit: an undefined IAR is no longer converted to 0.0. New decision note `02c` on E17 (undecided). Old T1 to T3 results superseded and kept in `results/superseded/v0.3.2/`. Blockers visible: S1, S11, S12, S13, independent scorer, E17 |
| 0.3.4 | 2026-11-04 | **Independent-review readiness; no change to scoring behaviour, statistical methods, cohort design or policy.** Added `01d-statistical-review-package.md` (S1, S2, S11, S12, S13: question, method, assumptions, simulation evidence and limits, what the reviewer must decide), `02d-scorer-contract.md` (inputs, outputs, algorithm, edge cases, expected fixture behaviour, silent points; E17 kept as an unresolved policy), `fixtures_export.json` (language-neutral fixtures with a fidelity check) and `02e-owner-decision-register.md`. Added `analysis/check_consistency.py` (54 checks). Fixed header version strings (`02-evaluation-protocol.md` line 3, `02b` generator), the missing README marking `analysis/scorer_fixtures/superseded_v0.3.2/`, and the specification date. Nothing is frozen; S1, S2, S11, S12, S13, E17, C13 and the independent scorer remain open |
| 0.3.6 | 2026-11-06 | **Statistical corrections and decision preparation after the v0.3.5 audit; no change to methods, results, scoring or policy.** `01d` corrected (S-1 power figures: oracle bound versus M6 as specified, shown from existing CSV files; S-2 unsupported 'floor alone' statement replaced; S-3 generator mean; S-4 random-voice target 1.972% / 1.979%; S-5 `m_eff` of the neutral T2 cell; S-7 oracle ρ values; S-8 'valid' removed) and the figures propagated to `01b` sections 5, 7.2(c), 7.3, 7.4 and 8.3, to this specification (10.4.2, C2, C13), `01c` and `02e`. `02e` completed (E1, E4, E14, E15 confirmations; E17, C13, TR-P2, TR-P3, TR-24 and R1 stated with decision, options and consequences). New `02f` (proposed resolutions for TR-01, TR-04, TR-06, TR-16, TR-24). `ref_scorer.py`, the fixtures and the simulation results are unchanged. Nothing is frozen |

**Unversioned wording amendments (E1 policy decisions, after commits `3f1c64f` and `d7c649f`).** §2 rule 5 (explicit substitution
link), §5.1 (rows `temporal_change`, `contradiction`, `unresolved`, and one sentence on `status` across encounters), §5.2 (rows
`injected_corruption` and `seeded_ambiguity`, rule 3) and §6 (new rules 7 and 8) were reworded to match the labels of the E1 pilot
generator, and the evaluation protocol §3.6 (B2 reads status) and §5.3 (`unresolved` row) were aligned. The version
number and section statuses are unchanged; nothing is frozen; no scoring behaviour, statistical method or result changed.

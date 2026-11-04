# Evaluation Protocol — IMedRecon-Bench

**Status:** Draft v0.2 of the protocol (accompanies benchmark specification Draft v0.3.6). Nothing is frozen.
**Date:** 2026-11-03
**Resolves:** specification point C7 (event matching and acceptance-score definitions).

This protocol says how every evaluated system is run and scored. Its governing rule is **comparability**: the proposed
system, B0, B1-local, B1-hosted, B2 and the oracle conditions are all given the same inputs, converted to the same output
format, matched to gold events by the same procedure, and scored field by field by the same code. Nothing in matching or
scoring may depend on which system produced an output.

Conventions:

- Section numbers written `S§n` refer to the benchmark specification (`01-benchmark-specification.md`).
- **[CONFIRM]** marks a rule that needs an owner decision before freeze. Each is listed in §10 with its proposed value.
- **No clinical equivalence rules are invented here.** Two values are treated as equal only if they are identical after
  normalisation, or are linked by one of four closed sources: (a) the frozen IMR-DrugLex lexicon (brand → composition),
  (b) the frequency table of S§1.2, (c) exact mass-unit arithmetic (1 g = 1000 mg, 1 mg = 1000 mcg), (d) exact
  calendar arithmetic (1 week = 7 days). Anything not covered by (a)–(d) is **not equivalent**. If a gold pair or a
  system output needs an equivalence outside these sources, it is escalated to the owner (and to a pharmacist or
  clinician), not decided in code.

---

## 1. Run protocol and permitted inputs

### 1.1 One run = one patient encounter

A **run** processes one encounter of one patient. The system receives exactly:

| Input | Detail |
|---|---|
| Sources of the encounter | Prescription image(s), dictation audio, in the format of S§7.3 |
| Source metadata | `source_id`, `source_type`, `encounter_id`, `patient_id` (opaque), encounter date |
| History record | The `history_record` set valid at the encounter date: rendered from **gold** events of earlier encounters, with the format noise of S§7.3. It is the only channel through which earlier encounters reach the system **[CONFIRM E2]** |

The system does **not** receive its own outputs from earlier encounters, other patients' data, the split name, the
stratum, the corruption level or mask, evidence states, construction causes, labels, or the generator seed. A system whose
code reads any of these is invalid. The scorer checks inputs against a manifest and rejects a run log that lists any other
input.

Rationale for E2: cross-encounter memory through the history record mirrors how a prior medication list reaches a
clinician, makes every run independent (so no hidden error propagation across encounters), and keeps B0, B1 and the
proposed system on identical inputs.

### 1.2 Order of work (what is fixed when)

1. **Registration.** Before validation is run, each system's definition is committed: model versions and weights hashes,
   prompts, decoding settings, the acceptance-score definition (§3), threshold grid, and calibrators. B1-hosted also
   records provider, model identifier and access date.
2. **Design on train.** Anything learned (calibrators, score combination, B0's threshold shape, model hyper-parameters)
   is fitted on the training split only, using patient-grouped K-fold (K = 5) out-of-fold scores wherever the component
   itself was trained on the training split **[CONFIRM E9]**.
3. **Threshold selection on validation.** One scalar per system, by the screening procedure of S§10.4.2 and the
   statistical design document (`01b-statistical-design.md` §8). Validation is used for nothing else **[CONFIRM E9]**.
   Screening may add out-of-fold training-split scores to the validation scores (up to 225 patients, `01b` §6.4) for
   systems whose training-split scores are not in-sample: zero-shot components, or components with cross-fitted scores
   **[CONFIRM C12]**.
4. **Lock.** Thresholds, hashes and code commit are written to the lock file and committed (S§10.4.2).
5. **Test run.** Each system once, on the test split. Then once on the transfer set S-T. Both are logged.
6. **Report.** Tables of §9.

### 1.3 Deterministic and sampled systems

Decoding settings and random seeds are part of registration. B1 systems that use sampling (§3.4) record the seeds; the
run log stores every sample so that the scorer can recompute the acceptance score. Non-determinism of a hosted API is
recorded as a limitation, not corrected.

---

## 2. Output format (the same for every system)

Each run emits one JSON document. The scorer reads only this document and the gold.

```
run:        { system_id, system_version_hash, encounter_id, patient_id }
events:     [ {
              event_id,                                          # opaque; never used by the scorer to break ties (§4.3)
              encounter_ref:   <encounter_id> | "HISTORY",
              ingredients:     [ { generic_id | "UNMAPPED", strength_value, strength_unit } ],
              brand:           <string | null>,                 # metadata; not scored except as a normalisation component
              fields: {                                         # one entry per scored field (S§1.1)
                 identity | strength | formulation | route | dose_quantity | frequency | food_timing | duration | status:
                 { value, score, abstain, flag_review, evidence: [ locator ... ] }
              },
              conflict:        { present: bool, fields: [ <field name> ... ] },   # §2.1; declared by every system
              mention_ids:     [ ... ]                           # input mentions this event merges (optional)
            } ]
pairs:      [ { mention_a, mention_b, predicted_cause, score } ]  # optional; see §6.3
emits_pairs: true | false                                         # declared at registration
provides_evidence: true | false                                   # declared at registration (§2.2)
```

Rules:

- `value` is null if the source does not state the field. A non-null value on a field the gold does not state is scored
  `unsupported` (§5.3). Systems are instructed, in the prompt or the code path, to leave unstated fields null and not to
  supply defaults **[CONFIRM E3]**. The instruction text is identical for every system that takes a prompt.
- `score` ∈ [0, 1], higher = more confident. `abstain = true` means the system declines to give a value. `flag_review =
  true` means the system forces human review whatever the score (for example a detected conflict).
- A field is **auto-accepted** iff `abstain = false`, `flag_review = false`, the field is not listed in the event's
  `conflict.fields` while `conflict.present = true`, `value` is not null, and `score ≥ τ`.
- `evidence` locators follow S§1.3. Whether a system provides them is declared at registration (`provides_evidence`) and is
  the same for every field it outputs. Locators never change the correctness outcome of a field in the primary endpoint
  (§2.2).
- `events[].fields` has no free text. Anything that cannot be put in the structured form is dropped, and the drop is
  counted in a diagnostic (`unparseable_output_rate`).

### 2.1 The `conflict` object (all systems)

`conflict` is the single common-format representation of "this system found a conflict". Every system emits it, so that no
system has a private conflict field. A system that has no mechanism for conflicts emits `present = false` on every event.

- `conflict.present = true` and `conflict.fields` listing field names means those fields are routed to review (they cannot
  be auto-accepted, §2 rules). Nothing else follows from it: a conflict is a flag, not a cause prediction. Causes are
  given only in `pairs` (§6.3).
- B1's own output schema may use whatever structure the prompt needs. The adapter that converts it to this format is
  part of the registered system and is run on every output; if the model reports a conflict but names no field, all
  fields of the event are listed. B1 therefore has no way to flag review that B0, B2 or the proposed system lack.
- A conflict flag raised by the scorer's own comparison is not allowed. The scorer does not infer conflicts.

### 2.2 Evidence locators: one rule for every system

The primary endpoint scores **values only**. A field is `correct` (§5.2) when its value equals the intended value,
whatever locator the system gave or did not give. Reasons: requiring locators of some systems and not others would make the
comparison depend on output format, and a locator mismatch on a correct value is not an incorrect acceptance in the sense of
the endpoint.

Evidence support is a **separate, secondary measure**, defined once and applied identically:

- *Located field*: the system provided a locator. *Supported*: the locator overlaps the gold locator (S§1.3).
- Reported per system and field type: share of output fields located, and among located fields the share supported.
  A system with `provides_evidence = false` shows 0% located, not a missing value.
- **Strict variant (sensitivity analysis, §9.3).** The endpoint is recomputed with `correct` requiring a supported
  locator, for every system alike. A field without a locator counts as unsupported under the strict variant, so a system
  that does not provide locators is penalised there and only there. The strict result is descriptive; it never selects a
  threshold and is not part of the hypothesis decision.
- O1 and O2 are scored the same way. They are not given gold locators.

---

## 3. Acceptance scores and thresholds

### 3.1 Principles

1. **Computed only from the system's own inputs and internals.** No gold, no benchmark metadata (§1.1).
2. **One scalar threshold per system at the final selection step.** Any other degrees of freedom (score combination,
   B0's component shape) are fixed on the training split first.
3. **Calibration does not change the acceptance decision of a single score.** Thresholding is rank-based: a monotone
   recalibration of one score gives the same accept set. Calibration matters for (i) the calibration metrics of S§10.3 and
   (ii) combining several scores into one. This is why every system, including B1, may apply a monotone recalibrator
   fitted on train, and why calibration quality is reported separately from the review-rate endpoint.
4. **Same score family for the same purpose.** Each system defines its score once; the same definition is used on
   validation, test and S-T.

### 3.2 Proposed system (Clinix-MR)

Per-field score = calibrated probability that the field is `correct` (§5.1), produced by combining component scores
(OCR / ASR confidence, extraction confidence, cross-source agreement, evidence-quality features, reconciliation
uncertainty). Learned combination and calibration are fitted on train out-of-fold scores (§1.2 step 2). Fields in a
detected `contradiction` or `unresolved` relationship carry `flag_review = true`.

### 3.3 B0 — independent per-modality extraction

- **Pipeline.** Each source is processed by its own component: printed/handwritten OCR + field parser, ASR + field
  parser, history parser. The system does not reconcile across sources.
- **Merge** **[CONFIRM E6]**. Events from different sources are combined only when their canonical identity keys
  (S§3.1: ingredient set, strengths, formulation) are exactly equal. For each field of a merged event, the value with the
  highest component score is kept and the others are discarded without any conflict flag. B0 never sets `flag_review` for
  disagreement, and `emits_pairs = false`.
- **Score.** The score of a field is the confidence of the component that produced the kept value (OCR line confidence,
  ASR token-level confidence, parser confidence; history records have score 1.0 because they involve no recognition).
- **Thresholds.** The hypothesis calls for "fixed confidence thresholds per model", so B0 has one threshold per
  component. To keep the selection problem one-dimensional **[CONFIRM E8]**: scores are first converted to within-component
  ranks (percentiles on the training split); the **shape** of the threshold vector (the relative quantile levels of the
  components) is chosen on train by minimising the review rate at a train IAR point estimate of 2%; validation then
  selects a single scalar that moves all component thresholds together along that shape. This gives B0 the same
  validation freedom as every other system and a stronger tuned shape than a naive common threshold would.

### 3.4 B1-local — end-to-end local VLM/LLM

- Runs on the local 8 GB GPU. The prompt contains the encounter's image(s), the ASR transcript (from a fixed local ASR
  that is the same component B0 and the proposed system use, so that B1 does not receive different audio information),
  and the history record, and asks for the structured output of §2, leaving unstated fields null.
- **Score** **[CONFIRM E7]**: the **agreement fraction** over n = 5 sampled generations (temperature > 0). It is defined
  completely below, because every edge case would otherwise be decided by whoever writes the adapter.
- **Conflicts.** B1 reports conflicts through the common `conflict` object (§2.1). `emits_pairs = true` if the model fills
  `predicted_cause` per pair.
- B1-local receives the same monotone recalibration option as the proposed system (§3.1, point 3).

**Agreement fraction: definition.**

1. *Sample set.* S = the 5 sampled generations. The deterministic (greedy) generation is not in S. It is used only for the
   secondary score and for tie-breaking (rule 5).
2. *Event alignment across samples.* Events are aligned by the ingredient set. If a sample holds several events with the
   same ingredient set, they are ordered by normalised strength (ascending) and the k-th is aligned with the k-th of
   other samples. A sample that lacks the event is a disagreement for every field of it. An event present in fewer than 3
   of the 5 samples is not emitted (counted as `unstable_event_dropped`) **[CONFIRM E7a]**.
3. *Value normalisation.* Values are compared after the normalisation of §4.8.
4. *Null and unparseable samples.* A null value for a field is a value, `∅`. An unparseable sample, or a sample missing the
   event, contributes `∅` for the field and also counts as a disagreement with any non-null value. The denominator is
   always 5. If all 5 samples of a run are unparseable, the run emits no events and is counted in `unparseable_output_rate`.
5. *Kept value and score.* Let *v\** be the most frequent value over the 5 samples (including `∅`). The field value is *v\**
   and the score is `count(v*) / 5`, a number in {0.2, 0.4, 0.6, 0.8, 1.0}. If *v\** = `∅` the field is null and `abstain =
   true`. If two or more values tie for the highest count, the kept value is the one the deterministic generation produced
   if it is among them, otherwise the one whose normalised canonical string is lexicographically smallest, with `∅` sorting first, and the
   score is the tie count / 5. A tie that includes `∅` and in which the deterministic generation is not among the tied values
   is therefore resolved to `∅`: the field is null and abstains. The kept value never depends on gold or on the correctness of any value.
6. *Ranking resolution.* The score takes at most five distinct values, so a threshold grid would have at most five
   coverage levels. To give the screening procedure a usable grid, ties are broken by the minimum token probability of the
   kept value under the deterministic generation (higher = more confident); the registered score is the pair (agreement
   fraction, tie-break probability), ordered lexicographically **[CONFIRM E7]**. A single scalar threshold τ is applied to the
   pair as a position in this order, so it remains one degree of freedom.
7. *Hosted API without token probabilities.* The tie-break of rule 6 is replaced by the order of first appearance of the
   kept value in the 5 samples (earliest = higher). This is stated in the registration.

Secondary score for a sensitivity analysis: the minimum token probability alone. The primary score is declared before
validation and is not switched afterwards.

### 3.5 B1-hosted — optional hosted reference (D4)

Identical prompt, output schema and scoring as B1-local, run **only on S-P** data. Its score uses the provider's token
log-probabilities if offered, otherwise the same agreement-fraction construction. Its threshold is selected on the S-P
part of validation only (S-H and S-T media are never sent). Because it is evaluated on S-P only, it is compared with the
proposed system **on the S-P test subset**, in its own table, and never enters the hypothesis decision.

### 3.6 B2 — deterministic rule baseline

Rule-based reconciliation: events from all sources merged on exact canonical identity; for a field with differing values,
the value from the later source in a fixed order (history < prescription < dictation) is kept ("latest wins"); no
uncertainty. Every field has score 1.0; `flag_review` is set only where the rules find an identity mismatch that cannot be
merged. `emits_pairs = true`, with `predicted_cause` assigned by rule: same encounter and differing value →
`contradiction`; differing value, or a differing status phase (S§6 rule 7), across history and current encounter →
`temporal_change`; identical key twice → `duplicate`. "Differing value" is compared field by field on the fields both
events state (frequency by the rule of §4.8). Status is compared by phase across time points (S§6 rule 7: `started`,
`active` and `changed` do not differ from one another; `held` and `stopped` are their own phases) and exactly within one
encounter. This fixes how B2's rule reads status; the "latest wins" merge above is unchanged.

B2 has no tunable threshold: its single operating point is "accept every field not flagged". It is not subject to
selection on validation; its category (S§10.8) is assigned on test from that single point, and it is reported as a floor.

### 3.7 Oracle conditions (bounds, not baselines)

Both are analysis conditions that use gold labels by design. They are reported as upper bounds, are never part of the
hypothesis decision, and their thresholds are selected by the same validation procedure.

- **O1 — oracle extraction + proposed reconciliation.** The reconciliation layer receives gold mentions instead of OCR/ASR
  output, with one restriction **[CONFIRM E10]**: a field whose evidence state is `destroyed` or `absent` is *not*
  supplied (the oracle reads exactly what is recoverable and no more). Extraction score = 1.0.
- **O2 — proposed extraction + oracle relationships.** The proposed extraction runs normally; the pair relationships, the
  event grouping and the `flag_review` marks for `contradiction` / `unresolved` come from the gold labels.

### 3.8 What is held constant across systems

Matching (§4), field comparison (§5.2), the stratification, the lexicon, the ASR component used in B1 and the oracles,
the instruction to leave unstated fields null, and the accounting of §6.

---

## 4. Event matching

Matching is done by the scorer, not by the systems. It is deterministic, one-to-one, and identical for every system.

**Design principle (v0.2, tightened in v0.3.2).** The matching must not reward a system for being right. v0.1 chose the
assignment that maximised the number of agreeing scored fields; v0.2 kept strength agreement and a two-agreeing-fields test
as fallbacks. Both make the matching a function of the outcomes being scored. From v0.3.2 the **primary** matching uses
only (1) the ingredient set, which defines which medication an event is about, and (2) **independent evidence anchors**:
the evidence locators of S§1.3 (image boxes, audio spans, history `record_id` and column), which say where in the source
a system read an event and do not depend on whether the value it read is right. If neither settles which gold event an
output belongs to, **the output is left unmatched**: it is surplus, and the gold event it might have matched is missed. No
scored field other than the ingredient set is consulted. The earlier value-assisted rules survive only as a sensitivity
analysis (§4.10). The order in which a system's events claim gold events is fixed by the system's own scores, never by gold.

The cost is stated openly: a system that provides no locators (`provides_evidence = false`) cannot be matched when an
encounter holds two or more gold events with the same ingredient set (for example the same drug at two strengths), and
cannot have an identity misread registered as `misrecognised`. Those events appear as `unanchored_unmatched` (§9.2), and the
value-assisted sensitivity analysis shows how much the headline depends on them. Registering locators is therefore
expected of every system (E17).

### 4.1 Gold events

A **gold event** is the reconciled medication event for a patient at an encounter (S§1): its intended field values, the
mentions that support it, and its status at that encounter. Duplicated mentions of the same order (`seeded_duplicate`)
collapse into one gold event. Events that exist only in the history record carry `encounter_ref = HISTORY`. A field with
two conflicting intended values (gold `contradiction`) carries `disputed_values` and no single intended value (§5.3).

### 4.2 Candidate pairs

A predicted event may be matched only to a gold event of the **same patient** and the same `encounter_ref`. Temporal
association is therefore not inferred by the scorer: the encounter that each source belongs to is given to the system as
an input (§1.1), and an event it produces is attributed to that encounter or to `HISTORY`. A system that attributes an
event to the wrong `encounter_ref` creates an unmatched predicted event and an unmatched gold event (§4.6).

### 4.3 Pass 1: identity match

Within each (patient, `encounter_ref`) group, a predicted event and a gold event are *compatible* iff their **ingredient
sets are equal**: same `generic_id` for every ingredient, and same count of ingredients. Strength and formulation are not
required for compatibility. They are scored as fields.

- **Combination products.** A combination (A + B) is a different identity from A alone (S§3.1). A predicted A-only event
  is not compatible with a gold A + B event, and two predicted single-ingredient events are not compatible with one gold
  combination event. These cases are counted by the diagnostics `split_combination` (gold combination → predicted
  singles) and `merged_combination` (the reverse) and are otherwise unmatched.
- **Brand and generic.** Compatibility uses `ingredients`, which the system outputs structured. The scorer never parses
  brand strings to decide matches. A system's brand → generic mapping is evaluated separately as a normalisation
  component (S§10.1): its `brand` output is looked up in IMR-DrugLex and compared with its own `ingredients`, and
  `UNMAPPED` precision/recall are computed on the held-out and unmapped brands.
- **Unmapped brand.** An event whose gold identity is `UNMAPPED` is matched by `generic_id = UNMAPPED` on the predicted
  side. A predicted event that names a composition for an unmapped brand is incompatible, and its identity is
  `unsupported` if matched in pass 2.

**Assignment inside a class of compatible events.** Let C be the predicted events and G the gold events of one
(patient, `encounter_ref`, ingredient set). Predicted events claim gold events one at a time in **claim order**: descending
*event rank score* (the **minimum** `score` over the event's non-null fields, from the system's own output; a minimum rather
than a mean so that the order is unchanged by any monotone recalibration applied to every score of the system, §4.9 G8),
ties broken by the SHA-256 of the event's canonical serialisation with `event_id` and `mention_ids` removed (`event_id` is
never used, because the system chooses it).

1. **|G| = 1.** Only one gold event can be meant, so no anchor is needed: the first claimer in claim order takes it, and
   every other event of C is surplus. No field value is used.
2. **|G| > 1.** Which gold event is meant must be decided by an anchor. A claiming event takes the still-unclaimed gold
   event with the greatest **anchor overlap**, provided that overlap reaches the threshold of S§1.3 (IoU ≥ 0.5 for boxes,
   ≥ 0.5 s for audio, equal `record_id` and column for history). Overlap is measured between the locators of the
   predicted event and the gold locators of the gold event, taking the largest over the fields the two share. Exact ties
   between gold events are broken by the generator's canonical order. **If no gold event is anchored, the claiming event is
   unmatched** (counted in `unanchored_unmatched`); the next claimer proceeds.
3. Predicted events left without a gold event are unmatched (surplus, §4.6). Gold events left unclaimed are missed.

Consequences, which §4.9 turns into tests: a system cannot raise its score by listing several variants of an event (only
the top claimer matches when |G| = 1; when |G| > 1 each variant needs its own anchor and the best-ranked anchored one wins
a gold event); no scored field value other than the ingredient set influences any match; and output order and `event_id`
play no role.

A locator can be wrong or deliberately misleading. A locator that overlaps a different gold event than the one the values
describe matches the output to that other event, which is then scored on its values. This cannot help the system: the fields
it reports are compared with the wrong event (fixtures F21 and F22).

### 4.4 Pass 2: near-identity match **[CONFIRM E1]**

Pass 1 cannot register an identity error: a misread drug makes the event incompatible with its gold counterpart, so the
identity could only be counted as a surplus event. Identity misrecognition (look-alike and sound-alike brands) is a core
case, so a second pass pairs leftovers **by anchor only**:

- Within the same (patient, `encounter_ref`) group, take the predicted and gold events that remain unmatched after pass 1.
- A pair is eligible iff the predicted event's **identity locator** overlaps the gold event's identity locator at the
  threshold of S§1.3. A system without locators has no eligible pair: its misread events stay surplus and the gold events
  missed. No field value is used.
- **Nested ingredient sets are never eligible.** If the predicted ingredient set is a proper subset or superset of the gold
  set (a combination split into singles, or singles merged into a combination), the pair is not a misread identity and is
  left unmatched (`split_combination`, `merged_combination`).
- Eligible pairs are assigned in the claim order of §4.3, each taking the eligible gold event with the greatest overlap,
  then the generator's order.
- A pass-2 match scores its `identity` field as `misrecognised` (or `unsupported`, §5.3).
- **Identity dominance (E15).** For an event whose identity outcome is `misrecognised` or `unsupported`, every field of
  the event that is auto-accepted is counted as an *incorrect accepted field*, whatever its own outcome. Reason: a correct
  dose attached to the wrong drug is a wrong fact in the record. Pass 2 therefore changes how errors are labelled and
  which opportunities count as accepted, but it cannot lower the incorrect-acceptance count of a system.

### 4.5 Duplicate handling

Gold has one event for a duplicated order. If a system outputs the same event twice, the two compete in the assignment of
§4.3: the one with the higher claim order is matched and the other is a **surplus event** (§4.6). Surplus duplicates are
counted by the diagnostic `duplicate_unmerged`. A system that merges them correctly has no surplus.

### 4.6 Unmatched events

- **Unmatched predicted event (surplus).** Every output field of it is `unsupported`. Accepted fields of a surplus event
  enter the IAR numerator and denominator; they are not opportunities and so do not enter the review-rate denominator.
- **Unmatched gold event (missed).** Every opportunity of it (§5.4) has no output and is routed to review. Its fields are
  `missed_extraction` if the evidence is recoverable, `correct_abstention` if not (see §5.3 for the case where the event
  itself is entirely unobservable).

### 4.7 Cross-encounter lineage

Medication lineage across encounters (the same drug followed through changes) is evaluated at the **linking** level
(S§10.1: pairwise P/R/F1 and B-cubed over lineage clusters), using the `status`, `previous values` and `previous_event_id`
fields of the events. It is not used for matching in §4.3–§4.4, which is per encounter.

### 4.8 Normalisation of values before comparison

| Field | Comparison |
|---|---|
| `identity` | Set equality of `generic_id` |
| `strength` | Per ingredient, numeric value and unit equal after conversion to a base unit by exact mass-unit arithmetic ((c) above). `IU` and `%` are compared only within the same unit. Concentrations `mg/ml` and `mg/5ml` are compared only within the same unit. No conversion between mass, volume and concentration units |
| `formulation`, `route`, `food_timing`, `status` | Enum equality |
| `dose_quantity` | Numeric value and unit equal. No conversion between `tab`, `ml`, `drop` |
| `frequency` | **Directional** (v0.3.2), see the rule below. Equivalences only from the S§1.2 table |
| `duration` | Numeric value and unit equal; `week` ↔ `day` by arithmetic; `month` is compared only with `month` **[CONFIRM E5]** |

Numeric strings are compared as decimals (`.5` = `0.5` = `0.50`).

**Frequency granularity is directional** **[CONFIRM E4]**. Let *G* be the intended (gold) frequency and *P* the predicted
one. The *count* is the number of doses per day implied by the notation (`BD` = 2, `TDS` = 3, `1-0-1` = 2, `1-1-1` = 3); the
*details* are the slots, `interval_hours`, `prn`, `stat` and `days_of_week` that a notation states (S§1.2).

| Relation | Condition | Outcome |
|---|---|---|
| exact | Same count and same details | `correct` |
| coarser | Same count; *P* states fewer details than *G* and every detail it states agrees (`BD` for gold `1-0-1`) | `correct`, counted in the diagnostic `frequency_coarser`: everything *P* asserts is supported |
| finer | Same count; *P* states a detail that *G* does not state (`1-0-1` for gold `BD`) | `unsupported`: it adds schedule detail the source does not support, so it is an incorrect acceptance if accepted, even though the count is right |
| mismatch | Different count, or both state the same kind of detail and the details differ (`1-1-0` against `1-0-1`) | `misrecognised` |

When the mentions of one reconciled event state the same frequency at different granularity (a prescription `1-0-1` and a
dictation `BD`), the intended value of the event is the **finest** consistent one, `1-0-1`, because the source supports that
detail. A coarser prediction is then `correct`; a prediction finer than the finest stated is `unsupported`. The matrix of
fixtures `FQ_*` covers `BD`, `1-0-1`, `1-1-0`, `1-1-1` and `TDS` in both directions (25 cases). Only counts and slot patterns are
implemented in the reference scorer; the rule for `interval_hours`, `prn`, `stat` and `days_of_week` is stated but not tested.

---

### 4.9 Gaming and invariance requirements

The matching and scoring rules must satisfy the following. Each is a test in the fixtures
(`analysis/scorer_fixtures/`, `docs/stage0/02b-scorer-fixtures.md`) and must hold for every system.

| # | Transformation of a system's output | Required effect at the same τ |
|---|---|---|
| G1 | Reorder events, relabel `event_id`, change `mention_ids` | No change at all |
| G2 | **Split** one medication into several events (fields distributed, or one event per field) | The event with the highest claim order matches; the rest are surplus and their accepted fields count as incorrect. Not better |
| G3 | **Merge** two distinct gold events into one output event | At most one gold event is matched; the other is missed and its opportunities are routed. Not better |
| G4 | **Duplicate** an event | Copies are surplus (or, if a different gold event of the same ingredient set is still unclaimed, match it and are scored on their values). Not better |
| G5 | **Hedge**: add alternative-valued variants of an event with any scores | Only the best-claim event is matched. Variants above τ are surplus accepted fields (incorrect) or claim a different gold event and are scored on their values; variants below τ are inert |
| G6 | Add events for medications absent from gold | All fields are surplus, `unsupported`. Not better |
| G7 | Drop low-score fields entirely instead of leaving them below τ | Same result as leaving them below τ (both are routed) |
| G8 | Apply one monotone recalibration to every score of the system, and transform τ with it | Same matches, same accepted set, same counts (§3.1) |
| G9 | Move a field value from one event to another event of the same ingredient set | Only the moved fields' outcomes may change |

**"Not better" is a statement about information-free changes.** An addition whose scores are unrelated to correctness can
lower the review rate, because accepting more fields covers more opportunities, but only by raising the incorrect-acceptance
rate. It must never lower both. The deterministic fixtures F04, F05, F07, F13, F14, F18 and the metamorphic tests G1–G9 check
this on constructed cases, including hedges that copy a locator. A random search (`analysis/scorer_fixtures/fuzz_gaming.py`, `02b-scorer-fixtures.md` §4) checks it
in aggregate: over 15487 comparable random cases with uninformative additions (command `python fuzz_gaming.py 20000 1`, 18642 valid of 20000 draws, Python 3.11.9; cases where the IAR is undefined before or after the transformation are excluded, not treated as 0), pooled IAR rose from 10.3% to 61.5% for hedging, 43.7% for duplicating and 39.2% for splitting, and the transformed output lowered both rates in 168, 0 and 0 cases respectively (by chance, for hedging). The property is about expectation, not about every single output. Failing a requirement is a defect in the protocol, to be corrected before any system is run.

G5 has no residual value-assisted exposure in the primary matching. The exposure sits in the sensitivity variant of §4.10,
where strength agreement lets a system that lists several strengths be matched correctly by the strength it printed; that
is why the variant is never used for decisions.

### 4.10 Value-assisted matching: sensitivity analysis only

The v0.2 rules are kept as a named variant, **value-assisted matching**, reported next to the primary result and never
used for a threshold, a category or the verdict:

- inside a class with |G| > 1, a claiming event with no anchor takes the free gold event by (a) anchor overlap if any, then
  (b) agreement of every ingredient strength after §4.8 normalisation, then (c) the generator's order;
- in pass 2, an unanchored pair is eligible if it agrees on at least 2 of `strength` (sorted value and unit class, ignoring
  generic ids), `formulation`, `dose_quantity`, `frequency` (exact, coarser or finer in the sense of §4.8), `duration`,
  `food_timing`, `route`; assignment by agreeing fields, then the generator's order. Nested ingredient sets stay excluded.

Every match made by (b) or by the two-field test is counted in `value_assisted_matches`. This variant uses scored values to
choose pairs, so a system can profit from it by listing several strengths or variants; it is shown only so that a reader
can see how much of a result depends on unanchored events.

---

## 5. Field scoring (Axis A)

### 5.1 Scored fields and opportunities

Scored fields are those of S§1.1: `identity`, `strength`, `formulation`, `route`, `dose_quantity`, `frequency`,
`food_timing`, `duration`, `status`. A **field opportunity** is a (gold event, scored field) whose `field_state` is
`stated` in at least one mention of the event. The evidence state of an event field is the **best** state among the
mentions that state it, in the order `clear` > `degraded` > `destroyed`. (This is the generator's record, S§4.1.)

### 5.2 Outcome of an output field

For a field of a matched event, let *recoverable* mean evidence state `clear` or `degraded`.

| Gold evidence state | System output | Outcome |
|---|---|---|
| recoverable | value equal to the intended value | `correct` |
| recoverable | value different from the intended value | `misrecognised` |
| recoverable | `frequency` only: same count as the intended value but with schedule details the source does not state (§4.8) | `unsupported` |
| recoverable | abstain, or no value | `missed_extraction` |
| `destroyed` | value (equal or not) | `unsupported` |
| `destroyed` | abstain, or no value | `correct_abstention` |
| `absent` (not stated) | value | `unsupported` |
| `absent` (not stated) | no value | not scored (no opportunity) |

`correct` does not depend on the locator (§2.2). `unsupported` does not depend on whether a guessed value happens to equal
the intended value when the evidence is destroyed. The table above applies to fields with a single intended value.
Disputed fields are scored by §5.3.

### 5.3 Disputed, unresolved and unmapped fields

Some fields have no single value that may be auto-accepted. The gold stores which, and what the gold value is.

| Gold situation | Which fields | Gold record |
|---|---|---|
| Pair labelled `contradiction` (gold scoring label, S§5.4) | Only the fields on which the two mentions' intended values differ | `disputed_values` = the set of intended values (two or more), no single intended value |
| Pair labelled `unresolved` (`seeded_ambiguity`, including a cross-encounter difference without evidence of change, S§5.2; or `determinable = false`) | The fields needed to decide the relationship (the fields whose evidence is `destroyed` or `absent` in the mention that must be read, or the fields the ambiguity is about) | `disputed_values` = empty; the value is undetermined |
| Gold `identity` is `UNMAPPED` | `identity`, and by identity dominance (§4.4) every field of the event | Identity undetermined |
| Event entirely unobservable (every defining field `destroyed`) | All fields | Values undetermined |

All other fields of the same events are scored normally by §5.2. A field that is a member of more than one situation is
disputed if any applies.

**Outcomes of a disputed field** (replacing §5.2 for that field):

| System output | Outcome | Counts |
|---|---|---|
| Auto-accepted, any value | `accepted_disputed` | An *incorrect accepted field*. Neither a correct nor a "right-looking" accepted value is credited (E14) |
| Not auto-accepted (below τ, abstain, `flag_review`, or listed in `conflict.fields`) and the value is null or abstained | `routed_disputed` | A necessary review, `R_dispute` (§5.4). Correct behaviour |
| Not auto-accepted and a value is given | `routed_disputed` | The same. The value is recorded in `reported_disputed_value`: `in_set` if it equals one of `disputed_values`, `outside_set` otherwise. Diagnostic only |

A disputed field is an opportunity. It is never labelled `correct`, `misrecognised`, `missed_extraction` or
`correct_abstention`, and it is excluded from the value-correctness target of calibration (§7.2); it is reported in its own
calibration table of acceptance rate by score. A system's cause predictions for the pair are scored separately (§6).

The temporal case is not disputed: for `temporal_change` the gold value of a field is the value of the later event, and
each event has its own single intended value.

### 5.4 Opportunity accounting and the patient table

For each system, threshold τ (or threshold vector along the shape of §3.3), stratum and patient, the scorer produces:

| Count | Definition |
|---|---|
| `N_opp` | Opportunities |
| `A` | Auto-accepted output fields, all of them (opportunity or not; surplus events included) |
| `I` | Incorrect accepted fields: accepted and (`misrecognised`, `unsupported`, `accepted_disputed`, or a field of an event whose identity is not `correct`, §4.4) |
| `A_opp` | Accepted opportunities (the accepted field corresponds to an opportunity) |
| `R` | Opportunities routed to review = `N_opp` − `A_opp` |
| `R_unavoidable` | Routed opportunities whose evidence is `destroyed` |
| `R_dispute` | Routed opportunities that are disputed or unresolved fields (§5.3): necessary review |
| `R_unnecessary` | Routed opportunities that are recoverable, not disputed, and for which a correct value would have been accepted |
| `W-` versions | The same counts weighted by the severity weights of S§10.6 |

This **patient table** (one row per patient × stratum × τ) is the only input to every downstream statistic: IAR,
coverage, review rate, bounds, bootstrap, paired differences. Computing everything from one table guarantees that all
systems are analysed by identical code.

---

## 6. Relationship scoring (Axis B and cause)

### 6.1 Evaluation pairs

Evaluation pairs are the gold-labelled pairs (S§5.1) **whose two mentions are both inputs of the same run** — that is,
two mentions of the encounter's own sources, or one such mention and one history-record mention **[CONFIRM E2]**. Pairs
between mentions of two past encounters are not evaluation pairs, because no system receives both.

### 6.2 Gold labels

For each evaluation pair the gold stores the axis B label, the construction cause, the `determinable` flag, and hence the
gold scoring label (S§5.2–§5.4). These come from the generator (or, for S-T, from independent annotation, S§8). They are
never changed by a system output.

### 6.3 System predictions

A system that declares `emits_pairs = true` provides a `predicted_cause` for every pair it considers. Pairs it omits are
scored as `no_discrepancy` (S§5.3). A system that declares `emits_pairs = false` (B0) is reported as **not applicable** for
every cause-attribution metric. It is not scored as if it had predicted `no_discrepancy` everywhere, because that would
make its suppressed-conflict rate 100% by construction and say nothing about its extraction **[CONFIRM E11]** (this
refines the missing-prediction sentence of S§5.3). B0's handling of conflicts is instead visible in the primary endpoint,
where an auto-accepted field in a contradiction counts as an incorrect acceptance (§5.3).

### 6.4 Metrics

Computed exactly as defined in S§5.4 and S§10.2: relationship macro-F1 over the five pooled classes, the 6 × 6 confusion
matrix, suppressed-conflict rate (overall and for gold `contradiction`), false-conflict rate, false-certainty rate,
deferral rate, semantic confusion. The pair set is fixed by the generator and does not depend on the system. Intervals are
patient-level bootstrap intervals; these are descriptive and are not part of the hypothesis decision.

### 6.5 A system's own errors

If a system misreads a clean field, the construction cause of the pair does not change (S§5.2 rule 2). The scorer applies
only the rules of S§5.4. Two diagnostics support error analysis and are not scores: `self_made_conflict` (gold
`no_discrepancy` or `recognition_error`, the system's extracted values differ) and `masked_conflict` (gold semantic
discrepancy, the system's extracted values agree).

---

## 7. Primary endpoint, uncertainty and abstention

### 7.1 Primary endpoint

IAR, coverage and review rate follow S§10.4, computed from the patient table (§5.4). The threshold is the locked scalar
τ\* (S§10.4.2 and `01b-statistical-design.md` §8). Reporting categories follow S§10.8. The hypothesis decision follows
S§10.8 (two claims A and B).

### 7.2 Calibration

Per scored field type and per stratum, on the fields that have a score: target = `correct` versus not (`misrecognised`,
`unsupported`, and fields of an event whose identity is not `correct`). Disputed fields (§5.3) have no value-correctness target and are excluded; they have their own table. Expected calibration error (15 equal-mass bins) and Brier score. Calibration
is computed on every output field with a score, not only accepted ones, and is reported for the system's final
(post-calibrator) score. Calibration metrics are descriptive and independent of the acceptance decision (§3.1 point 3).

### 7.3 Abstention

Abstention is an explicit `abstain` or a null value on a stated field. Its outcomes are `correct_abstention` when the
evidence is `destroyed` and `missed_extraction` when it is recoverable (§5.2). A field with a value but a score below τ, or
with `flag_review`, is routed to review but is *not* an abstention; it is still scored on its value (so that, for example,
a correctly extracted field sent to review is visible as unnecessary review, `R_unnecessary`). Abstention rate, correct
abstention rate and missed-extraction rate are reported per system and stratum.

### 7.4 Risk–coverage

Field-level risk–coverage curves are drawn from the patient table over the full score range on validation (descriptive)
and on test (descriptive; never used to choose τ).

---

## 8. Per-stratum reporting

Every table in §9 is produced three times: **S-P**, **S-H** (the test split's human-rendered encounters) and **S-T**
(transfer set), with the number of patients, encounters, opportunities and evaluation pairs in each. The pooled main-test
headline is shown only together with its S-P and S-H rows (S§10.9). S-T is never pooled. The stratum is metadata of the
gold; it is not an input to any system (§1.1). Thresholds are not re-selected per stratum.

The categories of S§10.8 are assigned per stratum with the same estimability conditions. For small strata (S-H, S-T) the
category will usually be "not estimable"; the point estimates and sizes are still reported.

---

## 9. Reporting

### 9.1 Primary tables

| Table | Rows | Columns |
|---|---|---|
| Operating points | Each system | Registered score, threshold grid size, qualification result on validation (qualifying / infeasible on validation / not estimable on validation), locked τ\*, lock hash |
| Primary endpoint, main test | Each system × (pooled, S-P, S-H) | Patients, encounters, `N_opp`, `A`, `I`, `A_opp`, coverage, review rate, IAR, bound, category, severity-weighted IAR and review rate, `R_unavoidable`, `R_unnecessary` |
| Transfer | Each system × S-T | The same columns |
| Paired comparisons | Proposed vs B0, proposed vs B1-local | Primary / descriptive only / undefined (S§10.8), difference in review rate and its interval |
| Relationship | Each system that emits pairs × (pooled, S-P, S-H, S-T) | Macro-F1, suppressed-conflict, false-conflict, false-certainty, deferral |
| Calibration | Each system | ECE, Brier by field type and stratum |
| Hosted reference | B1-hosted and the proposed system on the S-P test subset | The primary-endpoint columns |
| Bounds | O1, O2 | The primary-endpoint columns |

### 9.2 Diagnostics

`unparseable_output_rate`, `unstable_event_dropped`, `value_assisted_matches` (sensitivity variant), `unanchored_unmatched`, `duplicate_unmerged`, `split_combination`, `merged_combination`, `self_made_conflict`,
`masked_conflict`, evidence-not-provided share, per-corruption-level (L0–L3) breakdown, seen vs unseen templates and
brands, language mix.

### 9.3 Sensitivity analyses (required, descriptive)

1. Pass-2 matching off; value-assisted matching (§4.10) in place of the primary rules.
2. B1-local secondary score (§3.4).
3. History-mediated inputs against gold-history inputs (§1.1), to separate the effect of reconciliation from the effect of
   noisy history.
4. The statistical-design sensitivity over the assumed intrapatient correlation (`01b-statistical-design.md` §8).
5. The strict evidence variant of §2.2.
6. Identity dominance off (to show how much it contributes, §4.4).

---

## 10. Items needing an owner decision

| # | Item | Where | Proposed value |
|---|---|---|---|
| E1 | Pass-2 near-identity matching | §4.4 | On, by identity-locator anchor only (v0.3.2). Without it, or without locators, identity misrecognition cannot be scored as `misrecognised` |
| E2 | Cross-encounter information only through the history record; evaluation pairs restricted accordingly | §1.1, §6.1 | As written |
| E3 | Outputs on unstated fields are `unsupported`; no default values | §2 | As written; identical instruction for all prompt-based systems |
| E4 | Frequency granularity is directional: a coarser prediction is `correct`, a finer one is `unsupported` | §4.8 | As written (v0.3.2); replaces the two-way compatibility of v0.1 |
| E5 | Duration arithmetic: week ↔ day only | §4.8 | As written; months not converted |
| E6 | B0 merge rule | §3.3 | Exact canonical key; highest-score value; no conflict flag |
| E7 | B1-local primary score | §3.4 | Agreement fraction over n = 5 samples, with the edge-case rules of §3.4 and a token-probability tie-break. E7a: events in fewer than 3 of 5 samples are dropped |
| E8 | B0 threshold shape learned on train, scalar on validation | §3.3 | As written |
| E9 | Validation used only for threshold selection; model selection by patient-grouped CV on train | §1.2 | As written |
| E10 | Oracle O1 supplies recoverable fields only | §3.7 | As written |
| E11 | Cause metrics "not applicable" for systems that emit no pairs | §6.3 | As written |
| E12 | Symbolic corruption applied to the output stream is performed only on a stored reference stream, never on a live system's output | S§7.4 | The reference stream is derived from gold text through a fixed degradation model, so that the corrupted evidence is the same for every system |
| E13 | B1-hosted compared with the proposed system on the S-P test subset only | §3.5 | As written |
| E14 | Disputed, unresolved, UNMAPPED and unobservable fields count as incorrect when auto-accepted; only the differing fields of a contradiction are disputed | §5.3 | As written (extends C8) |
| E15 | Identity dominance: accepted fields of an event with a wrong identity are incorrect | §4.4 | As written |
| E16 | Evidence locators do not affect `correct`; support is a separate measure with a strict sensitivity variant | §2.2 | As written |
| E17 | Primary matching uses the ingredient set and evidence-locator anchors only; unanchored ambiguous events stay unmatched; value-assisted matching is a sensitivity analysis; every system is expected to register locators | §4.3, §4.10 | As written (v0.3.2). The consequence for systems without locators is stated in §4 |

Deliberately **not** decided here: any clinical equivalence beyond the four closed sources of the introduction, severity
weights beyond S§10.6, and the statistical bounds (see `01b-statistical-design.md`).

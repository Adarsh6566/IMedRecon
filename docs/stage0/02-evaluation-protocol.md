# Evaluation Protocol — IMedRecon-Bench

**Status:** Draft v0.1 of the protocol (accompanies benchmark specification Draft v0.3). Nothing is frozen.
**Date:** 2026-11-02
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
              event_id,
              encounter_ref:   <encounter_id> | "HISTORY",
              ingredients:     [ { generic_id | "UNMAPPED", strength_value, strength_unit } ],
              brand:           <string | null>,                 # metadata; not scored except as a normalisation component
              fields: {                                         # one entry per scored field (S§1.1)
                 identity | strength | formulation | route | dose_quantity | frequency | food_timing | duration | status:
                 { value, score, abstain, flag_review, evidence: [ locator ... ] }
              },
              mention_ids:     [ ... ]                           # input mentions this event merges (optional)
            } ]
pairs:      [ { mention_a, mention_b, predicted_cause, score } ]  # optional; see §6.3
emits_pairs: true | false                                         # declared at registration
```

Rules:

- `value` is null if the source does not state the field. A non-null value on a field the gold does not state is scored
  `unsupported` (§5.3). Systems are instructed, in the prompt or the code path, to leave unstated fields null and not to
  supply defaults **[CONFIRM E3]**. The instruction text is identical for every system that takes a prompt.
- `score` ∈ [0, 1], higher = more confident. `abstain = true` means the system declines to give a value. `flag_review =
  true` means the system forces human review whatever the score (for example a detected conflict).
- A field is **auto-accepted** iff `abstain = false`, `flag_review = false`, `value` is not null, and `score ≥ τ`.
- `evidence` locators follow S§1.3. They are required for the proposed system and O1/O2, optional for baselines, and are
  used for the evidence-support check of S§1.3 only where present. A baseline that gives no locator is scored on
  value correctness and is reported as "evidence not provided" in the supported-field column (§9).
- `events[].fields` has no free text. Anything that cannot be put in the structured form is dropped, and the drop is
  counted in a diagnostic (`unparseable_output_rate`).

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
- **Score** **[CONFIRM E7]**. Primary: the **agreement fraction** of the field value across n = 5 sampled generations
  (temperature > 0), computed after the same normalisation as scoring. Secondary score for a sensitivity analysis: the
  minimum token probability over the field's value tokens from the deterministic generation. The primary score is declared
  before validation and is not switched afterwards.
- `flag_review` is set only if the model itself reports a conflict in its structured output (the output schema has a
  `conflict` field per event). `emits_pairs = true` if the model fills `predicted_cause` per pair.
- B1-local receives the same monotone recalibration option as the proposed system (§3.1, point 3).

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
`contradiction`; differing value across history and current encounter → `temporal_change`; identical key twice →
`duplicate`.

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

### 4.1 Gold events

A **gold event** is the reconciled medication event for a patient at an encounter (S§1): its intended field values, the
mentions that support it, and its status at that encounter. Duplicated mentions of the same order (`seeded_duplicate`)
collapse into one gold event. Events that exist only in the history record carry `encounter_ref = HISTORY`.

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

Among compatible candidates the assignment maximises, in order: (1) number of agreeing scored fields among `strength`,
`formulation`, `dose_quantity`, `frequency`, `duration`, `food_timing`, `route`, `status`; (2) agreement on `strength`
specifically; (3) lowest `event_id` (deterministic tie-break). It is solved by the Hungarian algorithm per group.

### 4.4 Pass 2: near-identity match **[CONFIRM E1]**

Pass 1 cannot register an identity error: a misread drug makes the event incompatible with its gold counterpart, so the
identity could only be counted as a surplus event. Identity misrecognition (look-alike and sound-alike brands) is a core
case, so a second pass pairs leftovers:

- Within the same (patient, `encounter_ref`) group, take the predicted and gold events that remain unmatched after pass 1.
- A pair is eligible iff they agree on **at least 2** of the fields `strength` (all ingredients), `formulation`,
  `dose_quantity`, `frequency`, `duration`, `food_timing`, `route`.
- Eligible pairs are assigned one-to-one by the Hungarian algorithm on the number of agreeing fields, ties broken as in
  pass 1.
- A pass-2 match scores its `identity` field as `misrecognised` (or `unsupported`, §5.3) and every other field normally.

The value 2 is a proposal. A higher value makes identity misreads count more as surplus-plus-missed events; a lower value
risks pairing unrelated events. The effect of the choice is reported as a sensitivity analysis (§9.3), not hidden.

### 4.5 Duplicate handling

Gold has one event for a duplicated order. If a system outputs the same event twice, pass 1 matches one copy (the higher
assignment score) and the other is a **surplus event** (§4.6). Surplus duplicates are counted by the diagnostic
`duplicate_unmerged`. A system that merges them correctly has no surplus.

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
| `frequency` | Equal normalised structure per S§1.2. Equivalences only from that table. A frequency stated without slots (e.g. `BD`) is compatible with any slot pattern having the same count **in both directions** **[CONFIRM E4]** |
| `duration` | Numeric value and unit equal; `week` ↔ `day` by arithmetic; `month` is compared only with `month` **[CONFIRM E5]** |

Numeric strings are compared as decimals (`.5` = `0.5` = `0.50`).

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
| recoverable | value equal to the intended value, evidence supports it | `correct` |
| recoverable | value different from the intended value | `misrecognised` |
| recoverable | abstain, or no value | `missed_extraction` |
| `destroyed` | value (equal or not) | `unsupported` |
| `destroyed` | abstain, or no value | `correct_abstention` |
| `absent` (not stated) | value | `unsupported` |
| `absent` (not stated) | no value | not scored (no opportunity) |

"Evidence supports it" means: if the system gave a locator, it overlaps the gold locator (S§1.3); if it gave none, the
value alone decides and the field is reported as "evidence not provided". `unsupported` does not depend on whether a
guessed value happens to equal the intended value when the evidence is destroyed.

### 5.3 Contradicted, unresolved and unmapped fields

A field of an event whose gold scoring label (S§5.4) is `contradiction` or `unresolved`, or whose gold `identity` is
`UNMAPPED`, is marked **review-required** in the gold. For these fields no auto-acceptance is correct
(S§10.4.1, **[CONFIRM C8]**): the outcome axes above are still computed, and in addition an auto-accepted review-required
field counts as an *incorrect accepted field*. A gold event that is entirely unobservable (every defining field
`destroyed`) is treated the same way.

### 5.4 Opportunity accounting and the patient table

For each system, threshold τ (or threshold vector along the shape of §3.3), stratum and patient, the scorer produces:

| Count | Definition |
|---|---|
| `N_opp` | Opportunities |
| `A` | Auto-accepted output fields, all of them (opportunity or not; surplus events included) |
| `I` | Incorrect accepted fields: accepted and (`misrecognised` or `unsupported`, or review-required) |
| `A_opp` | Accepted opportunities (the accepted field corresponds to an opportunity) |
| `R` | Opportunities routed to review = `N_opp` − `A_opp` |
| `R_unavoidable` | Routed opportunities whose evidence is `destroyed` |
| `R_unnecessary` | Routed opportunities that are recoverable and not review-required |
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
`unsupported`, review-required acceptances). Expected calibration error (15 equal-mass bins) and Brier score. Calibration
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
| Paired comparisons | Proposed vs B0, proposed vs B1-local | Defined / undefined (S§10.8), difference in review rate and its interval |
| Relationship | Each system that emits pairs × (pooled, S-P, S-H, S-T) | Macro-F1, suppressed-conflict, false-conflict, false-certainty, deferral |
| Calibration | Each system | ECE, Brier by field type and stratum |
| Hosted reference | B1-hosted and the proposed system on the S-P test subset | The primary-endpoint columns |
| Bounds | O1, O2 | The primary-endpoint columns |

### 9.2 Diagnostics

`unparseable_output_rate`, `duplicate_unmerged`, `split_combination`, `merged_combination`, `self_made_conflict`,
`masked_conflict`, evidence-not-provided share, per-corruption-level (L0–L3) breakdown, seen vs unseen templates and
brands, language mix.

### 9.3 Sensitivity analyses (required, descriptive)

1. Pass-2 matching off, and threshold 3 instead of 2 (§4.4).
2. B1-local secondary score (§3.4).
3. History-mediated inputs against gold-history inputs (§1.1), to separate the effect of reconciliation from the effect of
   noisy history.
4. The statistical-design sensitivity over the assumed intrapatient correlation (`01b-statistical-design.md` §8).

---

## 10. Items needing an owner decision

| # | Item | Where | Proposed value |
|---|---|---|---|
| E1 | Pass-2 near-identity matching | §4.4 | On, with ≥ 2 agreeing fields. Without it identity misrecognition cannot be scored as `misrecognised` |
| E2 | Cross-encounter information only through the history record; evaluation pairs restricted accordingly | §1.1, §6.1 | As written |
| E3 | Outputs on unstated fields are `unsupported`; no default values | §2 | As written; identical instruction for all prompt-based systems |
| E4 | Frequency without slots compatible with any slot pattern of equal count, in both directions | §4.8 | As written |
| E5 | Duration arithmetic: week ↔ day only | §4.8 | As written; months not converted |
| E6 | B0 merge rule | §3.3 | Exact canonical key; highest-score value; no conflict flag |
| E7 | B1-local primary score | §3.4 | Agreement fraction over n = 5 samples |
| E8 | B0 threshold shape learned on train, scalar on validation | §3.3 | As written |
| E9 | Validation used only for threshold selection; model selection by patient-grouped CV on train | §1.2 | As written |
| E10 | Oracle O1 supplies recoverable fields only | §3.7 | As written |
| E11 | Cause metrics "not applicable" for systems that emit no pairs | §6.3 | As written |
| E12 | Symbolic corruption applied to the output stream is performed only on a stored reference stream, never on a live system's output | S§7.4 | The reference stream is derived from gold text through a fixed degradation model, so that the corrupted evidence is the same for every system |
| E13 | B1-hosted compared with the proposed system on the S-P test subset only | §3.5 | As written |
| E14 | Review-required fields (contradiction, unresolved, UNMAPPED, unobservable event) count as incorrect when auto-accepted | §5.3 | As written (extends C8) |

Deliberately **not** decided here: any clinical equivalence beyond the four closed sources of the introduction, severity
weights beyond S§10.6, and the statistical bounds (see `01b-statistical-design.md`).

# Owner Decision Register

**Status:** Draft v0.2, prepared in v0.3.4 and completed in v0.3.6 (after the v0.3.5 audit). Accompanies specification Draft v0.3.6. **No decision in this register has been taken.**
**Date:** 2026-11-06

This register lists the decisions that need the benchmark owner. For each: the exact decision, the options, the consequence of each option, the evidence, a recommendation **only where the
evidence supports one**, and what happens if it stays open. A recommendation is not a decision. "Evidence" means what this repository's documents and simulations show; the simulations use
invented data (`01d` §0) and are not evidence about the real benchmark.

Statistical judgements for the external reviewer (the bound, the paired interval, `ρ_max` estimation, clustering: S1, S2, S11, S12, S13) are in `01d-statistical-review-package.md`; the owner cannot close
them by choosing. The proposed resolutions of five scorer-policy findings are in `02f-scorer-policy-resolutions.md`.

## 1. Decisions needed before the independent scorer can begin

An independent implementer builds exactly what the protocol says. Each item below either changes what the scorer computes or is a place where the protocol is contradictory or silent.
For each, the owner may decide, or instruct that the item is **provisional** and that the implementer builds it behind a switch.

### 1.1 E17: evidence locators and primary event matching (with TR-24, oracle locators)

**Exact decision.** Must every system, including B0 and B1-local, supply evidence locators (Option A), or may locators be optional with a changed primary matching (Option B)?
And, whichever is chosen: how do the oracle conditions O1 and O2 obtain locators (TR-24)?

| Option | What changes | Consequence |
|---|---|---|
| **A. Locators mandatory for every system** | Anchor-only matching stays; a benchmark-supplied adapter for systems that cannot natively emit locators is a separate, undesigned item | A system without locators fails ambiguous encounters (a flawless one has IAR = *f*, the share of encounters containing two gold events of one ingredient set; with *f* > 2% the 2% target is unattainable for it). Burden on B1-local (a small VLM may not give reliable boxes) |
| **B1. Locators optional; value-assisted matching becomes primary** | The v0.2 rule (strength agreement, then generator order) | No locator burden. Matching depends on scored values, so a system can profit from listing several strengths or variants: in the fuzz run hedging, duplicating and splitting lowered both rates in 140, 132 and 373 of 15,487 comparable cases, against 168, 0 and 0 under anchors |
| **B2. Reading-order alignment** | Match inside a class by order of appearance | Needs the generator's canonical order to equal a system's emission order; mis-orders become false errors |
| **B3. Benchmark-supplied segmentation** | Every system receives pre-segmented lines or utterances and refers to a segment id | Value-free and fair, but removes line detection from the task: the benchmark measures something different |

| TR-24 sub-decision (oracle locators) | Consequence |
|---|---|
| a. Oracles emit their own locators | Bounds unaffected by ambiguity; natural if E17 = A |
| b. Oracles receive the gold locators | Restores the upper-bound property; contradicts protocol 2.2 |
| c. Oracles matched by gold identity | Bypasses the matching; the oracle then says nothing about the effect of matching; departs from "same code for every system" |
| d. Status quo: no locators | The oracles are not upper bounds when *f* > 0 |

**Evidence.** `02c-e17-decision-note.md`, `e17_impact.json` (stylised), fuzz results. Unmeasured: the generator's *f*, and whether B1-local can emit usable locators.
**Recommendation.** Option A, with moderate confidence (the argument is structural: no value-free rule can credit a locator-free system for getting strengths right; the calculation is stylised). Settle first the two unmeasured quantities. For TR-24 the evidence excludes only (d); a, b and c are a design choice and no recommendation is made beyond following E17.
**If left open.** The scorer stays on v0.3.3 behaviour (anchor-only); locator-free systems are penalised in ambiguous encounters; oracle bounds are not guaranteed to be bounds; the E17-dependent fixtures (`02d` §8) may change later; independent scorer validation cannot be completed.

### 1.2 TR-P2: tie-break between equal-rank events, and canonical gold order

**Exact decision.** (1) How are events with equal rank scores ordered when they compete for a gold event: hash of an exactly specified serialisation (A), a rule requiring systems to supply distinct scores (B), or tied events of different content are void (C)? (2) What defines the gold "canonical order" used for exact anchor ties?

| Option | Consequence (audit input: gold `metformin 500`; variants A correct, B strength 250, equal score) |
|---|---|
| A. Hash, serialisation specified byte for byte | Deterministic across implementations but arbitrary: `A` 8 and `I` 4 or 5 depending on the hash order (run, probe P11) |
| B. Systems supply distinct rank scores (registered tie-break) | Arbitrariness moves into the registration; B2 (all scores 1.0) needs a registered rule |
| C. Tied events of different content void | `A` 8, `I` 8, `A_opp` 0, `R` 4 (hand-derived): gaming-proof, harsh on honest ties |
| Canonical order: explicit attribute set by the generator / by gold event id / by list position | Affects the result only when two gold events have exactly equal anchor overlap; list position (the reference's choice) makes the result depend on input order (probe P10) |

**Evidence.** Probes P10, P11 (run). **Recommendation.** For the serialisation, specifying it exactly (A) is the minimum for reproducibility and needs no owner policy; the choice between A, B and C is a design decision on which the evidence does not favour an option. For canonical order, an explicit attribute in the gold schema is a documentation clarification.
**If left open.** Two correct independent implementations can report different counts for tied, differing variants; input order can change a result.

### 1.3 TR-P3: labels for UNMAPPED-in-pass-2 and for routed disputed fields

**Exact decision.** (1) An UNMAPPED gold event matched in pass 2: is the identity `unsupported` (protocol 4.3) or a disputed field (`accepted_disputed` / `routed_disputed`, 5.3)? (2) Disputed fields on a missed or unobservable event: are they `routed_disputed` and counted in `R_dispute` (the reference), or `missed_extraction` / `correct_abstention` and counted in `R_unavoidable`?
**Consequence.** Counts of `A`, `I`, `A_opp`, IAR and the total review rate are identical under all options (run, probes P2, P3b, P6); only labels, the decomposition of `R` and the calibration target (disputed fields are excluded from it) differ.
**Evidence.** Probes P2, P3b, P6. **Recommendation.** None required by the evidence; 5.3 governing (so UNMAPPED is disputed, consistent with E14) is the consistent reading and is a proposal in `02f` §4.
**If left open.** The protocol contradicts itself for UNMAPPED; the reported tables could differ between implementations.

### 1.4 E1: pass-2 near-identity matching

**Exact decision.** Is pass 2 (pairing a misread-identity output with its gold event by identity-locator anchor) on or off in the primary analysis?
| Option | Consequence |
|---|---|
| On (current) | Identity misreads are labelled `misrecognised`; the gold event's opportunities count as accepted (fixture F06: `N_opp` 4, `A` 4, `I` 4, `A_opp` 4, `R` 0). Requires locators |
| Off | The misread output is surplus and the gold event missed (F06b: `A` 4, `I` 4, `A_opp` 0, `R` 4). IAR is the same (identity dominance), the review rate is higher by the missed opportunities |
| On but with value-assisted fallback | Not the primary rule since v0.3.2 (4.10) |

**Evidence.** Fixtures F06, F06b, F06c. **Recommendation.** None: it is a choice about what an identity error means for the review rate. **If left open.** Pass 2 stays on and is reported with the "off" sensitivity analysis (protocol 9.3).

### 1.5 E4: frequency granularity is directional

**Exact decision.** Is a prediction coarser than the source (`BD` for a source `1-0-1`) fully `correct`, and one finer than the source (`1-0-1` for `BD`) `unsupported`?
| Option | Consequence on the 25-case matrix (`FQ_*`) |
|---|---|
| Directional (current): coarser correct, finer unsupported | `BD` for `1-0-1` adds no incorrect acceptance; `1-0-1` for `BD` adds one |
| Exact only: coarser also incorrect | Penalises a system that declines to invent slots; pushes systems to guess slot patterns |
| Symmetric compatibility (v0.1) | `1-0-1` for `BD` counts correct: rewards invented schedule detail |

**Evidence.** The fixtures show the counts; they are not evidence about which is clinically right. **Recommendation.** None: the clinical meaning of a dropped slot pattern is a judgement for the owner and a clinician. The symmetric option is the only one that rewards unsupported detail. **If left open.** Directional stays.

### 1.6 E14: accepting a disputed, unresolved, UNMAPPED or unobservable field counts as incorrect

**Exact decision.** Does auto-accepting a field on which the gold has no single value (a contradiction, an unresolved pair, an UNMAPPED drug, an unobservable event) count as an incorrect acceptance?
| Option | Consequence |
|---|---|
| Yes (current) | A system that does not flag a contradiction (B0 never does) accrues incorrect acceptances wherever it accepts one; the endpoint then measures contradiction handling |
| No when the accepted value is one of the disputed values | A system that silently picks a side is not penalised; the endpoint stops measuring the project's central capability |
| Not an opportunity; reported separately | Removes these fields from IAR and from the review rate; the claim is silent about them |

**Evidence.** Fixtures F08a–d, F10, F11a–c illustrate counts; no data on how often such fields occur. **Recommendation.** None from evidence; the specification's rationale (C8: acceptance would hide a flagged conflict or an unknown drug) is a safety-policy argument. **If left open.** The current rule applies.

### 1.7 E15: identity dominance

**Exact decision.** Is every accepted field of an event with a wrong identity counted incorrect?
| Option | Consequence |
|---|---|
| On (current) | A correct dose on the wrong drug is a wrong fact in the record; fixture F06: `I` 4 of `A` 4 (IAR 1.0) |
| Off | Fields scored independently: F06 would give `I` 1 of `A` 4 (IAR 0.25; hand-derived, not run), a misread drug with correct other fields looks mostly right |

**Evidence.** F06; the "off" variant is already a required sensitivity analysis (protocol 9.3 item 6). **Recommendation.** None from evidence; the rationale is clinical safety. **If left open.** On.

### 1.8 Confirming the documentation clarifications of `02f`

TR-01 (locator overlap by type) and TR-16 (numeric normalisation) are clarifications or implementation fixes that need no policy; TR-04's serialisation (minimum) likewise. The owner is asked only to say that they may be written. Changing S§1.3, E5 or the tie-break rule is a decision, not a clarification.

## 2. Decisions that do not block the independent scorer

### 2.1 C13: cohort size and split

**Exact decision.** How many programmatic patients, and what split, for the primary endpoint?
| Option | Consequence |
|---|---|
| **O1** keep 300, 60/15/25 | 75 test patients. Oracle power for a true IAR of 1% is 34% at ρ = 0.10 (oracle bound); for M6 as specified with ρ_max = ρ = 0.10 it is 33%, and 25% when ρ_max = 0.10 is declared for ρ = 0.05; the likely headline for a system near 1% is "inconclusive". At a true IAR of 0.5%: 79% (M6, ρ = ρ_max = 0.10), 86% (ρ = 0.05 with ρ_max = 0.10) |
| **O2** enlarge the programmatic cohort | Oracle: 80% power at 1% needs 225 patients (ρ = 0.10) to 500 (ρ = 0.20); M6 as specified is expected to need at least as many (not simulated at those sizes). More patients that share the same ~8–12 voices and layouts do not add independence along those factors (S1); the number of voices (D3) then matters |
| **O3** re-allocate within 300 | More test patients, a 30-patient validation set too small for even heuristic screening |
| **O4** add out-of-fold training scores to screening | Better threshold choice (up to 225 patients); no gain in test power |
| **O5** change what "supported" requires | More power, false-support rate above 2.5%; changes the claim, needs the statistician |
| **O6** many single-encounter patients plus fewer multi-encounter | More independent clusters per encounter; fewer temporal cases |
| O7 cap accepted fields per patient | Rejected in `01b` (it lowers the effective sample) |

**Evidence.** `01b` §7 (oracle table, now qualified), `results/v036_power_table.md` (M6 as specified, 45 and 75 patients only). **Corrected in v0.3.6:** the power figures previously quoted were for an oracle bound (true ρ, no `DEFF_hat`); they are optimistic relative to M6.
**Recommendation.** Direction only: O2 together with O4. **No number is recommended**: the required N depends on ρ (S2), on informative cluster sizes (S11) and on M6's behaviour at larger sizes, which has not been simulated.
**If left open.** The planned 300 patients remain "not shown adequate"; D3 and E17's share *f* cannot be sized.

### 2.2 R1: is the S11-restricted claim acceptable as the primary claim?

**Exact decision.** "Target demonstrated" now carries the condition that a patient's accepted count is not positively associated with their error propensity (`01c` §2.4). Accept that wording, require a design change, or wait for the statistician?
| Option | Consequence |
|---|---|
| Accept the restricted wording | Every "Target demonstrated" is conditional; M6 failed up to 16.7% when error-prone patients contribute more accepted fields; the condition is not testable from sparse errors |
| Design change (for example standardise accepted fields per patient, or a patient-level endpoint) | Removes the dependence; changes the estimand and the review-rate definition |
| Wait for the external statistician (S11) | Claim stays restricted in the meantime |

**Evidence.** `01c` §2; T2 results. **Recommendation.** None; a joint call with the statistician. **If left open.** The restricted wording stays.

### 2.3 C2: does "Supported" require "Target demonstrated"?
Options: strict (current); relax to "Point estimate meets target" with intervals; relax the confidence level. Relaxing raises the false-support rate above 2.5% (`01b` O5, S7). **Recommendation:** keep strict until the external review. If left open: strict applies; with 75 test patients "Supported" is attainable only for a true IAR about half the target (oracle bound; M6 is lower).

### 2.4 R2: start Deliverable 2 before the external reviews?
Start in parallel (it does not depend on the open items; the freeze checklist gates engine work, not literature work) or wait. **Recommendation:** parallel. If left open: no loss except time.

### 2.5 Later items
D2 (number of volunteers and speakers), D3 (TTS model and number of voices), D6 (transfer-set adjudicator), D7 (brand lexicon source), C4–C6, C10–C12, and the generator's target share *f* of ambiguous encounters (which decides how much E17 matters) remain open as listed in the specification.

## 3. Decisions already taken and not reopened
D1 (field-level IAR ≤ 2%), D4 (hosted baseline on S-P only; B1-local is the primary end-to-end baseline), D5 (independent semi-synthetic transfer set).

## 4. Exactly what is needed before the independent scorer can begin

1. **E17** (and the oracle sub-decision TR-24), or an instruction that E17 is provisional and the implementer builds the two matching policies behind a switch.
2. **TR-P2:** the tie-break (A, B or C) and the canonical gold order; or accept the minimum clarification (exact serialisation, explicit order attribute) and the residual arbitrariness.
3. **TR-P3:** the label for UNMAPPED-in-pass-2 and for routed disputed fields (or accept 5.3 governing).
4. **E1, E4, E14, E15:** confirm each as written, or mark it provisional.
5. **Permission to write the clarifications** of TR-01 and TR-16 (and the serialisation of TR-04) into the protocol and contract.
Not needed first: C13, R1, C2, R2 and the later items.

## 5. External reviews needed before any section can be frozen
1. **External statistician:** S1, S2, S11, S12, S13 (and S3, S5, S7, S9, S10 of `01b` §10), using `01d`.
2. **Independent scorer implementation** by someone who has not read the reference scorer, against `02d` and `fixtures_export.json`, after §4 above.
3. **Native Hindi and Telugu speakers** for the frequency and food-timing phrase tables.
4. **A pharmacist or clinician** for clinical equivalences outside the four closed sources, for E4, and for transfer-set adjudication (D6).
5. **Licence checks** for datasets, models and the brand lexicon (§12), none of which has been done.

# Reviewer Handoff Checklist (v0.3.5 audit)

**Status:** audit record against v0.3.4 (`de900e3`). Nothing was changed in v0.3.4. Nothing is frozen. Item identifiers (TR-xx, S-x) refer to
`01-traceability-matrix.md` and `02-statistical-package-audit.md`. The corrections named here are **proposals**; none has been applied.
**Date:** 2026-11-05

## 0. Sending order and send-readiness

| Package | Verdict | Condition |
|---|---|---|
| Statistical review package (`01d`) | **Send after specific text corrections** (no new simulation) | Correct S-1, S-2, S-3, S-4, S-5, S-7, S-8 (§A). The package's conclusions are supported by the CSV files; the issues are two unsupported or mis-described statements and several missing qualifications |
| Independent scorer package (`02d` + `fixtures_export.json`) | **Not ready** | Needs the documentation corrections of §C.1 and a decision on how to handle E17 (§C.2). Sending it as it stands would let the implementer's disagreements with the reference be mistaken for disagreements with the protocol, or the reverse |

Independence rule for the scorer review: the implementer must **not** receive `ref_scorer.py`, `cases.py`, `run_fixtures.py`, `fuzz_gaming.py`, the probes of the audit or
the audit's description of what the reference does (`01-traceability-matrix.md` §2 column "Reference scorer", §4 evidence column). Otherwise agreement proves nothing.

## A. Corrections before the statistician receives the package (proposed)

| ID | Where | Correction |
|---|---|---|
| S-1 | 01d §2; also 01b §7.4; 02e C13 | Say the quoted power figures are for the oracle floor-only bound (design effect from the true ρ), and add the M6 figures (78.8%, 32.6%, 86.4%, 24.9% at 75 patients) with the cost of over-declaring ρ_max |
| S-2 | 01d §5 | Remove or reword 'the floor alone behaves conservatively'; no floor-only bound was simulated for false certification |
| S-3 | 01d Appendix A | T3 opportunities: Poisson(Gamma(shape 4, scale 12)), mean 48 |
| S-4 | 01d §1; `t1_voice_effects.csv` | The random-voice target was fitted on 200 voice draws and is 1.972% / 1.979%; label the CSV column accordingly |
| S-5 | 01d §4, Appendix A | The neutral T2 scenario has m_eff = 41 against about 51 in the baseline and the plan |
| S-7 | 01d §1 | ρ_cond and ρ_total are oracle values from the generator; 2.1% is within 2 SE of the limit |
| S-8 | 01d §2 | Replace 'valid' |
| optional | S-6, S-9 to S-13 | Wording and notes |

## B. External statistician

### B.1 Send
1. Commit hash of the version reviewed (after the §A corrections) and the statement that no section is frozen.
2. `docs/stage0/01d-statistical-review-package.md` (written to be read alone).
3. `docs/stage0/01-benchmark-specification.md` §10.4 (endpoint and bound), §10.7 (paired intervals), §10.8 (claims and verdict).
4. `docs/stage0/01b-statistical-design.md` (methods M1–M9, threshold selection, sample size) and `01c-statistical-addendum.md` (T1–T3 with Monte-Carlo errors).
5. `analysis/stats_audit/`: `common.py`, `deff_reference.py`, `sim_t1.py`, `sim_t2.py`, `sim_t2_mechanism.py`, `sim_t3.py`, `sim_fixed_threshold.py`, `sim_sizing.py`, tests, `results/*.csv`, `results/v033_run_record.json`. Not `results/superseded/`.
6. `02-statistical-package-audit.md` (this audit's findings on the package) so that known weaknesses are not rediscovered.
7. A short statement of the planned design: 300 patients, 60/15/25 split (75 test patients), about 40 accepted fields per patient, target IAR 2%, one-sided 97.5%, fixed voices/layouts/writers.

### B.2 Do not send
`results/superseded/v0.3.2/` (marked superseded), the scorer package, any text that says the methods are validated.

### B.3 Tell the reviewer plainly
No method has a coverage theorem; every table is Monte-Carlo output of invented generators; C13 (cohort size) and the S11 restriction are undecided; the open questions are S1, S2, S11, S12, S13.

### B.4 Questions the reviewer must answer
| # | Question | Acceptable forms of answer |
|---|---|---|
| Q1 (S1) | Is a patient-clustered bound defensible for the fixed-factor estimand with crossed voice × layout × writer × patient structure and 8–12 levels per factor? If not, which bound, or which design change? | accept with conditions / replace (definition given) / restrict the claim; plus the minimum levels per factor |
| Q2 (S2) | Which correlation must the pilot estimate (pooled over the benchmark's own voices; size-weighted), with what estimator and upper limit, from a few dozen patients? Does a high-error estimate transfer to the 2% regime? | estimator and limit defined; transfer argument or 'sensitivity analysis only' |
| Q3 (S11) | Is there a bound for a ratio of totals with informative cluster sizes and a rare numerator that has a coverage argument? If not, is the restricted claim acceptable and how should 'Target demonstrated' be worded? Is a design change (standardised accepted counts, patient-level endpoint) preferable? | method defined with argument / restriction accepted with wording / design change |
| Q4 (S12) | Is conditioning on the locked thresholds the correct inference for the superiority claim? If not, how should selection variability enter? What is valid below about 15 clusters? Is the two-comparison conjunction acceptable without adjustment? | decision per sub-question |
| Q5 (S13) | Can `max(DEFF_hat, 1 + (m_eff − 1) ρ_max)` with a fractional beta-quantile limit carry the primary claim? How should zero and sparse errors be handled? Is 97.5% one-sided appropriate? | accept / replace / restrict |
| Q6 | Which simulations are required before any section may be frozen, with acceptance criteria? | a list with pass criteria |
| Q7 | Do the wording of 10.4.2 steps 1–2 and 10.8 say no more than the evidence supports? | corrections |
| Q8 | Which findings of the audit (`02-statistical-package-audit.md`) do you disagree with? | list |

### B.5 Evidence that the review is complete
- [ ] A signed written report that names the commit reviewed and gives, for each of S1, S2, S11, S12, S13, one of: accept with stated conditions, replace (with a definition precise enough to implement), restrict the claim, with reasons.
- [ ] For any replacement method, a validity argument that is not only simulation, or an explicit statement that none exists.
- [ ] The list of required simulations with acceptance criteria (Q6).
- [ ] Marked-up wording for specification 10.4.2 and 10.8 (Q7).
- [ ] A statement of the reviewer's independence (not involved in the design, no stake in the outcome) and of what they did and did not check (for example, whether they reran the code).
- [ ] The report is filed in the repository (suggested: `docs/stage0/reviews/`) and each item is turned into an owner decision or a specification change by a new version, never silently.
A review that only comments on presentation, or that says the simulations look reasonable, is **not** a completed review.

## C. Independent scorer implementer

### C.1 Corrections before sending (proposed)
Documentation: TR-01 (overlap per locator type), TR-02, TR-03 (canonical order), TR-04 (serialisation, or a different tie-break), TR-05 (rank score of an empty event; contract self-contradiction),
TR-06 (UNMAPPED matched in pass 2), TR-11, TR-12, TR-13, TR-18 (invalid inputs; equality at τ), TR-19 (export schema and its mapping to the protocol schema), TR-22 (G1–G9 wording), TR-23 (remove the fuzz-agreement suggestion), TR-27 (scope statement).
Test data: TR-21 (export G1–G9 baselines and transformations), TR-08 (fields, states, units not yet fixtured), TR-07, TR-09, TR-15/TR-16 (fixtures for decimals, duration, frequency notations, which also require the reference to be corrected or the rule narrowed).
Items that can wait: TR-10, TR-14, TR-17, TR-20, TR-25, TR-26.

### C.2 The E17 question
Two acceptable ways to proceed, both leaving the decision to the owner:
- **Decide E17 first** (preferred, see `02c` and `02e`), then correct and send.
- **Send with E17 explicitly open:** instruct the implementer to build the matching behind a policy switch with exactly two settings, anchor-only (current v0.3.3 rule) and value-assisted (protocol 4.10); not to build any locator adapter or alternative; and to report separately on every E17-dependent case listed in `02d` §8. Also settle TR-24 (oracle locators), because it is part of E17.

### C.3 Send
1. `02-evaluation-protocol.md` (v0.2) and `02d-scorer-contract.md` (corrected), with the specification sections they cite (S§1.1–S§1.3, S§3.1, S§4, S§5.4, S§10.4.1, S§10.6).
2. `analysis/scorer_fixtures/fixtures_export.json` and the description of its schema (TR-19).
3. The scope statement: **in scope** protocol §1 (input validation excepted), §2, §4, §5 and the counts of §5.4; **out of scope** §3 pipelines other than the B1 agreement-fraction adapter, §4.7 lineage, §6 relationship scoring, §7.2 calibration, §7.4, §8, §9 (no reference, no fixtures; validating them needs further work).

### C.4 Do not send
`ref_scorer.py`, `cases.py`, `run_fixtures.py`, `fuzz_gaming.py`, `audit_probes_v035.*`, `trace_coverage_v035.*`, `01-traceability-matrix.md` (reveals the reference's behaviour), `02b` §4–§5 (fuzz results from the reference).

### C.5 Questions the implementer must answer
| # | Question |
|---|---|
| Q1 | For each of the ten silent points of `02d` §7.1 (and the additional ones in the corrected contract): what did you implement, was it forced by the text, and what other reading is possible? |
| Q2 | List every sentence of the protocol or contract that you found contradictory or unimplementable, with the section references. |
| Q3 | Which fixtures did your implementation fail, with your output and the expected output? Do not adjust your code to pass a fixture without recording why. |
| Q4 | Construct your own baselines for G1–G9 and report whether each requirement held. |
| Q5 | Where would two correct implementations differ in a reported count (for example exact rank ties, input order, locator geometry)? |
| Q6 | Which protocol requirements have no fixture? |

### C.6 Evidence that the review is complete
- [ ] A written declaration that the reference scorer was not read, with the date work started.
- [ ] The implementation source and its commit hash; the language and version.
- [ ] A results table with, for every case of the export (67 + 9 + 3), pass or fail and the actual output.
- [ ] The G1–G9 baselines used and their results.
- [ ] The answers to Q1 to Q6.
- [ ] A reconciliation: every mismatch resolved by amending the protocol or the contract (with a version bump), or recorded as an owner decision. Not resolved by copying code.
- [ ] Zero unexplained mismatches on the export, G1–G9 satisfied, and every silent point either specified in the documents or listed as an owner decision.
**Until this is done, no claim of 'independent scorer validated' may be made**, and even then it covers only the in-scope sections of §C.3.

## D. Records to keep
For each review: the commit sent, the date, the reviewer's identity and independence statement, the report, and the resulting specification version. Receipt of a report does not freeze anything.

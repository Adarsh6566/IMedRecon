# Statistical Design Addendum (v0.3.1)

**Status:** Draft v0.1 of the addendum, accompanies benchmark specification Draft v0.3.1 and `01b-statistical-design.md`.
Nothing is frozen. **Not reviewed by a statistician.**
**Date:** 2026-11-03
**Supports:** specification sections 10.4.2 (estimand and bound), 10.7 (paired intervals) and 14.2 (C14).

An external review of v0.3 raised three statistical points that `01b` had left open or had stated too loosely: (1) whether
voices, layouts and writers are **fixed or random** factors, (2) what the IAR bound **assumes because IAR is a ratio of
totals** and because a design effect is applied to it, and (3) how the **paired review-rate interval** should be built.
This addendum answers each with the evidence it has, says what remains open, and marks what needs a statistician.

It does not reopen D1 (2% field-level IAR), D4 (hosted baseline on S-P only; B1-local is the primary end-to-end baseline) or
D5 (independent semi-synthetic transfer set), and it does not change the split. The simulations are in
`analysis/stats_audit/sim_addendum.py` (Python 3.11, numpy 2.4.6, scipy 1.17.1, fixed seeds) and contain no benchmark
generator, no model code and no data. As in `01b`, the scenarios are invented. They show how methods behave under stated
assumptions, not how the real benchmark will behave.

**A discrepancy found while writing this addendum.** The simulations of `01b` computed the M6 bound with a design effect
of at least the larger of the assumed value and the value estimated from the data (`common.ucb_cp_deff_assumed`), while the
text of `01b` §3 and of specification §10.4.2 step 2 stated only the assumed value. The bound that was simulated is the
one with the maximum. Both documents now state the maximum (§2.4 below). The effect is conservative: the estimate can
only raise the design effect.

---

## 1. Fixed or random source factors

### 1.1 The question

Fields are clustered by patient, and also by the way a source was rendered: TTS voice, printed layout, handwriting
writer, script template. If those factors are **random** (the benchmark's 8–12 voices stand for all possible voices), the
effective number of independent units along each factor is the number of levels, not the number of patients. If they are
**fixed** (the claim is about these voices, layouts and writers and no others), voices add no sampling uncertainty to the
estimand, but patients allocated to a voice must be an unbiased sample of that voice's behaviour.

v0.3 said only that the inference population is "patients rendered with the benchmark's fixed templates, voices and
writers" (C14) without testing what that protects.

### 1.2 Decision proposed: a fixed-factor estimand, stated in every claim

The primary estimand of specification section 10.4.2 is conditional on the benchmark's voices, layouts, writers and script templates: the IAR
of the system for **these** rendering conditions, averaged over the patients drawn. Every verdict is worded accordingly
("on the benchmark's rendering conditions"), and no claim is made about voices, layouts or writers outside it.

Reasons:

1. **It is what the data can support.** With 8–12 levels per factor, a random-effects variance is barely identifiable and
   a cluster-robust analysis with that few clusters is unreliable (S1). A random-factor claim would need roughly an order
   of magnitude more levels, which is a data-collection decision (D2, D3), not a statistical one.
2. **The evidence says the patient-clustered bound is valid for the fixed-factor estimand** under the scenario tried and
   **not** for the random-factor estimand when voice effects are strong (T1).

### T1. Coverage of the patient-clustered bound when voices carry an effect (75 patients, 10 voices, rho_max = 0.05, 4,000 runs)

| True IAR p | patient rho | voice effect CV | Coverage, fixed-voice estimand | Coverage, random-voice estimand |
|---|---|---|---|---|
| 0.02 | 0.02 | 0.0 | 99.8% | 99.8% |
| 0.02 | 0.02 | 0.25 | 99.8% | 99.7% |
| 0.02 | 0.02 | 0.5 | 99.7% | 98.7% |
| 0.02 | 0.02 | 1.0 | 99.4% | 91.2% |
| 0.02 | 0.05 | 0.0 | 99.0% | 99.0% |
| 0.02 | 0.05 | 0.25 | 99.0% | 98.7% |
| 0.02 | 0.05 | 0.5 | 98.6% | 96.5% |
| 0.02 | 0.05 | 1.0 | 97.7% | 88.7% |
| 0.05 | 0.02 | 0.0 | 99.7% | 99.7% |
| 0.05 | 0.02 | 0.25 | 99.7% | 98.7% |
| 0.05 | 0.02 | 0.5 | 99.4% | 94.1% |
| 0.05 | 0.02 | 1.0 | 98.9% | 80.6% |
| 0.05 | 0.05 | 0.0 | 98.4% | 98.4% |
| 0.05 | 0.05 | 0.25 | 98.5% | 97.5% |
| 0.05 | 0.05 | 0.5 | 97.4% | 92.0% |
| 0.05 | 0.05 | 1.0 | 97.5% | 81.7% |

How to read T1: with no voice effect the two targets coincide and the bound is conservative (98.4–99.8%). As the voice
effect grows, the coverage of the **fixed-voice** target stays between 97.4% and 99.8% in every row (nominal 97.5%; Monte-Carlo error
about ±0.3 points), while the coverage of the **random-voice** target falls to 80.6–91.2% when the voice multiplier has a
coefficient of variation of 1.0, meaning some voices are several times worse than others. At a coefficient of variation of
0.5 it is 92.0–98.7%.

### 1.3 Conditions that make the fixed-factor claim valid, and what is reported

- **Allocation.** Patients are assigned to voices, layouts and writers independent of anything that predicts errors, and
  allocation is balanced (the simulation used ten voices, with seven or eight patients each). Allocation per split is
  tabulated. If a split contains a voice or layout with very few patients, it is reported and not silently pooled.
- **One level per patient and source.** The simulation assigned one voice per patient. Real patients have a prescription
  layout, a writer and a voice each, and these cross. The simulation does **not** cover crossed factors (S1).
- **Descriptive disclosure of the factor effect.** For every system at its locked threshold, a table gives the IAR, accepted
  fields and incorrect accepted fields **per voice, per layout and per writer** (descriptive, no intervals), and the
  category of specification section 10.8 recomputed leaving out each level once. If the category changes when one level is left out, the
  verdict is annotated with the level.
- **Seen versus unseen templates.** The 25% unseen-template share in the test split (spec §9) is a descriptive generalisation
  check along the factors, not an inference to a population of templates.
- **What is not claimed.** That the benchmark's IAR carries over to other voices or writers. A reader who wants that claim
  needs either many more levels or the transfer set S-T, whose writers and speakers are independent of the generator.

### 1.4 Open (needs a statistician)

S1 stands: crossed voice × layout × writer × patient structure, and whether a two-way or multi-way cluster-robust bound
exists that is valid with 8–12 levels per factor. T1 is a one-factor, multiplicative, balanced scenario.

---

## 2. IAR is a ratio of totals: what the design-effect bound assumes

### 2.1 What the bound is

IAR θ = ΣX / ΣA is a **ratio estimator** over patients: both the number of accepted fields m_i and the number of incorrect
accepted fields X_i vary by patient, and m_i depends on the system and on τ. The bound of spec §10.4.2 applies a design
effect DEFF = 1 + (m_eff − 1) ρ, m_eff = Σm_i² / Σm_i, to a Clopper–Pearson limit on the pooled counts.

### 2.2 Assumptions made by that construction

| # | Assumption | Why it matters | Tested here |
|---|---|---|---|
| R1 | The design-effect formula is the one for equal-sized exchangeable clusters with a common correlation ρ. Unequal m_i enter only through m_eff | A ratio estimator's variance also depends on how m_i covaries with the error propensity | Yes, T2 |
| R2 | The accepted count m_i does not depend on the patient's own error propensity | Under confidence thresholding the accepted count usually falls for error-prone patients, but the dependence can run either way | Yes, T2 |
| R3 | Scaling both counts by DEFF (x_eff = X/DEFF, n_eff = A/DEFF) gives a count that behaves like a binomial | An approximation, not an exact result; there is no coverage theorem for it | Indirectly (all of `01b`) |
| R4 | m_eff is computed from the realised m_i of the system being evaluated | It is therefore a statistic of the test data and of τ, not a design constant | Yes, T2 |
| R5 | ρ is a single number for the incorrect-acceptance indicator of a patient | ρ depends on the error rate and on τ, and is estimated from error-rich pilot data (S2) | No |

### 2.3 Evidence

### T2.Coverage of the design-effect bound when accepted counts depend on error propensity (population IAR 2.00% in every row, 2,000 runs)

gamma > 0: error-prone patients have fewer accepted fields (what confidence thresholding usually does); gamma < 0: more. `m_eff` is the mean realised sum(m^2)/sum(m). Coverage = P(bound >= true IAR); nominal 97.5%.

| Patients | patient rho | gamma | true IAR | m_eff | rho_max = rho or next above | independent-field CP |
|---|---|---|---|---|---|---|
| 45 | 0.02 | -1.0 | 2.00% | 112.1 | 99.7% (rho_max 0.05) | 84.2% |
| 45 | 0.02 | 0.0 | 2.00% | 41.0 | 99.8% (rho_max 0.05) | 93.9% |
| 45 | 0.02 | 1.0 | 2.00% | 66.0 | 100.0% (rho_max 0.05) | 95.2% |
| 45 | 0.05 | -1.0 | 2.00% | 188.9 | 97.9% (rho_max 0.05) | 63.3% |
| 45 | 0.05 | 0.0 | 2.00% | 41.0 | 98.9% (rho_max 0.05) | 87.5% |
| 45 | 0.05 | 1.0 | 2.00% | 66.4 | 100.0% (rho_max 0.05) | 94.3% |
| 45 | 0.1 | -1.0 | 2.00% | 239.6 | 88.3% (rho_max 0.1) | 41.9% |
| 45 | 0.1 | 0.0 | 2.00% | 41.0 | 99.5% (rho_max 0.1) | 79.5% |
| 45 | 0.1 | 1.0 | 2.00% | 63.9 | 100.0% (rho_max 0.1) | 93.3% |
| 75 | 0.02 | -1.0 | 2.00% | 112.8 | 99.8% (rho_max 0.05) | 85.4% |
| 75 | 0.02 | 0.0 | 2.00% | 41.0 | 99.7% (rho_max 0.05) | 93.5% |
| 75 | 0.02 | 1.0 | 2.00% | 66.1 | 100.0% (rho_max 0.05) | 94.8% |
| 75 | 0.05 | -1.0 | 2.00% | 187.7 | 99.0% (rho_max 0.05) | 64.5% |
| 75 | 0.05 | 0.0 | 2.00% | 41.0 | 98.8% (rho_max 0.05) | 87.9% |
| 75 | 0.05 | 1.0 | 2.00% | 66.5 | 100.0% (rho_max 0.05) | 93.5% |
| 75 | 0.1 | -1.0 | 2.00% | 239.8 | 94.5% (rho_max 0.1) | 46.9% |
| 75 | 0.1 | 0.0 | 2.00% | 41.0 | 99.0% (rho_max 0.1) | 80.2% |
| 75 | 0.1 | 1.0 | 2.00% | 64.1 | 100.0% (rho_max 0.1) | 92.2% |

How to read T2 (the simulation draws a patient's error propensity, then makes the expected accepted count a clipped power of
the propensity, within a factor of 0.2 to 5 of the average):

- **gamma = 0** (accepted count unrelated to propensity) and **gamma = 1** (error-prone patients have fewer accepted fields):
  coverage was 98.8–100.0% in every row where ρ ≤ ρ_max. The independent-field bound falls to 79.5–95.2%.
- **gamma = −1** (error-prone patients have **more** accepted fields; m_eff 112–240 against 41 when unrelated): coverage was
  97.9–99.8% at ρ = 0.02–0.05, but **88.3% (45 patients) and 94.5% (75 patients) at ρ = 0.10 with ρ_max = 0.10**, below the
  nominal 97.5%, although ρ was not above ρ_max. The design effect from m_eff alone does not capture a strong positive
  association between accepted count and error propensity. With ρ_max = 0.20 the 75-patient row covers 96.9%.
  **Correction (v0.3.2):** v0.3.1 reported 90.1% and 95.0% for these two rows, but their population IAR was 2.24%, not 2%,
  because the propensity-scale search could not reach 2% (its lower limit was too high). The rows were recalibrated and rerun
  with the lower limit lowered; every tabulated row now has a population IAR of 2.00% (the table builder refuses a row that
  does not).

The adverse case is extreme (a fivefold range of accepted counts tied to propensity) and runs against what confidence
thresholding normally does, but it cannot be excluded for a system whose score is poorly related to correctness.

### 2.4 Consequences for the specification

1. **The bound is stated as it was simulated:** DEFF = max(DEFF_hat, 1 + (m_eff − 1) ρ_max), where DEFF_hat is the linearised
   ratio-estimator design effect from the data (1 when there are no observed errors). The assumed value is the floor.
2. **Diagnostics added to every report:** m_eff and the largest m_i; the rank correlation between m_i and the per-patient
   error rate (descriptive, undefined with few errors); and the sensitivity range of ρ_max (already required). They tell the
   reader whether R2 plausibly holds. A *flag* (not a threshold with a statistical justification) is raised when m_eff
   exceeds twice the value in the pilot **[CONFIRM C15]**. The factor 2 is a reporting convention.
3. **Claims are worded conditionally.** "If ρ ≤ ρ_max and the accepted count is not strongly and positively associated with
   a patient's error propensity" is added to the guarantee statement of specification section 10.4.2.
4. **No new coverage claim is made.** T2 shows one family of dependence. It is not a proof.

### 2.5 Open (needs a statistician)

S11: a bound for a ratio of totals with cluster-size-dependent propensity and a rare numerator. Candidates a statistician
may know: a Fieller-type or likelihood-ratio interval for the ratio, a score interval for clustered binary data with
varying cluster size, or a design-based argument that gives a coverage statement.

### 2.6 Exact definition of DEFF_hat (v0.3.2)

Inputs: per patient the accepted count `m_i` and the incorrect accepted count `x_i`; `ρ_max`. With P patients, `A = Σ m_i`,
`X = Σ x_i`, `p̂ = X/A`, `m_eff = Σ m_i² / A`:

```
e_i = x_i − p̂ m_i      V_cl = P/(P−1) · Σ e_i² / A²      V_bin = p̂(1 − p̂)/A
DEFF_hat = max(1, V_cl / V_bin)   if X > 0,   else 1
DEFF     = max(DEFF_hat, 1 + (m_eff − 1) ρ_max)       n_eff = A/DEFF     x_eff = X/DEFF
UCB      = Beta⁻¹(0.975; x_eff + 1, n_eff − x_eff)    (= 1 if n_eff ≤ x_eff)
```

| Situation | Behaviour |
|---|---|
| `A = 0` | Not estimable; no bound; IAR is undefined, never 0 |
| `P < 2` | Not estimable (V_cl needs P − 1 > 0) |
| `X = 0` | `DEFF_hat = 1`; the assumed term alone sets DEFF; UCB = 1 − 0.025^(1/n_eff) |
| Sparse errors (`X` small) | `DEFF_hat` is computed but noisy; the floor usually dominates. Neither term is validated for very few errors (S13) |
| `p̂ = 1` | `e_i = 0`, `DEFF_hat = 1`, UCB = 1 |
| Design-time estimability | `A / (1 + (m_eff − 1) ρ_max) ≥ 183`, the assumed term only, so it needs no error counts |

Agreement between documents and code: specification 10.4.2 step 2, `01b` §3 (M6) and this section state the same formulas.
`analysis/stats_audit/deff_reference.py` implements them for one dataset; `tests_deff.py` (7 hand-computed or edge-case
checks and one comparison) shows that the vectorised code behind every simulation (`common.ucb_cp_deff_assumed`) agrees
with it to within 1e-6 on 10,800 random datasets (maximum difference 0). One difference of convention: for `A = 0` the
simulation code returns a number, the specification declares the dataset not estimable; the simulations never evaluate it.

---

## 3. The paired review-rate interval

### 3.1 The problem with the v0.3 rule

Specification §10.7 prescribed a patient-level paired percentile bootstrap with at least 10,000 resamples. Review rate is a
ratio of totals (opportunities routed ÷ opportunities), the same patients feed both systems, and the sample is small (75
test patients; a few dozen in S-H; fewer in S-T). The percentile bootstrap is known to under-cover with few clusters. The
resample count controls Monte-Carlo noise, not coverage.

### 3.2 Evidence

### T3.Coverage of 95% two-sided intervals for a paired review-rate difference (500 runs per row; Monte-Carlo error about +/-1 point)

| Patients | routing rho | pair corr | true diff | percentile bootstrap | bootstrap-t | cluster-robust Wald-t |
|---|---|---|---|---|---|---|
| 15 | 0.05 | 0.5 | 0.0 | 93.0% | 95.2% | 96.0% |
| 15 | 0.05 | 0.5 | -0.1 | 90.8% | 94.0% | 93.4% |
| 15 | 0.2 | 0.7 | 0.0 | 90.6% | 92.0% | 94.8% |
| 15 | 0.2 | 0.7 | -0.1 | 91.6% | 94.4% | 95.0% |
| 30 | 0.05 | 0.5 | 0.0 | 94.6% | 94.8% | 95.8% |
| 30 | 0.05 | 0.5 | -0.1 | 95.0% | 96.8% | 96.4% |
| 30 | 0.2 | 0.7 | 0.0 | 93.8% | 93.8% | 95.2% |
| 30 | 0.2 | 0.7 | -0.1 | 94.2% | 95.8% | 95.6% |
| 75 | 0.05 | 0.5 | 0.0 | 94.2% | 94.6% | 94.4% |
| 75 | 0.05 | 0.5 | -0.1 | 94.4% | 94.8% | 95.4% |
| 75 | 0.2 | 0.7 | 0.0 | 95.6% | 96.6% | 96.2% |
| 75 | 0.2 | 0.7 | -0.1 | 93.4% | 95.2% | 94.6% |
| 225 | 0.05 | 0.5 | 0.0 | 94.0% | 95.2% | 95.2% |
| 225 | 0.05 | 0.5 | -0.1 | 95.4% | 95.6% | 95.6% |
| 225 | 0.2 | 0.7 | 0.0 | 94.8% | 94.4% | 94.4% |
| 225 | 0.2 | 0.7 | -0.1 | 95.8% | 96.2% | 96.2% |

How to read T3 (routing is generated at the field level with a patient effect and a shared component between the two
systems; the quantity is the difference of ratios of totals):

- The **percentile bootstrap** covered 90.6–93.0% at 15 patients (nominal 95%), 93.8–95.0% at 30, and 93.4–95.8% at 75 and 225.
- The **cluster-robust linearised Wald-t** interval (t with P − 1 degrees of freedom on the linearised difference of ratios)
  covered 93.4–96.0% at 15 patients and 94.4–96.4% from 30 patients, so it is closer to nominal at small P. **Bootstrap-t**
  was similar to it (92.0–96.8%), at higher cost.
- Monte-Carlo error with 500 runs is about ±1 point, so differences of one or two points between methods in a row are not
  meaningful.

### 3.3 Decision proposed

- **Primary paired interval:** the cluster-robust linearised Wald-t interval for the difference of review rates (ratio of
  totals), two-sided 95%, patients as clusters.
- **Cross-check:** bootstrap-t over patients, ≥ 10,000 resamples. Reported next to it; if the two disagree on whether the
  interval contains zero, the report says so and the verdict is "Inconclusive".
- **Percentile bootstrap:** descriptive only.
- **Small strata (S-H, S-T):** intervals are descriptive whatever the method (the simulation does not cover fewer than 15
  clusters).
- **The interval is conditional on the locked operating points.** Both thresholds were fixed before the test labels were
  opened. Their screening variability is not part of this interval. The verdict is a statement about those operating points.

### 3.4 What this does not settle

The scenarios have a single clustering level, a common patient routing effect and a simple pairing structure. They do not
cover cross-classified clustering (S1), or the case in which the two systems' operating points correspond to different
risks (which Claim B already excludes by requiring both to demonstrate the target, v0.3.2). S12: an inferential statement that also
reflects threshold-selection variability.

---

## 4. Items for a statistician added or sharpened

| # | Issue | Where | Needs external statistics |
|---|---|---|---|
| S1 | Crossed clustering by voice, layout, writer and patient; fixed-factor estimand justified only for a one-factor balanced scenario | §1 | Yes |
| S11 | Ratio-of-totals bound with cluster-size-dependent propensity (T2 gamma = −1) | §2 | Yes |
| S12 | Paired review-rate interval that reflects threshold-selection variability, and its behaviour with fewer than 15 clusters | §3 | Yes |
| S13 | Whether the maximum of the estimated and assumed design effects (§2.4) has a defensible coverage argument or needs a different construction | §2 | Yes |

The items S2, S3, S5 and S7 of `01b` stand. S1–S5, S7 and S11–S13 are the items on which external statistical review is
required **before any section is frozen**.

## 5. Reproducing

```
cd analysis/stats_audit
python sim_addendum.py source 4000 results/addendum_source.csv
python sim_addendum.py ratio  2000 results/addendum_ratio.csv
python sim_addendum.py paired  500 results/addendum_paired.csv
python make_addendum_tables.py
```

Seeds are fixed. Run one process at a time; the paired simulation takes several minutes.

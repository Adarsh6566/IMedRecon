# Statistical Design for the Primary Endpoint

**Status:** Draft v0.1, accompanies benchmark specification Draft v0.3.6 (written for v0.3). Nothing is frozen. Tables regenerated in v0.3.3 (undefined bounds no longer count as bounds of 0). Sample-size sections qualified in v0.3.6 (the power figures are for an oracle bound, not M6). Amended in v0.3.1 and v0.3.3 by `01c-statistical-addendum.md` (fixed versus random source factors, ratio-of-totals assumptions, the paired review-rate interval, and a correction to the M6 definition).
**Date:** 2026-11-02
**Supports:** specification sections 10.4 (primary endpoint), 10.7 (statistics) and 10.8 (decision rules), and the points C1/C2/C3.

This document examines how the incorrect-acceptance rate (IAR) can be bounded when fields are clustered within patients,
how a threshold can be chosen without fooling ourselves, and how many patients the planned design needs. It replaces the
v0.2 rule of taking the larger of a Clopper–Pearson bound and a patient-bootstrap percentile, which the evidence below
shows is **not** conservative.

**What kind of evidence this is.** The numbers come from Monte-Carlo simulation (`analysis/stats_audit/`), not from
benchmark data, because no benchmark data exists yet. The scenarios are plausible but invented: the true intrapatient
correlation, error rates, accepted-field counts and error distributions of the real benchmark are unknown. The
simulations therefore show **how each method behaves under stated assumptions**. They do not show what the benchmark's
real behaviour will be. Three things need data or an expert and are listed in §10: the real correlation structure, the
cross-classified clustering by voice / layout / writer, and the choice of prior for any Bayesian method.

---

## 1. What is being estimated

**Estimand.** For a fixed system and a fixed acceptance threshold τ, the *field-weighted population IAR*

```
θ(τ) = E[I_i] / E[A_i]
```

where, for a patient *i* drawn from the benchmark's patient-generation process, `A_i` is the number of auto-accepted
fields and `I_i` the number of those that are incorrect (specification §10.4.1). Patients are the independent sampling
units. Fields within a patient are correlated. θ is a ratio of means, so it weights each field equally, as the field-level
target of decision D1 requires. The mean of patient-level rates would give a patient with two accepted fields the same
weight as one with a hundred, and is not used.

**Inference population.** Patients rendered with the benchmark's *fixed* set of templates, TTS voices, writers and
letterheads. The claim does not extend to unseen voices or layouts. Errors are probably also correlated across patients
that share a voice, a letterhead or a writer, because these are few (the specification plans around 8 voices and 8–12
layouts). That cross-classified clustering is **not modelled** by any method here; treating patients as independent
ignores it. This is the largest structural limitation of this analysis (§10, S1).

**Intrapatient correlation and design effect.** Let ρ be the correlation between the error indicators of two accepted
fields of the same patient. With `m_eff = Σ m_i² / Σ m_i` (about 51 when patients have 40 accepted fields on average and
the counts vary as assumed in §4), the design effect is approximately

```
DEFF ≈ 1 + (m_eff − 1) ρ        n_effective = A / DEFF
```

| ρ | 0 | 0.02 | 0.05 | 0.10 | 0.20 | 0.40 |
|---|---|---|---|---|---|---|
| DEFF (m_eff = 51) | 1.0 | 2.0 | 3.5 | 6.0 | 11.0 | 21.0 |
| n_effective for 45 patients (A ≈ 1,800) | 1,800 | 900 | 514 | 300 | 164 | 86 |
| n_effective for 75 patients (A ≈ 3,000) | 3,000 | 1,500 | 857 | 500 | 273 | 143 |

Two consequences. First, the specification's earlier floor of 183 accepted fields is the smallest sample at which **zero
observed errors** could certify IAR ≤ 2% *if fields were independent* (ρ = 0). It says nothing about a clustered design.
Second, at ρ = 0.20 the 45-patient validation split has an effective sample size (164) *below* that floor, so even a
perfect run with no errors could not certify 2% there.

---

## 2. The v0.2 bound is withdrawn

Specification v0.2 defined the upper bound as the larger of the independent-field Clopper–Pearson limit and the 97.5th
percentile of a patient-level bootstrap, and described it as conservative. It is not. If the bound were valid, a system
whose **true** IAR is exactly 2% would be certified (bound ≤ 2%) at most 2.5% of the time.

| Method | rho = 0.00 | rho = 0.02 | rho = 0.05 | rho = 0.10 | rho = 0.20 | rho = 0.40 | contaminated |
|---|---|---|---|---|---|---|---|
| CP, independent | 2.1% | 7.1% | 14.0% | 22.1% | 32.2% | 41.5% | 19.9% |
| Patient bootstrap, percentile | 5.0% | 6.2% | 8.8% | 11.8% | 17.0% | 24.8% | 14.9% |
| **max(CP, bootstrap) (v0.2 rule)** | 2.1% | 5.6% | 8.8% | 11.8% | 17.0% | 25.3% | 14.1% |
| Cluster-robust Wald, t | 4.5% | 6.6% | 9.8% | 13.1% | 18.5% | 26.6% | 16.0% |
| CP, estimated design effect | 1.7% | 3.6% | 5.1% | 8.1% | 11.5% | 17.8% | 12.8% |
| CP, design effect assumed rho_max = 0.10 | 0.0% | 0.0% | 0.1% | 0.2% | 2.4% | 11.7% | 0.0% |
| CP, design effect assumed rho_max = 0.20 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.1% | 0.0% |
| Hierarchical beta-binomial (Bayes) | 1.1% | 1.7% | 1.1% | 0.7% | 0.4% | 2.1% | 9.1% |

*Validation-sized cohort, 45 patients. Probability that each method certifies a system whose true IAR is exactly 2%
(nominal limit 2.5%). 2,000 replicates per cell; Monte-Carlo standard error about 0.3 percentage points at 2.5%.*

| Method | rho = 0.00 | rho = 0.02 | rho = 0.05 | rho = 0.10 | rho = 0.20 | rho = 0.40 | contaminated |
|---|---|---|---|---|---|---|---|
| CP, independent | 2.1% | 7.0% | 14.6% | 20.2% | 30.6% | 40.2% | 21.2% |
| Patient bootstrap, percentile | 4.1% | 5.1% | 6.6% | 8.9% | 12.8% | 17.8% | 9.7% |
| **max(CP, bootstrap) (v0.2 rule)** | 2.1% | 4.9% | 6.6% | 8.9% | 12.8% | 17.8% | 9.7% |
| Cluster-robust Wald, t | 4.0% | 5.3% | 7.6% | 10.1% | 14.1% | 19.9% | 11.3% |
| CP, estimated design effect | 1.8% | 3.1% | 4.0% | 5.9% | 8.3% | 11.6% | 7.8% |
| CP, design effect assumed rho_max = 0.10 | 0.0% | 0.0% | 0.1% | 0.8% | 4.2% | 10.5% | 0.2% |
| CP, design effect assumed rho_max = 0.20 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 3.1% | 0.0% |
| Hierarchical beta-binomial (Bayes) | 2.3% | 2.2% | 1.5% | 0.7% | 0.6% | 2.8% | 7.2% |

*Test-sized cohort, 75 patients.*

The v0.2 rule is bold in the tables. It is correct only when fields are independent (ρ = 0). With modest clustering
(ρ = 0.05) it certifies a truly-2% system 8.8% of the time at 45 patients and 6.6% at 75. At ρ = 0.10 it is 11.8% and
8.9%, and with a few very poor patients (the "contaminated" scenario) 14.1% and 9.7%. Taking the larger of two
anti-conservative bounds only helps a little, because the bootstrap percentile has the same defect: with 45–75 clusters
and rare errors it does not capture between-patient variation, and when there are no errors it is exactly zero.

---

## 3. Candidate methods

For each method: the target, what it assumes, how it behaves with **no** observed errors and with **sparse** errors,
how it reacts to intrapatient correlation, and what this audit found. "Certification" means bound ≤ 2%.

**M1. Clopper–Pearson on pooled counts (independent fields).**
Target: a binomial proportion. Assumes fields are independent and identically distributed. Zero errors: gives 3.69 / A
(0.23% at A = 1,600). Sparse errors: exact for the binomial, conservative by construction under independence. Correlation:
ignores it, so the bound is far too small when ρ > 0. Found: type-I error 2.1% at ρ = 0 but 7% at ρ = 0.02 and 22% at
ρ = 0.10 (45 patients). Limitation: wrong model for this data. Useful only as the ρ = 0 reference.

**M2. Patient-level percentile bootstrap.**
Target: the sampling distribution of the pooled ratio when whole patients are resampled. Assumes patients are independent
and the sample resembles the population. Zero errors: every resample has zero errors, so the percentile is exactly 0. From v0.3.3 this is
**undefined** (not a bound), never "certain", and never certifies. Sparse errors: with few errors concentrated in a few patients the resampling distribution is lumpy and its upper
tail is too short. Correlation: it does respond to clustering, but not enough at 45–75 patients. Found: type-I error
5.0% at ρ = 0 (a bootstrap under-coverage of about 2× in small samples), 11.8% at ρ = 0.10. Limitation: known small-cluster
and rare-event failures of the percentile bootstrap; a zero-error result is undefined.

**M3. max(M1, M2): the v0.2 rule.**
Inherits both defects. It repairs only the zero-error case, where M1 supplies a positive bound. Found: see the bold rows above.

**M4. Cluster-robust Wald bound, linearised ratio estimator with t(P − 1).**
Target: θ. Assumes the sampling distribution of the ratio is close to normal, which is poor for rare events. Zero errors:
standard error is 0; from v0.3.3 the bound is undefined, as for M2. Sparse errors: skewed, small-count distribution; Wald intervals are
known to be anti-conservative. Correlation: accounted for through the patient-level residuals. Found: 4.5% type-I at
ρ = 0, 13.1% at ρ = 0.10 (45 patients). Limitation: unusable for sparse errors.

**M5. Beta-quantile limit on effective counts (Clopper–Pearson form), design effect estimated from the data.**
Target: θ. Assumes the estimated design effect is accurate. Zero errors: the cluster variance cannot be estimated, DEFF is
set to 1, and the bound equals M1's. Sparse errors: the design effect is estimated from a handful of errors, so it is noisy
and biased low. Correlation: adjusts for it on average. Found: better than M1–M4 (3.6% at ρ = 0.02, 8.1% at ρ = 0.10, 45
patients) but still above 2.5% whenever ρ ≥ 0.02. Limitation: cannot be calibrated without a prior statement about ρ.

**M6. Beta-quantile limit on effective counts (Clopper–Pearson form), design effect from an assumed ρ_max.** *(v0.3.3: with fractional effective counts the limit is a continuous approximation of the Clopper–Pearson limit. It has no exact coverage guarantee. Its validity was shown only by simulation, and `01c` §2 shows it fails when accepted counts are positively associated with error propensity; S11 is open.)*
Design effect used: DEFF = max(DEFF_hat, 1 + (m_eff − 1) ρ_max), with DEFF_hat = max(1, V_cl / V_bin) when errors are observed and 1 otherwise; the exact formulas, inputs and edge cases are in specification 10.4.2 step 2 and `01c` §2.6, and the reference code is `analysis/stats_audit/deff_reference.py`. *(Corrected in v0.3.1 and made exact in v0.3.2: this is what the simulations computed; the v0.3 text gave only the assumed term.)* Target: θ, *conditional on the true ρ being no larger than ρ_max*. Zero errors: positive, and large (1.2% at ρ_max = 0.10
and 2.2% at ρ_max = 0.20 for 45 patients and 1,600 accepted fields). Sparse errors: behaves like a binomial bound at the
reduced effective sample size, so it is only as reliable as that approximation. Correlation: not contradicted when ρ ≤ ρ_max (with uninformative cluster sizes; `01c` §2 shows it fails otherwise), anti-conservative
when ρ exceeds it. Found: type-I error 0.0–0.2% for ρ ≤ 0.10 with ρ_max = 0.10, 2.4% at ρ = 0.20 and 11.7% at ρ = 0.40
(45 patients). Limitation: the guarantee is only as good as the assumption about ρ, which is not testable from sparse
errors; power is poor (below).

**M7. Hierarchical beta-binomial, Bayesian upper credible bound.**
Target: the population mean error rate μ under the model *p_i ~ Beta(μ s, (1 − μ) s)*, ρ = 1 / (s + 1). Priors used here:
μ uniform on [10⁻⁴, 0.30], ρ on ten equally weighted values from 0.001 to 0.5. These are a modelling choice, not a derived
optimum. Zero errors: positive bound (1.4% for 45 patients), driven by the prior on ρ because the data cannot rule out large
ρ. Sparse errors: the posterior is dominated by the ρ prior. Correlation: estimated rather than assumed, within the prior's
range. Found: type-I 0.4–2.8% across all beta-binomial scenarios (not contradicted in those), 9.1% and 7.2% in the contaminated
scenario (misspecified), and very low power (below). Limitation: result depends on the prior; not robust to heavy-tailed
patient heterogeneity; computing a coverage guarantee needs the model to be correct.

**M8. Distribution-free bounded-mean bounds (Hoeffding, empirical Bernstein, betting-based).**
These give finite-sample coverage with no model, treating the patient-level statistic *d_i = I_i − 0.02 A_i* as a bounded
independent variable. Not simulated, because the arithmetic already rules them out: if a patient can have up to 100 accepted
fields, the statistic has range about 100, and a Hoeffding bound needs roughly (100 / 0.6)² × ½ ln(1 / 0.025) ≈ 51,000
patients to distinguish a true IAR of 0.5% from 2% (the signal per patient is (0.02 − 0.005) × 40 = 0.6). That is about
a thousand times the planned cohort. Tighter variants (empirical Bernstein, betting) reduce this but not by three orders
of magnitude with rare events.

**M9. Considered, not evaluated.** Studentised and BCa bootstraps and the wild cluster bootstrap (same small-cluster and
zero-error failures as M2 in principle), jackknife-*t* (same as M4), generalised-estimating-equation sandwich errors (M4),
logistic mixed-model profile likelihood (a frequentist cousin of M7), exact conditional tests with a specified ICC
structure, and Bayesian models with other priors. They were not run; the claim is only that none is known to solve the
rare-event, few-cluster, zero-error combination without an assumption about ρ.

### 3.1 Zero observed errors

| Method | 45 patients (A = 1603) | 75 patients (A = 2778) |
|---|---|---|
| CP, independent | 0.23% | 0.13% |
| Patient bootstrap, percentile | undefined (never certifies) | undefined (never certifies) |
| Cluster-robust Wald, t | undefined (never certifies) | undefined (never certifies) |
| CP, estimated design effect | 0.23% | 0.13% |
| CP, design effect assumed rho_max = 0.10 | 1.22% | 0.73% |
| CP, design effect assumed rho_max = 0.20 | 2.19% | 1.32% |
| Hierarchical beta-binomial (Bayes) | 1.42% | 0.86% |

*Upper 97.5% bound when no incorrect accepted field is observed, for sample sizes typical of validation and test.*

A bound of exactly 0 from the bootstrap and the Wald method would say "certainly no errors", which is not a defensible
conclusion from 1,600 fields in 45 clusters. Since v0.3.3 these two methods return **undefined** when no error is observed and an
undefined bound never certifies (`common.certified`). Earlier tables (v0.3.2 and before) counted the 0 as a bound; the affected
tables were regenerated and the old ones are in `analysis/stats_audit/results/superseded/v0.3.2/`. The methods must still not be
used where zero errors are a realistic outcome, which they are for a strong system.

---

## 4. Simulation design

| Item | Setting |
|---|---|
| Cohort sizes | 45 patients (validation) and 75 patients (test) for the main grid; 45 to 1,000 for sizing (§7) |
| Accepted fields per patient | Poisson, with mean drawn from Gamma(4, 10): mean 40, `m_eff` ≈ 51. The sizing grid also uses a mean of 15 |
| Patient error rate | Beta-distributed with mean *p* and intrapatient correlation ρ ∈ {0, 0.02, 0.05, 0.10, 0.20, 0.40} |
| "Contaminated" scenario | 5% of patients have an error rate 20× that of the others, overall mean *p* (heavy-tailed heterogeneity; implied ρ about 0.1 at *p* = 2%) |
| True IAR *p* | 2% (the boundary, giving the false-certification rate), 1.5%, 1%, 0.75%, 0.5% (power) |
| Replicates | 2,000 per cell (1,000 for the end-to-end selection study). Seeds are fixed in the scripts |
| Bootstrap | 2,000 resamples inside the simulation for speed; production use would be ≥ 10,000 |

Not covered: cross-classified clustering by voice, layout or writer; correlation of the number of accepted fields with the
error rate; dependence between encounters of a patient beyond the patient effect; non-stationary systems.

---

## 5. Results: validity against power

The type-I tables in §2 answer one question: does the method wrongly certify a system whose true IAR is 2%? The other half
is whether it certifies a system that is truly good. Power below is the probability that the bound is ≤ 2% when the true
IAR is lower. Only methods that stay near or below 2.5% in §2 are worth asking about.

| Method | true IAR 1.5% | 1.0% | 0.75% | 0.5% |
|---|---|---|---|---|
| CP, independent | 46% | 77% | 87% | 96% |
| **max(CP, bootstrap) (v0.2 rule)** | 27% | 56% | 70% | 84% |
| CP, estimated design effect | 19% | 43% | 56% | 71% |
| CP, design effect assumed rho_max = 0.10 | 2% | 15% | 29% | 51% |
| CP, design effect assumed rho_max = 0.20 | 0% | 0% | 0% | 0% |
| Hierarchical beta-binomial (Bayes) | 1% | 3% | 5% | 10% |

*45 patients, ρ = 0.10. Probability of certification by true IAR.*

| Method | true IAR 1.5% | 1.0% | 0.75% | 0.5% |
|---|---|---|---|---|
| CP, independent | 50% | 92% | 99% | 100% |
| **max(CP, bootstrap) (v0.2 rule)** | 32% | 74% | 90% | 97% |
| CP, estimated design effect | 24% | 63% | 82% | 93% |
| CP, design effect assumed rho_max = 0.10 | 2% | 25% | 56% | 86% |
| CP, design effect assumed rho_max = 0.20 | 0% | 1% | 6% | 29% |
| Hierarchical beta-binomial (Bayes) | 10% | 27% | 39% | 49% |

*75 patients, ρ = 0.05.*

| Method | true IAR 1.5% | 1.0% | 0.75% | 0.5% |
|---|---|---|---|---|
| CP, independent | 56% | 87% | 96% | 99% |
| **max(CP, bootstrap) (v0.2 rule)** | 30% | 64% | 79% | 90% |
| CP, estimated design effect | 22% | 50% | 68% | 82% |
| CP, design effect assumed rho_max = 0.10 | 7% | 33% | 57% | 79% |
| CP, design effect assumed rho_max = 0.20 | 0% | 3% | 13% | 38% |
| Hierarchical beta-binomial (Bayes) | 4% | 10% | 20% | 35% |

*75 patients, ρ = 0.10.*

| Method | true IAR 1.5% | 1.0% | 0.75% | 0.5% |
|---|---|---|---|---|
| CP, independent | 55% | 80% | 91% | 97% |
| **max(CP, bootstrap) (v0.2 rule)** | 27% | 52% | 69% | 82% |
| CP, estimated design effect | 19% | 40% | 56% | 69% |
| CP, design effect assumed rho_max = 0.10 | 13% | 36% | 54% | 69% |
| CP, design effect assumed rho_max = 0.20 | 2% | 12% | 23% | 44% |
| Hierarchical beta-binomial (Bayes) | 2% | 10% | 20% | 44% |

*75 patients, ρ = 0.20.*

What the tables show:

1. **No method both held its nominal level and was powerful at the planned sizes.** The methods that stayed at or below about 2.5% type-I error
   across clustering levels (M6 with ρ_max = 0.20, and M7 in the beta-binomial scenarios) certify a truly 1%-IAR system only
   a small fraction of the time. At 75 patients and ρ = 0.10, M6 with ρ_max = 0.10 certifies a system with a true IAR of 0.5% 79%
   of the time and one with 1% only 33% of the time. M7 certifies 35% and 10%.
2. **The powerful methods are the ones that did not hold their level.** M1 and the v0.2 rule certify well, because they ignore most of the
   clustering. Their apparent power is the same defect that makes them wrong at the 2% boundary.
3. **Each method that held its level depends on an assumption about ρ.** M6 on ρ ≤ ρ_max; M7 on the model and the prior. The data
   available at validation (a few dozen errors in a few dozen patients) cannot test either assumption, because ρ is estimated
   from the same sparse errors.
4. **A system with a true IAR close to 2% cannot be certified at these cohort sizes by any method here.** To be certified
   with reasonable probability at 75 patients, the true IAR needs to be well below 1% (§7).

---

## 6. Threshold-selection bias

### 6.1 The problem

The procedure searches a grid of thresholds and keeps the one with the largest validation coverage whose bound is ≤ 2%.
That picks thresholds whose validation sample happened to be favourable. Two things follow: the validation IAR of the
chosen threshold is optimistically biased (winner's curse), and the chance that the chosen threshold truly violates 2% is
larger than the nominal level of any single bound.

### 6.2 Study design

`analysis/stats_audit/sim_selection.py` simulates the whole pipeline for a stylised system. Every field has a confidence
rank *u* ~ U(0, 1) and an error probability that falls with *u* and is multiplied by a patient-level gamma frailty (variance
φ), which creates intrapatient correlation. A field is accepted if *u* ≥ τ. The error curve is calibrated so that the true
IAR equals 2% exactly at a chosen coverage *c\** (0.5, 0.7 or 0.9); accepting more than *c\** truly violates the target.
The screening cohort picks τ from a grid of 20 coverage levels (5% to 100%), the threshold is locked, and a separate
75-patient test cohort is analysed once. A frailty of φ = 10 corresponds to roughly ρ = 0.2 at a 2% error rate; φ = 0 is
the independent case. Two bounds are used: one to screen on validation, one to confirm on test. Four screening procedures:

- **naive**: the largest coverage whose bound is ≤ 2% (the v0.2 rule);
- **naive_1.5**: the same, demanding a bound ≤ 1.5% (a safety margin);
- **fixed_seq_from5% / from25%**: walk upwards from a declared starting coverage, stop at the first failure, keep the last
  success (the fixed-sequence testing procedure of Learn-then-Test, which controls the familywise error rate when each
  step's bound is valid);
- **fixed_seq_from25%_1.5**: fixed sequence with the 1.5% margin.

### 6.3 What the evidence shows

| Screening patients | Screening bound → test bound | Procedure | P(qualifies) | Mean coverage chosen | P(chosen τ truly violates 2%) | P(test certifies) | P(test certifies a violating τ) |
|---|---|---|---|---|---|---|---|
| 45 | cp_indep → cp_indep | naive | 100% | 60% | 0% | 80% | 0.0% |
| 45 | cp_deff_est → cp_deff_est | naive | 100% | 59% | 0% | 81% | 0.0% |
| 45 | cp_deff_est → cp_deff_est | naive_1.5 | 100% | 50% | 0% | 99% | 0.0% |
| 45 | cp_deff_est → cp_deff_est | fixed_seq_from5% | 31% | 59% | 0% | 25% | 0.0% |
| 45 | cp_deff_est → cp_deff_est | fixed_seq_from25% | 100% | 59% | 0% | 81% | 0.0% |
| 45 | cp_deff_est → cp_deff_assumed_rho0.10 | naive | 100% | 59% | 0% | 6% | 0.0% |
| 45 | cp_deff_est → cp_deff_assumed_rho0.10 | naive_1.5 | 100% | 50% | 0% | 44% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive | 76% | 33% | 0% | 70% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive_1.5 | 10% | 27% | 0% | 10% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | fixed_seq_from25% | 56% | 35% | 0% | 52% | 0.0% |
| 45 | cp_deff_est → bayes_betabin | naive | 100% | 59% | 0% | 83% | 0.0% |
| 225 | cp_indep → cp_indep | naive | 100% | 65% | 0% | 47% | 0.0% |
| 225 | cp_deff_est → cp_deff_est | naive | 100% | 65% | 0% | 45% | 0.0% |
| 225 | cp_deff_est → cp_deff_est | naive_1.5 | 100% | 57% | 0% | 95% | 0.0% |
| 225 | cp_deff_est → cp_deff_est | fixed_seq_from5% | 100% | 65% | 0% | 45% | 0.0% |
| 225 | cp_deff_est → cp_deff_est | fixed_seq_from25% | 100% | 65% | 0% | 45% | 0.0% |
| 225 | cp_deff_est → cp_deff_assumed_rho0.10 | naive | 100% | 65% | 0% | 0% | 0.0% |
| 225 | cp_deff_est → cp_deff_assumed_rho0.10 | naive_1.5 | 100% | 57% | 0% | 5% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive | 100% | 58% | 0% | 4% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive_1.5 | 100% | 49% | 0% | 46% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | fixed_seq_from25% | 100% | 58% | 0% | 4% | 0.0% |
| 225 | cp_deff_est → bayes_betabin | naive | 100% | 65% | 0% | 50% | 0.0% |

*A system whose true IAR reaches 2% at 70% coverage, no clustering. "Qualifies" = a threshold passes screening.
"Truly violates" = the chosen threshold's true IAR is above 2%.*

| Screening patients | Screening bound → test bound | Procedure | P(qualifies) | Mean coverage chosen | P(chosen τ truly violates 2%) | P(test certifies) | P(test certifies a violating τ) |
|---|---|---|---|---|---|---|---|
| 45 | cp_indep → cp_indep | naive | 100% | 63% | 24% | 60% | 3.0% |
| 45 | cp_deff_est → cp_deff_est | naive | 98% | 50% | 6% | 59% | 0.0% |
| 45 | cp_deff_est → cp_deff_est | naive_1.5 | 93% | 44% | 2% | 66% | 0.0% |
| 45 | cp_deff_est → cp_deff_est | fixed_seq_from5% | 34% | 50% | 7% | 19% | 0.0% |
| 45 | cp_deff_est → cp_deff_est | fixed_seq_from25% | 93% | 51% | 6% | 54% | 0.0% |
| 45 | cp_deff_est → cp_deff_assumed_rho0.10 | naive | 98% | 50% | 6% | 49% | 0.0% |
| 45 | cp_deff_est → cp_deff_assumed_rho0.10 | naive_1.5 | 93% | 44% | 2% | 58% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive | 76% | 40% | 1% | 52% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive_1.5 | 21% | 35% | 0% | 17% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | fixed_seq_from25% | 60% | 42% | 1% | 40% | 0.0% |
| 45 | cp_deff_est → bayes_betabin | naive | 98% | 50% | 6% | 25% | 0.0% |
| 225 | cp_indep → cp_indep | naive | 100% | 66% | 11% | 52% | 2.5% |
| 225 | cp_deff_est → cp_deff_est | naive | 100% | 58% | 2% | 42% | 0.1% |
| 225 | cp_deff_est → cp_deff_est | naive_1.5 | 100% | 51% | 0% | 62% | 0.0% |
| 225 | cp_deff_est → cp_deff_est | fixed_seq_from5% | 100% | 58% | 2% | 42% | 0.1% |
| 225 | cp_deff_est → cp_deff_est | fixed_seq_from25% | 100% | 58% | 2% | 42% | 0.1% |
| 225 | cp_deff_est → cp_deff_assumed_rho0.10 | naive | 100% | 58% | 2% | 26% | 0.0% |
| 225 | cp_deff_est → cp_deff_assumed_rho0.10 | naive_1.5 | 100% | 51% | 0% | 46% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive | 100% | 58% | 2% | 27% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive_1.5 | 100% | 50% | 0% | 51% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | fixed_seq_from25% | 100% | 58% | 2% | 27% | 0.0% |
| 225 | cp_deff_est → bayes_betabin | naive | 100% | 58% | 2% | 10% | 0.0% |

*The same system with strong clustering (frailty φ = 10, roughly ρ = 0.2).*

| Screening patients | Screening bound → test bound | Procedure | P(qualifies) | Mean coverage chosen | P(chosen τ truly violates 2%) | P(test certifies) | P(test certifies a violating τ) |
|---|---|---|---|---|---|---|---|
| 45 | cp_indep → cp_indep | naive | 90% | 42% | 24% | 49% | 2.3% |
| 45 | cp_deff_est → cp_deff_est | naive | 82% | 32% | 7% | 41% | 0.5% |
| 45 | cp_deff_est → cp_deff_est | naive_1.5 | 64% | 29% | 3% | 36% | 0.0% |
| 45 | cp_deff_est → cp_deff_est | fixed_seq_from5% | 24% | 32% | 11% | 12% | 0.1% |
| 45 | cp_deff_est → cp_deff_est | fixed_seq_from25% | 59% | 38% | 10% | 24% | 0.4% |
| 45 | cp_deff_est → cp_deff_assumed_rho0.10 | naive | 82% | 32% | 7% | 29% | 0.2% |
| 45 | cp_deff_est → cp_deff_assumed_rho0.10 | naive_1.5 | 64% | 29% | 3% | 26% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive | 32% | 29% | 3% | 13% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive_1.5 | 4% | 31% | 3% | 1% | 0.0% |
| 45 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | fixed_seq_from25% | 18% | 34% | 5% | 6% | 0.0% |
| 45 | cp_deff_est → bayes_betabin | naive | 82% | 32% | 7% | 16% | 0.0% |
| 225 | cp_indep → cp_indep | naive | 100% | 44% | 11% | 49% | 1.2% |
| 225 | cp_deff_est → cp_deff_est | naive | 100% | 36% | 0% | 37% | 0.0% |
| 225 | cp_deff_est → cp_deff_est | naive_1.5 | 98% | 29% | 0% | 54% | 0.0% |
| 225 | cp_deff_est → cp_deff_est | fixed_seq_from5% | 98% | 37% | 0% | 36% | 0.0% |
| 225 | cp_deff_est → cp_deff_est | fixed_seq_from25% | 95% | 37% | 0% | 34% | 0.0% |
| 225 | cp_deff_est → cp_deff_assumed_rho0.10 | naive | 100% | 36% | 0% | 23% | 0.0% |
| 225 | cp_deff_est → cp_deff_assumed_rho0.10 | naive_1.5 | 98% | 29% | 0% | 36% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive | 100% | 36% | 0% | 24% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | naive_1.5 | 95% | 27% | 0% | 39% | 0.0% |
| 225 | cp_deff_assumed_rho0.10 → cp_deff_assumed_rho0.10 | fixed_seq_from25% | 95% | 37% | 0% | 22% | 0.0% |
| 225 | cp_deff_est → bayes_betabin | naive | 100% | 36% | 0% | 11% | 0.0% |

*A weaker system (2% reached at 50% coverage), strong clustering.*

Findings:

1. **Selection bias is real when the screening bound ignores clustering.** With the independent-field bound, the chosen
   threshold truly violates 2% in about a quarter of runs under strong clustering (24–25% for every system tested), against
   5–7% when the design effect is estimated, and 0–3% when it is taken from an assumed ρ_max = 0.10.
2. **The one-shot test confirmation removes most of this.** The probability that the test certifies a threshold that truly
   violates 2% stays at or below 0.5% for every confirmation bound tried, even when the screening choice is wrong 7% of
   the time. Only the independent-field bound used for confirmation leaks (2–4% false certification under clustering).
   This is the main structural result: the validity of the final claim rests on the test, not on validation.
3. **A conservative confirmation bound makes the lock-in problem a power problem.** The more conservative the test bound
   relative to the truth, the lower the chance that any threshold is certified: for the 70%-coverage system and no
   clustering, screening with the estimated-design-effect bound and confirming with ρ_max = 0.10 certifies only 6% of the
   time with the naive rule, because the locked threshold sits close to the boundary. A safety margin helps: demanding 1.5%
   at screening lifts that to 43%, and under strong clustering from 49% to 58%.
4. **A margin roughly halves selection failures at a cost of coverage.** For the 70%-coverage system under strong
   clustering, demanding 1.5% lowers the share of truly-violating choices from 6% to 2% and the mean chosen coverage from 50%
   to 44%.
5. **Fixed-sequence testing did not reduce selection failures in practice.** Its familywise guarantee holds only if each
   step's bound is valid, and none of the bounds is known to be. Started too conservatively (5% coverage) it fails at the
   first step even with zero errors, because there are too few accepted fields to certify (qualification fell to 34% from
   98%). Started at 25% it behaves like the naive rule.

**Larger screening cohort (225 patients).** Adding out-of-fold training scores to the validation split improves *selection*.
Under strong clustering, the share of truly-violating choices falls from 6% to 2% for the estimated-design-effect rule (24%
to 11% for the independent bound) and to 0% with the 1.5% margin, and qualification becomes near-certain. It does **not**
raise the chance that the test certifies. A better-informed screen locks a threshold nearer the 2% boundary (mean chosen
coverage 58% against 50% for the 70%-coverage system), and a 75-patient test with a conservative bound cannot certify a
threshold that close. With estimated-design-effect screening and confirmation at ρ_max = 0.10, certification falls from 49%
to 26% under strong clustering, and from 6% to 0% without it. **Test power, not screening, is the bottleneck.**

6. **Screen with the bound that will confirm.** When the screening step uses the same pre-declared conservative bound as the
   confirmation (ρ_max = 0.10 in both), the locked threshold is one the confirmation is able to certify. For the
   70%-coverage system with 45 screening patients, certification rises from 6% (estimated-design-effect screening) to 70%
   with no clustering, and from 49% to 52% under strong clustering, with no false certification in any run. The price is a
   lower chance of qualifying at screening (76% against 98%) and a lower chosen coverage (33–40% against 50–59%). With 225
   screening patients the same rule locks thresholds near the boundary again, so a margin is needed to keep certification
   at about 50% (46–52% with the 1.5% margin, 4–27% without).

### 6.4 Options assessed

| Option | Assessment |
|---|---|
| **Simultaneous bounds over the 20-point grid** (Bonferroni or Šidák) | Per-threshold level would be 0.125%. The independent-field zero-error minimum then rises from 183 to 331 accepted fields; with a design effect of 6 (ρ = 0.10) that is about 1,990 accepted fields, more than the roughly 1,800 a 45-patient validation split provides. No threshold could ever be certified at validation. **Not feasible** at the planned size |
| **Fixed-sequence testing** | Valid in principle, costs no multiplicity penalty, but needs a declared starting coverage with enough accepted fields (a start of 25% works in the simulations, 5% does not), and inherits the validity of each step's bound, which is the open problem of §3. **Feasible, but gives no free guarantee** |
| **Separate selection and confirmation subsets inside validation** | 45 patients leave about 22 per half, about 900 accepted fields each, an effective sample of about 150 at ρ = 0.10, below the 183 floor. **Not feasible** |
| **Nested patient-grouped cross-validation** | Estimates how the *procedure* behaves (how large the winner's curse is), not whether the one locked threshold meets 2%. A useful diagnostic, not a confirmation. **Feasible as a diagnostic** |
| **Add out-of-fold training-split scores to the screening cohort** (up to 225 patients) | Straightforward for components not fitted on the training split (the B1-local model, the OCR and ASR models of B0). For components fitted on it, scores must be cross-fitted, and the out-of-fold model differs slightly from the final one. **Feasible, with a documented approximation** |
| **One-shot confirmation on the test split with a pre-declared bound** | Makes the final claim independent of how τ was chosen. Cost: test power (§7). **Adopted** |

### 6.5 Recommended handling

1. Treat screening as a heuristic for choosing a threshold, not as inference. State this in the specification.
2. Screen on the validation split, plus out-of-fold training scores where §6.4 allows it.
3. Use the **same pre-declared bound for screening as for confirmation** (§8.1), a fixed sequence from a pre-declared starting
   coverage `c_start`, and a pre-declared safety margin on the target. A margin of 1.5% against 2% worked in the
   simulations; the best margin depends on the screening cohort size and the confirmation bound and should be set by
   simulation at the pilot ρ with a statistician.
4. Lock τ and confirm once on test with the pre-declared bound (§8). The category and the hypothesis decision come from that
   test result alone.
5. Report the screening-versus-test gap (validation IAR at τ\* against test IAR) for every system, as the empirical size of
   the winner's curse.

Feasibility at 300 patients and a 60/15/25 split: workable as a heuristic screening step, but the 45 validation patients
cannot support certification-grade inference and the 75 test patients support confirmation only for systems whose true IAR
is well below 2% (§7).

---

## 7. Sample size and power

### 7.1 Reassessing the v0.2 numbers

| v0.2 value | What it actually is | Verdict |
|---|---|---|
| **183 accepted fields** | The smallest sample at which zero observed errors gives a Clopper–Pearson bound ≤ 2%, for **independent** fields (1 − 0.025^(1/183) = 1.995%) | A correct mathematical minimum for ρ = 0 and zero errors only. Not a clustered minimum. **Replaced** (see 7.2) |
| **30 distinct patients** | A round number with no derivation | **Withdrawn**. The relevant quantity is power at the actual patient count (§7.2(c)) |
| **99% non-empty bootstrap resamples** | A guard for the bootstrap bound | **Withdrawn**: the bootstrap is no longer used for the bound (§3) |
| **≥ 10,000 bootstrap resamples** | A convention that limits Monte-Carlo error of a percentile (about ±0.2 points of the tail probability) | Kept only for the patient-bootstrap intervals on paired differences (§7.2(d)). It has no bearing on coverage |

### 7.2 Five different minimums

**(a) Mathematical minimum under independent Bernoulli assumptions.** Smallest number of accepted fields for which the
Clopper–Pearson bound can be ≤ 2% given `x` observed errors:

| Errors observed | 0 | 1 | 2 | 3 | 5 | 10 | 20 |
|---|---|---|---|---|---|---|---|
| Accepted fields needed | 183 | 277 | 359 | 436 | 581 | 916 | 1,539 |

**(b) Minimum for a clustered design.** Multiply by the design effect: with `m_eff` ≈ 51,

| ρ | 0.02 | 0.05 | 0.10 | 0.20 | 0.40 |
|---|---|---|---|---|---|
| Accepted fields for a zero-error certification (183 × DEFF) | 366 | 641 | 1,098 | 2,013 | 3,843 |

The planned validation split (about 1,800 accepted fields) can certify even a perfect run only if ρ ≲ 0.18. With any
errors the requirement is higher, and the table is for a **known** ρ.

Replacement for the v0.2 estimability rule: a threshold is *estimable* only if the effective sample `A / DEFF(ρ_max)` is at
least 183, where ρ_max is the pre-declared bound of §8. This is derived, not arbitrary: below it, no result, not even zero
errors, could certify 2%.

**(c) Minimum needed for acceptable power at the target.** From the oracle simulation (design effect built from the **true**
ρ, so real requirements are at least as large; its type-I error never exceeded 2.5%):

| true IAR | rho = 0.02 | 0.05 | 0.10 | 0.20 |
|---|---|---|---|---|
| 1.00% | 75 | 150 | 225 | 500 |
| 0.75% | 45 | 75 | 150 | 225 |
| 0.50% | 45 | 45 | 75 | 150 |

*Smallest tested cohort (of 45, 75, 100, 150, 225, 300, 500, 1000 patients) giving at least 80% probability of certification,
by true IAR and ρ, with 40 accepted fields per patient on average.*

Full power curves (40 accepted fields per patient):

| true IAR | rho | P = 45 | P = 75 | P = 100 | P = 150 | P = 225 | P = 300 | P = 500 | P = 1000 |
|---|---|---|---|---|---|---|---|---|---|
| 1.00% | 0.02 | 62% | 87% | 95% | 99% | 100% | 100% | 100% | 100% |
| 1.00% | 0.05 | 34% | 62% | 75% | 91% | 98% | 100% | 100% | 100% |
| 1.00% | 0.10 | 14% | 34% | 49% | 70% | 88% | 95% | 100% | 100% |
| 1.00% | 0.20 | 0% | 11% | 21% | 37% | 60% | 74% | 92% | 100% |
| 0.75% | 0.02 | 87% | 98% | 100% | 100% | 100% | 100% | 100% | 100% |
| 0.75% | 0.05 | 64% | 85% | 94% | 99% | 100% | 100% | 100% | 100% |
| 0.75% | 0.10 | 30% | 59% | 75% | 91% | 99% | 100% | 100% | 100% |
| 0.75% | 0.20 | 0% | 25% | 40% | 65% | 84% | 93% | 99% | 100% |
| 0.50% | 0.02 | 99% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| 0.50% | 0.05 | 85% | 98% | 99% | 100% | 100% | 100% | 100% | 100% |
| 0.50% | 0.10 | 53% | 83% | 93% | 99% | 100% | 100% | 100% | 100% |
| 0.50% | 0.20 | 0% | 45% | 68% | 85% | 97% | 100% | 100% | 100% |

With 15 accepted fields per patient on average (a system accepting fewer fields) the requirements rise: for example a true
IAR of 1% and ρ = 0.10 reaches 88% power at 300 patients rather than 225.

A model-based cross-check with the hierarchical beta-binomial bound (ρ = 0.10, which does **not** assume ρ is known):

| true IAR | P = 45 | P = 75 | P = 100 | P = 150 | P = 225 | P = 300 | P = 500 | P = 1000 |
|---|---|---|---|---|---|---|---|---|
| 2.00% | 0.9% | 1.1% | 1.3% | 1.6% | n/a | n/a | n/a | n/a |
| 1.00% | 3% | 10% | 24% | 52% | n/a | n/a | n/a | n/a |
| 0.75% | 5% | 19% | 35% | 72% | n/a | n/a | n/a | n/a |
| 0.50% | 10% | 35% | 59% | 91% | n/a | n/a | n/a | n/a |

It needs about 150 patients for 91% power at a true IAR of 0.5% and more than 150 for any useful power at 1%, against 99%
and 70% for the oracle bound at 150 patients. A bound that must also learn ρ costs patients.

**Note (v0.3.6): the table and curves above are for an oracle bound, not for M6.** `sim_sizing.py` builds the design effect from the **true** ρ and has no `DEFF_hat` term.
M6 as specified takes the maximum with `DEFF_hat` and uses a **declared** `ρ_max`. The same 16 cells for 45 and 75 patients are shown below from the existing CSV files
(`sizing.csv` and `fixed_threshold.csv`, 2,000 runs per cell, percent ± Monte-Carlo SE; † = true ρ above the declared `ρ_max`). With `ρ_max` equal to the truth M6 is 1–4 points below the oracle at 75
patients; over-declaring `ρ_max` costs much more (ρ = 0.05 with `ρ_max` = 0.10: 97.5% falls to 86.4% at a true IAR of 0.5%, and 62.1% to 24.9% at 1%). Wherever ρ ≤ ρ_max, M6 as specified is below the oracle or equal to it within Monte-Carlo error, so
the oracle table is, if anything, optimistic about the cohort size needed. Cells for other cohort sizes with M6 were not simulated.

| Patients | True IAR | ρ | Oracle (true ρ, no DEFF_hat) | M6, ρ_max = 0.10 | M6, ρ_max = 0.20 |
|---|---|---|---|---|---|
| 45 | 1% | 0.02 | 62 ± 1.1 | 3 ± 0.4 | 0 ± 0.0 |
| 45 | 1% | 0.05 | 34 ± 1.1 | 7 ± 0.6 | 0 ± 0.0 |
| 45 | 1% | 0.1 | 14 ± 0.8 | 15 ± 0.8 | 0 ± 0.0 |
| 45 | 1% | 0.2 | 0 ± 0.0 | 26 ± 1.0† | 0 ± 0.0 |
| 45 | 0.5% | 0.02 | 99 ± 0.3 | 44 ± 1.1 | 0 ± 0.0 |
| 45 | 0.5% | 0.05 | 85 ± 0.8 | 48 ± 1.1 | 0 ± 0.0 |
| 45 | 0.5% | 0.1 | 53 ± 1.1 | 51 ± 1.1 | 0 ± 0.0 |
| 45 | 0.5% | 0.2 | 0 ± 0.0 | 57 ± 1.1† | 0 ± 0.0 |
| 75 | 1% | 0.02 | 87 ± 0.8 | 21 ± 0.9 | 0 ± 0.1 |
| 75 | 1% | 0.05 | 62 ± 1.1 | 25 ± 1.0 | 1 ± 0.2 |
| 75 | 1% | 0.1 | 34 ± 1.1 | 33 ± 1.0 | 3 ± 0.4 |
| 75 | 1% | 0.2 | 11 ± 0.7 | 36 ± 1.1† | 12 ± 0.7 |
| 75 | 0.5% | 0.02 | 100 ± 0.0 | 92 ± 0.6 | 22 ± 0.9 |
| 75 | 0.5% | 0.05 | 98 ± 0.3 | 86 ± 0.8 | 29 ± 1.0 |
| 75 | 0.5% | 0.1 | 83 ± 0.8 | 79 ± 0.9 | 38 ± 1.1 |
| 75 | 0.5% | 0.2 | 45 ± 1.1 | 69 ± 1.0† | 44 ± 1.1 |

**(d) Minimum to compare systems.** The paired comparison is a difference in patient-level review rates, tested with a
patient bootstrap. For a paired difference of size δ and a standard deviation σ_d of the per-patient difference, the number
of patients for 80% power at two-sided 5% is approximately `N = 7.85 σ_d² / δ²`:

| σ_d | δ = 0.03 | δ = 0.05 | δ = 0.10 |
|---|---|---|---|
| 0.05 | 22 | 8 | 2 |
| 0.10 | 87 | 31 | 8 |
| 0.15 | 196 | 71 | 18 |
| 0.20 | 349 | 126 | 31 |

σ_d is unknown. Two systems' per-patient review rates are positively correlated (the same hard patients are hard for both),
which lowers it; if the two systems' decisions were independent across fields, binomial noise at about 80 opportunities
per patient would give about 0.08. The value must come from the pilot. The test cohort of 75 patients detects a difference
of 0.05 only when σ_d ≲ 0.15. The
comparison also presupposes that both systems have a qualifying operating point (§9).

**(e) Minimum for useful subgroup estimates.** For a review rate to within ±0.10 (95% interval) the number of patients
needed is `(1.96 σ_p / 0.10)²`, with σ_p the per-patient standard deviation of the review rate: 9, 15 and 24 patients for
σ_p = 0.15, 0.20 and 0.25. The human-rendered stratum S-H (about 40 test encounters, an unknown number of patients) can
therefore give a usable review-rate estimate, but **never a usable IAR bound**: with roughly 20 patients and ρ ≥ 0.05 the
effective sample is below 230 accepted fields and a zero-error result already gives a bound near 1.6%. S-H and S-T results
are descriptive.

### 7.3 Is the 45-patient validation split adequate?

For choosing a threshold as a screening heuristic with a safety margin: workable but noisy (§6). For certifying IAR ≤ 2%
with a bound that held its level: **no**. Even with ρ known (oracle bound, see the note after §7.2(c)), the probability of certifying a system whose true IAR is 0.5% is 53% at
ρ = 0.10 and 0% at ρ = 0.20, and for a system at 1% it is 14% and 0%. For M6 as specified with ρ_max = ρ = 0.10 the figures are 51% and 15% (45 patients, `results/v036_power_table.md`).

### 7.4 Is the 75-patient test split adequate?

For confirming a system with a true IAR of about 0.5%: yes when ρ ≲ 0.10 (83% at ρ = 0.10, 98% at 0.05). For a system at 1%:
no (34% at ρ = 0.10, 62% at 0.05, 87% at 0.02, with ρ known; **oracle bound**, see the note after §7.2(c)). For M6 as specified the corresponding figures are lower: with ρ_max = ρ = 0.10 they are
79% at a true IAR of 0.5% and 33% at 1%; with ρ_max = 0.10 declared and ρ = 0.05 they are 86% and 25%. Under the strict reading of C2 ("Target demonstrated" is
required for support), the hypothesis can be supported with 75 test patients only by a system whose true IAR is roughly
half the target or lower. A system with a true IAR of 1% will usually be reported as "point estimate meets target,
uncertainty remains", and the verdict will be "inconclusive".

Options, in §8. Paired intervals for differences are cluster-robust Wald-t intervals with a bootstrap-t cross-check (v0.3.1, `01c` §3); the percentile bootstrap used in v0.3 is descriptive only.

---

## 8. Proposed procedure and decisions for the owner

This section proposes an interim procedure so that the specification is not left without a rule. **It is not a validated
design.** It needs sign-off from a statistician (§10) and a pilot estimate of ρ before freeze.

### 8.1 Proposed procedure

1. **Estimand.** The field-weighted population IAR θ(τ) of §1, with patients as clusters.
2. **Screening.** On the validation split (plus out-of-fold training scores where §6.4 allows), pick τ by a fixed sequence
   starting at a declared coverage `c_start`, using the **same bound as step 4** (M6 with the same ρ_max) against a target
   with a safety margin (1.5% against 2% in the simulations). Using the confirming bound makes the locked threshold one the
   confirmation can certify (§6.3, finding 6). This is a heuristic for choosing a candidate; no claim rests on it.
3. **Lock.** Write τ\* and its hash to the lock file before test labels are opened.
4. **Confirmation, once, on test.** Compute the design-effect beta-quantile bound (Clopper–Pearson form, M6) with a **pre-declared ρ_max** for the pooled patient-level correlation across the benchmark's own voices (`01c` §1). The
   IAR category of the specification (section 10.8) is assigned from this bound.
5. **Sensitivity.** Report the category for ρ_max ∈ {0.02, 0.05, 0.10, 0.20}, the estimated design effect (M5), the
   hierarchical beta-binomial bound (M7) and the cluster-robust point estimate with its Wald interval (M4, descriptive only).
   If the category changes across this range, the report says which assumption it depends on.
6. **Estimability.** A threshold is estimable iff `A / DEFF(ρ_max) ≥ 183` (§7.2(b)). Zero accepted fields, or an effective
   sample below 183, gives "not estimable": IAR is undefined, never 0%.
7. **How ρ_max is set.** From a pilot on error-rich data (a few dozen patients, accepted and rejected fields, a range of
   corruption levels), as an upper confidence limit of the estimated intrapatient correlation with an explicit safety margin.
   The limit and the margin are recorded before the validation split is opened. **Extrapolating ρ from the pilot's error
   rate to the target error rate has not been tested here** and is a named open problem (§10, S2).

Why M6 rather than M7 as the primary bound: M6's guarantee is transparent and its failure mode (ρ above ρ_max) is exposed
by the sensitivity table. M7 behaved well in the simulations that matched its model (type-I error ≤ 2.8%), but is
sensitive to the prior on ρ and was anti-conservative (7–9%) when heterogeneity was heavy-tailed. Both are reported. This is
a judgement for the statistician to confirm or overturn.

### 8.2 What this procedure can and cannot claim

It can claim: "if the intrapatient correlation of incorrect-acceptance indicators in this benchmark's patient population does
not exceed ρ_max, and patients are independent draws from the benchmark's generator, then the probability that a system
whose true IAR is 2% or higher is reported as 'Target demonstrated' is no more than about 2.5%." The simulations support
this for ρ ≤ ρ_max in the scenarios tried.

It cannot claim: validity if errors cluster by voice, layout or writer beyond the patient effect (S1), validity if
heterogeneity is heavier-tailed than the scenarios (S5), or any guarantee for the screening step.

### 8.3 The planned cohort and the options

With the planned split, "Target demonstrated" is attainable at 75 test patients only for systems whose true IAR is about
0.5% (ρ ≲ 0.10) and rarely for a true IAR of 1% (§7.4). The options below change what the study can show. None is adopted
by this document. **Do not read the planned 300-patient split as adequate.**

| # | Option | Effect (evidence in §7) | Cost and caveats |
|---|---|---|---|
| O1 | Keep 300 patients and 60/15/25. Accept that a true IAR near 1% will usually yield "inconclusive" | None. Honest, but the primary hypothesis becomes hard to support | No work. The headline is likely "inconclusive" |
| O2 | **Enlarge the programmatic cohort** (patients are synthetic, so cost is compute, not people), for example ≥ 225–500 test patients | 80% power at a true IAR of 1% needs 225 (ρ = 0.10) to 500 (ρ = 0.20) test patients even with ρ known (**oracle bound**; M6 as specified needs more, see §7.2(c) note) | More generation and annotation-free scoring; TTS and rendering throughput. More patients sharing the same ~8 voices and ~10 layouts do **not** add independence along those dimensions (S1), so voices and layouts should grow too, which touches D3 |
| O3 | Re-allocate within 300 (for example 40/10/50) | More test patients (150: 91% power for a 1% system at ρ = 0.05, 70% at 0.10), fewer validation patients | Screening cohort of 30 patients is too small for even heuristic screening. Combine with O4 |
| O4 | Add out-of-fold training scores to screening (up to 225) | Better threshold choice. Does not raise test power | Needs cross-fitting for fine-tuned components (§6.4) |
| O5 | Change what "supported" requires (for example a one-sided 90% bound, or "point estimate meets target" with the interval reported) | Raises power. Increases the false-support rate, which is no longer 2.5% | Changes the claim. D1 (2% target) is untouched. A statistician and the owner must decide; not done here |
| O6 | Many single-encounter patients plus a smaller set of multi-encounter patients for temporal cases | More independent clusters per encounter | Temporal and change scenarios need ≥ 2 encounters; reduces their count |
| O7 | Cap accepted fields per patient when estimating IAR | **Rejected**: capping lowers the total effective sample (n_eff = P m / (1 + (m − 1) ρ) rises with m) | — |

Recommendation (to be decided by the owner with a statistician): O2 together with O4, because both change cost, not
people. Specification point C1 stays open and records the shortfall. The specification is **not** silently changed.

---

## 9. Comparing systems when a comparator does not qualify

Two claims must be kept apart.

**Claim A: operating-point feasibility.** Does this system have an operating point that meets IAR ≤ 2% under the
predeclared statistical rule? It is evaluated for every system, separately.

**Claim B: review-burden superiority.** Does the proposed system need less human review than a comparator that **also**
meets the target? A difference in review rate is a statement about equal risk only if both systems are at operating points
that satisfy the same risk target. If one system has no such point, its review rate at some other point is a number at a
different risk, and subtracting the two says nothing about equal-risk effort.

| Situation | Claim A | Claim B for that comparator | What is reported |
|---|---|---|---|
| Both qualify on validation; **both** test categories are "Target demonstrated" | yes for both | **Primary**: paired difference in review rate with its interval | Interval and verdict by the rules below |
| Both qualify on validation; either test category is "Point estimate meets target, uncertainty remains" | yes for the system that demonstrated it; the other has a point estimate only | **Descriptive only** (v0.3.2): equal risk is not demonstrated for both | Difference and interval shown, labelled "descriptive: not both systems demonstrated the target"; not used for the verdict in either direction |
| Both qualify on validation; the comparator's test category is "Target missed" or "Not estimable" | proposed yes; comparator no | **Undefined at equal risk** | Comparator marked "did not hold the target on test"; any review-rate difference is shown but labelled as obtained at different risk, and is not used for the verdict |
| Comparator has **no qualifying operating point**, estimable on validation (all bounds above 2%) | proposed yes; comparator "infeasible on validation" | **Undefined**: no equal-risk review rate exists | A feasibility contrast is reported, **not** a superiority result |
| Comparator has no qualifying point because the evidence is insufficient (not estimable) | proposed yes; comparator "not estimable" | **Undefined** | Reported as insufficient evidence, **not** as evidence that the comparator is worse |
| Proposed system has no qualifying point | no | Not evaluated | Hypothesis not supported |

Reporting rules:

1. A non-qualifying comparator is never given an invented review rate (for example by accepting nothing, which yields 100%
   review at undefined IAR), and no paired difference is computed against it.
2. "Infeasible on validation" and "not estimable" are different statements. Only the first says something about the
   comparator. Neither is described as "cannot reach 2%" without qualification: it means *did not qualify under the
   predeclared procedure and cohort*.
3. The result "Clinix-MR has a qualifying operating point and B0 / B1-local does not" is reported as a **feasibility
   finding**, with the validation and test numbers of both systems, and is allowed to stand on its own.

Hypothesis verdicts:

| Verdict | Condition |
|---|---|
| **Supported (feasibility and superiority)** | The proposed system qualifies and its test category is "Target demonstrated"; **and** for B0 and for B1-local, Claim B is a primary comparison and the paired interval for the review-rate difference lies entirely below zero |
| **Partially supported: feasibility only** | The proposed system qualifies and is "Target demonstrated"; for at least one comparator Claim B is not a primary comparison (undefined, or descriptive only); and for every comparator for which it is a primary comparison, the paired interval lies entirely below zero. The report states which comparators were not comparable |
| **Inconclusive** | Proposed system's category is "Point estimate meets target, uncertainty remains" or "Not estimable"; or a paired interval includes zero |
| **Not supported** | Proposed system has no qualifying point; or its test category is "Target missed"; or a comparator for which Claim B is a primary comparison has a significantly lower review rate |

"Supported" and "Partially supported" are both statements about the primary hypothesis, but only the first claims that the
proposed system needs less review than both baselines at equal risk. Losing to B1-local remains a valid result.

---

## 10. Unresolved assumptions and items for a statistician

This document does not settle the following. Items S1–S5, S7 and S11–S13 need external statistical expertise (S11–S13 are defined in `01c-statistical-addendum.md`).

| # | Issue | Why it matters |
|---|---|---|
| S1 | **Cross-classified clustering.** Errors are probably correlated within TTS voice, letterhead, writer and script template, not only within patient. There may be only 8–12 of each. A patient-clustered analysis treats these as independent noise | The effective number of independent units may be far below the patient count; every bound here may be anti-conservative. The inference population (fixed voices and layouts) needs stating. Needs a two-way or multi-way cluster method and a design decision on how many voices and layouts the benchmark has |
| S2 | **ρ is not known and cannot be estimated from sparse errors.** A pilot on error-rich data gives ρ at a higher error rate than 2%; whether it transfers is unknown | The M6 guarantee depends entirely on ρ_max |
| S3 | **Bayesian prior.** The prior on ρ (ten values, 0.001–0.5) and on μ (uniform) are choices; the bound was dominated by the ρ prior at zero errors | M7's results are prior-dependent; a different prior changes both validity and power |
| S4 | **Realism of the simulated system.** The stylised system has a smooth, monotone error-versus-confidence curve and independent confidence ranks. Real systems have non-monotone curves, discrete scores and ties | Screening results could differ |
| S5 | **Heavy-tailed heterogeneity.** In the contaminated scenario (a few very poor patients) even the beta-binomial bound failed (7–9%) and only the most conservative design-effect bound held | Real handwriting or audio outliers could behave like this |
| S6 | **Estimand.** Field-weighted ratio, with the number of accepted fields depending on the system and on τ | A severity-weighted or patient-weighted target would need its own analysis |
| S7 | **Confidence level.** One-sided 97.5% is a convention carried from v0.2; it was not derived from a stated loss | Option O5 is a choice about it |
| S11 | Ratio-of-totals bound when accepted counts depend on error propensity | **Unresolved** (`01c` §2): the size-weighted heterogeneity is not captured by m_eff and ρ; no alternative method held across cluster-size relationships. Claim restricted. Needs a statistician |
| S12 | Paired review-rate interval that reflects threshold-selection variability | See `01c` §3. Needs a statistician |
| S13 | Defensibility of the maximum of the estimated and assumed design effects | See `01c` §2.6 and §5. Needs a statistician |
| S8 | **Monte-Carlo error.** 2,000 replicates give ±0.3 percentage points near 2.5%; 1,000 give ±0.5; the sizing grid uses 2,000. Differences smaller than this are not meaningful | Do not read small differences between rows |
| S9 | **Multiplicity across systems and strata.** Feasibility is reported per system; the superiority claim is a conjunction of two comparisons; stratum results are descriptive | A different decision structure could need an adjustment |
| S10 | **Repeated use of the test split.** One confirmation per system is assumed. Re-running after changes consumes the guarantee | Governance rule, enforced by the lock file |

---

## 11. Reproducing the numbers

All simulations are in `analysis/stats_audit/`: `common.py` (data generators and bound methods), `sim_fixed_threshold.py`
(§2, §5), `sim_selection.py` (§6), `sim_sizing.py` (§7), `zero_error.py` (§3.1), `make_tables.py` (builds the tables in this
document from the CSV files in `results/`). Python 3.11, numpy 2.4.6, scipy 1.17.1. Seeds are fixed in the scripts through
`numpy.random.SeedSequence`. The simulations contain no benchmark generator, no model code and no data; they exist only to
characterise statistical methods. Files in `results/` that are not read by `make_tables.py` are earlier runs kept for the
record and are described in `analysis/stats_audit/README.md`.

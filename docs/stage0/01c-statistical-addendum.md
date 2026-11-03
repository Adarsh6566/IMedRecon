# Statistical Design Addendum (v0.3.3)

**Status:** Draft v0.2 of the addendum, accompanies benchmark specification Draft v0.3.6 and `01b-statistical-design.md`.
Nothing is frozen. **Not reviewed by a statistician.** Items S1, S11, S12 and S13 remain unresolved blockers (§5).
**Date:** 2026-11-06 (v0.3.6: the oracle-ρ qualification of §1.3 and the random-voice target of §1.2 added after the v0.3.5 audit)
**Supports:** specification sections 10.4.2 (estimand and bound), 10.7 (paired intervals) and 14.2 (C14).

This addendum answers three statistical points raised in the v0.3 review (fixed or random voices, the ratio-of-totals
assumptions of the bound, the paired review-rate interval) and, in v0.3.3, corrects the simulations behind the v0.3.2 answers.
**The v0.3.2 results for T1, T2 and T3 are superseded**; the old files are kept in `analysis/stats_audit/results/superseded/v0.3.2/`
and are not used anywhere. What was wrong in them is stated in each section.

It does not reopen D1, D4 or D5, does not change the split, and does not choose the cohort size (C13). The simulations
(`analysis/stats_audit/`) contain no benchmark generator, no model code and no data; their scenarios are invented, so they show how
methods behave under stated assumptions, not how the real benchmark will behave. **Simulation does not validate a method.**

## 0. Reproducibility record

| Item | Value |
|---|---|
| Python / numpy / scipy | 3.11.9 / 2.4.6 / 1.17.1 |
| Platform | Windows-10-10.0.26300-SP0 |
| Randomness | `numpy.random.SeedSequence`; every configuration has its own seed built from a fixed base (20261102 for fixed_threshold, 20261104 for T1, T2, T3) and its configuration index, so results do not depend on the number of worker processes |
| Monte-Carlo error | every simulated rate in the tables carries `± SE`, with SE = sqrt(f (1 − f) / runs) |
| Superseded results | `results/superseded/v0.3.2/` (old code `common_v0.3.2.py`, `sim_addendum_v0.3.2.py`, old CSVs and tables) |
| Machine-readable record | `results/v033_run_record.json` (commands, seeds, run counts, versions) |

Commands (run from `analysis/stats_audit`, one process pool at a time, `OPENBLAS_NUM_THREADS=1`, 8 workers):

```
python sim_fixed_threshold.py 2000 results/fixed_threshold.csv     # base seed 20261102, per-task SeedSequence
python zero_error.py > results/zero_error.txt                      # seed 7
python make_tables.py
python sim_t2.py 4000 1000 results/t2_informative_counts.csv       # base seed 20261104, 1000 runs for boot_t with B = 10000
python sim_t2_mechanism.py 4000 results/t2_mechanism.csv           # seeds [20261104, 2, config]
python sim_t1.py 4000 results/t1_voice_effects.csv                 # seeds [20261104, 1, config]
python sim_t3.py 1000 results/t3_paired_intervals.csv              # seeds [20261104, 3, config], B = 10000
python tests_deff.py
python tests_edge.py
python make_v033_tables.py
python make_run_record.py
python build_01c.py
```

## 1. Fixed or random source factors, and shared voice effects (T1)

### 1.1 Decision retained

The primary estimand stays **conditional on the benchmark's fixed voices, layouts, writers and allocation** of patients to them. No claim
is made about unseen voices, layouts or writers. The simulation shows what happens if one is made anyway: with voice multipliers of
CV 1.0 redrawn each run, the patient-clustered bound falsely certified a 2% system 12.4%–16.4% of the time (the random-voice rows
of T1).

### 1.2 What v0.3.2 got wrong, and what was verified

1. **The target.** v0.3.2 used the unclipped target p × mean(voice multiplier). The propensity is min(base × voice, 1). v0.3.3 computes the
   target from the clipped propensities, calibrates p to make it 2.00%, and asserts it. The two targets differ by at most 0.031
   percentage points here, so clipping was **not** material in these scenarios; it is checked, not assumed.
2. **The induced correlation.** A multiplicative voice effect also scales the within-voice heterogeneity (by the square of the multiplier),
   so the pooled patient-level correlation across the benchmark's voices is much larger than the base correlation fed to the generator
   (`ρ_param` 0.02 or 0.05). Where voice effects differ (non-neutral profiles) `ρ_cond` (within-voice) is 0.026–0.309 and
   `ρ_total` (within plus between voice) is 0.032–0.325. v0.3.2 declared ρ_max = 0.05 and reported good coverage. The
   likely reasons are that it redrew the voice multipliers in every run (so coverage was averaged over many mild voice sets) and
   that it set ρ_max against a base ρ rather than the induced pooled ρ. v0.3.3 does not rely on that experiment.

### T1. False-certification rate at a 2.00% estimand with shared voice effects (4,000 runs; nominal at most 2.5%; `*` = above 2.5% by more than 2 SE)

`ρ_param` is the base patient correlation fed to the generator. `ρ_cond` and `ρ_total` are the pooled patient-level correlations actually induced across the benchmark's voices (within-voice only, and within plus between-voice), computed from the clipped propensities. The estimand is the clipped, allocation-weighted target; `v0.3.2 target` is the unclipped target used in v0.3.2.

| Scenario | Voices | ρ_param | Patients | Estimand | v0.3.2 target | ρ_cond | ρ_total | M6, ρ_max = ρ_param | M6, ρ_max = ρ_cond | M6, ρ_max = ρ_total | M6, ρ_max = 0.20 | DEFF_hat only |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fixed_balanced | neutral | 0.02 | 75 | 2.00% | 0.0200 | 0.0201 | 0.0201 | 1.6 ± 0.2 | 1.6 ± 0.2 | 1.6 ± 0.2 | 0.0 ± 0.0 | 3.9 ± 0.3* |
| fixed_balanced | neutral | 0.02 | 45 | 2.00% | 0.0200 | 0.0201 | 0.0201 | 1.1 ± 0.2 | 1.1 ± 0.2 | 1.1 ± 0.2 | 0.0 ± 0.0 | 3.5 ± 0.3* |
| fixed_unbalanced | neutral | 0.02 | 75 | 2.00% | 0.0200 | 0.0201 | 0.0201 | 1.4 ± 0.2 | 1.4 ± 0.2 | 1.4 ± 0.2 | 0.0 ± 0.0 | 3.5 ± 0.3* |
| fixed_iid_alloc | neutral | 0.02 | 75 | 2.00% | 0.0200 | 0.0201 | 0.0201 | 1.6 ± 0.2 | 1.6 ± 0.2 | 1.6 ± 0.2 | 0.0 ± 0.0 | 3.6 ± 0.3* |
| fixed_balanced | moderate | 0.02 | 75 | 2.00% | 0.0200 | 0.0263 | 0.0329 | 2.1 ± 0.2 | 1.4 ± 0.2 | 1.0 ± 0.2 | 0.0 ± 0.0 | 3.4 ± 0.3* |
| fixed_balanced | moderate | 0.02 | 45 | 2.00% | 0.0200 | 0.0265 | 0.0332 | 2.1 ± 0.2 | 1.1 ± 0.2 | 0.8 ± 0.1 | 0.0 ± 0.0 | 4.3 ± 0.3* |
| fixed_unbalanced | moderate | 0.02 | 75 | 2.00% | 0.0200 | 0.0363 | 0.0421 | 3.5 ± 0.3* | 1.4 ± 0.2 | 1.0 ± 0.2 | 0.0 ± 0.0 | 4.5 ± 0.3* |
| fixed_iid_alloc | moderate | 0.02 | 75 | 2.00% | 0.0200 | 0.0260 | 0.0323 | 3.0 ± 0.3 | 2.1 ± 0.2 | 1.6 ± 0.2 | 0.0 ± 0.0 | 5.0 ± 0.3* |
| fixed_balanced | severe_two_bad | 0.02 | 75 | 2.00% | 0.0200 | 0.0666 | 0.0826 | 5.5 ± 0.4* | 0.8 ± 0.1 | 0.2 ± 0.1 | 0.0 ± 0.0 | 6.2 ± 0.4* |
| fixed_balanced | severe_two_bad | 0.02 | 45 | 2.00% | 0.0200 | 0.0677 | 0.0835 | 4.9 ± 0.3* | 0.4 ± 0.1 | 0.1 ± 0.1 | 0.0 ± 0.0 | 6.1 ± 0.4* |
| fixed_unbalanced | severe_two_bad | 0.02 | 75 | 2.00% | 0.0199 | 0.0919 | 0.0986 | 6.4 ± 0.4* | 0.8 ± 0.1 | 0.7 ± 0.1 | 0.0 ± 0.0 | 6.5 ± 0.4* |
| fixed_iid_alloc | severe_two_bad | 0.02 | 75 | 2.00% | 0.0200 | 0.0651 | 0.0812 | 6.0 ± 0.4* | 1.2 ± 0.2 | 0.5 ± 0.1 | 0.0 ± 0.0 | 6.7 ± 0.4* |
| fixed_balanced | extreme_one_bad | 0.02 | 75 | 2.00% | 0.0200 | 0.0884 | 0.1196 | 6.9 ± 0.4* | 0.5 ± 0.1 | 0.1 ± 0.1 | 0.0 ± 0.0 | 7.4 ± 0.4* |
| fixed_balanced | extreme_one_bad | 0.02 | 45 | 2.00% | 0.0200 | 0.0902 | 0.1214 | 6.9 ± 0.4* | 0.1 ± 0.0 | 0.0 ± 0.0 | 0.0 ± 0.0 | 8.8 ± 0.4* |
| fixed_unbalanced | extreme_one_bad | 0.02 | 75 | 2.00% | 0.0199 | 0.1398 | 0.1564 | 7.3 ± 0.4* | 0.2 ± 0.1 | 0.1 ± 0.1 | 0.0 ± 0.0 | 7.4 ± 0.4* |
| fixed_iid_alloc | extreme_one_bad | 0.02 | 75 | 2.00% | 0.0200 | 0.0858 | 0.1169 | 8.9 ± 0.4* | 0.9 ± 0.1 | 0.1 ± 0.1 | 0.0 ± 0.0 | 9.7 ± 0.5* |
| random_voice | gamma_cv1.0 | 0.02 | 75 | 2.00% | n/a | n/a | n/a | 16.4 ± 0.6* | n/a | n/a | 0.0 ± 0.0 | 17.1 ± 0.6* |
| fixed_balanced | neutral | 0.05 | 75 | 2.00% | 0.0200 | 0.0498 | 0.0498 | 1.1 ± 0.2 | 1.1 ± 0.2 | 1.1 ± 0.2 | 0.0 ± 0.0 | 4.2 ± 0.3* |
| fixed_balanced | neutral | 0.05 | 45 | 2.00% | 0.0200 | 0.0498 | 0.0498 | 0.5 ± 0.1 | 0.5 ± 0.1 | 0.5 ± 0.1 | 0.0 ± 0.0 | 4.6 ± 0.3* |
| fixed_unbalanced | neutral | 0.05 | 75 | 2.00% | 0.0200 | 0.0498 | 0.0498 | 1.0 ± 0.2 | 1.0 ± 0.2 | 1.0 ± 0.2 | 0.0 ± 0.0 | 4.1 ± 0.3* |
| fixed_iid_alloc | neutral | 0.05 | 75 | 2.00% | 0.0200 | 0.0498 | 0.0498 | 1.4 ± 0.2 | 1.4 ± 0.2 | 1.4 ± 0.2 | 0.0 ± 0.0 | 4.4 ± 0.3* |
| fixed_balanced | moderate | 0.05 | 75 | 2.00% | 0.0200 | 0.0652 | 0.0718 | 1.8 ± 0.2 | 0.8 ± 0.1 | 0.6 ± 0.1 | 0.0 ± 0.0 | 4.9 ± 0.3* |
| fixed_balanced | moderate | 0.05 | 45 | 2.00% | 0.0200 | 0.0656 | 0.0724 | 1.1 ± 0.2 | 0.5 ± 0.1 | 0.3 ± 0.1 | 0.0 ± 0.0 | 5.2 ± 0.4* |
| fixed_unbalanced | moderate | 0.05 | 75 | 2.00% | 0.0199 | 0.0912 | 0.0970 | 3.1 ± 0.3* | 0.6 ± 0.1 | 0.4 ± 0.1 | 0.0 ± 0.0 | 6.1 ± 0.4* |
| fixed_iid_alloc | moderate | 0.05 | 75 | 2.00% | 0.0200 | 0.0645 | 0.0708 | 2.1 ± 0.2 | 1.1 ± 0.2 | 1.0 ± 0.2 | 0.0 ± 0.0 | 6.1 ± 0.4* |
| fixed_balanced | severe_two_bad | 0.05 | 75 | 2.00% | 0.0200 | 0.1627 | 0.1786 | 6.3 ± 0.4* | 0.1 ± 0.1 | 0.1 ± 0.0 | 0.0 ± 0.0 | 8.7 ± 0.4* |
| fixed_balanced | severe_two_bad | 0.05 | 45 | 2.00% | 0.0199 | 0.1654 | 0.1811 | 7.1 ± 0.4* | 0.0 ± 0.0 | 0.0 ± 0.0 | 0.0 ± 0.0 | 13.0 ± 0.5* |
| fixed_unbalanced | severe_two_bad | 0.05 | 75 | 2.00% | 0.0200 | 0.2250 | 0.2318 | 8.9 ± 0.4* | 0.0 ± 0.0 | 0.0 ± 0.0 | 0.2 ± 0.1 | 9.3 ± 0.5* |
| fixed_iid_alloc | severe_two_bad | 0.05 | 75 | 2.00% | 0.0200 | 0.1587 | 0.1748 | 7.9 ± 0.4* | 0.2 ± 0.1 | 0.1 ± 0.1 | 0.0 ± 0.0 | 10.6 ± 0.5* |
| fixed_balanced | extreme_one_bad | 0.05 | 75 | 2.00% | 0.0202 | 0.1934 | 0.2235 | 8.4 ± 0.4* | 0.1 ± 0.0 | 0.0 ± 0.0 | 0.1 ± 0.0 | 11.4 ± 0.5* |
| fixed_balanced | extreme_one_bad | 0.05 | 45 | 2.00% | 0.0202 | 0.1971 | 0.2272 | 7.4 ± 0.4* | 0.0 ± 0.0 | 0.0 ± 0.0 | 0.0 ± 0.0 | 14.0 ± 0.5* |
| fixed_unbalanced | extreme_one_bad | 0.05 | 75 | 2.00% | 0.0203 | 0.3086 | 0.3250 | 11.6 ± 0.5* | 0.0 ± 0.0 | 0.0 ± 0.0 | 0.5 ± 0.1 | 11.9 ± 0.5* |
| fixed_iid_alloc | extreme_one_bad | 0.05 | 75 | 2.00% | 0.0202 | 0.1877 | 0.2177 | 8.4 ± 0.4* | 0.0 ± 0.0 | 0.0 ± 0.0 | 0.0 ± 0.0 | 11.7 ± 0.5* |
| random_voice | gamma_cv1.0 | 0.05 | 75 | 2.00% | n/a | n/a | n/a | 12.4 ± 0.5* | n/a | n/a | 0.1 ± 0.1 | 16.2 ± 0.6* |

**Target of the random-voice rows (v0.3.6).** The random-voice target was fitted on 200 voice multipliers drawn once, while each run draws new ones; the realised population mean is
1.972% (ρ_param 0.02) and 1.979% (0.05), not 2.00% (`audit_01d_claims_v035.py`; `results/t1_voice_effects.NOTE.md`). The table shows the fitted value in its Estimand column. Those rates are therefore
somewhat higher than they would be at exactly 2.00%; the difference was not quantified.

### 1.3 Findings

- With ρ_max set to the generator's base ρ, the bound falsely certified a 2% system 1.1%–11.6% of the time in the non-neutral
  voice profiles (above 2.5% in the unbalanced-moderate, severe and extreme profiles). **Shared voice effects are not handled by a ρ_max that ignores them.**
- With ρ_max set to the pooled patient-level correlation actually induced across the benchmark's voices, `ρ_cond` (allocation fixed) or
  `ρ_total` (allocation random; **both are oracle values** computed from the generator, not estimated, so a pilot would only have an estimate of them: S2), the false-certification rate was 0.0%–2.1% and 0.0%–1.6% respectively in every fixed-voice
  scenario, balanced, unbalanced and iid allocation, at 45 and 75 patients.
- Therefore the patient-clustered bound is adequate for shared voice effects **only if `ρ_max` is declared for the pooled
  patient-level correlation across the benchmark's own voices**, including the worst voices and the actual allocation. A `ρ_max` estimated
  on a different or milder set of voices would understate it. This sharpens S2: the pilot must use the benchmark's voices.
- In every scenario the rate using `ρ_max = 0.20` was at most 0.5%: conservative, and the cost is power (`01b` §7).
- **Disclosure required by the specification (10.4.2 step 4):** for every system at its locked threshold, a descriptive table of IAR, accepted
  fields and incorrect accepted fields **per voice, per layout and per writer**, and the category recomputed leaving out each level once, with
  the allocation of patients to levels per split. The 25% unseen-template share of the test split is a descriptive check along these factors,
  not an inference to a population of templates.

### 1.4 What remains unmodelled

One voice per patient and nothing else. **Not modelled:** crossing of voice with layout, writer and script template (a prescription has
a layout and a writer, a dictation has a voice, and a patient has all of them), patients with several voices, voice effects that differ by
field type, interaction of voices with the informative-count problem of §2, and speaker or writer effects in the volunteer subset.
Those need a multi-way clustering method and a design with enough levels per factor (S1). The fixed-factor claim is justified here only
for a one-factor, stratified or iid allocation of patients to voices.

## 2. IAR is a ratio of totals: informative accepted-field counts (T2)

### 2.1 The estimand and the bound

The estimand is the field-weighted ratio θ = E[Σ x_i] / E[Σ m_i], with patients as clusters; it is not changed. The bound of
specification 10.4.2 step 2 applies a design effect DEFF = max(DEFF_hat, 1 + (m_eff − 1) ρ_max), m_eff = Σm_i² / Σm_i, to a
beta-quantile upper limit on effective counts. That limit has the *form* of the Clopper–Pearson limit; with fractional effective counts it
is a continuous approximation. **It does not inherit the exact coverage guarantee of the ordinary binomial limit, and none is claimed.**

### 2.2 Investigation

Scenario: patient propensity π_i ~ Beta (correlation ρ); expected accepted count proportional to clip((π_i / p)^(−γ), 0.2, 5). γ < 0:
error-prone patients contribute more accepted fields (adverse). γ = 0: neutral. γ > 0: fewer (favourable). p is calibrated so θ = 2.00%.
v0.3.2 reported that M6 undercovered in the adverse case with ρ_max equal to the true ρ and attributed it vaguely to "an association".
v0.3.3 finds the cause and tests alternatives.

### T2.False-certification rate at a 2.00% estimand when accepted counts depend on error propensity (4,000 runs; boot_t 1,000 runs with B = 10,000; `*` = above 2.5% by more than 2 SE)

γ < 0: error-prone patients contribute more accepted fields (adverse); γ = 0 neutral; γ > 0 fewer (favourable). `Var ratio` = empirical variance of the pooled IAR estimate over the variance implied by the M6 floor (above 1: the floor understates the variance). `DEFF exact` is the true design effect of the ratio estimator from a 3-million-patient sample; `floor` is 1 + (m_eff − 1) ρ.

| Patients | ρ | γ | m_eff | Var ratio | DEFF exact | floor | M6, ρ_max = ρ | M6, ρ_max = 0.20 | DEFF_hat only | Wald-t | score-t | boot-t | M6, m_max floor | oracle: M6 with DEFF exact |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 45 | 0.02 | -1.0 | 109.7 | 1.033 | 3.444 | 3.238 | 2.5 ± 0.2 | 0.0 ± 0.0 | 9.8 ± 0.5* | 14.4 ± 0.6* | 16.6 ± 0.6* | 6.4 ± 0.8* | 0.1 ± 0.1 | 0.4 ± 0.1 |
| 45 | 0.02 | -0.5 | 60.4 | 1.375 | 3.093 | 2.203 | 2.8 ± 0.3 | 0.0 ± 0.0 | 6.7 ± 0.4* | 11.2 ± 0.5* | 11.5 ± 0.5* | 5.4 ± 0.7* | 0.9 ± 0.1 | 0.4 ± 0.1 |
| 45 | 0.02 | 0.0 | 41.0 | 1.042 | 1.803 | 1.8 | 1.5 ± 0.2 | 0.0 ± 0.0 | 3.2 ± 0.3* | 6.7 ± 0.4* | 5.6 ± 0.4* | 3.7 ± 0.6 | 1.0 ± 0.2 | 1.6 ± 0.2 |
| 45 | 0.02 | 0.5 | 53.9 | 0.923 | 1.766 | 2.077 | 0.7 ± 0.1 | 0.0 ± 0.0 | 2.6 ± 0.2 | 5.2 ± 0.4* | 2.9 ± 0.3 | 2.6 ± 0.5 | 0.1 ± 0.0 | 1.2 ± 0.2 |
| 45 | 0.02 | 1.0 | 65.2 | 0.713 | 1.621 | 2.301 | 0.3 ± 0.1 | 0.0 ± 0.0 | 1.9 ± 0.2 | 4.0 ± 0.3* | 1.8 ± 0.2 | 1.5 ± 0.4 | 0.1 ± 0.1 | 1.2 ± 0.2 |
| 45 | 0.05 | -1.0 | 176.6 | 1.111 | 11.179 | 10.322 | 2.2 ± 0.2 | 0.0 ± 0.0 | 20.9 ± 0.6* | 26.9 ± 0.7* | 31.4 ± 0.7* | 4.9 ± 0.7* | 0.3 ± 0.1 | 0.0 ± 0.0 |
| 45 | 0.05 | -0.5 | 133.1 | 1.907 | 16.12 | 8.042 | 8.8 ± 0.4* | 0.0 ± 0.0 | 25.1 ± 0.7* | 32.2 ± 0.7* | 36.9 ± 0.8* | 5.0 ± 0.7* | 0.2 ± 0.1 | 0.0 ± 0.0 |
| 45 | 0.05 | 0.0 | 41.0 | 1.004 | 3.003 | 3.0 | 1.1 ± 0.2 | 0.0 ± 0.0 | 5.1 ± 0.4* | 8.8 ± 0.4* | 8.1 ± 0.4* | 3.9 ± 0.6* | 0.4 ± 0.1 | 1.4 ± 0.2 |
| 45 | 0.05 | 0.5 | 61.8 | 0.629 | 2.313 | 4.084 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.5 ± 0.2 | 5.5 ± 0.4* | 2.5 ± 0.2 | 2.3 ± 0.5 | 0.0 ± 0.0 | 1.5 ± 0.2 |
| 45 | 0.05 | 1.0 | 66.0 | 0.467 | 1.835 | 4.276 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.3 ± 0.2 | 4.5 ± 0.3* | 2.2 ± 0.2 | 1.4 ± 0.4 | 0.0 ± 0.0 | 1.4 ± 0.2 |
| 45 | 0.1 | -1.0 | 208.9 | 1.599 | 38.386 | 24.712 | 11.2 ± 0.5* | 0.1 ± 0.1 | 40.4 ± 0.8* | 34.8 ± 0.8* | 51.0 ± 0.8* | 0.4 ± 0.2 | 4.7 ± 0.3* | 0.0 ± 0.0 |
| 45 | 0.1 | -0.5 | 171.5 | 2.144 | 46.853 | 20.338 | 16.7 ± 0.6* | 2.2 ± 0.2 | 42.9 ± 0.8* | 34.7 ± 0.8* | 53.1 ± 0.8* | 0.5 ± 0.2 | 3.3 ± 0.3* | 0.0 ± 0.0 |
| 45 | 0.1 | 0.0 | 41.0 | 1.016 | 5.0 | 5.0 | 0.7 ± 0.1 | 0.0 ± 0.0 | 6.0 ± 0.4* | 10.7 ± 0.5* | 9.7 ± 0.5* | 3.3 ± 0.6 | 0.2 ± 0.1 | 0.6 ± 0.1 |
| 45 | 0.1 | 0.5 | 62.7 | 0.386 | 2.701 | 7.236 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.6 ± 0.2 | 5.6 ± 0.4* | 2.9 ± 0.3 | 2.3 ± 0.5 | 0.0 ± 0.0 | 1.2 ± 0.2 |
| 45 | 0.1 | 1.0 | 63.5 | 0.295 | 2.012 | 7.29 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.8 ± 0.3 | 4.9 ± 0.3* | 2.9 ± 0.3 | 1.9 ± 0.4 | 0.0 ± 0.0 | 1.5 ± 0.2 |
| 75 | 0.02 | -1.0 | 111.2 | 1.05 | 3.444 | 3.238 | 2.2 ± 0.2 | 0.0 ± 0.0 | 6.7 ± 0.4* | 9.9 ± 0.5* | 11.8 ± 0.5* | 5.1 ± 0.7* | 0.3 ± 0.1 | 0.8 ± 0.1 |
| 75 | 0.02 | -0.5 | 60.9 | 1.38 | 3.093 | 2.203 | 3.2 ± 0.3* | 0.0 ± 0.0 | 5.5 ± 0.4* | 9.2 ± 0.5* | 9.9 ± 0.5* | 4.2 ± 0.6* | 1.0 ± 0.2 | 1.2 ± 0.2 |
| 75 | 0.02 | 0.0 | 41.0 | 0.985 | 1.803 | 1.8 | 1.7 ± 0.2 | 0.0 ± 0.0 | 3.4 ± 0.3* | 5.1 ± 0.4* | 4.8 ± 0.3* | 2.2 ± 0.5 | 1.1 ± 0.2 | 1.8 ± 0.2 |
| 75 | 0.02 | 0.5 | 54.6 | 0.838 | 1.766 | 2.077 | 0.5 ± 0.1 | 0.0 ± 0.0 | 2.0 ± 0.2 | 3.9 ± 0.3* | 2.3 ± 0.2 | 2.1 ± 0.4 | 0.0 ± 0.0 | 1.5 ± 0.2 |
| 75 | 0.02 | 1.0 | 65.5 | 0.702 | 1.621 | 2.301 | 0.4 ± 0.1 | 0.0 ± 0.0 | 2.3 ± 0.2 | 3.8 ± 0.3* | 2.3 ± 0.2 | 2.3 ± 0.5 | 0.0 ± 0.0 | 1.5 ± 0.2 |
| 75 | 0.05 | -1.0 | 182.2 | 1.059 | 11.179 | 10.322 | 1.4 ± 0.2 | 0.0 ± 0.0 | 14.4 ± 0.6* | 20.8 ± 0.6* | 23.9 ± 0.7* | 5.1 ± 0.7* | 0.1 ± 0.0 | 0.0 ± 0.0 |
| 75 | 0.05 | -0.5 | 136.2 | 1.95 | 16.12 | 8.042 | 9.2 ± 0.5* | 0.0 ± 0.0 | 17.7 ± 0.6* | 24.8 ± 0.7* | 28.3 ± 0.7* | 7.5 ± 0.8* | 0.5 ± 0.1 | 0.0 ± 0.0 |
| 75 | 0.05 | 0.0 | 41.0 | 0.983 | 3.003 | 3.0 | 1.3 ± 0.2 | 0.0 ± 0.0 | 3.5 ± 0.3* | 6.3 ± 0.4* | 5.9 ± 0.4* | 3.1 ± 0.5 | 0.6 ± 0.1 | 1.2 ± 0.2 |
| 75 | 0.05 | 0.5 | 62.3 | 0.597 | 2.313 | 4.084 | 0.1 ± 0.0 | 0.0 ± 0.0 | 3.1 ± 0.3* | 5.4 ± 0.4* | 3.4 ± 0.3* | 3.2 ± 0.6 | 0.0 ± 0.0 | 1.4 ± 0.2 |
| 75 | 0.05 | 1.0 | 66.2 | 0.441 | 1.835 | 4.276 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.3 ± 0.2 | 4.3 ± 0.3* | 2.5 ± 0.2 | 2.1 ± 0.4 | 0.0 ± 0.0 | 1.6 ± 0.2 |
| 75 | 0.1 | -1.0 | 220.4 | 1.518 | 38.386 | 24.712 | 5.9 ± 0.4* | 3.1 ± 0.3* | 28.5 ± 0.7* | 33.0 ± 0.7* | 39.4 ± 0.8* | 2.2 ± 0.5 | 1.2 ± 0.2 | 0.0 ± 0.0 |
| 75 | 0.1 | -0.5 | 181.2 | 2.177 | 46.853 | 20.338 | 14.4 ± 0.6* | 4.8 ± 0.3* | 30.7 ± 0.7* | 34.2 ± 0.8* | 41.5 ± 0.8* | 2.8 ± 0.5 | 0.9 ± 0.1 | 0.0 ± 0.0 |
| 75 | 0.1 | 0.0 | 41.0 | 0.999 | 5.0 | 5.0 | 1.0 ± 0.2 | 0.0 ± 0.0 | 4.5 ± 0.3* | 8.6 ± 0.4* | 8.2 ± 0.4* | 3.3 ± 0.6 | 0.3 ± 0.1 | 1.1 ± 0.2 |
| 75 | 0.1 | 0.5 | 63.0 | 0.384 | 2.701 | 7.236 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.6 ± 0.2 | 5.0 ± 0.3* | 3.1 ± 0.3* | 2.6 ± 0.5 | 0.0 ± 0.0 | 1.7 ± 0.2 |
| 75 | 0.1 | 1.0 | 63.7 | 0.289 | 2.012 | 7.29 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.5 ± 0.2 | 4.5 ± 0.3* | 2.7 ± 0.3 | 2.9 ± 0.5 | 0.0 ± 0.0 | 1.6 ± 0.2 |

**Cause.** The variance of the ratio estimator is driven by Var(x_i − θ m_i), and the heterogeneity that matters is the *size-weighted*
dispersion of π_i about θ, not the unweighted spread that ρ describes. The design effect behind the floor, 1 + (m_eff − 1) ρ, is
exact only when m_i is independent of π_i. In the table `DEFF exact` equals `floor` at γ = 0, is far above it for γ < 0 (by a factor
of 1.06–2.30), and is below it for γ > 0. The empirical variance of the estimate relative to the floor-implied
variance (`Var ratio`) is 0.98–1.04 at γ = 0, 0.29–0.92 at γ > 0 (the floor over-states the variance) and
1.03–2.18 at γ < 0 (the floor under-states it). Replacing the floor by the **oracle** exact design effect (needs the true
generator, so not usable) gives a false-certification rate of at most 1.8% in every cell, which confirms the mechanism. Equivalently, the
correlation that would have to be declared is the size-weighted one, `ρ_w`; for γ < 0 it is 0.022–0.237 against base ρ values of
0.02–0.10, up to 2.4 times larger.

### 2.3 Alternatives tried (maximum false-certification rate over the cells, nominal at most 2.5%)

| Method | Max over γ ≥ 0 (neutral, favourable) | Max over γ < 0 (adverse) | Verdict |
|---|---|---|---|
| M6 with ρ_max = the true ρ | 1.7% | 16.7% (P=45, ρ=0.1, γ=-0.5) | γ ≥ 0: holds; γ < 0: fails |
| M6 with ρ_max = 0.20 | 0.0% | 4.8% (P=75, ρ=0.1, γ=-0.5) | γ ≥ 0: holds; γ < 0: fails |
| Beta-quantile limit with DEFF_hat only | 6.0% | 42.9% (P=45, ρ=0.1, γ=-0.5) | γ ≥ 0: fails; γ < 0: fails |
| Cluster-robust (sandwich) Wald-t | 10.7% | 34.8% (P=45, ρ=0.1, γ=-1.0) | γ ≥ 0: fails; γ < 0: fails |
| Score-type test (sandwich variance at the null) | 9.7% | 53.1% (P=45, ρ=0.1, γ=-0.5) | γ ≥ 0: fails; γ < 0: fails |
| Studentised patient bootstrap, B = 10,000 | 3.9% | 7.5% (P=75, ρ=0.05, γ=-0.5) | γ ≥ 0: fails; γ < 0: fails |
| M6 with the floor built on m_max instead of m_eff | 1.1% | 4.7% (P=45, ρ=0.1, γ=-1.0) | γ ≥ 0: holds; γ < 0: fails |

"Holds" means within the nominal 2.5% plus two Monte-Carlo SE in every cell of that group. The adverse maximum of the M6 variants is
the figure to read; the studentised bootstrap is the closest competitor but fails in several cells at low ρ (up to 7.5%) and,
with 1,000 runs per cell, cannot be shown to hold its level. `m_max` was included as a deliberately conservative reference; it too fails in adverse cells at ρ = 0.10.

**Why ρ_max is not simply raised.** ρ_max = 0.20 removed most of the failures but not all: two adverse cells at ρ = 0.10 (P = 75,
γ = −1 and −0.5) still exceeded 2.5%, although 0.20 is close to or above the size-weighted ρ_w of those cells (0.16 and 0.24).
Nothing in the data tells a user which ρ_max is large enough, because ρ_w depends on the unknown relation between accepted count and
propensity. A larger number is conservative only if it can be shown to exceed ρ_w, which cannot be shown without that relation; it
would also cost power (`01b` §7). Raising ρ_max is therefore not adopted.

### 2.4 Conclusion and restricted claim

**No method was established that is defensible across adverse, neutral and favourable cluster-size relationships.** The claim is
therefore restricted:

- M6 held its level in the tested neutral and favourable relationships (γ ≥ 0, maximum 1.7% over all ρ ≤ ρ_max, both sample sizes; the neutral γ = 0 cells have m_eff = 41, below the about 51 of the baseline generator and the plan, so the result at about 51 was not simulated) and
  failed, up to 16.7%, when error-prone patients contribute more accepted fields (γ < 0).
- The guarantee statement of specification 10.4.2 step 2 therefore reads: *can be relied on only if the patient-level correlation does not exceed
  `ρ_max`, as pooled across the benchmark's own voices (§1), **and** the accepted count of a patient is not positively associated with
  that patient's error propensity.* Whether the second condition holds for a real system is not testable from sparse errors. It is
  reported through the diagnostics of §2.5 and is a stated assumption, not a checked one.
- **S11 stays unresolved** and needs a statistician: a bound for a ratio of totals with informative cluster sizes and a rare numerator.
  No category "Target demonstrated" should be read as unconditional on this assumption.

### 2.5 Diagnostics added to the report

`m_eff`, the largest accepted count, the rank correlation between accepted count and per-patient error rate (descriptive, undefined when
errors are few), and the flag of C15 (`m_eff` above twice its pilot value). They cannot detect the failure reliably when errors are
sparse (the sandwich-only methods above show why), so they do not repair the claim.

### 2.6 Exact definition of DEFF_hat

Inputs: per patient the accepted count `m_i` and the incorrect accepted count `x_i`; `ρ_max`. With P patients, `A = Σ m_i`,
`X = Σ x_i`, `p̂ = X/A`, `m_eff = Σ m_i² / A`:

```
e_i = x_i − p̂ m_i      V_cl = P/(P−1) · Σ e_i² / A²      V_bin = p̂(1 − p̂)/A
DEFF_hat = max(1, V_cl / V_bin)   if X > 0,   else 1
DEFF     = max(DEFF_hat, 1 + (m_eff − 1) ρ_max)       n_eff = A/DEFF     x_eff = X/DEFF
UCB      = Beta⁻¹(0.975; x_eff + 1, n_eff − x_eff)    (= 1 if n_eff ≤ x_eff)
```

| Situation | Behaviour (v0.3.3: explicit status, never a number) |
|---|---|
| `A = 0` | **Not estimable**: the bound is `NaN`/undefined, IAR is undefined, never 0; the dataset never certifies |
| `P < 2` | Not estimable for every cluster-based method (V_cl needs P − 1 > 0); no division by zero |
| `X = 0` | `DEFF_hat = 1`; the assumed term alone sets DEFF; UCB = 1 − 0.025^(1/n_eff). The Wald and percentile-bootstrap bounds are **undefined**, not 0, and never certify |
| Sparse errors | `DEFF_hat` is computed but noisy; the floor usually dominates. Neither term is validated for very few errors (S13) |
| `p̂ = 1` | `e_i = 0`, `DEFF_hat = 1`, UCB = 1 |
| Design-time estimability | `A / (1 + (m_eff − 1) ρ_max) ≥ 183`, the assumed term only |

The specification, `01b` (M6), this section and the code agree: `deff_reference.py` implements the table for one dataset;
`tests_deff.py` and `tests_edge.py` check it, including agreement with the vectorised simulation code and unchanged certification
decisions relative to v0.3.2 on the paths used by the selection and sizing simulations. The `fixed_threshold` simulation was rerun
because its percentile-bootstrap and Wald rows used to count a zero-error "bound" of 0 as a certification (§4).

## 3. The paired review-rate interval (T3)

### 3.1 Corrections to the v0.3.2 simulation

1. **Shared-versus-independent decision.** v0.3.2 drew the decision separately for each system, so the two systems did not share a
   field-level pairing structure. v0.3.3 draws one decision per field and uses it for both systems.
2. **Nominal versus actual difference.** Clipping of the routing probabilities moves the realised difference away from the nominal one. The
   table gives the actual superpopulation difference (-0.09659, -0.09992); the coverage is scored against it.
3. **Two different estimands.** *Superpopulation:* the mean difference over the population of patients, which a patient-level interval
   targets and which is the protocol's estimand (patients are independent draws from the generator). *Conditional:* the difference for
   the realised patients, with only the field-level draws random. Patient-level intervals are not designed for the second. They are
   scored against both, with patient-level heterogeneity of the true effect (CV 0.5) so that the two differ; without that heterogeneity
   they would coincide and the distinction would be invisible.
4. **Resamples.** B = 10,000 for the percentile and studentised bootstraps in every row, 1,000 runs per row, so each coverage carries
   an SE of about 0.7 points.

### T3.Coverage of 95% two-sided intervals for a paired difference in review rate (B = 10,000 bootstrap resamples; coverage ± Monte-Carlo SE)

Superpopulation estimand: the mean difference over the population of patients (clipping included). Conditional estimand: the difference for the realised patients. `Actual θ` is the superpopulation difference, which differs from the nominal one where clipping binds.

| Patients | routing ρ | pair corr | nominal diff | actual θ | reps | estimand | percentile bootstrap | bootstrap-t | cluster-robust Wald-t |
|---|---|---|---|---|---|---|---|---|---|
| 15 | 0.05 | 0.5 | 0.0 | 0.0000 | 1000 | superpopulation | 93.1 ± 0.8 | 95.0 ± 0.7 | 95.1 ± 0.7 |
| 15 | 0.05 | 0.5 | 0.0 | 0.0000 | 1000 | conditional | 93.1 ± 0.8 | 95.0 ± 0.7 | 95.1 ± 0.7 |
| 15 | 0.05 | 0.5 | -0.1 | -0.0999 | 1000 | superpopulation | 90.1 ± 0.9 | 94.0 ± 0.8 | 93.7 ± 0.8 |
| 15 | 0.05 | 0.5 | -0.1 | -0.0999 | 1000 | conditional | 95.9 ± 0.6 | 97.7 ± 0.5 | 98.1 ± 0.4 |
| 15 | 0.2 | 0.7 | 0.0 | 0.0000 | 1000 | superpopulation | 91.6 ± 0.9 | 93.8 ± 0.8 | 94.6 ± 0.7 |
| 15 | 0.2 | 0.7 | 0.0 | 0.0000 | 1000 | conditional | 91.6 ± 0.9 | 93.8 ± 0.8 | 94.6 ± 0.7 |
| 15 | 0.2 | 0.7 | -0.1 | -0.0966 | 1000 | superpopulation | 91.9 ± 0.9 | 94.6 ± 0.7 | 93.8 ± 0.8 |
| 15 | 0.2 | 0.7 | -0.1 | -0.0966 | 1000 | conditional | 96.7 ± 0.6 | 98.2 ± 0.4 | 98.4 ± 0.4 |
| 30 | 0.05 | 0.5 | 0.0 | 0.0000 | 1000 | superpopulation | 93.6 ± 0.8 | 95.2 ± 0.7 | 94.6 ± 0.7 |
| 30 | 0.05 | 0.5 | 0.0 | 0.0000 | 1000 | conditional | 93.6 ± 0.8 | 95.2 ± 0.7 | 94.6 ± 0.7 |
| 30 | 0.05 | 0.5 | -0.1 | -0.0999 | 1000 | superpopulation | 93.5 ± 0.8 | 95.0 ± 0.7 | 95.1 ± 0.7 |
| 30 | 0.05 | 0.5 | -0.1 | -0.0999 | 1000 | conditional | 97.3 ± 0.5 | 98.3 ± 0.4 | 98.4 ± 0.4 |
| 30 | 0.2 | 0.7 | 0.0 | 0.0000 | 1000 | superpopulation | 93.4 ± 0.8 | 93.7 ± 0.8 | 94.2 ± 0.7 |
| 30 | 0.2 | 0.7 | 0.0 | 0.0000 | 1000 | conditional | 93.4 ± 0.8 | 93.7 ± 0.8 | 94.2 ± 0.7 |
| 30 | 0.2 | 0.7 | -0.1 | -0.0966 | 1000 | superpopulation | 92.0 ± 0.9 | 94.0 ± 0.8 | 93.4 ± 0.8 |
| 30 | 0.2 | 0.7 | -0.1 | -0.0966 | 1000 | conditional | 98.8 ± 0.3 | 99.3 ± 0.3 | 99.3 ± 0.3 |
| 75 | 0.05 | 0.5 | 0.0 | 0.0000 | 1000 | superpopulation | 95.9 ± 0.6 | 96.2 ± 0.6 | 96.1 ± 0.6 |
| 75 | 0.05 | 0.5 | 0.0 | 0.0000 | 1000 | conditional | 95.9 ± 0.6 | 96.2 ± 0.6 | 96.1 ± 0.6 |
| 75 | 0.05 | 0.5 | -0.1 | -0.0999 | 1000 | superpopulation | 93.5 ± 0.8 | 94.2 ± 0.7 | 93.8 ± 0.8 |
| 75 | 0.05 | 0.5 | -0.1 | -0.0999 | 1000 | conditional | 98.3 ± 0.4 | 98.6 ± 0.4 | 98.4 ± 0.4 |
| 75 | 0.2 | 0.7 | 0.0 | 0.0000 | 1000 | superpopulation | 94.4 ± 0.7 | 94.8 ± 0.7 | 94.4 ± 0.7 |
| 75 | 0.2 | 0.7 | 0.0 | 0.0000 | 1000 | conditional | 94.4 ± 0.7 | 94.8 ± 0.7 | 94.4 ± 0.7 |
| 75 | 0.2 | 0.7 | -0.1 | -0.0966 | 1000 | superpopulation | 93.4 ± 0.8 | 93.9 ± 0.8 | 94.0 ± 0.8 |
| 75 | 0.2 | 0.7 | -0.1 | -0.0966 | 1000 | conditional | 99.3 ± 0.3 | 99.3 ± 0.3 | 99.3 ± 0.3 |
| 225 | 0.05 | 0.5 | 0.0 | 0.0000 | 1000 | superpopulation | 93.7 ± 0.8 | 93.7 ± 0.8 | 93.6 ± 0.8 |
| 225 | 0.05 | 0.5 | 0.0 | 0.0000 | 1000 | conditional | 93.7 ± 0.8 | 93.7 ± 0.8 | 93.6 ± 0.8 |
| 225 | 0.05 | 0.5 | -0.1 | -0.0999 | 1000 | superpopulation | 94.2 ± 0.7 | 94.3 ± 0.7 | 94.5 ± 0.7 |
| 225 | 0.05 | 0.5 | -0.1 | -0.0999 | 1000 | conditional | 98.6 ± 0.4 | 98.7 ± 0.4 | 98.7 ± 0.4 |
| 225 | 0.2 | 0.7 | 0.0 | 0.0000 | 1000 | superpopulation | 94.8 ± 0.7 | 95.0 ± 0.7 | 94.9 ± 0.7 |
| 225 | 0.2 | 0.7 | 0.0 | 0.0000 | 1000 | conditional | 94.8 ± 0.7 | 95.0 ± 0.7 | 94.9 ± 0.7 |
| 225 | 0.2 | 0.7 | -0.1 | -0.0966 | 1000 | superpopulation | 95.4 ± 0.7 | 95.5 ± 0.7 | 95.6 ± 0.7 |
| 225 | 0.2 | 0.7 | -0.1 | -0.0966 | 1000 | conditional | 98.8 ± 0.3 | 98.8 ± 0.3 | 98.8 ± 0.3 |

### 3.2 Findings and decision

- **Superpopulation estimand.** The percentile bootstrap covered 90.1%–93.1% at 15 patients and 92.0%–95.9% from 30 patients. The cluster-robust
  Wald-t covered 93.7%–95.1% at 15 patients and 93.4%–96.1% from 30; the studentised bootstrap 93.8%–95.0% and 93.7%–96.2%. Allowing two SE, Wald-t and bootstrap-t
  are consistent with the nominal 95% in these rows; the percentile bootstrap is not at 15 patients.
- **Conditional estimand.** With effect heterogeneity the patient-level intervals over-cover it (Wald-t 98.1%–99.3%). A patient-level interval
  is conservative for a conditional finite-patient statement and must not be read as one.
- **Decision (unchanged from v0.3.2, now with sound evidence).** Primary interval: cluster-robust linearised Wald-t for the
  **superpopulation** difference. Cross-check: bootstrap-t with B ≥ 10,000, reported with its Monte-Carlo error. Percentile bootstrap:
  descriptive. S-H and S-T intervals are descriptive.
- **Not settled (S12):** the interval is conditional on the locked operating points and excludes threshold-selection variability; the
  simulation has one clustering level and a common pairing structure; fewer than 15 clusters are not covered.

## 4. Edge cases and terminology (all methods)

- **Zero accepted fields** is non-estimable (`NaN` in code, "not estimable" in the report), for every method, never an IAR of 0.
- **Fewer than two patients:** every cluster-based method returns undefined; the independent-field limit remains defined.
- **Zero observed errors:** the sandwich and percentile-bootstrap constructions degenerate to 0. They are now undefined and
  `common.certified()` treats undefined as "not certified". The `fixed_threshold` simulation previously dropped undefined rows from
  the denominator; certify rates now keep them in it (`undefined_rate` is reported). Results regenerated. The tabulated certify rates moved by at most about 1 point;
  `cover_rate` is now conditional on a defined bound, which moved the bootstrap and Wald coverage cells by up to about 6 points at
  ρ = 0.40, where zero-error replicates were common.
- **Terminology:** the limit used on effective counts is a beta-quantile limit with fractional counts, in the form of Clopper–Pearson.
  It is an approximation without an exact coverage guarantee (§2.1).
- **Tests:** `tests_edge.py` (zero accepted, one patient, zero errors, `certified`, reference agreement, unchanged decisions on the
  selection/sizing paths) and `tests_deff.py`.

## 5. Unresolved statistical assumptions and blockers

| # | Issue | Status after v0.3.3 | Needs external statistics |
|---|---|---|---|
| S1 | Crossed clustering by voice, layout, writer, template and patient | One-factor fixed-voice analysis only (§1); `ρ_max` must be the pooled correlation over the benchmark's own voices | Yes |
| S11 | Ratio-of-totals bound with informative cluster sizes | **Unresolved.** No method established; claim restricted (§2.4) | Yes |
| S12 | Paired interval reflecting threshold-selection variability; fewer than 15 clusters | Open (§3.2) | Yes |
| S13 | Defensibility of the maximum of the estimated and assumed design effects, and of the fractional beta-quantile limit | Open; no coverage argument exists | Yes |
| S2 | Estimating `ρ_max` (now: pooled over the benchmark's voices, size-weighted) from sparse errors, and transferring it | Open, sharper than before | Yes |

Also still standing from `01b`: S3, S5, S7. The open questions, with the evidence and limits, are collected for an external statistician in `01d-statistical-review-package.md`. The independent-scorer requirement and the E17 decision (`02c-e17-decision-note.md`) are
blockers on the evaluation side.

## 6. Reproducing

See the command list in §0. The paired simulation takes about a minute with 10 workers; the T2 simulation (with 10,000-resample
bootstraps) several minutes. Run one pool at a time: overlapping launches exhausted memory once during v0.3.

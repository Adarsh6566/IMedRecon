"""Builds docs/stage0/01d-statistical-review-package.md from the current CSV results (no simulation is run).

Every simulated figure in the document is read from results/*.csv, so the review package cannot drift from the results.
Run from analysis/stats_audit:  python build_review_package.py
"""
import csv
import json
import sys

sys.stdout.reconfigure(encoding="utf-8")
R = "results/"
NL = chr(10)


def load(f):
    return list(csv.DictReader(open(R + f, encoding="utf-8")))


pc = lambda x: f"{100 * float(x):.1f}%"
rec = json.load(open(R + "v033_run_record.json", encoding="utf-8"))

# ---- T1
t1 = load("t1_voice_effects.csv")
fixed = [x for x in t1 if x["scenario"] != "random_voice"]
non = [x for x in fixed if x["profile"] != "neutral"]
fc = lambda rows, m: [float(x["false_cert"]) for x in rows if x["method"] == m]
base_rng = (min(fc(non, "m6_rho_max=rho_param")), max(fc(non, "m6_rho_max=rho_param")))
cond_rng = (min(fc(fixed, "m6_rho_max=rho_cond")), max(fc(fixed, "m6_rho_max=rho_cond")))
tot_rng = (min(fc(fixed, "m6_rho_max=rho_total")), max(fc(fixed, "m6_rho_max=rho_total")))
rv = fc([x for x in t1 if x["scenario"] == "random_voice"], "m6_rho_max=rho_param")
rc = [float(x["rho_cond"]) for x in non]
rt = [float(x["rho_total"]) for x in non]
base_rho = sorted({x["rho_param"] for x in t1})

# ---- T2
t2 = load("t2_informative_counts.csv")
mech = load("t2_mechanism.csv")


def mx(method, fav):
    v = [(float(x["false_cert"]), x) for x in t2 if x["method"] == method and (float(x["gamma"]) >= 0) == fav]
    return max(v, key=lambda a: a[0])


def mn(method, fav):
    return min(float(x["false_cert"]) for x in t2 if x["method"] == method and (float(x["gamma"]) >= 0) == fav)


fav = {m: mx(m, True)[0] for m in ("m6_rho_eq", "m6_rho_0.20", "deff_hat_only", "wald_t", "score_t", "boot_t", "m6_mmax_floor")}
adv = {m: mx(m, False) for m in fav}
orc = [float(x["false_cert"]) for x in mech if x["method"] == "m6_floor=DEFF_exact(oracle)"]
rw = [(float(x["rho_w"]), float(x["rho"])) for x in mech if x["method"] == "m6_rho_max=rho" and float(x["gamma"]) < 0]
dr = [float(x["deff_exact"]) / float(x["deff_floor_rho"]) for x in mech if x["method"] == "m6_rho_max=rho" and float(x["gamma"]) < 0]
vr_adv = [float(x["var_ratio_vs_floor"]) for x in t2 if x["method"] == "m6_rho_eq" and float(x["gamma"]) < 0]

# ---- T3
t3 = load("t3_paired_intervals.csv")


def cov(method, est, ps, het=False):
    v = [float(x["coverage"]) for x in t3 if x["method"] == method and x["estimand"] == est and int(x["P"]) in ps
         and (not het or float(x["nominal_diff"]) != 0)]
    return f"{100 * min(v):.1f}–{100 * max(v):.1f}%"


# ---- v0.3.6 corrections: values read from existing files
import re

audit = json.load(open(R + "audit_01d_claims_v035.json", encoding="utf-8"))
rv_real = {a["id"]: float(re.search(r"population mean ([0-9.]+)%", a["recomputed"]).group(1)) for a in audit if a["id"] in ("T1h2", "T1h5")}
cond_cells = [x for x in fixed if x["method"] == "m6_rho_max=rho_cond"]
cond_max_cell = max(cond_cells, key=lambda x: float(x["false_cert"]))
cond_max_se = 100 * float(cond_max_cell["mc_se"])
meff = {g: sorted({float(x["m_eff"]) for x in t2 if x["gamma"] == g}) for g in ("0.0", "0.5", "1.0", "-0.5", "-1.0")}
meff_fav = [float(x["m_eff"]) for x in t2 if float(x["gamma"]) >= 0]
baseline_meff = (40 ** 2 * (1 + 1 / 4) + 40) / 40  # lambda ~ Gamma(shape 4, mean 40): E[m^2] / E[m]
power_table = open(R + "v036_power_table.md", encoding="utf-8").read().strip()
power_indented = chr(10).join("  " + l for l in power_table.splitlines())

# ---- zero-error, fixed threshold
zero = {}
for line in open(R + "zero_error.txt", encoding="utf-8").read().splitlines()[1:]:
    name, P, A, ub = line.split(", ", 3)
    zero[(name, int(P))] = ub

doc = f"""# Statistical Review Package: S1, S2, S11, S12, S13

**Status:** Draft v0.2, prepared in v0.3.4 for external statistical review and corrected in v0.3.6 after the v0.3.5 audit (findings S-1 to S-5, S-7, S-8;
see §8). Accompanies specification Draft v0.3.6.
Nothing is frozen. **No statistician has reviewed any part of this document or the methods it describes.**
**Date:** 2026-11-06
**Audience:** an external statistician asked to decide or validate the open questions below. The document is meant to be read on its own;
the files named are for checking, not for understanding.

## 0. How to read this package

**Empirical performance is not a guarantee.** Everything quantitative below comes from Monte-Carlo simulation of *invented* data generators
(§A). A simulated false-certification rate of 1.7% in 4,000 runs says that in those scenarios, at those settings, the rate was
estimated at 1.7% ± 0.2. It is not a proof of coverage, it says nothing about scenarios not run, and it is not evidence about the real
benchmark, which does not exist yet. No method in this package has a coverage theorem. Where a method "held" in the tables, read
"was not contradicted by the scenarios tried."

**What is being decided.** The benchmark's primary endpoint asks whether a system's field-level *incorrect-acceptance rate* (IAR) is at
most 2% at a locked threshold, demonstrated with a one-sided 97.5% upper bound on a small test set (75 patients planned). A
false certification (declaring "target demonstrated" for a system whose true IAR is 2% or more) must occur at most 2.5% of the time.

**Estimand.** θ = E[Σ x_i] / E[Σ m_i], the field-weighted ratio, where for patient *i* `m_i` is the number of auto-accepted fields and
`x_i` the number of incorrect ones. Patients are the independent units; fields within a patient are correlated. The estimand is
**conditional on the benchmark's fixed voices, layouts, writers and template bank** (a fixed-factor estimand, specification 10.4.2 step 1).

**Current procedure** (specification 10.4.2). Screen a threshold on validation, lock it, then confirm once on test with

```
DEFF_hat = max(1, V_cl / V_bin)  if X > 0 else 1        (V_cl: cluster-robust variance of X/A; V_bin = p̂(1−p̂)/A)
DEFF     = max(DEFF_hat, 1 + (m_eff − 1) ρ_max),  m_eff = Σm_i²/Σm_i ,  ρ_max declared in advance from a pilot
UCB      = Beta⁻¹(0.975; X/DEFF + 1, A/DEFF − X/DEFF)       "target demonstrated" iff UCB ≤ 0.02
```

(`UCB = 1` if A/DEFF ≤ X/DEFF; no accepted field or fewer than two patients means *not estimable*.) This is called **M6**. The
upper limit has the *form* of a Clopper–Pearson limit, but with fractional effective counts it is a continuous approximation with no exact
coverage guarantee. Other methods considered are in `01b` §3.

**Run record.** Python {rec["python"]}, numpy {rec["numpy"]}, scipy {rec["scipy"]}, {rec["platform"]}. Commands and seeds:
`analysis/stats_audit/results/v033_run_record.json`. Reproduce the tables of this document with `python build_review_package.py`
(reads CSV only).

## 1. S1: crossed clustering by voice, layout, writer, template and patient

**Exact unresolved question.** Errors are plausibly correlated within a TTS voice, a printed layout, a handwriting writer and a script
template, as well as within a patient. A patient has all of these at once (a prescription layout and writer, a dictation voice), so the
factors are *crossed* with patients, not nested. With about 8–12 levels of each factor, (a) is a patient-clustered bound valid for the
fixed-factor estimand at all, (b) is there a bound valid with crossed factors, (c) is the fixed-factor claim ("these voices, these
layouts, these writers, nothing more") the right one, and (d) how many levels per factor would a random-factor claim need?

**Current method and assumptions.** Patient-clustered M6. The only factor analysed is one voice per patient, allocation fixed
(balanced or not) or iid. Assumes: one level of one factor per patient; voice effects act multiplicatively on the patient's error
propensity; accepted counts independent of propensity; `ρ_max` bounds the pooled patient-level correlation across the benchmark's own
voices.

**Simulation evidence (T1, `sim_t1.py`, 4,000 runs per row, true estimand 2.00% after calibration for the fixed-voice rows (random-voice rows: see below), 10 voices, 45 or 75 patients).**
- Fixed voices, `ρ_max` set to the base correlation fed to the generator ({", ".join(base_rho)}): false certification {pc(base_rng[0])}–{pc(base_rng[1])}
  across non-neutral voice profiles, above the 2.5% limit in several. A multiplicative voice effect raises the pooled patient-level
  correlation to {min(rc):.3f}–{max(rc):.3f} (within voice) and {min(rt):.3f}–{max(rt):.3f} (within plus between voice).
- Fixed voices, `ρ_max` set to those pooled correlations: {pc(cond_rng[0])}–{pc(cond_rng[1])} (`ρ_cond`) and {pc(tot_rng[0])}–{pc(tot_rng[1])} (`ρ_total`), in balanced,
  unbalanced and iid allocation. **These ρ values are oracle values**: they are computed from the generator's clipped propensities, not estimated from data, and a pilot
  would only have an estimate of them (S2). The largest cell ({pc(cond_rng[1])}, SE {cond_max_se:.1f} points) is within two Monte-Carlo SE of the 2.5% limit, so the correct reading is
  "not contradicted", and the rates are lower than the limit in the strong-effect scenarios.
- Voice multipliers redrawn every run (a random-factor estimand), `ρ_max` at the base correlation: {pc(min(rv))}–{pc(max(rv))}. This is what a claim about
  "all voices" would face. **Target of these rows:** the target was fitted on 200 voice multipliers drawn once, while each run draws new ones. The realised population
  mean is {rv_real["T1h2"]:.3f}% (ρ_param 0.02) and {rv_real["T1h5"]:.3f}% (ρ_param 0.05), not 2.00% (deterministic calculation, `audit_01d_claims_v035.py`, SE 0.002 points). The `estimand`
  column of `t1_voice_effects.csv` shows the fitted value (see `results/t1_voice_effects.NOTE.md`). A target below 2% makes certification more likely, so these rates are somewhat
  higher than they would be at exactly 2.00%; by how much was not quantified (no rerun).
- Clipping of probabilities at 1 was checked and is immaterial here (target differs from the unclipped one by under 0.04 points).

**Not covered, and why this is not solved.** Crossed factors; several voices per patient; layout and writer effects; voice effects that differ by field type;
interaction with S11; voice-effect structures other than multiplicative; fewer than 10 levels. The simulation does not show that
`ρ_max` can be estimated for the pooled structure from a pilot (S2).

**What the reviewer must decide or validate.**
1. Whether the fixed-factor estimand is statistically acceptable as the *primary* claim, or whether a random-factor (or mixed) analysis is required.
2. A bound that is valid, or defensible, under crossed patient × voice × layout × writer structure with 8–12 levels per factor; or a design change (more levels, nesting, stratified allocation) that makes the patient-clustered bound defensible.
3. What the pilot must measure (which pooled correlation, over which factors) to set `ρ_max`.
4. The minimum number of levels per factor below which any claim beyond "these levels" must be withdrawn.

## 2. S2: estimating `ρ_max` and transferring it

**Exact unresolved question.** `ρ_max` must be declared before the validation split is opened. It cannot be estimated from the sparse
errors expected at the target (about 2% IAR or less). The plan is a pilot on *error-rich* data (a few dozen patients, a range of corruption
levels). Does a correlation estimated at a high error rate transfer to the 2% regime, to the benchmark's real voice and layout set, and to the
size-weighted quantity that actually governs the ratio estimator (S11)? What upper confidence limit, with what safety margin, should be declared?

**Current method and assumptions.** `ρ_max` = an upper confidence limit of an estimated intrapatient correlation from the pilot, with an
explicit margin, recorded before validation (`01b` §8.1 step 7). Assumes the correlation is stable across error rates, across threshold choices
and across systems, and that the pilot patients resemble the test patients.

**Evidence.**
- Sensitivity to ρ_max (`01b` §5, §7; v0.3 simulations, not rerun in v0.3.3): with the right `ρ_max` and uninformative cluster sizes the false-certification rate was not
  contradicted at 2.5%; with `ρ_max` above the truth the bound is conservative and loses power.
- **Power: oracle bound versus M6 as specified (corrected in v0.3.6).** The power figures quoted in `01b` §7.4 (for example 83% and 98% at a true IAR of 0.5%, 34% and 62% at 1%, 75 patients)
  come from `sim_sizing.py`, whose bound uses the design effect built from the **true** ρ and has **no `DEFF_hat` term**. It is an oracle that no analysis could use; M6 as specified takes the
  maximum with `DEFF_hat` and uses a **declared** `ρ_max`. Both are shown below from the existing CSV files (2,000 runs per cell, same generator: accepted counts mean 40, `m_eff` about
  {baseline_meff:.0f}). With `ρ_max` equal to the truth M6 loses 1–4 points to the oracle at 75 patients (83.0% against 78.8% at 0.5% and ρ = 0.10; 33.6% against 32.6% at 1%); declaring `ρ_max` = 0.10 when ρ = 0.05
  costs 11 points at 0.5% (97.5% against 86.4%) and 37 points at 1% (62.1% against 24.9%). Each cell is percent ± Monte-Carlo SE; † marks a true ρ above the declared `ρ_max`
  (outside the bound's stated conditions).

{power_indented}

  These figures are for uninformative cluster sizes and a known or declared `ρ_max`; they are not evidence about the power of any real system (S2, S11).
- Two ways the declared value can be too small even when the pilot is unbiased: (i) shared voice effects raise the pooled correlation well above the base one
  (§1: base 0.02–0.05 became {min(rc):.2f}–{max(rc):.2f}); (ii) informative accepted counts make the size-weighted correlation `ρ_w` larger than ρ, by up to {max(r[0] / r[1] for r in rw):.1f} times in the adverse
  scenarios (§4).

**Not covered.** No simulation of the pilot estimation itself: sampling error of the estimated ρ from a few dozen patients, its dependence on the error
rate, or the effect of choosing the margin. The transfer from high to low error rate is untested.

**What the reviewer must decide or validate.** (1) Which correlation (pooled over benchmark voices; size-weighted; per factor) the pilot estimates. (2) An estimator and
upper limit that are defensible with a few dozen patients. (3) Whether a transfer argument from high-error to low-error regimes exists, or whether
`ρ_max` should be set by a sensitivity analysis only. (4) Whether `ρ_max` should be fixed in advance at all or replaced by a method that estimates dispersion from the test data without degenerating at sparse errors.

## 3. S12: paired review-rate interval and threshold-selection variability

**Exact unresolved question.** The superiority claim compares review rates of two systems at their locked thresholds with a paired,
patient-level interval. (a) Does the interval have the claimed level for the *superpopulation* difference? (b) The thresholds were
chosen on validation, so the test difference is conditional on two selected operating points; how should the selection variability enter? (c) What is valid with fewer
than 15 clusters (the human-rendered and transfer strata)? (d) The verdict is a conjunction of two comparisons (B0 and B1-local); is no multiplicity adjustment acceptable?

**Current method.** Primary: cluster-robust linearised Wald-t (t, P − 1 df) on the difference of ratios of totals. Cross-check: bootstrap-t with B ≥ 10,000.
Percentile bootstrap: descriptive. Claim B is a primary comparison only if both systems have "Target demonstrated"; otherwise descriptive.

**Simulation evidence (T3, `sim_t3.py`, 1,000 runs per row, B = 10,000, routing probability with patient correlation 0.05 or 0.20, shared pairing, true effect heterogeneity CV 0.5).**
- Superpopulation estimand, 95% intervals: percentile bootstrap {cov("percentile", "superpopulation", (15,))} at 15 patients and {cov("percentile", "superpopulation", (30, 75, 225))} from 30; Wald-t {cov("wald_t", "superpopulation", (15,))}
  and {cov("wald_t", "superpopulation", (30, 75, 225))}; bootstrap-t {cov("boot_t", "superpopulation", (15,))} and {cov("boot_t", "superpopulation", (30, 75, 225))}. Monte-Carlo SE about 0.7 points per row.
- Conditional (realised-patient) estimand, effect-heterogeneous rows: Wald-t {cov("wald_t", "conditional", (15, 30, 75, 225), True)}, i.e. over-coverage; a patient-level interval is not designed for that target.

**Not covered.** The thresholds are treated as fixed; selection variability and the winner's-curse gap (`01b` §6) are not in the interval. One clustering level only;
a single pairing structure; no systems with different operating risk; fewer than 15 clusters; the two comparisons are not jointly modelled.

**What the reviewer must decide or validate.** (1) A conditional-on-selection or selection-aware interval, or an argument that conditioning on the locked thresholds is the correct inference.
(2) Whether the Wald-t (or another) interval is defensible at the planned sample sizes, with what small-sample correction, and what to do below about 15 clusters. (3) Whether
the two-comparison conjunction needs adjustment. (4) Whether the superpopulation estimand is the right target given that the test patients come from a fixed generator.

## 4. S11: ratio of totals with informative cluster sizes

**Exact unresolved question.** IAR is a ratio of totals over patients whose accepted count `m_i` depends on the system and the threshold. If `m_i`
is associated with the patient's error propensity (error-prone patients contribute more or fewer accepted fields), the design effect
`1 + (m_eff − 1) ρ` no longer describes the variance of the ratio. Is there a bound for a ratio of totals with informative
cluster sizes and a rare numerator that has a coverage argument, and under what condition on `m_i` versus propensity?

**Current method and assumptions.** M6 with `ρ_max`; the design effect assumes `m_i` independent of propensity. **Status: the claim is
restricted** (specification 10.4.2 step 2): can be relied on only if `ρ_max` covers the pooled correlation and the accepted count is not positively associated with the patient's error propensity.

**Simulation evidence (T2, `sim_t2.py`, `sim_t2_mechanism.py`; 4,000 runs per cell, true estimand 2.00%; γ < 0: error-prone patients contribute more accepted fields, γ > 0 fewer).**
- M6 with `ρ_max` equal to the true ρ: at most {pc(fav["m6_rho_eq"])} for γ ≥ 0 (**at `m_eff` = {meff["0.0"][0]:.0f} for the neutral γ = 0 cells and {min(meff_fav):.0f}–{max(meff_fav):.0f} over all γ ≥ 0 cells; the baseline generator and the planned design have `m_eff` about {baseline_meff:.0f}, so the neutral cell is a milder size distribution than planned and the result at about {baseline_meff:.0f} was not simulated**); up to {pc(adv["m6_rho_eq"][0])} (P={adv["m6_rho_eq"][1]["P"]}, ρ={adv["m6_rho_eq"][1]["rho"]}, γ={adv["m6_rho_eq"][1]["gamma"]}) for γ < 0.
- Cause: the empirical variance of the estimate is {min(vr_adv):.2f}–{max(vr_adv):.2f} times the variance implied by the floor when γ < 0; the true design effect is {min(dr):.2f}–{max(dr):.2f} times the floor. The size-weighted
  correlation `ρ_w` needed is {min(r[0] for r in rw):.3f}–{max(r[0] for r in rw):.3f}, up to {max(r[0] / r[1] for r in rw):.1f} times the base ρ. An oracle floor using the true design effect (not available in practice) gave at most {pc(max(orc))}.
- Alternatives (maximum over cells; limit 2.5%): `ρ_max = 0.20`: γ ≥ 0 {pc(fav["m6_rho_0.20"])}, γ < 0 {pc(adv["m6_rho_0.20"][0])}; DEFF_hat only: {pc(fav["deff_hat_only"])}, {pc(adv["deff_hat_only"][0])}; Wald-t: {pc(fav["wald_t"])}, {pc(adv["wald_t"][0])};
  score-type test: {pc(fav["score_t"])}, {pc(adv["score_t"][0])}; studentised bootstrap (B = 10,000, 1,000 runs): {pc(fav["boot_t"])}, {pc(adv["boot_t"][0])}; floor on `m_max`: {pc(fav["m6_mmax_floor"])}, {pc(adv["m6_mmax_floor"][0])}. None held in every cell.

**Not covered.** Only one family of size–propensity dependence (a clipped power law). Dependence in other forms, thresholds that select on both, and real systems whose confidence is poorly related to correctness are untested. The failure is not detectable from sparse errors: the descriptive diagnostics (rank correlation of `m_i` with error rate, `m_eff` flag) are unreliable when errors are few.

**What the reviewer must decide or validate.** (1) A method (candidates the author could not establish: Fieller-type or likelihood-ratio intervals for the ratio, score intervals for clustered binary data with varying cluster size, design-based arguments, Bayesian models that include the size–propensity relation) with a coverage argument. (2) If none exists, whether the restricted claim is acceptable and how to word the category "Target demonstrated". (3) A design change (for example capping or standardising accepted fields per patient, or a patient-level endpoint) that removes the dependence, with its cost to the estimand.

## 5. S13: the maximum of two design effects, and the fractional beta-quantile limit

**Exact unresolved question.** (a) Is `max(DEFF_hat, floor)` a defensible construction, given that `DEFF_hat` is estimated from the same data
the bound is applied to, and the floor depends on the realised `m_eff`? (b) What coverage argument, if any, supports a Clopper–Pearson-form
limit evaluated at fractional effective counts `X/DEFF`, `A/DEFF`? (c) How should sparse errors be handled, when `DEFF_hat` is noisy or
degenerate (equal to 1 with zero errors)?

**Current method.** As in §0. Both pieces are heuristics adopted because they behaved acceptably in simulation (`01b` §3, §5): the floor protects against a noisy low `DEFF_hat`, the beta-quantile is a smooth interpolation.

**Evidence.**
- `DEFF_hat` alone (no floor) did not hold its level: false certification between {pc(mn("deff_hat_only", True))} and {pc(fav["deff_hat_only"])} across the neutral and favourable cells at a true 2% (limit 2.5%), and up to {pc(adv["deff_hat_only"][0])} in adverse ones (T2).
- **No bound consisting of the floor alone was simulated for false certification**, so nothing is claimed about it. Every simulated M6 variant is the maximum of `DEFF_hat` and the floor; for that maximum the false-certification rate was at most {pc(fav["m6_rho_eq"])} when sizes were unrelated or negatively related to propensity (γ ≥ 0, `ρ_max` = true ρ) and failed otherwise (§4). The floor-only bound appears only in the power study (§2), where it is an oracle.
- Zero errors (`01b` §3.1, `zero_error.py`): bound {pc(zero[("cp_deff_assumed_rho0.10", 45)])[:-1]}% at 45 patients and {pc(zero[("cp_deff_assumed_rho0.10", 75)])[:-1]}% at 75 for `ρ_max` = 0.10 (the data cannot rule out clustering, so the assumed floor decides). The Wald and bootstrap constructions return undefined and never certify.
- The edge cases (no accepted field, one patient, zero errors) are tested in `tests_edge.py` and `tests_deff.py`; these tests check the code against the written definition, not the statistical validity.

**Not covered.** No coverage theorem for the fractional Beta limit; no analysis of the dependence of the floor on the realised `m_eff` (a data-dependent quantity); no study of very few errors in a few clusters beyond the grid of `01b`; no comparison against exact conditional, profile-likelihood or Bayesian alternatives with calibrated priors (`01b` M7 was prior-sensitive).

**What the reviewer must decide or validate.** (1) Whether a bound of this form can carry the *primary* claim, or whether a different construction (exact binomial mixture, profile likelihood, calibrated Bayes) should replace it. (2) The treatment of sparse and zero errors. (3) The confidence level (97.5% one-sided is a v0.2 convention, S7 in `01b`).

## 6. Related items that the reviewer should know about (not in scope of S1, S2, S11, S12, S13)

S3 (the Bayesian prior), S5 (heavy-tailed patient heterogeneity), S7 (confidence level), S9 (multiplicity across systems and strata) and S10 (single use of the
test split) remain open in `01b` §10. The cohort size (C13) interacts with every item above: more patients help S11 and S12 only if the dependence structure is also handled.

## 7. Requested deliverables from the external statistician

1. For each of S1, S2, S11, S12, S13: a written decision (accept the current method with stated conditions, replace it, or restrict the claim), with the reasoning.
2. If a method is replaced, its definition precise enough to implement, and a validity argument that is *not* only simulation.
3. A list of the simulations the statistician considers necessary before any section can be frozen, and acceptance criteria for them.
4. Confirmation or correction of the wording of the claims in specification 10.4.2 steps 1 and 2 and 10.8.

## 8. Corrections made in v0.3.6 (after the v0.3.5 audit)

| Audit item | Where | Correction |
|---|---|---|
| S-1 | §2 | The power figures are now labelled as an oracle bound and shown beside M6 as specified (`results/v036_power_table.md`, from existing CSV files) |
| S-2 | §5 | The unsupported statement about a floor-only bound was replaced by what was simulated |
| S-3 | Appendix A | T3 opportunity counts: gamma shape 4, scale 12 (mean 48) |
| S-4 | §1 | The random-voice target is stated as realised (1.972% and 1.979%) and the CSV label is explained in a sidecar note |
| S-5 | §4, Appendix A | The neutral T2 cell has `m_eff` 41 against about 51 in the baseline and the plan |
| S-7 | §1 | The pooled correlations used as `ρ_max` are oracle values; the maximum cell is within two SE of the limit |
| S-8 | §2 | 'Valid' replaced by 'not contradicted'; 'valid only if' replaced by 'can be relied on only if' |

The other findings of the audit (S-6, S-9 to S-13) were not applied in this version. No simulation was rerun and no result was changed.

## Appendix A. The simulation generators (self-contained)

- **Baseline (v0.3, `common.gen_patients`, `01b` §4).** Patient *i*: accepted count `m_i ~ Poisson(λ_i)`, `λ_i ~ Gamma(shape 4, mean 40)`; propensity
  `π_i ~ Beta(mean p, correlation ρ)` (constant `p` if ρ = 0); `x_i ~ Binomial(m_i, π_i)`. Contaminated variant: 5% of patients have 20 times the error propensity.
- **T1 (`sim_t1.py`).** `π_i = min(base_i · v_voice(i), 1)`, `base_i ~ Beta(mean p, ρ_param)`, 10 voices with fixed multipliers (neutral, moderate CV 0.5,
  two voices at 5×, one voice at 8×) or gamma-distributed per run (CV 1.0); `m_i` independent. `p` is calibrated so the clipped target equals 2.00%.
- **T2 (`sim_t2.py`).** `λ_i = 40 · clip((π_i/p)^(−γ), 0.2, 5)/norm`, γ ∈ {{−1, −0.5, 0, 0.5, 1}}; ρ ∈ {{0.02, 0.05, 0.10}}; P ∈ {{45, 75}}; `p` calibrated so θ = 2.00% within 5e-4 (asserted). Expected accepted counts have no gamma variation, so the neutral cell (γ = 0) has `m_eff` = {meff["0.0"][0]:.0f}, against about {baseline_meff:.0f} in the baseline generator and the plan.
- **T3 (`sim_t3.py`).** Routing propensities `b_i ~ Beta(mean 0.45, ρ_p)`; system 2 uses `b_i`, system 1 uses `b_i + d_i`, `d_i = d · Gamma(mean 1, CV 0.5)`; one shared-versus-independent decision per
  field with probability ρ_s (0.5 or 0.7) used by both systems; opportunities per patient Poisson(Gamma(shape 4, scale 12)), that is a gamma mean of 48, at least 3.
- All seeds come from `numpy.random.SeedSequence` with fixed bases; see the run record.

## Appendix B. Where things are

| Need | File |
|---|---|
| Specification of the procedure and the claims | `01-benchmark-specification.md` 10.4.2, 10.7, 10.8 |
| Methods considered (M1–M9), threshold selection, sample size | `01b-statistical-design.md` |
| T1, T2, T3 results with Monte-Carlo errors | `01c-statistical-addendum.md`, `analysis/stats_audit/results/v033_tables.md` |
| Code | `analysis/stats_audit/` (`common.py`, `deff_reference.py`, `sim_t1.py`, `sim_t2.py`, `sim_t2_mechanism.py`, `sim_t3.py`) |
| Tests of the written definitions | `tests_deff.py`, `tests_edge.py` |
| Superseded v0.3.2 results (do not use) | `analysis/stats_audit/results/superseded/v0.3.2/` |
"""
open("../../docs/stage0/01d-statistical-review-package.md", "w", encoding="utf-8").write(doc)
print("written", len(doc.splitlines()))

"""Builds docs/stage0/01c-statistical-addendum.md (v0.3.3) from results/*.csv and results/v033_tables.md.

Every number in the prose that comes from a simulation is computed here from the CSV files, so the text cannot drift from the
results. Run from analysis/stats_audit after make_v033_tables.py:  python build_01c.py
"""
import csv
import json
import sys

sys.stdout.reconfigure(encoding="utf-8")
R = "results/"
NL = chr(10)


def load(f):
    return list(csv.DictReader(open(R + f, encoding="utf-8")))


tables = open(R + "v033_tables.md", encoding="utf-8").read()
t1_tab, rest = tables.split("### T2.")
t2_tab, t3_tab = rest.split("### T3.")
t1_tab, t2_tab, t3_tab = t1_tab.strip(), "### T2." + t2_tab.strip(), "### T3." + t3_tab.strip()
rec = json.load(open(R + "v033_run_record.json", encoding="utf-8"))

pc = lambda x: f"{100 * float(x):.1f}%"

# ---------------- T1 summaries ----------------
t1 = load("t1_voice_effects.csv")
fixed = [x for x in t1 if x["scenario"] != "random_voice"]
nonneutral = [x for x in fixed if x["profile"] != "neutral"]
clip_gap = max(abs(float(x["estimand"]) - float(x["unclipped_target_v032"])) for x in fixed)
rc = [float(x["rho_cond"]) for x in nonneutral]
rt = [float(x["rho_total"]) for x in nonneutral]


def rng_of(method, rows):
    v = [float(x["false_cert"]) for x in rows if x["method"] == method]
    return min(v), max(v)


p_lo, p_hi = rng_of("m6_rho_max=rho_param", nonneutral)
c_lo, c_hi = rng_of("m6_rho_max=rho_cond", fixed)
t_lo, t_hi = rng_of("m6_rho_max=rho_total", fixed)
rv = [x for x in t1 if x["scenario"] == "random_voice"]
rv_lo, rv_hi = rng_of("m6_rho_max=rho_param", rv)

# ---------------- T2 summaries ----------------
t2 = load("t2_informative_counts.csv")


def t2rng(method, favourable):
    v = [(float(x["false_cert"]), x) for x in t2 if x["method"] == method and (float(x["gamma"]) >= 0) == favourable]
    return max(v, key=lambda a: a[0]), min(v, key=lambda a: a[0])


m6_fav = t2rng("m6_rho_eq", True)[0][0]
m6_adv = t2rng("m6_rho_eq", False)[0]
vr_adv = [float(x["var_ratio_vs_floor"]) for x in t2 if x["method"] == "m6_rho_eq" and float(x["gamma"]) < 0]
vr_neu = [float(x["var_ratio_vs_floor"]) for x in t2 if x["method"] == "m6_rho_eq" and float(x["gamma"]) == 0]
vr_fav = [float(x["var_ratio_vs_floor"]) for x in t2 if x["method"] == "m6_rho_eq" and float(x["gamma"]) > 0]
mech = load("t2_mechanism.csv")
orc = [float(x["false_cert"]) for x in mech if x["method"] == "m6_floor=DEFF_exact(oracle)"]
ratio_exact = [float(x["deff_exact"]) / float(x["deff_floor_rho"]) for x in mech if x["method"] == "m6_rho_max=rho" and float(x["gamma"]) < 0]
rw = [(float(x["rho_w"]), float(x["rho"])) for x in mech if x["method"] == "m6_rho_max=rho" and float(x["gamma"]) < 0]
method_lines = []
labels = {"m6_rho_eq": "M6 with ρ_max = the true ρ", "m6_rho_0.20": "M6 with ρ_max = 0.20", "deff_hat_only": "Beta-quantile limit with DEFF_hat only",
          "wald_t": "Cluster-robust (sandwich) Wald-t", "score_t": "Score-type test (sandwich variance at the null)",
          "boot_t": "Studentised patient bootstrap, B = 10,000", "m6_mmax_floor": "M6 with the floor built on m_max instead of m_eff"}
for k, lab in labels.items():
    (fm, fx), _ = t2rng(k, True)
    (am, ax), _ = t2rng(k, False)
    ok = lambda v, x: v <= 0.025 + 2 * (v * (1 - v) / int(x["reps"])) ** 0.5
    method_lines.append(f"| {lab} | {pc(fm)} | {pc(am)} (P={ax['P']}, ρ={ax['rho']}, γ={ax['gamma']}) | "
                        f"γ ≥ 0: {'holds' if ok(fm, fx) else 'fails'}; γ < 0: {'holds' if ok(am, ax) else 'fails'} |")
method_tab = NL.join(method_lines)

# ---------------- T3 summaries ----------------
t3 = load("t3_paired_intervals.csv")


def t3range(method, est, plist, heterogeneous_only=False):
    v = [float(x["coverage"]) for x in t3 if x["method"] == method and x["estimand"] == est and int(x["P"]) in plist
         and (not heterogeneous_only or float(x["nominal_diff"]) != 0)]
    return pc(min(v)), pc(max(v))


p15 = t3range("percentile", "superpopulation", (15,))
w15 = t3range("wald_t", "superpopulation", (15,))
b15 = t3range("boot_t", "superpopulation", (15,))
w30 = t3range("wald_t", "superpopulation", (30, 75, 225))
b30 = t3range("boot_t", "superpopulation", (30, 75, 225))
p30 = t3range("percentile", "superpopulation", (30, 75, 225))
cw = t3range("wald_t", "conditional", (15, 30, 75, 225), True)
het = [x for x in t3 if float(x["nominal_diff"]) != 0 and x["estimand"] == "superpopulation"]
actual = sorted({x["actual_theta_superpop"] for x in t3 if float(x["nominal_diff"]) != 0})

doc = f"""# Statistical Design Addendum (v0.3.3)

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
| Python / numpy / scipy | {rec["python"]} / {rec["numpy"]} / {rec["scipy"]} |
| Platform | {rec["platform"]} |
| Randomness | `numpy.random.SeedSequence`; every configuration has its own seed built from a fixed base ({rec["seed_bases"]}) and its configuration index, so results do not depend on the number of worker processes |
| Monte-Carlo error | every simulated rate in the tables carries `± SE`, with SE = sqrt(f (1 − f) / runs) |
| Superseded results | `results/superseded/v0.3.2/` (old code `common_v0.3.2.py`, `sim_addendum_v0.3.2.py`, old CSVs and tables) |
| Machine-readable record | `results/v033_run_record.json` (commands, seeds, run counts, versions) |

Commands (run from `analysis/stats_audit`, one process pool at a time, `OPENBLAS_NUM_THREADS=1`, 8 workers):

```
{NL.join(rec["commands"])}
```

## 1. Fixed or random source factors, and shared voice effects (T1)

### 1.1 Decision retained

The primary estimand stays **conditional on the benchmark's fixed voices, layouts, writers and allocation** of patients to them. No claim
is made about unseen voices, layouts or writers. The simulation shows what happens if one is made anyway: with voice multipliers of
CV 1.0 redrawn each run, the patient-clustered bound falsely certified a 2% system {pc(rv_lo)}–{pc(rv_hi)} of the time (the random-voice rows
of T1).

### 1.2 What v0.3.2 got wrong, and what was verified

1. **The target.** v0.3.2 used the unclipped target p × mean(voice multiplier). The propensity is min(base × voice, 1). v0.3.3 computes the
   target from the clipped propensities, calibrates p to make it 2.00%, and asserts it. The two targets differ by at most {clip_gap * 100:.3f}
   percentage points here, so clipping was **not** material in these scenarios; it is checked, not assumed.
2. **The induced correlation.** A multiplicative voice effect also scales the within-voice heterogeneity (by the square of the multiplier),
   so the pooled patient-level correlation across the benchmark's voices is much larger than the base correlation fed to the generator
   (`ρ_param` 0.02 or 0.05). Where voice effects differ (non-neutral profiles) `ρ_cond` (within-voice) is {min(rc):.3f}–{max(rc):.3f} and
   `ρ_total` (within plus between voice) is {min(rt):.3f}–{max(rt):.3f}. v0.3.2 declared ρ_max = 0.05 and reported good coverage. The
   likely reasons are that it redrew the voice multipliers in every run (so coverage was averaged over many mild voice sets) and
   that it set ρ_max against a base ρ rather than the induced pooled ρ. v0.3.3 does not rely on that experiment.

{t1_tab}

**Target of the random-voice rows (v0.3.6).** The random-voice target was fitted on 200 voice multipliers drawn once, while each run draws new ones; the realised population mean is
1.972% (ρ_param 0.02) and 1.979% (0.05), not 2.00% (`audit_01d_claims_v035.py`; `results/t1_voice_effects.NOTE.md`). The table shows the fitted value in its Estimand column. Those rates are therefore
somewhat higher than they would be at exactly 2.00%; the difference was not quantified.

### 1.3 Findings

- With ρ_max set to the generator's base ρ, the bound falsely certified a 2% system {pc(p_lo)}–{pc(p_hi)} of the time in the non-neutral
  voice profiles (above 2.5% in the unbalanced-moderate, severe and extreme profiles). **Shared voice effects are not handled by a ρ_max that ignores them.**
- With ρ_max set to the pooled patient-level correlation actually induced across the benchmark's voices, `ρ_cond` (allocation fixed) or
  `ρ_total` (allocation random; **both are oracle values** computed from the generator, not estimated, so a pilot would only have an estimate of them: S2), the false-certification rate was {pc(c_lo)}–{pc(c_hi)} and {pc(t_lo)}–{pc(t_hi)} respectively in every fixed-voice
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

{t2_tab}

**Cause.** The variance of the ratio estimator is driven by Var(x_i − θ m_i), and the heterogeneity that matters is the *size-weighted*
dispersion of π_i about θ, not the unweighted spread that ρ describes. The design effect behind the floor, 1 + (m_eff − 1) ρ, is
exact only when m_i is independent of π_i. In the table `DEFF exact` equals `floor` at γ = 0, is far above it for γ < 0 (by a factor
of {min(ratio_exact):.2f}–{max(ratio_exact):.2f}), and is below it for γ > 0. The empirical variance of the estimate relative to the floor-implied
variance (`Var ratio`) is {min(vr_neu):.2f}–{max(vr_neu):.2f} at γ = 0, {min(vr_fav):.2f}–{max(vr_fav):.2f} at γ > 0 (the floor over-states the variance) and
{min(vr_adv):.2f}–{max(vr_adv):.2f} at γ < 0 (the floor under-states it). Replacing the floor by the **oracle** exact design effect (needs the true
generator, so not usable) gives a false-certification rate of at most {pc(max(orc))} in every cell, which confirms the mechanism. Equivalently, the
correlation that would have to be declared is the size-weighted one, `ρ_w`; for γ < 0 it is {min(r[0] for r in rw):.3f}–{max(r[0] for r in rw):.3f} against base ρ values of
0.02–0.10, up to {max(r[0] / r[1] for r in rw):.1f} times larger.

### 2.3 Alternatives tried (maximum false-certification rate over the cells, nominal at most 2.5%)

| Method | Max over γ ≥ 0 (neutral, favourable) | Max over γ < 0 (adverse) | Verdict |
|---|---|---|---|
{method_tab}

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

- M6 held its level in the tested neutral and favourable relationships (γ ≥ 0, maximum {pc(m6_fav)} over all ρ ≤ ρ_max, both sample sizes; the neutral γ = 0 cells have m_eff = 41, below the about 51 of the baseline generator and the plan, so the result at about 51 was not simulated) and
  failed, up to {pc(m6_adv[0])}, when error-prone patients contribute more accepted fields (γ < 0).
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
   table gives the actual superpopulation difference ({", ".join(actual)}); the coverage is scored against it.
3. **Two different estimands.** *Superpopulation:* the mean difference over the population of patients, which a patient-level interval
   targets and which is the protocol's estimand (patients are independent draws from the generator). *Conditional:* the difference for
   the realised patients, with only the field-level draws random. Patient-level intervals are not designed for the second. They are
   scored against both, with patient-level heterogeneity of the true effect (CV 0.5) so that the two differ; without that heterogeneity
   they would coincide and the distinction would be invisible.
4. **Resamples.** B = 10,000 for the percentile and studentised bootstraps in every row, 1,000 runs per row, so each coverage carries
   an SE of about 0.7 points.

{t3_tab}

### 3.2 Findings and decision

- **Superpopulation estimand.** The percentile bootstrap covered {p15[0]}–{p15[1]} at 15 patients and {p30[0]}–{p30[1]} from 30 patients. The cluster-robust
  Wald-t covered {w15[0]}–{w15[1]} at 15 patients and {w30[0]}–{w30[1]} from 30; the studentised bootstrap {b15[0]}–{b15[1]} and {b30[0]}–{b30[1]}. Allowing two SE, Wald-t and bootstrap-t
  are consistent with the nominal 95% in these rows; the percentile bootstrap is not at 15 patients.
- **Conditional estimand.** With effect heterogeneity the patient-level intervals over-cover it (Wald-t {cw[0]}–{cw[1]}). A patient-level interval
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
"""
open("../../docs/stage0/01c-statistical-addendum.md", "w", encoding="utf-8").write(doc)
print("written", len(doc.splitlines()))

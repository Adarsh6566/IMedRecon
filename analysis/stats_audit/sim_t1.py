"""T1 (v0.3.3): shared voice effects. Statistics only: no benchmark generator, no model code, no data.

Setting: V = 10 voices; each patient has ONE voice (the crossed voice x layout x writer structure is NOT modelled). Patient i has
propensity pi_i = min(base_i * v_{voice(i)}, 1) with base_i ~ Beta(mean p, correlation rho_cond), so rho_cond is the
within-voice patient correlation. Accepted counts are independent of propensity (T2 covers the informative case).

v0.3.2 used the unclipped target p * mean(v). This version computes the target from the clipped propensities and checks it:
  theta_fixed = mean over patients of E[pi_i | voice]      (the estimand conditional on the benchmark's voices and allocation)
and reports two correlations, both derived from the clipped propensities:
  rho_cond  = within-voice variance of pi / (theta (1 - theta))      (what a patient-clustered bound must cover if allocation is fixed)
  rho_total = (within + between-voice variance) / (theta (1 - theta)) (what it must cover if patients are iid draws from the voice mixture)

Scenarios
  fixed_balanced     voices fixed, patients allocated to voices in equal numbers (stratified)
  fixed_unbalanced   voices fixed, allocation 30/15/10/5/5/3/3/2/1/1 of 75 patients
  fixed_iid_alloc    voices fixed, each patient's voice drawn iid uniformly (so allocation varies by replicate); estimand is the
                     mixture mean, theta_mix = mean_v E[pi | v]
  random_voice       voices re-drawn each replicate (gamma, CV 1.0); estimand is the population mean over voices (NOT claimed)

p is calibrated so that the estimand equals 2.00% (asserted to 5e-4). Output: false-certification rate at the 2% estimand
(valid bound: <= 2.5%) with its Monte-Carlo standard error.

Usage: python sim_t1.py <reps> <out.csv>
"""
import csv
import sys

import numpy as np

import common as c

TARGET = 0.02
V = 10
PROFILES = {  # raw multipliers per voice (scale is absorbed by the calibration of p)
    "neutral": np.ones(V),
    "moderate": np.random.default_rng(3).gamma(4.0, 0.25, size=V),  # CV 0.5, fixed draw
    "severe_two_bad": np.array([5.0, 5.0] + [1.0] * 8),
    "extreme_one_bad": np.array([8.0] + [1.0] * 9),
}
ALLOC_BAL = np.arange(75) % V
ALLOC_UNB = np.repeat(np.arange(V), [30, 15, 10, 5, 5, 3, 3, 2, 1, 1])
N_MC = 400_000


def voice_moments(p, rho, v):
    """E[pi | voice] and Var(pi | voice) for each voice multiplier v, with pi = min(base * v, 1)."""
    s = (1 - rho) / rho
    base = np.random.default_rng(9).beta(p * s, (1 - p) * s, size=N_MC)
    pi = np.minimum(base[:, None] * v[None, :], 1.0)
    return pi.mean(0), pi.var(0)


def estimand(p, rho, v, alloc=None):
    g, w = voice_moments(p, rho, v)
    if alloc is None:  # iid uniform voices
        mean = g.mean()
        within = w.mean()
        between = g.var()
    else:
        gi, wi = g[alloc], w[alloc]
        mean, within, between = gi.mean(), wi.mean(), gi.var()
    return mean, within, between


def calibrate(rho, v, alloc):
    lo, hi = 1e-5, 0.3
    for _ in range(40):
        mid = np.sqrt(lo * hi)
        lo, hi = (lo, mid) if estimand(mid, rho, v, alloc)[0] > TARGET else (mid, hi)
    p = np.sqrt(lo * hi)
    mean, within, between = estimand(p, rho, v, alloc)
    assert abs(mean - TARGET) < 5e-4, (rho, mean)
    return p, mean, within, between


def run_config(task):
    idx, scen, prof, rho, P, reps = task
    rng = np.random.default_rng(np.random.SeedSequence([20261104, 1, idx]))
    s = (1 - rho) / rho
    if scen == "random_voice":
        # voice multipliers re-drawn each replicate; calibrate p on the population mean over voices
        lo, hi = 1e-5, 0.3
        vv = np.random.default_rng(4).gamma(1.0, 1.0, size=(400, V))  # CV 1.0
        def pop_mean(p):
            base = np.random.default_rng(9).beta(p * s, (1 - p) * s, size=20000)
            return float(np.mean([np.minimum(base * v, 1).mean() for v in vv[:, :1].ravel()[:200]]))
        for _ in range(35):
            mid = np.sqrt(lo * hi)
            lo, hi = (lo, mid) if pop_mean(mid) > TARGET else (mid, hi)
        p = np.sqrt(lo * hi)
        mean = pop_mean(p)
        assert abs(mean - TARGET) < 1e-3, mean
        within = between = float("nan")
        v_draw = rng.gamma(1.0, 1.0, size=(reps, V))
        voice = ALLOC_BAL[:P]
        base = rng.beta(p * s, (1 - p) * s, size=(reps, P))
        pi = np.minimum(base * v_draw[:, voice], 1.0)
        rho_cond = rho_total = float("nan")
    else:
        v = PROFILES[prof]
        alloc = {"fixed_balanced": ALLOC_BAL[:P], "fixed_unbalanced": ALLOC_UNB, "fixed_iid_alloc": None}[scen]
        p, mean, within, between = calibrate(rho, v, alloc)
        base = rng.beta(p * s, (1 - p) * s, size=(reps, P))
        if scen == "fixed_iid_alloc":
            voice = rng.integers(0, V, size=(reps, P))
            pi = np.minimum(base * v[voice], 1.0)
        else:
            pi = np.minimum(base * v[alloc][None, :], 1.0)
        th = mean
        unclipped = p * float(np.mean(v[alloc])) if alloc is not None else p * float(np.mean(v))
        rho_cond = within / (th * (1 - th))
        rho_total = (within + between) / (th * (1 - th))
    m = rng.poisson(rng.gamma(4.0, 10.0, size=(reps, P)))
    x = rng.binomial(m, pi)
    rows = []
    if scen == "random_voice":
        unclipped = float("nan")
    methods = {"m6_rho_max=rho_param": c.ucb_cp_deff_assumed(m, x, rho),
               "m6_rho_max=0.20": c.ucb_cp_deff_assumed(m, x, 0.20),
               "deff_hat_only": c.ucb_cp_deff_est(m, x)}
    if not np.isnan(rho_total):
        methods["m6_rho_max=rho_cond"] = c.ucb_cp_deff_assumed(m, x, float(rho_cond))
        methods["m6_rho_max=rho_total"] = c.ucb_cp_deff_assumed(m, x, float(rho_total))
    for k, ub in methods.items():
        f = float(np.mean(c.certified(ub, TARGET)))
        rows.append(dict(scenario=scen, profile=prof, rho_param=rho, P=P, estimand=round(float(mean), 5), unclipped_target_v032=round(float(unclipped), 5),
                         rho_cond=round(float(rho_cond), 4), rho_total=round(float(rho_total), 4), method=k, reps=reps,
                         false_cert=round(f, 4), mc_se=round(float(np.sqrt(f * (1 - f) / reps)), 4)))
    return rows


if __name__ == "__main__":
    reps, outp = int(sys.argv[1]), sys.argv[2]
    tasks, i = [], 0
    for rho in (0.02, 0.05):
        for prof in PROFILES:
            for scen, P in (("fixed_balanced", 75), ("fixed_balanced", 45), ("fixed_unbalanced", 75), ("fixed_iid_alloc", 75)):
                tasks.append((i, scen, prof, rho, P, reps))
                i += 1
        tasks.append((i, "random_voice", "gamma_cv1.0", rho, 75, reps))
        i += 1
    from multiprocessing import Pool
    import os
    with Pool(int(os.environ.get("SIM_WORKERS", "8"))) as pool:
        res = pool.map(run_config, tasks, chunksize=1)
    rows = [r for rs in res for r in rs]
    with open(outp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("wrote", outp, len(rows), "rows")

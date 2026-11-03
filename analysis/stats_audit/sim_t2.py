"""T2 (v0.3.3): informative accepted-field counts. Statistics only: no benchmark generator, no model code, no data.

Question: the field-weighted ratio estimand theta = E[sum x_i] / E[sum m_i] is kept. Patient i has error propensity pi_i
(Beta, mean p, intrapatient correlation rho) and expected accepted count lambda_i = 40 * clip((pi_i/p)^-gamma, 0.2, 5) / norm.
gamma < 0: error-prone patients contribute MORE accepted fields (adverse); gamma = 0: neutral; gamma > 0: FEWER (favourable;
what confidence thresholding normally does). p is calibrated so that theta equals the target (2% unless stated) to within 5e-4;
the calibration is asserted, never assumed.

Every method is scored on one event: it declares "target demonstrated" iff its upper bound is <= 2% (an undefined bound never
does). At theta = 2% the probability of that event is the false-certification rate and must not exceed 2.5% for a valid
one-sided 97.5% bound. Monte-Carlo standard error: sqrt(f (1 - f) / reps).

Methods
  m6_rho_eq        M6 (spec 10.4.2 step 2) with rho_max = the true rho
  m6_rho_0.20      M6 with rho_max = 0.20
  deff_hat_only    Beta-quantile limit with DEFF_hat only (no assumed floor)
  wald_t           cluster-robust (sandwich) Wald bound, t(P-1)
  score_t          score-type test: sandwich variance computed at the null theta0 = 2%, t(P-1)
  boot_t           studentised patient bootstrap, B = 10,000 (first BOOT_REPS replicates only)
  m6_mmax_floor    M6 with the floor 1 + (m_max - 1) rho_max in place of m_eff (a deliberately conservative reference)

Usage: python sim_t2.py <reps> <boot_reps> <out.csv>
"""
import csv
import sys

import numpy as np
from scipy import stats

import common as c

TARGET = 0.02
BOOT_B = 10000


def weights(pi, p, gamma):
    return np.clip((pi / p) ** (-gamma), 0.2, 5.0)


def theta_of(p, rho, gamma, n=1_000_000, seed=5):
    s = (1 - rho) / rho
    pi = np.random.default_rng(seed).beta(p * s, (1 - p) * s, size=n)
    w = weights(pi, p, gamma)
    return float((pi * w).mean() / w.mean()), float(w.mean())


def calibrate(theta_t, rho, gamma):
    lo, hi = 1e-5, 0.3
    for _ in range(40):
        mid = np.sqrt(lo * hi)
        lo, hi = (lo, mid) if theta_of(mid, rho, gamma)[0] > theta_t else (mid, hi)
    p = np.sqrt(lo * hi)
    th, wbar = theta_of(p, rho, gamma)
    assert abs(th - theta_t) < 5e-4, (theta_t, rho, gamma, th)
    return p, th, wbar


def gen(rng, reps, P, p, rho, gamma, wbar):
    s = (1 - rho) / rho
    pi = rng.beta(p * s, (1 - p) * s, size=(reps, P))
    lam = 40.0 * weights(pi, p, gamma) / wbar
    m = rng.poisson(lam)
    x = rng.binomial(m, pi)
    return m, x


def sandwich(m, x, theta):
    """(theta_hat, se) with residuals about `theta` (the estimate if theta is None)."""
    A, X = m.sum(1), x.sum(1)
    P = m.shape[1]
    th = X / np.maximum(A, 1)
    cen = th if theta is None else np.full_like(th, theta)
    e = x - cen[:, None] * m
    se = np.sqrt(P / (P - 1) * (e ** 2).sum(1)) / np.maximum(A, 1)
    return th, se


def m6_variant(m, x, rho_max, size="m_eff"):
    A, X = m.sum(1), x.sum(1)
    big = m.astype(float).max(1) if size == "m_max" else (m.astype(float) ** 2).sum(1) / np.maximum(A, 1)
    d = np.maximum(c._deff_est(m, x), 1 + (big - 1) * rho_max)
    return np.where(c._ok_cluster(m), c._beta_ucb(X / d, A / d), np.nan)


def boot_t_ub(m, x, rng, B=BOOT_B):
    """Studentised patient bootstrap upper bound: theta_hat - q_{0.025}(t*) * se_hat. NaN if no observed error."""
    reps, P = m.shape
    out = np.full(reps, np.nan)
    th, se = sandwich(m, x, None)
    for r in range(reps):
        if x[r].sum() == 0 or m[r].sum() == 0:
            continue
        idx = rng.integers(0, P, size=(B, P))
        mm, xx = m[r][idx], x[r][idx]
        A, X = mm.sum(1), xx.sum(1)
        ok = A > 0
        thb = X[ok] / A[ok]
        e = xx[ok] - thb[:, None] * mm[ok]
        seb = np.sqrt(P / (P - 1) * (e ** 2).sum(1)) / A[ok]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (thb - th[r]) / seb
        t = np.where(seb == 0, np.where(thb < th[r], -np.inf, np.inf), t)  # zero resample variance: treated as extreme
        q = np.quantile(t, 0.025)
        out[r] = th[r] - q * se[r]
    return out


def run_config(task):
    idx, P, rho, gamma, theta_t, reps, boot_reps = task
    p, th, wbar = calibrate(theta_t, rho, gamma)
    rng = np.random.default_rng(np.random.SeedSequence([20261104, idx]))
    m, x = gen(rng, reps, P, p, rho, gamma, wbar)
    A, X = m.sum(1), x.sum(1)
    out = {}
    out["m6_rho_eq"] = c.ucb_cp_deff_assumed(m, x, rho)
    out["m6_rho_0.20"] = c.ucb_cp_deff_assumed(m, x, 0.20)
    out["deff_hat_only"] = c.ucb_cp_deff_est(m, x)
    out["wald_t"] = c.ucb_wald_t(m, x)
    out["m6_mmax_floor"] = m6_variant(m, x, rho, "m_max")
    th_hat, se0 = sandwich(m, x, TARGET)
    z = (th_hat - TARGET) / np.where(se0 > 0, se0, np.nan)
    tcrit = stats.t.ppf(0.975, P - 1)
    cert = {k: c.certified(v, TARGET) for k, v in out.items()}
    cert["score_t"] = np.where(np.isnan(z), False, z < -tcrit)
    nb = min(boot_reps, reps)
    cert_boot = c.certified(boot_t_ub(m[:nb], x[:nb], rng), TARGET)
    rows = []
    # diagnostic: empirical variance of theta_hat against the variance implied by the M6 floor
    th_hat_all = X / np.maximum(A, 1)
    m_eff = (m.astype(float) ** 2).sum(1) / np.maximum(A, 1)
    implied = th * (1 - th) / np.maximum(A, 1) * (1 + (m_eff - 1) * rho)
    var_ratio = float(np.var(th_hat_all) / np.mean(implied))
    for k, v in list(cert.items()) + [("boot_t", cert_boot)]:
        n = len(v)
        f = float(np.mean(v))
        rows.append(dict(P=P, rho=rho, gamma=gamma, theta=round(th, 5), method=k, reps=n, false_cert=round(f, 4),
                         mc_se=round(float(np.sqrt(f * (1 - f) / n)), 4), m_eff=round(float(m_eff.mean()), 1),
                         var_ratio_vs_floor=round(var_ratio, 3)))
    return rows


if __name__ == "__main__":
    reps, boot_reps, outp = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    tasks, i = [], 0
    for P in (45, 75):
        for rho in (0.02, 0.05, 0.10):
            for gamma in (-1.0, -0.5, 0.0, 0.5, 1.0):
                tasks.append((i, P, rho, gamma, TARGET, reps, boot_reps))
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

"""T2 mechanism check (v0.3.3): is the undercoverage of M6 explained by cluster-size-weighted heterogeneity?

The ratio estimator X/A has variance driven by the residuals e_i = x_i - theta m_i, not by the unweighted spread of pi_i. With
m_i informative about pi_i, the relevant dispersion is weighted by cluster size. For each (rho, gamma) this script computes, from a
very large sample of the SAME generator as sim_t2.py:
  DEFF_exact = Var(e_i) / (E[m] theta (1 - theta))     the true design effect of the ratio estimator at one patient
  rho_w      = the correlation that would reproduce DEFF_exact through 1 + (E[m^2]/E[m] - 1) rho_w
and then tests M6 with those ORACLE quantities in place of the pilot-declared rho_max. These oracle bounds are not usable in
practice (they need the true generator); the point is to locate the cause of the failure, not to propose a method.

Usage: python sim_t2_mechanism.py <reps> <out.csv>
"""
import csv
import sys

import numpy as np

import common as c
import sim_t2 as t

N_BIG = 3_000_000


def population_quantities(p, rho, gamma, wbar):
    rng = np.random.default_rng(31)
    s = (1 - rho) / rho
    pi = rng.beta(p * s, (1 - p) * s, size=N_BIG)
    lam = 40.0 * t.weights(pi, p, gamma) / wbar
    m = rng.poisson(lam)
    x = rng.binomial(m, pi)
    theta = x.sum() / m.sum()
    e = x - theta * m
    deff_exact = e.var() / (m.mean() * theta * (1 - theta))
    m_eff = (m.astype(float) ** 2).mean() / m.mean()
    rho_w = (deff_exact - 1) / (m_eff - 1)
    return float(theta), float(deff_exact), float(m_eff), float(rho_w)


def run_config(task):
    idx, P, rho, gamma, reps = task
    p, th, wbar = t.calibrate(t.TARGET, rho, gamma)
    theta_big, deff_exact, m_eff_pop, rho_w = population_quantities(p, rho, gamma, wbar)
    rng = np.random.default_rng(np.random.SeedSequence([20261104, 2, idx]))
    m, x = t.gen(rng, reps, P, p, rho, gamma, wbar)
    A, X = m.sum(1), x.sum(1)
    d_hat = c._deff_est(m, x)
    out = {"m6_rho_max=rho": c.ucb_cp_deff_assumed(m, x, rho), "m6_rho_max=rho_w(oracle)": c.ucb_cp_deff_assumed(m, x, max(rho_w, 0.0))}
    d_or = np.maximum(d_hat, deff_exact)
    out["m6_floor=DEFF_exact(oracle)"] = np.where(t._ok_cluster(m) if hasattr(t, "_ok_cluster") else c._ok_cluster(m),
                                                  c._beta_ucb(X / d_or, A / d_or), np.nan)
    rows = []
    for k, ub in out.items():
        f = float(np.mean(c.certified(ub, t.TARGET)))
        rows.append(dict(P=P, rho=rho, gamma=gamma, theta=round(theta_big, 5), deff_exact=round(deff_exact, 3),
                         m_eff_pop=round(m_eff_pop, 1), deff_floor_rho=round(1 + (m_eff_pop - 1) * rho, 3),
                         rho_w=round(rho_w, 4), method=k, reps=reps, false_cert=round(f, 4),
                         mc_se=round(float(np.sqrt(f * (1 - f) / reps)), 4)))
    return rows


if __name__ == "__main__":
    reps, outp = int(sys.argv[1]), sys.argv[2]
    tasks, i = [], 0
    for P in (45, 75):
        for rho in (0.02, 0.05, 0.10):
            for gamma in (-1.0, -0.5, 0.0, 0.5, 1.0):
                tasks.append((i, P, rho, gamma, reps))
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

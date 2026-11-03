"""T3 (v0.3.3): coverage of 95% two-sided intervals for a paired difference in review rate (ratio of totals).
Statistics only: no benchmark generator, no model code, no data.

Generator (v0.3.3, corrected). Patient i has n_i opportunities (Poisson of a gamma mean, at least 3) and a routing propensity
b_i ~ Beta(mean 0.45, patient correlation rho_p). System 2 routes a field with probability p2_i = clip(b_i, .01, .99), system 1
with probability p1_i = clip(b_i + d_i, .01, .99), where d_i = d * g_i is a patient-level effect with mean d (the NOMINAL
difference) and Gamma heterogeneity g_i of CV 0.5. The heterogeneity is what separates the two estimands below: without it the
conditional difference would equal the superpopulation one whenever clipping does not bind (v0.3.3 first attempt). For each FIELD one shared-versus-independent
decision is drawn and used by BOTH systems: with probability rho_s the field uses one shared uniform for both systems, otherwise
each system uses its own independent uniform. (v0.3.2 drew the decision separately for each system, which weakened and
mis-specified the pairing.)

Two estimands are scored separately, because they are different targets:
  superpopulation  theta_sp = E[p1 - p2] over the population of patients (n_i independent of b_i), computed by simulation with
                   clipping included. Patients are a random sample from the generator. This is what a patient-level
                   bootstrap or sandwich interval targets, and the protocol's estimand.
  conditional      theta_cond = sum n_i (p1_i - p2_i) / sum n_i for the realised patients. Only the field-level draws are random.
                   A patient-level interval is NOT designed for this target and is expected to be conservative for it.
The actual theta_sp differs from the nominal d when clipping binds; both are reported.

Methods: percentile bootstrap, bootstrap-t (both B = 10,000 resamples of patients), cluster-robust linearised Wald-t (t, P - 1 df).
Coverage is reported with its Monte-Carlo standard error sqrt(c (1 - c) / reps).

Usage: python sim_t3.py <reps> <out.csv>
"""
import csv
import os
import sys

import numpy as np
from scipy import stats

B = 10000
MEAN_B = 0.45
EFFECT_CV = 0.5  # patient-level heterogeneity of the true difference: d_i = d * g_i, g_i ~ Gamma(mean 1, CV 0.5)


def effect(rng, d, size):
    k = 1 / EFFECT_CV ** 2
    return d * rng.gamma(k, 1 / k, size=size) if d != 0 else np.zeros(size)


def theta_superpop(rho_p, d, n=2_000_000, seed=17):
    s = (1 - rho_p) / rho_p
    rng = np.random.default_rng(seed)
    b = rng.beta(MEAN_B * s, (1 - MEAN_B) * s, size=n)
    return float(np.mean(np.clip(b + effect(rng, d, n), .01, .99) - np.clip(b, .01, .99)))


def gen(rng, P, rho_p, rho_s, d):
    n = np.maximum(rng.poisson(rng.gamma(4.0, 12.0, size=P)), 3)
    s = (1 - rho_p) / rho_p
    b = rng.beta(MEAN_B * s, (1 - MEAN_B) * s, size=P)
    p2, p1 = np.clip(b, .01, .99), np.clip(b + effect(rng, d, P), .01, .99)
    pid = np.repeat(np.arange(P), n)
    N = len(pid)
    shared = rng.random(N) < rho_s          # ONE decision per field, used by both systems
    ush = rng.random(N)
    u1 = np.where(shared, ush, rng.random(N))
    u2 = np.where(shared, ush, rng.random(N))
    r1 = np.bincount(pid, weights=(u1 < p1[pid]), minlength=P)
    r2 = np.bincount(pid, weights=(u2 < p2[pid]), minlength=P)
    theta_cond = float((n * (p1 - p2)).sum() / n.sum())
    return n.astype(float), r1, r2, theta_cond


def intervals(n, r1, r2, rng):
    P = len(n)
    N = n.sum()
    d = (r1.sum() - r2.sum()) / N
    e = (r1 - r2) - d * n
    se = np.sqrt(P / (P - 1) * (e ** 2).sum()) / N
    tc = stats.t.ppf(0.975, P - 1)
    out = {"wald_t": (d - tc * se, d + tc * se)}
    idx = rng.integers(0, P, size=(B, P))
    nb, ab = n[idx], (r1 - r2)[idx]
    Nb = nb.sum(1)
    db = ab.sum(1) / Nb
    out["percentile"] = tuple(np.quantile(db, [0.025, 0.975]))
    eb = ab - db[:, None] * nb
    seb = np.sqrt(P / (P - 1) * (eb ** 2).sum(1)) / Nb
    t = (db - d) / np.maximum(seb, 1e-12)
    ql, qh = np.quantile(t, [0.025, 0.975])
    out["boot_t"] = (d - qh * se, d - ql * se)
    return out


def run_config(task):
    idx, P, rho_p, rho_s, d, reps = task
    rng = np.random.default_rng(np.random.SeedSequence([20261104, 3, idx]))
    th_sp = theta_superpop(rho_p, d)
    cov = {}
    wid = {}
    for _ in range(reps):
        n, r1, r2, th_c = gen(rng, P, rho_p, rho_s, d)
        for k, (lo, hi) in intervals(n, r1, r2, rng).items():
            cov.setdefault(k, [0, 0])
            cov[k][0] += int(lo <= th_sp <= hi)
            cov[k][1] += int(lo <= th_c <= hi)
            wid.setdefault(k, []).append(hi - lo)
    rows = []
    for k, (a, b2) in cov.items():
        for est, hits, tv in (("superpopulation", a, th_sp), ("conditional", b2, None)):
            f = hits / reps
            rows.append(dict(P=P, rho_routing=rho_p, rho_pair=rho_s, nominal_diff=d, actual_theta_superpop=round(th_sp, 5),
                             estimand=est, method=k, reps=reps, coverage=round(f, 4),
                             mc_se=round(float(np.sqrt(f * (1 - f) / reps)), 4), mean_width=round(float(np.mean(wid[k])), 4),
                             B=B))
    return rows


if __name__ == "__main__":
    reps, outp = int(sys.argv[1]), sys.argv[2]
    tasks, i = [], 0
    for P in (15, 30, 75, 225):
        for rho_p, rho_s in ((0.05, 0.5), (0.20, 0.7)):
            for d in (0.0, -0.10):
                tasks.append((i, P, rho_p, rho_s, d, reps))
                i += 1
    from multiprocessing import Pool
    with Pool(int(os.environ.get("SIM_WORKERS", "8"))) as pool:
        res = pool.map(run_config, tasks, chunksize=1)
    rows = [r for rs in res for r in rs]
    with open(outp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("wrote", outp, len(rows), "rows")

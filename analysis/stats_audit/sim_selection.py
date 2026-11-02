"""Simulation 2: threshold selection on validation, one-shot confirmation on test, end to end.

A stylised system: each field opportunity has a confidence rank u ~ U(0,1) and an error probability
z_patient * q(u), q(u) = q0 * exp(-k u), where z_patient is a gamma frailty (mean 1, variance phi) that creates
intrapatient correlation. A field is auto-accepted iff u >= tau. q0 is solved so that the TRUE population IAR equals 2%
exactly at coverage c_star; accepting more than c_star therefore truly violates the target.
Screening cohort: 45 patients (validation only) or 225 (validation + out-of-fold training), test: 75 patients, ~80 field opportunities per patient (gamma-Poisson, CV 0.5).
Threshold grid: 20 values, coverage 5%..100% in steps of 5%.

Procedures on validation (all use the same upper-bound method):
  naive      : the grid threshold with the largest coverage whose UCB <= 2% (the v0.2 rule)
  fixed_seq  : walk from the most conservative threshold downward, stop at the first UCB > 2%, keep the last passed
  naive_1.5  : naive, but demanding UCB <= 1.5% (a safety margin)
  fixed_seq_from25%_1.5 : fixed sequence from 25% coverage with the 1.5% margin
  fixed_seq_from5% / from25% : the fixed-sequence version, starting at 5% or 25% coverage (the start must be declared
               in advance; starting where too few fields are accepted fails at step one even with zero errors)
Confirmation: the locked threshold is tested once on the test split with the same bound; certified iff UCB <= 2%.
Usage: python sim_selection.py [n_reps] [out_csv] [screening cohort sizes, e.g. 45,225] [workers]
"""
import csv
import sys
from multiprocessing import Pool

import numpy as np
from scipy.optimize import brentq

import common as c

K = 20
COVER = np.arange(1, K + 1) / K  # coverage when accepting the top (K - j) bins; index 0 = lowest coverage 5%
TARGET = 0.02
KSTEEP = 6.0

UCB = {
    "cp_indep": lambda m, x: c.ucb_cp(m, x),
    "cp_deff_est": lambda m, x: c.ucb_cp_deff_est(m, x),
    "cp_deff_assumed_rho0.10": lambda m, x: c.ucb_cp_deff_assumed(m, x, 0.10),
    "cp_deff_assumed_rho0.20": lambda m, x: c.ucb_cp_deff_assumed(m, x, 0.20),
    "bayes_betabin": lambda m, x: c.ucb_bayes_bb(m, x),
}


def q_bins(q0):
    """Mean error probability of each of the K confidence bins (bin 0 = lowest confidence)."""
    edges = np.linspace(0, 1, K + 1)
    return q0 * (np.exp(-KSTEEP * edges[:-1]) - np.exp(-KSTEEP * edges[1:])) / (KSTEEP * (edges[1] - edges[0]))


def true_iar(q0):
    """True IAR when accepting the top j bins, j = 1..K (coverage j/K)."""
    qb = q_bins(q0)[::-1]  # highest-confidence bin first
    return np.cumsum(qb) / np.arange(1, K + 1)


def solve_q0(c_star):
    j = int(round(c_star * K))
    return brentq(lambda q0: true_iar(q0)[j - 1] - TARGET, 1e-6, 5.0)


def gen_split(rng, n_reps, P, q0, phi, mean_opps=80.0):
    lam = rng.gamma(4.0, mean_opps / 4.0, size=(n_reps, P))
    n = rng.poisson(lam)
    z = np.ones((n_reps, P)) if phi <= 0 else rng.gamma(1.0 / phi, phi, size=(n_reps, P))
    qb = q_bins(q0)  # bin 0 = lowest confidence
    nb = np.empty((n_reps, P, K), dtype=np.int64)
    for r in range(n_reps):
        nb[r] = rng.multinomial(n[r], np.full(K, 1.0 / K))
    xb = rng.binomial(nb, np.clip(z[:, :, None] * qb[None, None, :], 0, 1))
    # accepted set for "top j bins": cumulative from the highest-confidence bin downwards
    m_j = np.cumsum(nb[:, :, ::-1], axis=2)  # (reps, P, K): j-th entry = accept top j+1 bins
    x_j = np.cumsum(xb[:, :, ::-1], axis=2)
    return m_j, x_j


COMBOS = [  # (validation selection bound, test confirmation bound)
    ("cp_indep", "cp_indep"),
    ("cp_deff_est", "cp_deff_est"),
    ("cp_deff_est", "cp_deff_assumed_rho0.10"),
    ("cp_deff_est", "cp_deff_assumed_rho0.20"),
    ("cp_deff_est", "bayes_betabin"),
    ("cp_deff_assumed_rho0.10", "cp_deff_assumed_rho0.10"),
]
PROCS = (("naive", TARGET, 0), ("naive_1.5", 0.015, 0), ("fixed_seq_from5%", TARGET, 0), ("fixed_seq_from25%", TARGET, 4),
         ("fixed_seq_from25%_1.5", 0.015, 4))


def run(task):
    idx, c_star, phi, n_reps, pv = task
    rng = np.random.default_rng(np.random.SeedSequence([20261103, idx]))
    q0 = solve_q0(c_star)
    t_iar = true_iar(q0)
    mv, xv = gen_split(rng, n_reps, pv, q0, phi)
    mt, xt = gen_split(rng, n_reps, 75, q0, phi)
    need_v = {v for v, _ in COMBOS}
    need_t = {t for _, t in COMBOS}
    ucb_v = {k: np.stack([UCB[k](mv[:, :, j], xv[:, :, j]) for j in range(K)], axis=1) for k in need_v}
    ucb_t = {k: np.stack([UCB[k](mt[:, :, j], xt[:, :, j]) for j in range(K)], axis=1) for k in need_t}
    rows = []
    for vm, tm in COMBOS:
        for proc, tgt, start in PROCS:
            ok = ucb_v[vm] <= tgt  # (reps, K), coverage ascending
            if proc.startswith("fixed_seq"):
                ok2 = ok[:, start:]
                run_ok = np.cumprod(ok2, axis=1).astype(bool)
                pick = np.where(run_ok.any(1), start + run_ok.sum(1) - 1, -1)
            else:
                pick = np.where(ok.any(1), K - 1 - np.argmax(ok[:, ::-1], axis=1), -1)
            q = pick >= 0
            nq = int(q.sum())
            sel = np.clip(pick, 0, K - 1)
            ti = t_iar[sel]
            cert = (ucb_t[tm][np.arange(n_reps), sel] <= TARGET) & q
            rows.append(dict(
                c_star=c_star, phi=phi, n_val_patients=pv, val_bound=vm, test_bound=tm, procedure=proc, n_reps=n_reps,
                p_qualify=nq / n_reps,
                mean_cov_sel=float(COVER[sel][q].mean()) if nq else float("nan"),
                p_sel_truly_bad=float(np.mean(ti[q] > TARGET + 1e-12)) if nq else float("nan"),
                p_certified=float(cert.mean()),
                p_false_cert=float(np.mean(cert & (ti > TARGET + 1e-12))),
                p_cert_given_qual=float(cert[q].mean()) if nq else float("nan"),
            ))
    return rows


if __name__ == "__main__":
    n_reps = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    out = sys.argv[2] if len(sys.argv) > 2 else "results/selection.csv"
    tasks, i = [], 0
    pv_list = [int(v) for v in sys.argv[3].split(",")] if len(sys.argv) > 3 else [45, 225]
    workers = int(sys.argv[4]) if len(sys.argv) > 4 else 6
    for pv in pv_list:  # validation only (45), or validation + out-of-fold training patients (225)
        for c_star in (0.5, 0.7, 0.9):
            for phi in (0.0, 2.0, 5.0, 10.0):
                tasks.append((i, c_star, phi, n_reps, pv))
                i += 1
    with Pool(workers) as pool:
        res = pool.map(run, tasks, chunksize=1)
    rows = [r for rs in res for r in rs]
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("wrote", out, len(rows), "rows")

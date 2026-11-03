"""Simulation 1: operating characteristics of IAR upper-bound methods at a FIXED threshold.

For each scenario (patients P, intrapatient correlation rho or contamination, true IAR p) and each method we record:
  certify_rate = P(UCB <= 2%)          -> false-certification rate when p >= 2%, power when p < 2%
  cover_rate   = P(UCB >= p)           -> nominal 97.5% if the method were an exact one-sided bound
  zero_rate    = P(no incorrect accepted field)
Usage: python sim_fixed_threshold.py [n_reps] [out_csv]
"""
import csv
import sys
from multiprocessing import Pool

import numpy as np

import common as c

TARGET = 0.02
METHODS = {
    "cp_indep": lambda m, x, rng: c.ucb_cp(m, x),
    "boot_pct": lambda m, x, rng: c.ucb_boot(m, x, rng),
    "max_cp_boot(v0.2)": None,  # derived
    "wald_cluster_t": lambda m, x, rng: c.ucb_wald_t(m, x),
    "cp_deff_est": lambda m, x, rng: c.ucb_cp_deff_est(m, x),
    "cp_deff_assumed_rho0.10": lambda m, x, rng: c.ucb_cp_deff_assumed(m, x, 0.10),
    "cp_deff_assumed_rho0.20": lambda m, x, rng: c.ucb_cp_deff_assumed(m, x, 0.20),
    "bayes_betabin": lambda m, x, rng: c.ucb_bayes_bb(m, x),
}


def run(task):
    idx, P, model, rho, p, n_reps = task
    rng = np.random.default_rng(np.random.SeedSequence([20261102, idx]))
    m, x = c.gen_patients(rng, n_reps, P, p, rho, model=model)
    ubs = {}
    for name, fn in METHODS.items():
        if fn is not None:
            ubs[name] = fn(m, x, rng)
    # v0.2 rule max(CP, bootstrap): an undefined bootstrap (no observed error) no longer counts as a bound of 0, so the CP limit
    # alone then decides; np.fmax ignores the NaN. This reproduces the v0.2 rule's zero-error behaviour.
    ubs["max_cp_boot(v0.2)"] = np.fmax(ubs["cp_indep"], ubs["boot_pct"])
    zero = float(np.mean(x.sum(1) == 0))
    rows = []
    for name, ub in ubs.items():
        defined = ~np.isnan(ub)
        # v0.3.3: an undefined bound (NaN) never certifies and stays in the denominator of certify_rate
        rows.append(dict(P=P, model=model, rho=rho, p=p, method=name, n_reps=len(ub), n_defined=int(defined.sum()),
                         certify_rate=float(np.mean(c.certified(ub, TARGET))),
                         cover_rate=float(np.mean(ub[defined] >= p)) if defined.any() else float("nan"),
                         undefined_rate=float(np.mean(~defined)),
                         mean_ucb=float(np.mean(ub[defined])) if defined.any() else float("nan"), zero_rate=zero))
    return rows


if __name__ == "__main__":
    n_reps = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    out = sys.argv[2] if len(sys.argv) > 2 else "results/fixed_threshold.csv"
    tasks, i = [], 0
    for P in (45, 75):
        for p in (0.02, 0.015, 0.01, 0.0075, 0.005):
            for model, rho in (("bb", 0.0), ("bb", 0.02), ("bb", 0.05), ("bb", 0.10), ("bb", 0.20), ("bb", 0.40),
                               ("contam", float("nan"))):
                tasks.append((i, P, model, rho, p, n_reps))
                i += 1
    with Pool(int(__import__('os').environ.get('SIM_WORKERS', '8'))) as pool:
        results = pool.map(run, tasks, chunksize=1)
    rows = [r for rs in results for r in rs]
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("wrote", out, len(rows), "rows")

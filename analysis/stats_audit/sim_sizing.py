"""Simulation 3: how many independent patients are needed to certify IAR <= 2%?

Uses a design-effect Clopper-Pearson bound whose design effect is built from the TRUE intrapatient correlation
(1 + (m_eff - 1) * rho). This is an ORACLE benchmark: it assumes rho is known, so real requirements are at least as
large. It is used only to size the study, never as an analysis method. Bayesian bound included for rho = 0.10 and P <= 150 as a
cross-check on a method that does not assume rho (it is too slow for larger cohorts).
Output: power = P(UCB <= 2%) by number of patients P, true IAR p, correlation rho; and the type-I rate at p = 2%.
Usage: python sim_sizing.py [n_reps] [out_csv]
"""
import csv
import sys
from multiprocessing import Pool

import numpy as np
from scipy import stats

import common as c

TARGET = 0.02


def ucb_known(m, x, rho):
    A, X = m.sum(1), x.sum(1)
    m_eff = (m.astype(float) ** 2).sum(1) / np.maximum(A, 1)
    d = 1 + (m_eff - 1) * rho
    return stats.beta.ppf(1 - c.ALPHA, X / d + 1, np.maximum(A / d - X / d, 1e-9))


def run(task):
    idx, P, rho, p, n_reps, mean_acc = task
    rng = np.random.default_rng(np.random.SeedSequence([20261104, idx]))
    m, x = c.gen_patients(rng, n_reps, P, p, rho, mean_accepted=mean_acc)
    rows = [dict(P=P, rho=rho, p=p, mean_acc=mean_acc, method="cp_deff_known_rho",
                 certify_rate=float(np.mean(ucb_known(m, x, rho) <= TARGET)))]
    if abs(rho - 0.10) < 1e-9 and mean_acc == 40.0 and P <= 150:
        rows.append(dict(P=P, rho=rho, p=p, mean_acc=mean_acc, method="bayes_betabin",
                         certify_rate=float(np.mean(c.ucb_bayes_bb(m, x) <= TARGET))))
    return rows


if __name__ == "__main__":
    n_reps = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    out = sys.argv[2] if len(sys.argv) > 2 else "results/sizing.csv"
    tasks, i = [], 0
    for mean_acc in (40.0, 15.0):
        for P in (45, 75, 100, 150, 225, 300, 500, 1000):
            for rho in (0.0, 0.02, 0.05, 0.10, 0.20):
                for p in (0.02, 0.01, 0.0075, 0.005):
                    tasks.append((i, P, rho, p, n_reps, mean_acc))
                    i += 1
    with Pool(22) as pool:
        res = pool.map(run, tasks, chunksize=4)
    rows = [r for rs in res for r in rs]
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("wrote", out, len(rows), "rows")

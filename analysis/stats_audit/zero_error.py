"""Upper bounds produced by each method when NO incorrect accepted field is observed, for a plausible validation size.

45 patients x 40 accepted fields each (A = 1,800), and 75 patients x 40 (A = 3,000). Deterministic given the seed.
"""
import numpy as np

import common as c

rng = np.random.default_rng(7)
print("method, P, A, bound at X = 0 (true rho not needed: no errors observed)")
for P in (45, 75):
    m = rng.poisson(rng.gamma(4.0, 10.0, size=(1, P)))
    x = np.zeros_like(m)
    A = int(m.sum())
    out = {
        "cp_indep": c.ucb_cp(m, x)[0],
        "boot_pct": c.ucb_boot(m, x, rng, 2000)[0],
        "wald_cluster_t": c.ucb_wald_t(m, x)[0],
        "cp_deff_est": c.ucb_cp_deff_est(m, x)[0],
        "cp_deff_assumed_rho0.10": c.ucb_cp_deff_assumed(m, x, 0.10)[0],
        "cp_deff_assumed_rho0.20": c.ucb_cp_deff_assumed(m, x, 0.20)[0],
        "bayes_betabin": c.ucb_bayes_bb(m, x)[0],
    }
    for k, v in out.items():
        print(f"{k}, {P}, {A}, " + ("undefined (no observed error: not a valid bound, never certifies)" if np.isnan(v) else f"{v:.5f}"))

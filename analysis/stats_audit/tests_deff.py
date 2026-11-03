"""Checks of deff_reference.py: hand-computed examples, edge cases, and agreement with the vectorised simulation code.
Run: python tests_deff.py   (prints each check; exit code 1 on failure)."""
import sys

import numpy as np
from scipy import stats

import common
from deff_reference import iar_bound

fails = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  " + detail))
    if not ok:
        fails.append(name)


# 1. zero errors, hand computed: m = 10,20,30; rho_max = 0.1
r = iar_bound([10, 20, 30], [0, 0, 0], 0.1)
m_eff = (100 + 400 + 900) / 60
deff = 1 + (m_eff - 1) * 0.1
exp = 1 - 0.025 ** (1 / (60 / deff))
check("zero_errors_hand", abs(r["ucb"] - exp) < 1e-12 and r["deff_hat"] == 1.0 and abs(r["deff"] - deff) < 1e-12, str(r))
# 2. sparse errors, hand computed: P=4, m=10 each, one error, rho_max = 0.05
r = iar_bound([10] * 4, [1, 0, 0, 0], 0.05)
check("sparse_deff_hat_hand", abs(r["deff_hat"] - (4 / 3 * 0.75 / 1600) / (0.025 * 0.975 / 40)) < 1e-12, str(r["deff_hat"]))
check("sparse_floor_dominates", abs(r["deff"] - 1.45) < 1e-12 and r["deff_hat"] < 1.45, str(r))
# 3. zero accepted fields, one patient
r = iar_bound([0, 0, 0], [0, 0, 0], 0.1)
check("zero_accepted_not_estimable", (not r["estimable"]) and r["ucb"] is None and "undefined" in r["reason"])
r = iar_bound([30], [0], 0.1)
check("single_patient_not_estimable", not r["estimable"])
# 4. every accepted field wrong
r = iar_bound([5, 5], [5, 5], 0.1)
check("all_wrong_bound_is_one", r["ucb"] == 1.0 and r["deff_hat"] == 1.0)
# 5. design-time estimability uses the assumed term only
r = iar_bound([40] * 60, [0] * 60, 0.05)
check("design_estimable_uses_floor", r["design_estimable"] == bool(r["A"] / r["deff_floor"] >= 183))
# 6. agreement with the vectorised simulation code on random datasets (zero, sparse and dense errors)
rng = np.random.default_rng(7)
worst = 0.0
for p in (0.0005, 0.002, 0.02, 0.1):
    for rho in (0.0, 0.05, 0.2):
        m, x = common.gen_patients(rng, 300, int(rng.integers(5, 80)), p, rho)
        for rho_max in (0.02, 0.1, 0.2):
            vec = common.ucb_cp_deff_assumed(m, x, rho_max)
            for i in range(len(m)):
                if m[i].sum() == 0:
                    continue
                ref = iar_bound(m[i], x[i], rho_max)["ucb"]
                worst = max(worst, abs(ref - vec[i]))
check("agrees_with_vectorised_code", worst < 1e-6, f"max abs difference {worst:.2e}")
print(f"\nworst difference vs vectorised code: {worst:.2e}")
print(f"{len(fails)} failure(s)" if fails else "all checks passed")
sys.exit(1 if fails else 0)

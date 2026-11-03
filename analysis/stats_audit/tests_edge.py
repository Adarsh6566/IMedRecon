"""Edge-case tests for the bound functions (v0.3.3): zero accepted fields, fewer than two patients, zero errors, and
behaviour-preservation with respect to the v0.3.2 code on the paths used by the selection and sizing simulations.

Run: python tests_edge.py   (exit code 1 on failure)
"""
import importlib.util
import sys

import numpy as np

import common as c
from deff_reference import iar_bound

fails = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  " + str(detail)))
    if not ok:
        fails.append(name)


rng = np.random.default_rng(11)
zero_acc = (np.zeros((1, 5), dtype=int), np.zeros((1, 5), dtype=int))
one_pat = (np.array([[40]]), np.array([[1]]))
zero_err = (np.array([[30, 40, 50, 20, 60]]), np.zeros((1, 5), dtype=int))
some_err = (np.array([[30, 40, 50, 20, 60]]), np.array([[1, 0, 2, 0, 0]]))
METHODS = {
    "cp_indep": lambda m, x: c.ucb_cp(m, x),
    "boot_pct": lambda m, x: c.ucb_boot(m, x, np.random.default_rng(1), 500),
    "wald_cluster_t": lambda m, x: c.ucb_wald_t(m, x),
    "cp_deff_est": lambda m, x: c.ucb_cp_deff_est(m, x),
    "cp_deff_assumed": lambda m, x: c.ucb_cp_deff_assumed(m, x, 0.1),
    "bayes_betabin": lambda m, x: c.ucb_bayes_bb(m, x),
}

# 1. zero accepted fields: every method returns NaN and never certifies
for k, f in METHODS.items():
    ub = f(*zero_acc)
    check(f"zero_accepted_nan[{k}]", bool(np.isnan(ub[0])), ub)
    check(f"zero_accepted_not_certified[{k}]", not bool(c.certified(ub)[0]))

# 2. fewer than two patients: cluster-based methods are NaN (no crash, no divide by zero)
import warnings
with warnings.catch_warnings():
    warnings.simplefilter("error")  # any numpy warning (division by zero, invalid value) is a failure
    for k in ("boot_pct", "wald_cluster_t", "cp_deff_est", "cp_deff_assumed"):
        ub = METHODS[k](*one_pat)
        check(f"one_patient_nan[{k}]", bool(np.isnan(ub[0])), ub)
check("one_patient_independent_cp_still_defined", not np.isnan(c.ucb_cp(*one_pat)[0]))

# 3. zero observed errors: Wald and percentile bootstrap are undefined (never a valid 0 bound, never certify)
for k in ("boot_pct", "wald_cluster_t"):
    ub = METHODS[k](*zero_err)
    check(f"zero_errors_undefined[{k}]", bool(np.isnan(ub[0])), ub)
    check(f"zero_errors_not_certified[{k}]", not bool(c.certified(ub)[0]))
check("zero_errors_cp_positive", c.ucb_cp(*zero_err)[0] > 0)
check("zero_errors_deff_bounds_positive", c.ucb_cp_deff_est(*zero_err)[0] > 0 and c.ucb_cp_deff_assumed(*zero_err, 0.1)[0] > 0)
check("some_errors_wald_and_boot_defined", not np.isnan(METHODS["wald_cluster_t"](*some_err)[0]) and not np.isnan(METHODS["boot_pct"](*some_err)[0]))

# 4. certified() treats NaN as not certified
check("certified_nan_false", not bool(c.certified(np.array([np.nan]))[0]) and bool(c.certified(np.array([0.01]))[0]))

# 5. agreement with the one-dataset reference, including the undefined cases
for name, (m, x) in {"zero_acc": zero_acc, "one_pat": one_pat, "zero_err": zero_err, "some_err": some_err}.items():
    ref = iar_bound(m[0], x[0], 0.1)
    vec = c.ucb_cp_deff_assumed(m, x, 0.1)[0]
    same = (ref["ucb"] is None and np.isnan(vec)) or (ref["ucb"] is not None and abs(ref["ucb"] - vec) < 1e-9)
    check(f"reference_agrees[{name}]", same, (ref["ucb"], vec))

# 6. behaviour preserved on the paths used by the selection and sizing simulations (certification decisions unchanged)
spec = importlib.util.spec_from_file_location("old_common", "results/superseded/v0.3.2/common_v0.3.2.py")
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
mism = 0
total = 0
for p in (0.0005, 0.005, 0.02, 0.1):
    for rho in (0.0, 0.05, 0.3):
        for P in (3, 45):
            m, x = c.gen_patients(rng, 200, P, p, rho)
            m[::17] = 0
            x[::17] = 0  # include datasets with no accepted field
            for name, new_f, old_f in (("cp_indep", c.ucb_cp, old.ucb_cp), ("cp_deff_est", c.ucb_cp_deff_est, old.ucb_cp_deff_est),
                                       ("assumed", lambda a, b: c.ucb_cp_deff_assumed(a, b, 0.1), lambda a, b: old.ucb_cp_deff_assumed(a, b, 0.1))):
                with np.errstate(all="ignore"):
                    n_ub, o_ub = new_f(m, x), old_f(m, x)
                for tgt in (0.015, 0.02):
                    total += len(m)
                    mism += int(np.sum(c.certified(n_ub, tgt) != np.where(np.isnan(o_ub), False, o_ub <= tgt)))
check("certification_decisions_unchanged_vs_v0.3.2", mism == 0, f"{mism} of {total} differ")

print(f"\n{len(fails)} failure(s)" if fails else "\nall edge-case checks passed")
sys.exit(1 if fails else 0)

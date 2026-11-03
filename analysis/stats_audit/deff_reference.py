"""Reference implementation of the IAR upper bound of specification 10.4.2 step 2 (v0.3.2), for ONE dataset.

Inputs: m[i] = accepted fields of patient i, x[i] = incorrect accepted fields of patient i (x[i] <= m[i]), rho_max.
This is the exact definition the specification, 01b and 01c refer to. tests_deff.py checks that the vectorised code used by
the simulations (common.ucb_cp_deff_assumed) agrees with it.
"""
import numpy as np
from scipy import stats

ALPHA = 0.025


def iar_bound(m, x, rho_max, alpha=ALPHA):
    m = np.asarray(m, dtype=float)
    x = np.asarray(x, dtype=float)
    P = len(m)
    A, X = m.sum(), x.sum()
    out = dict(P=P, A=A, X=X, estimable=False, reason=None, m_eff=None, deff_hat=None, deff_floor=None, deff=None,
               n_eff=None, x_eff=None, ucb=None, design_estimable=None)
    if A == 0:
        out["reason"] = "zero accepted fields: IAR undefined, not 0"
        return out
    if P < 2:
        out["reason"] = "fewer than 2 patients: cluster variance undefined"
        return out
    m_eff = (m ** 2).sum() / A
    ph = X / A
    if X == 0:
        deff_hat = 1.0                       # no errors observed: the cluster variance is not estimable
    else:
        e = x - ph * m                       # patient residuals of the ratio estimator
        v_cl = P / (P - 1) * (e ** 2).sum() / A ** 2
        v_bi = ph * (1 - ph) / A
        deff_hat = max(1.0, v_cl / v_bi) if v_bi > 0 else 1.0   # ph = 1 gives v_bi = 0 and e = 0: deff_hat = 1
    floor = 1 + (m_eff - 1) * rho_max
    deff = max(deff_hat, floor)
    n_eff, x_eff = A / deff, X / deff
    ucb = 1.0 if n_eff - x_eff <= 0 else float(stats.beta.ppf(1 - alpha, x_eff + 1, n_eff - x_eff))
    out.update(estimable=True, m_eff=m_eff, deff_hat=deff_hat, deff_floor=floor, deff=deff, n_eff=n_eff, x_eff=x_eff, ucb=ucb,
               design_estimable=bool(A / floor >= 183))
    return out

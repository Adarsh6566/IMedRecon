"""Shared generators and upper-bound methods for the IAR statistical audit.

Estimand used throughout: the field-weighted population IAR, E[errors per patient] / E[accepted fields per patient],
for a system and threshold that are FIXED (no selection). Patients are the independent sampling units; fields within a
patient are correlated. This file contains no benchmark generator and no model code.
"""
import numpy as np
from scipy import stats
from scipy.special import gammaln

ALPHA = 0.025  # one-sided 97.5% upper bounds


def gen_patients(rng, n_reps, n_patients, p, rho, model="bb", mean_accepted=40.0, size_shape=4.0):
    """Return (m, x): accepted-field counts and incorrect-accepted counts per patient, shape (n_reps, n_patients).

    model "bb": patient error rate ~ Beta with mean p and intrapatient correlation rho (rho == 0 -> constant p).
    model "contam": 5% of patients have an error rate 20x that of the others, overall mean p (heavy-tailed clustering).
    Accepted counts per patient are Poisson with gamma-distributed mean (CV = 0.5), independent of the error rate.
    """
    lam = rng.gamma(size_shape, mean_accepted / size_shape, size=(n_reps, n_patients))
    m = rng.poisson(lam)
    if model == "bb":
        if rho <= 0:
            pi = np.full((n_reps, n_patients), p)
        else:
            s = (1 - rho) / rho
            pi = rng.beta(p * s, (1 - p) * s, size=(n_reps, n_patients))
    elif model == "contam":
        f, mult = 0.05, 20.0
        p_low = p / (1 - f + f * mult)
        hard = rng.random((n_reps, n_patients)) < f
        pi = np.where(hard, mult * p_low, p_low)
    else:
        raise ValueError(model)
    x = rng.binomial(m, np.clip(pi, 0, 1))
    return m, x


def ucb_cp(m, x):
    """One-sided Clopper-Pearson upper limit on pooled counts (treats fields as independent)."""
    A, X = m.sum(1), x.sum(1)
    ub = stats.beta.ppf(1 - ALPHA, X + 1, np.maximum(A - X, 1e-9))
    return np.where(A > 0, np.where(X >= A, 1.0, ub), np.nan)


def _deff_est(m, x):
    A, X = m.sum(1), x.sum(1)
    P = m.shape[1]
    ph = np.divide(X, A, out=np.zeros(len(A)), where=A > 0)
    e = x - ph[:, None] * m
    v_cl = P / (P - 1) * (e ** 2).sum(1) / np.maximum(A, 1) ** 2
    v_bi = np.maximum(ph * (1 - ph) / np.maximum(A, 1), 1e-18)
    return np.where(X > 0, np.maximum(1.0, v_cl / v_bi), 1.0)


def ucb_cp_deff_est(m, x):
    """Clopper-Pearson on effective counts, with the design effect estimated from the data (ratio linearisation).
    Falls back to deff = 1 when there are no observed errors (the cluster variance is then unestimable)."""
    A, X = m.sum(1), x.sum(1)
    d = _deff_est(m, x)
    n_eff, x_eff = A / d, X / d
    return stats.beta.ppf(1 - ALPHA, x_eff + 1, np.maximum(n_eff - x_eff, 1e-9))


def ucb_cp_deff_assumed(m, x, rho_max):
    """As above, but the design effect is at least 1 + (m_eff - 1) * rho_max, where m_eff = sum(m^2)/sum(m).
    Valid only if the true intrapatient correlation is <= rho_max (an ASSUMPTION, not something the data certify)."""
    A, X = m.sum(1), x.sum(1)
    m_eff = (m.astype(float) ** 2).sum(1) / np.maximum(A, 1)
    d = np.maximum(_deff_est(m, x), 1 + (m_eff - 1) * rho_max)
    n_eff, x_eff = A / d, X / d
    return stats.beta.ppf(1 - ALPHA, x_eff + 1, np.maximum(n_eff - x_eff, 1e-9))


def ucb_boot(m, x, rng, n_boot=2000):
    """97.5th percentile of the pooled ratio over patient-level bootstrap resamples."""
    n_reps, P = m.shape
    out = np.empty(n_reps)
    for r in range(n_reps):
        idx = rng.integers(0, P, size=(n_boot, P))
        A = m[r][idx].sum(1)
        X = x[r][idx].sum(1)
        ok = A > 0
        out[r] = np.quantile(X[ok] / A[ok], 1 - ALPHA) if ok.any() else np.nan
    return out


def ucb_wald_t(m, x):
    """Cluster-robust (linearised) Wald bound with t(P-1) critical value. SE is 0 when there are no errors."""
    A, X = m.sum(1), x.sum(1)
    P = m.shape[1]
    ph = np.divide(X, A, out=np.zeros(len(A)), where=A > 0)
    e = x - ph[:, None] * m
    se = np.sqrt(P / (P - 1) * (e ** 2).sum(1)) / np.maximum(A, 1)
    return ph + stats.t.ppf(1 - ALPHA, P - 1) * se


_MU = np.exp(np.linspace(np.log(1e-4), np.log(0.30), 90))
_MU_W = np.gradient(_MU)  # flat prior on mu (density x width)
_RHO = np.array([0.001, 0.01, 0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5])


def ucb_bayes_bb(m, x, chunk=40):
    """Upper 97.5% posterior quantile of the population mean error rate mu under a hierarchical beta-binomial model:
    p_i ~ Beta(mu*s, (1-mu)*s), s = (1-rho)/rho, with mu ~ Uniform(1e-4, 0.30) and rho on a 10-point grid in [0.001, 0.5]
    with equal prior weight. These priors are a modelling choice, not a derived optimum."""
    n_reps, P = m.shape
    s = (1 - _RHO) / _RHO  # (R,)
    a = _MU[:, None] * s[None, :]  # (G, R)
    b = (1 - _MU)[:, None] * s[None, :]
    base = gammaln(a) + gammaln(b) - gammaln(a + b)  # (G, R)
    out = np.empty(n_reps)
    for c0 in range(0, n_reps, chunk):
        mm, xx = m[c0:c0 + chunk], x[c0:c0 + chunk]  # (C, P)
        C = len(mm)
        # log-lik over (C, G, R): sum_i [gl(x+a) + gl(m-x+b) - gl(m+s)] - P*base
        t1 = gammaln(xx[:, None, None, :] + a[None, :, :, None])
        t2 = gammaln((mm - xx)[:, None, None, :] + b[None, :, :, None])
        t3 = gammaln(mm[:, None, None, :] + s[None, None, :, None])
        ll = (t1 + t2 - t3).sum(-1) - P * base[None]
        ll -= ll.max(axis=(1, 2), keepdims=True)
        w = np.exp(ll).sum(2) * _MU_W[None, :]  # marginalise rho (equal weights), (C, G)
        cdf = np.cumsum(w, axis=1)
        cdf /= cdf[:, -1:]
        for k in range(C):
            out[c0 + k] = np.interp(1 - ALPHA, cdf[k], _MU)
    return out

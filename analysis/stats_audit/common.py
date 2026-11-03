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


def certified(ub, target=0.02):
    """Certification rule: an undefined bound (NaN) never certifies. Use this, not a bare `ub <= target`."""
    return np.where(np.isnan(ub), False, ub <= target)


def _ok_cluster(m):
    """Datasets for which a cluster-based bound is defined: at least one accepted field and at least two patients."""
    A = m.sum(1)
    return (A > 0) & (m.shape[1] >= 2)


def ucb_cp(m, x):
    """One-sided Clopper-Pearson upper limit on pooled counts (treats fields as independent). NaN if no accepted field."""
    A, X = m.sum(1), x.sum(1)
    ub = stats.beta.ppf(1 - ALPHA, X + 1, np.maximum(A - X, 1e-9))
    return np.where(A > 0, np.where(X >= A, 1.0, ub), np.nan)


def _deff_est(m, x):
    """DEFF_hat of specification 10.4.2 step 2: max(1, V_cl / V_bin) if X > 0 else 1. NaN where undefined (A = 0 or P < 2)."""
    A, X = m.sum(1), x.sum(1)
    P = m.shape[1]
    if P < 2:
        return np.full(len(A), np.nan)
    ph = np.divide(X, A, out=np.zeros(len(A)), where=A > 0)
    e = x - ph[:, None] * m
    v_cl = P / (P - 1) * (e ** 2).sum(1) / np.maximum(A, 1) ** 2
    v_bi = np.maximum(ph * (1 - ph) / np.maximum(A, 1), 1e-18)
    d = np.where(X > 0, np.maximum(1.0, v_cl / v_bi), 1.0)
    return np.where(A > 0, d, np.nan)


def _beta_ucb(x_eff, n_eff):
    """Beta-quantile upper limit Beta^-1(1 - alpha; x_eff + 1, n_eff - x_eff) with possibly fractional effective counts.
    It has the form of the Clopper-Pearson limit but is a continuous approximation: it does NOT inherit the exact coverage
    guarantee of the ordinary binomial limit. 1 if n_eff <= x_eff."""
    return np.where(n_eff - x_eff <= 0, 1.0, stats.beta.ppf(1 - ALPHA, x_eff + 1, np.maximum(n_eff - x_eff, 1e-9)))


def ucb_cp_deff_est(m, x):
    """Beta-quantile limit on effective counts, design effect estimated from the data (DEFF_hat). NaN where undefined.
    DEFF_hat = 1 when no error is observed."""
    A, X = m.sum(1), x.sum(1)
    d = _deff_est(m, x)
    return np.where(_ok_cluster(m), _beta_ucb(X / d, A / d), np.nan)


def ucb_cp_deff_assumed(m, x, rho_max):
    """Beta-quantile limit on effective counts with DEFF = max(DEFF_hat, 1 + (m_eff - 1) * rho_max), m_eff = sum(m^2)/sum(m).
    Valid only if the true intrapatient correlation is <= rho_max (an ASSUMPTION, not something the data certify), and, per
    the T2 audit (v0.3.3), not in general when accepted counts are informative about error propensity. NaN where undefined."""
    A, X = m.sum(1), x.sum(1)
    m_eff = (m.astype(float) ** 2).sum(1) / np.maximum(A, 1)
    d = np.maximum(_deff_est(m, x), 1 + (m_eff - 1) * rho_max)
    return np.where(_ok_cluster(m), _beta_ucb(X / d, A / d), np.nan)


def ucb_boot(m, x, rng, n_boot=2000):
    """97.5th percentile of the pooled ratio over patient-level bootstrap resamples.
    NaN when undefined: no accepted field, fewer than two patients, or NO observed incorrect field (every resample then has
    ratio 0, and a bound of 0 is not a valid upper bound: it must never certify)."""
    n_reps, P = m.shape
    out = np.full(n_reps, np.nan)
    if P < 2:
        return out
    for r in range(n_reps):
        if m[r].sum() == 0 or x[r].sum() == 0:
            continue
        idx = rng.integers(0, P, size=(n_boot, P))
        A = m[r][idx].sum(1)
        X = x[r][idx].sum(1)
        ok = A > 0
        if ok.any():
            out[r] = np.quantile(X[ok] / A[ok], 1 - ALPHA)
    return out


def ucb_wald_t(m, x):
    """Cluster-robust (linearised) Wald bound with t(P-1) critical value.
    NaN when undefined: no accepted field, fewer than two patients, or no observed incorrect field (the standard error is then
    0 and the 'bound' 0 is not valid; it must never certify)."""
    A, X = m.sum(1), x.sum(1)
    P = m.shape[1]
    if P < 2:
        return np.full(len(A), np.nan)
    ph = np.divide(X, A, out=np.zeros(len(A)), where=A > 0)
    e = x - ph[:, None] * m
    se = np.sqrt(P / (P - 1) * (e ** 2).sum(1)) / np.maximum(A, 1)
    ub = ph + stats.t.ppf(1 - ALPHA, P - 1) * se
    return np.where((A > 0) & (X > 0), ub, np.nan)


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
    return np.where(m.sum(1) > 0, out, np.nan)

"""v0.3.1 addendum simulations (statistics only; no benchmark generator, no model code, no data).

Three questions, each run separately:
  ratio   - does the design-effect bound (M6) keep its level when the number of accepted fields m_i is correlated with the
            patient's error propensity (so IAR is a ratio of totals, not a mean of equal-sized clusters)?
  source  - voices (or layouts/writers) as a source factor: bound validity for a FIXED-voice estimand versus a RANDOM-voice
            estimand, when the bound only models patient clustering.
  paired  - coverage of 95% two-sided intervals for a paired difference in review rate (ratio of totals) between two
            systems: patient percentile bootstrap, bootstrap-t, and a linearised cluster-robust Wald-t interval.

Usage: python sim_addendum.py <question> <reps> <out.csv>
Seeds come from numpy.random.SeedSequence, so a rerun with the same arguments reproduces the numbers. Single process.
"""
import csv
import sys

import numpy as np
from scipy import stats

from common import ALPHA, ucb_cp, ucb_cp_deff_assumed


def _lam(pi, p, gamma, norm):
    """Expected accepted fields of a patient with error propensity pi: 40 * clip((pi/p)^-gamma, 0.2, 5) / norm."""
    return 40.0 * np.clip((pi / p) ** (-gamma), 0.2, 5.0) / norm


def _norm(p, rho, gamma, seed=3):
    s = (1 - rho) / rho
    pi = np.random.default_rng(seed).beta(p * s, (1 - p) * s, size=400000)
    return float(np.clip((pi / p) ** (-gamma), 0.2, 5.0).mean())


def true_theta(p, rho, gamma):
    """Population IAR = E[pi * lam] / E[lam] (the ratio of expectations), for a given propensity scale p."""
    s = (1 - rho) / rho
    pi = np.random.default_rng(5).beta(p * s, (1 - p) * s, size=400000)
    w = np.clip((pi / p) ** (-gamma), 0.2, 5.0)
    return float((pi * w).mean() / w.mean())


def run_ratio(reps, out):
    rows = []
    for P in (45, 75):
        for rho in (0.02, 0.05, 0.10):
            for gamma in (-1.0, 0.0, 1.0):  # <0: error-prone patients get MORE accepted fields; >0: FEWER
                lo, hi = 1e-5, 0.2  # v0.3.2: the v0.3.1 lower limit 0.002 could not reach 2% when gamma = -1, rho = 0.10
                for _ in range(30):  # calibrate the propensity scale so that the population IAR is 2%
                    mid = (lo + hi) / 2
                    lo, hi = (lo, mid) if true_theta(mid, rho, gamma) > 0.02 else (mid, hi)
                p = (lo + hi) / 2
                th = true_theta(p, rho, gamma)
                at_target = abs(th - 0.02) < 0.0005
                norm = _norm(p, rho, gamma)
                rng = np.random.default_rng(np.random.SeedSequence([P, int(rho * 1000), int((gamma + 2) * 10)]))
                s = (1 - rho) / rho
                pi = rng.beta(p * s, (1 - p) * s, size=(reps, P))
                m = rng.poisson(_lam(pi, p, gamma, norm))
                x = rng.binomial(m, pi)
                m_eff = float((m.astype(float) ** 2).sum(1).mean() / m.sum(1).mean())
                for rho_max in (0.05, 0.10, 0.20):
                    ub = ucb_cp_deff_assumed(m, x, rho_max)
                    rows.append(dict(P=P, rho=rho, gamma=gamma, true_theta=round(th, 4), at_2pct=at_target, rho_max=rho_max,
                                     coverage=round(float(np.mean(ub >= th)), 4), m_eff=round(m_eff, 1)))
                rows.append(dict(P=P, rho=rho, gamma=gamma, true_theta=round(th, 4), at_2pct=at_target, rho_max="indep",
                                 coverage=round(float(np.mean(ucb_cp(m, x) >= th)), 4), m_eff=round(m_eff, 1)))
    write(rows, out)


def run_source(reps, out):
    """V = 10 voices, balanced over P = 75 patients. The voice multiplies the patient's error propensity by a gamma effect
    with coefficient of variation voice_cv (mean 1). The bound models patient clustering only (rho_max = 0.05).
    Coverage = P(UCB >= target) for two different targets:
      random-voice estimand: theta = p, the mean over the population of possible voices
      fixed-voice estimand:  theta = mean over patients of p * (realised voice effect), the voices actually in the benchmark"""
    rows = []
    P, V = 75, 10
    for p in (0.02, 0.05):
        for rho_pat in (0.02, 0.05):
            for cv_v in (0.0, 0.25, 0.5, 1.0):
                rng = np.random.default_rng(np.random.SeedSequence([int(p * 1000), int(rho_pat * 1000), int(cv_v * 100), 77]))
                voice = np.arange(P) % V
                s = (1 - rho_pat) / rho_pat
                if cv_v > 0:
                    k = 1 / cv_v ** 2
                    v_eff = rng.gamma(k, 1 / k, size=(reps, V))
                else:
                    v_eff = np.ones((reps, V))
                base = rng.beta(p * s, (1 - p) * s, size=(reps, P))
                pi = np.clip(base * v_eff[:, voice], 0, 1)
                m = rng.poisson(rng.gamma(4.0, 10.0, size=(reps, P)))
                x = rng.binomial(m, pi)
                ub = ucb_cp_deff_assumed(m, x, 0.05)
                th_fixed = p * v_eff[:, voice].mean(1)
                rows.append(dict(p=p, rho_patient=rho_pat, voice_cv=cv_v,
                                 coverage_random_voice_estimand=round(float(np.mean(ub >= p)), 4),
                                 coverage_fixed_voice_estimand=round(float(np.mean(ub >= th_fixed)), 4)))
    write(rows, out)


def boot_diff(m, nopp, r1, r2, rng, B=1000):
    """patient-level paired bootstrap of difference in review rates (ratio of totals). Returns percentile CI, t-CI."""
    P = len(nopp)
    idx = rng.integers(0, P, size=(B, P))
    d_b = r1[idx].sum(1) / nopp[idx].sum(1) - r2[idx].sum(1) / nopp[idx].sum(1)
    return np.quantile(d_b, [0.025, 0.975])


def run_paired(reps, out):
    rows = []
    for P in (15, 30, 75, 225):
        for rho_p, rho_s in ((0.05, 0.5), (0.20, 0.7)):  # cluster correlation of routing; correlation between systems
            for true_d in (0.0, -0.10):
                rng = np.random.default_rng(np.random.SeedSequence([P, int(rho_p * 100), int(rho_s * 100), int(-true_d * 100)]))
                cover = {"percentile": 0, "t_boot": 0, "wald_t": 0}
                widths = {"percentile": [], "t_boot": [], "wald_t": []}
                for r in range(reps):
                    nopp = rng.poisson(rng.gamma(4.0, 12.0, size=P)).clip(min=3)
                    s = (1 - rho_p) / rho_p
                    base = rng.beta(0.45 * s, 0.55 * s, size=P)  # patient routing propensity
                    z = rng.random(P)  # shared patient factor for pairing
                    p2 = np.clip(base + 0.0, 0.01, 0.99)
                    p1 = np.clip(base + true_d, 0.01, 0.99)
                    shared = rho_s
                    u = rng.random((P, 1))
                    # paired routing: field-level shared uniform with probability rho_s, else independent
                    r1 = np.zeros(P)
                    r2 = np.zeros(P)
                    for i in range(P):
                        n = nopp[i]
                        ush = rng.random(n)
                        a = np.where(rng.random(n) < shared, ush, rng.random(n))
                        b = np.where(rng.random(n) < shared, ush, rng.random(n))
                        r1[i] = np.sum(a < p1[i])
                        r2[i] = np.sum(b < p2[i])
                    N = nopp.sum()
                    d = r1.sum() / N - r2.sum() / N
                    # truth: ratio-of-expectations difference under the same law
                    truth = (np.sum(nopp * p1) - np.sum(nopp * p2)) / N
                    # wald-t, linearised
                    e = (r1 - r2) - d * nopp
                    se = np.sqrt(P / (P - 1) * (e ** 2).sum()) / N
                    tcrit = stats.t.ppf(0.975, P - 1)
                    lo_w, hi_w = d - tcrit * se, d + tcrit * se
                    # percentile bootstrap (B = 1000 here; the specification convention is >= 10,000)
                    lo_p, hi_p = boot_diff(None, nopp, r1, r2, rng)
                    # bootstrap-t
                    idx = rng.integers(0, P, size=(1000, P))
                    Nb = nopp[idx].sum(1)
                    db = (r1[idx].sum(1) - r2[idx].sum(1)) / Nb
                    eb = (r1[idx] - r2[idx]) - db[:, None] * nopp[idx]
                    seb = np.sqrt(P / (P - 1) * (eb ** 2).sum(1)) / Nb
                    tb = (db - d) / np.maximum(seb, 1e-12)
                    q_lo, q_hi = np.quantile(tb, [0.025, 0.975])
                    lo_t, hi_t = d - q_hi * se, d - q_lo * se
                    for k, (lo, hi) in (("percentile", (lo_p, hi_p)), ("t_boot", (lo_t, hi_t)), ("wald_t", (lo_w, hi_w))):
                        cover[k] += int(lo <= truth <= hi)
                        widths[k].append(hi - lo)
                for k in cover:
                    rows.append(dict(P=P, rho_routing=rho_p, rho_pair=rho_s, true_diff=true_d, method=k,
                                     coverage=round(cover[k] / reps, 3), mean_width=round(float(np.mean(widths[k])), 4)))
    write(rows, out)


def write(rows, out):
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("wrote", out, len(rows), "rows")


if __name__ == "__main__":
    q, reps, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    {"ratio": run_ratio, "source": run_source, "paired": run_paired}[q](reps, out)

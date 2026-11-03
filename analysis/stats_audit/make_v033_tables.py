"""Builds results/v033_tables.md from the v0.3.3 CSV files (tables quoted in docs/stage0/01c-statistical-addendum.md).

Cells are percentages with the Monte-Carlo standard error, `value ± se`. For false-certification rates (T1, T2) a cell is
marked `*` when it exceeds the nominal 2.5% by more than two standard errors.
"""
import csv
import os
import sys
from collections import OrderedDict

sys.stdout.reconfigure(encoding="utf-8")
R = "results/"


def load(f):
    return list(csv.DictReader(open(R + f, encoding="utf-8")))


def cell(f, se, flag=True):
    v = 100 * float(f)
    s = 100 * float(se)
    mark = "*" if flag and v - 2.5 > 2 * s else ""
    return f"{v:.1f} ± {s:.1f}{mark}"


out = []
# ---------------- T1 ----------------
rows = load("t1_voice_effects.csv")
out.append("### T1. False-certification rate at a 2.00% estimand with shared voice effects (4,000 runs; nominal at most 2.5%; `*` = above 2.5% by more than 2 SE)\n")
out.append("`ρ_param` is the base patient correlation fed to the generator. `ρ_cond` and `ρ_total` are the pooled patient-level correlations "
           "actually induced across the benchmark's voices (within-voice only, and within plus between-voice), computed from the clipped propensities. "
           "The estimand is the clipped, allocation-weighted target; `v0.3.2 target` is the unclipped target used in v0.3.2.\n")
out.append("| Scenario | Voices | ρ_param | Patients | Estimand | v0.3.2 target | ρ_cond | ρ_total | M6, ρ_max = ρ_param | M6, ρ_max = ρ_cond | M6, ρ_max = ρ_total | M6, ρ_max = 0.20 | DEFF_hat only |")
out.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
g = OrderedDict()
for r in rows:
    g.setdefault((r["scenario"], r["profile"], r["rho_param"], r["P"], r["estimand"], r["unclipped_target_v032"], r["rho_cond"], r["rho_total"]), {})[r["method"]] = r
for k, d in g.items():
    def c(m):
        return cell(d[m]["false_cert"], d[m]["mc_se"]) if m in d else "n/a"
    nz = lambda x: "n/a" if x == "nan" else f"{float(x):.4f}"
    out.append(f"| {k[0]} | {k[1]} | {k[2]} | {k[3]} | {float(k[4]) * 100:.2f}% | {nz(k[5])} | {nz(k[6])} | {nz(k[7])} | "
               f"{c('m6_rho_max=rho_param')} | {c('m6_rho_max=rho_cond')} | {c('m6_rho_max=rho_total')} | {c('m6_rho_max=0.20')} | {c('deff_hat_only')} |")
out.append("")
# ---------------- T2 ----------------
rows = load("t2_informative_counts.csv")
mech = {(r["P"], r["rho"], r["gamma"], r["method"]): r for r in load("t2_mechanism.csv")}
out.append("### T2. False-certification rate at a 2.00% estimand when accepted counts depend on error propensity (4,000 runs; boot_t 1,000 runs with B = 10,000; `*` = above 2.5% by more than 2 SE)\n")
out.append("γ < 0: error-prone patients contribute more accepted fields (adverse); γ = 0 neutral; γ > 0 fewer (favourable). `Var ratio` = empirical variance "
           "of the pooled IAR estimate over the variance implied by the M6 floor (above 1: the floor understates the variance). `DEFF exact` is the true "
           "design effect of the ratio estimator from a 3-million-patient sample; `floor` is 1 + (m_eff − 1) ρ.\n")
out.append("| Patients | ρ | γ | m_eff | Var ratio | DEFF exact | floor | M6, ρ_max = ρ | M6, ρ_max = 0.20 | DEFF_hat only | Wald-t | score-t | boot-t | M6, m_max floor | oracle: M6 with DEFF exact |")
out.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
g = OrderedDict()
for r in rows:
    g.setdefault((r["P"], r["rho"], r["gamma"]), {})[r["method"]] = r
for k, d in g.items():
    mm = mech[(k[0], k[1], k[2], "m6_rho_max=rho")]
    orc = mech[(k[0], k[1], k[2], "m6_floor=DEFF_exact(oracle)")]
    a = d["m6_rho_eq"]
    out.append(f"| {k[0]} | {k[1]} | {k[2]} | {a['m_eff']} | {a['var_ratio_vs_floor']} | {mm['deff_exact']} | {mm['deff_floor_rho']} | "
               + " | ".join(cell(d[m]["false_cert"], d[m]["mc_se"]) for m in ("m6_rho_eq", "m6_rho_0.20", "deff_hat_only", "wald_t", "score_t", "boot_t", "m6_mmax_floor"))
               + f" | {cell(orc['false_cert'], orc['mc_se'])} |")
out.append("")
# ---------------- T3 ----------------
if os.path.exists(R + "t3_paired_intervals.csv"):
    rows = load("t3_paired_intervals.csv")
    out.append("### T3. Coverage of 95% two-sided intervals for a paired difference in review rate (B = 10,000 bootstrap resamples; coverage ± Monte-Carlo SE)\n")
    out.append("Superpopulation estimand: the mean difference over the population of patients (clipping included). Conditional estimand: the difference for "
               "the realised patients. `Actual θ` is the superpopulation difference, which differs from the nominal one where clipping binds.\n")
    out.append("| Patients | routing ρ | pair corr | nominal diff | actual θ | reps | estimand | percentile bootstrap | bootstrap-t | cluster-robust Wald-t |")
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    g = OrderedDict()
    for r in rows:
        g.setdefault((r["P"], r["rho_routing"], r["rho_pair"], r["nominal_diff"], r["actual_theta_superpop"], r["reps"], r["estimand"]), {})[r["method"]] = r
    for k, d in g.items():
        out.append(f"| {k[0]} | {k[1]} | {k[2]} | {k[3]} | {float(k[4]):.4f} | {k[5]} | {k[6]} | "
                   + " | ".join(cell(d[m]["coverage"], d[m]["mc_se"], flag=False) for m in ("percentile", "boot_t", "wald_t")) + " |")
    out.append("")
open(R + "v033_tables.md", "w", encoding="utf-8").write("\n".join(out) + "\n")
print("\n".join(out))

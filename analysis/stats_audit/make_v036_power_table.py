"""v0.3.6: power of M6 as specified against the oracle bound quoted in v0.3 (no simulation is run; reads existing CSV files).

oracle  = results/sizing.csv, method cp_deff_known_rho: design effect from the TRUE rho, no DEFF_hat term (sim_sizing.ucb_known), 2,000 runs
M6      = results/fixed_threshold.csv, methods cp_deff_assumed_rho0.10 / cp_deff_assumed_rho0.20: DEFF = max(DEFF_hat, floor with the
          DECLARED rho_max), 2,000 runs. Same generator (accepted counts mean 40, gamma-distributed expected sizes, m_eff about 51).
Cells are percentages with the Monte-Carlo SE; a dagger marks a true rho above the declared rho_max (the bound is then outside its stated conditions).
Writes results/v036_power_table.md.   Usage (from analysis/stats_audit): python make_v036_power_table.py
"""
import csv
import math
import sys

sys.stdout.reconfigure(encoding="utf-8")
sz = list(csv.DictReader(open("results/sizing.csv", encoding="utf-8")))
ft = list(csv.DictReader(open("results/fixed_threshold.csv", encoding="utf-8")))
REPS = 2000


def cell(v, dag=False):
    return f"{100 * v:.0f} ± {100 * math.sqrt(v * (1 - v) / REPS):.1f}{'†' if dag else ''}"


def oracle(P, rho, p):
    return [float(x["certify_rate"]) for x in sz if x["P"] == str(P) and abs(float(x["rho"]) - rho) < 1e-9 and abs(float(x["p"]) - p) < 1e-9
            and x["method"] == "cp_deff_known_rho" and x["mean_acc"] == "40.0"][0]


def m6(P, rho, p, rmax):
    m = f"cp_deff_assumed_rho{rmax:.2f}"
    return [float(x["certify_rate"]) for x in ft if x["P"] == str(P) and x["model"] == "bb" and abs(float(x["rho"]) - rho) < 1e-9
            and abs(float(x["p"]) - p) < 1e-9 and x["method"] == m][0]


out = ["| Patients | True IAR | ρ | Oracle (true ρ, no DEFF_hat) | M6, ρ_max = 0.10 | M6, ρ_max = 0.20 |", "|---|---|---|---|---|---|"]
for P in (45, 75):
    for p in (0.01, 0.005):
        for rho in (0.02, 0.05, 0.10, 0.20):
            out.append(f"| {P} | {100 * p:g}% | {rho} | {cell(oracle(P, rho, p))} | {cell(m6(P, rho, p, 0.10), rho > 0.10)} | {cell(m6(P, rho, p, 0.20))} |")
text = "\n".join(out) + "\n"
open("results/v036_power_table.md", "w", encoding="utf-8").write(text)
print(text)

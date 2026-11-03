"""Builds results/addendum_tables.md from the addendum CSV files (tables quoted in docs/stage0/01c-statistical-addendum.md)."""
import csv
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding="utf-8")
R = "results/"


def pct(x):
    return f"{100 * float(x):.1f}%"


out = []
# ---- source ----
rows = list(csv.DictReader(open(R + "addendum_source.csv")))
out.append("### T1. Coverage of the patient-clustered bound when voices carry an effect (75 patients, 10 voices, rho_max = 0.05, 4,000 runs)\n")
out.append("| True IAR p | patient rho | voice effect CV | Coverage, fixed-voice estimand | Coverage, random-voice estimand |")
out.append("|---|---|---|---|---|")
for r in rows:
    out.append(f"| {float(r['p']):.2f} | {r['rho_patient']} | {r['voice_cv']} | {pct(r['coverage_fixed_voice_estimand'])} | {pct(r['coverage_random_voice_estimand'])} |")
out.append("")
# ---- ratio ----
rows = list(csv.DictReader(open(R + "addendum_ratio.csv")))
out.append("### T2. Coverage of the design-effect bound when accepted counts depend on error propensity (population IAR 2.00% in every row, 2,000 runs)\n")
out.append("gamma > 0: error-prone patients have fewer accepted fields (what confidence thresholding usually does); gamma < 0: more. "
           "`m_eff` is the mean realised sum(m^2)/sum(m). Coverage = P(bound >= true IAR); nominal 97.5%.\n")
out.append("| Patients | patient rho | gamma | true IAR | m_eff | rho_max = rho or next above | independent-field CP |")
out.append("|---|---|---|---|---|---|---|")
by = defaultdict(dict)
for r in rows:
    by[(r["P"], r["rho"], r["gamma"])][r["rho_max"]] = r
for (P, rho, g), d in by.items():
    rmax = next(k for k in ("0.05", "0.1", "0.2") if float(k) >= float(rho))
    a = d[rmax]
    assert a["at_2pct"] == "True", f"row not at 2%: {P} {rho} {g} {a['true_theta']}"  # v0.3.2: only nominal-2% rows are tabulated
    out.append(f"| {P} | {rho} | {g} | {float(a['true_theta']) * 100:.2f}% | {a['m_eff']} | {pct(a['coverage'])} (rho_max {rmax}) | {pct(d['indep']['coverage'])} |")
out.append("")
# ---- paired ----
rows = list(csv.DictReader(open(R + "addendum_paired.csv")))
out.append("### T3. Coverage of 95% two-sided intervals for a paired review-rate difference (500 runs per row; Monte-Carlo error about +/-1 point)\n")
out.append("| Patients | routing rho | pair corr | true diff | percentile bootstrap | bootstrap-t | cluster-robust Wald-t |")
out.append("|---|---|---|---|---|---|---|")
by = defaultdict(dict)
for r in rows:
    by[(r["P"], r["rho_routing"], r["rho_pair"], r["true_diff"])][r["method"]] = r
for k, d in by.items():
    out.append(f"| {k[0]} | {k[1]} | {k[2]} | {k[3]} | {pct(d['percentile']['coverage'])} | {pct(d['t_boot']['coverage'])} | {pct(d['wald_t']['coverage'])} |")
open(R + "addendum_tables.md", "w", encoding="utf-8").write("\n".join(out) + "\n")
print("\n".join(out))

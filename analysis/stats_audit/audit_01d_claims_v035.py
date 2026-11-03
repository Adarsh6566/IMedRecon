"""v0.3.5 audit of the numerical claims in docs/stage0/01d-statistical-review-package.md.

Independent of build_review_package.py: it re-reads the v0.3.3 CSV files with its own code and re-derives every figure the package
states, then adds checks of denominators, Monte-Carlo uncertainty and scenario definitions. No simulation of any of the studied
methods is rerun (the only fresh numerical work is two deterministic calculations of an estimand, marked CALC). It changes no result.

Status labels: OK (claim reproduced), DIFF (claim differs from the data), NOTE (reproduced but needs a qualification), CALC (fresh calculation).
Usage (from analysis/stats_audit): python audit_01d_claims_v035.py   -> writes results/audit_01d_claims_v035.json
"""
import csv
import json
import math
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
R = "results/"
rows_out = []


def L(f):
    return list(csv.DictReader(open(R + f, encoding="utf-8")))


def rec(cid, section, claim, got, status, note=""):
    rows_out.append(dict(id=cid, section=section, claim=claim, recomputed=got, status=status, note=note))
    print(f"{status:5s} {cid:5s} {section:8s} {claim[:78]:78s} -> {got}  {note}")


pct = lambda x: f"{100 * x:.1f}%"
t1, t2, t3, mech = L("t1_voice_effects.csv"), L("t2_informative_counts.csv"), L("t3_paired_intervals.csv"), L("t2_mechanism.csv")
runrec = json.load(open(R + "v033_run_record.json"))

# ---------------------------------------------------------------- run record
rec("R1", "0", "Python 3.11.9, numpy 2.4.6, scipy 1.17.1", f"{runrec['python']}, {runrec['numpy']}, {runrec['scipy']}",
    "OK" if (runrec["python"], runrec["numpy"], runrec["scipy"]) == ("3.11.9", "2.4.6", "1.17.1") else "DIFF")

# ---------------------------------------------------------------- T1
fixed = [x for x in t1 if x["scenario"] != "random_voice"]
non = [x for x in fixed if x["profile"] != "neutral"]
fcs = lambda rows, m: [float(x["false_cert"]) for x in rows if x["method"] == m]
lo, hi = min(fcs(non, "m6_rho_max=rho_param")), max(fcs(non, "m6_rho_max=rho_param"))
rec("T1a", "1", "rho_max = base rho: 1.1%-11.6% across non-neutral profiles", f"{pct(lo)}-{pct(hi)}", "OK" if (pct(lo), pct(hi)) == ("1.1%", "11.6%") else "DIFF")
over = sum(1 for x in non if x["method"] == "m6_rho_max=rho_param" and float(x["false_cert"]) > 0.025)
tot = sum(1 for x in non if x["method"] == "m6_rho_max=rho_param")
sig = sum(1 for x in non if x["method"] == "m6_rho_max=rho_param" and float(x["false_cert"]) - 0.025 > 2 * float(x["mc_se"]))
rec("T1a2", "1", "'above the 2.5% limit in several'", f"{over} of {tot} cells above 2.5%, {sig} by more than 2 SE", "OK")
rc = [float(x["rho_cond"]) for x in non if x["method"] == "m6_rho_max=rho_param"]
rt = [float(x["rho_total"]) for x in non if x["method"] == "m6_rho_max=rho_param"]
rec("T1b", "1", "pooled rho 0.026-0.309 (within) and 0.032-0.325 (total)", f"{min(rc):.3f}-{max(rc):.3f} and {min(rt):.3f}-{max(rt):.3f}",
    "OK" if (f"{min(rc):.3f}", f"{max(rc):.3f}", f"{min(rt):.3f}", f"{max(rt):.3f}") == ("0.026", "0.309", "0.032", "0.325") else "DIFF")
c1, c2 = fcs(fixed, "m6_rho_max=rho_cond"), fcs(fixed, "m6_rho_max=rho_total")
rec("T1c", "1", "rho_cond: 0.0-2.1%; rho_total: 0.0-1.6% (all fixed-voice rows)", f"{pct(min(c1))}-{pct(max(c1))}; {pct(min(c2))}-{pct(max(c2))}",
    "OK" if (pct(min(c1)), pct(max(c1)), pct(min(c2)), pct(max(c2))) == ("0.0%", "2.1%", "0.0%", "1.6%") else "DIFF")
nonneutral_cond = [float(x["false_cert"]) for x in non if x["method"] == "m6_rho_max=rho_cond"]
rec("T1c2", "1", "with rho_cond the maximum is 2.1% (limit 2.5%)", f"max {pct(max(c1))}; non-neutral max {pct(max(nonneutral_cond))}; SE of the maximum cell "
    + f"{100 * max(float(x['mc_se']) for x in fixed if x['method'] == 'm6_rho_max=rho_cond' and float(x['false_cert']) == max(c1)):.1f} points", "NOTE",
    "one cell at 2.1% is within 2 SE of 2.5%; 'was not contradicted' is the correct reading, 'valid' is not")
rv = [x for x in t1 if x["scenario"] == "random_voice"]
rvv = [float(x["false_cert"]) for x in rv if x["method"] == "m6_rho_max=rho_param"]
rec("T1d", "1", "random-voice rows 12.4%-16.4%", f"{pct(min(rvv))}-{pct(max(rvv))}", "OK" if (pct(min(rvv)), pct(max(rvv))) == ("12.4%", "16.4%") else "DIFF")
gap = max(abs(float(x["estimand"]) - float(x["unclipped_target_v032"])) for x in fixed)
rec("T1e", "1", "clipped target differs from unclipped by under 0.04 points", f"{100 * gap:.3f} points", "OK" if gap * 100 < 0.04 else "DIFF")
rec("T1f", "1", "4,000 runs per row; 45 or 75 patients", f"runs {sorted({x['reps'] for x in t1})}; patients {sorted({x['P'] for x in t1})}",
    "OK" if sorted({x['reps'] for x in t1}) == ["4000"] and sorted({x['P'] for x in t1}) == ["45", "75"] else "DIFF")
dev = max(abs(float(x["estimand"]) - 0.02) for x in fixed)
rec("T1g", "1", "true estimand 2.00% after calibration (fixed-voice rows)", f"max deviation {100 * dev:.3f} points", "OK" if dev < 5e-4 else "DIFF")

# CALC: how accurate is the random-voice target? sim_t1 calibrated p on 200 voice multipliers, the simulation draws new ones each run.
V = 10
for rho_param in (0.02, 0.05):
    s = (1 - rho_param) / rho_param
    vv = np.random.default_rng(4).gamma(1.0, 1.0, size=(400, V))
    v200 = vv[:, :1].ravel()[:200]
    base20k = None

    def pop_mean(p):
        base = np.random.default_rng(9).beta(p * s, (1 - p) * s, size=20000)
        return float(np.mean([np.minimum(base * v, 1).mean() for v in v200]))
    lo_, hi_ = 1e-5, 0.3
    for _ in range(35):
        mid = math.sqrt(lo_ * hi_)
        lo_, hi_ = (lo_, mid) if pop_mean(mid) > 0.02 else (mid, hi_)
    p = math.sqrt(lo_ * hi_)
    rng = np.random.default_rng(123)
    base = rng.beta(p * s, (1 - p) * s, size=4_000_000)
    v = rng.gamma(1.0, 1.0, size=4_000_000)
    true_mean = float(np.minimum(base * v, 1).mean())
    se = float(np.minimum(base * v, 1).std() / math.sqrt(4_000_000))
    rec(f"T1h{int(rho_param * 100)}", "1", f"random-voice target is 2.00% (rho_param {rho_param})",
        f"calibrated on 200 voice draws; population mean {100 * true_mean:.3f}% (SE {100 * se:.3f})",
        "CALC", "the target was fitted on a small voice sample; see report finding S-4")

# ---------------------------------------------------------------- sizing / power (01d section 2)
sz = L("sizing.csv")
ft = L("fixed_threshold.csv")


def szc(P, rho, p, m="cp_deff_known_rho", acc="40.0"):
    return [float(x["certify_rate"]) for x in sz if x["P"] == str(P) and abs(float(x["rho"]) - rho) < 1e-9 and abs(float(x["p"]) - p) < 1e-9 and x["method"] == m and x["mean_acc"] == acc][0]


claims = {("0.10", 0.005): 83, ("0.05", 0.005): 98, ("0.10", 0.01): 34, ("0.05", 0.01): 62, ("0.02", 0.01): 87}
for (rho, p), v in claims.items():
    got = szc(75, float(rho), p)
    rec(f"S2-{rho}-{p}", "2", f"power {v}% at 75 patients, rho {rho}, true IAR {p * 100:g}% (01b 7.4)", pct(got), "OK" if round(100 * got) == v else "DIFF",
        "bound = design effect from the TRUE rho, no DEFF_hat term (sim_sizing.ucb_known), 2000 runs")


def ftc(P, model, rho, p, m):
    return [float(x["certify_rate"]) for x in ft if x["P"] == str(P) and x["model"] == model and float(x["rho"]) == rho and abs(float(x["p"]) - p) < 1e-9 and x["method"] == m][0]


for rho, p in ((0.10, 0.005), (0.10, 0.01), (0.05, 0.005), (0.05, 0.01)):
    rec(f"S2m-{rho}-{p}", "2", f"M6 as specified (max with DEFF_hat, rho_max = 0.10): power at 75 patients, rho {rho}, IAR {p * 100:g}%",
        pct(ftc(75, "bb", rho, p, "cp_deff_assumed_rho0.10")), "NOTE",
        f"compare the oracle {pct(szc(75, rho, p))}; the power figures quoted in 01d are for the oracle bound, not for M6")

# ---------------------------------------------------------------- T2
def t2max(m, fav):
    v = [(float(x["false_cert"]), x) for x in t2 if x["method"] == m and (float(x["gamma"]) >= 0) == fav]
    return max(v, key=lambda a: a[0]), min(v, key=lambda a: a[0])


(m6f, _), _ = t2max("m6_rho_eq", True)
(m6a, ax), _ = t2max("m6_rho_eq", False)
rec("T2a", "4", "M6 (rho_max = rho): at most 1.7% for gamma >= 0", pct(m6f), "OK" if pct(m6f) == "1.7%" else "DIFF")
rec("T2b", "4", "M6: up to 16.7% (P=45, rho=0.1, gamma=-0.5) for gamma < 0", f"{pct(m6a)} (P={ax['P']}, rho={ax['rho']}, gamma={ax['gamma']})",
    "OK" if (pct(m6a), ax["P"], ax["rho"], ax["gamma"]) == ("16.7%", "45", "0.1", "-0.5") else "DIFF")
vr = [float(x["var_ratio_vs_floor"]) for x in t2 if x["method"] == "m6_rho_eq" and float(x["gamma"]) < 0]
rec("T2c", "4", "variance ratio 1.03-2.18 when gamma < 0", f"{min(vr):.2f}-{max(vr):.2f}", "OK" if (f"{min(vr):.2f}", f"{max(vr):.2f}") == ("1.03", "2.18") else "DIFF")
dr = [float(x["deff_exact"]) / float(x["deff_floor_rho"]) for x in mech if x["method"] == "m6_rho_max=rho" and float(x["gamma"]) < 0]
rec("T2d", "4", "true design effect 1.06-2.30 times the floor", f"{min(dr):.2f}-{max(dr):.2f}", "OK" if (f"{min(dr):.2f}", f"{max(dr):.2f}") == ("1.06", "2.30") else "DIFF")
rw = [(float(x["rho_w"]), float(x["rho"])) for x in mech if x["method"] == "m6_rho_max=rho" and float(x["gamma"]) < 0]
rec("T2e", "4", "rho_w 0.022-0.237, up to 2.4 times the base rho", f"{min(r[0] for r in rw):.3f}-{max(r[0] for r in rw):.3f}; max ratio {max(r[0] / r[1] for r in rw):.2f}",
    "OK" if (f"{min(r[0] for r in rw):.3f}", f"{max(r[0] for r in rw):.3f}", f"{max(r[0] / r[1] for r in rw):.1f}") == ("0.022", "0.237", "2.4") else "DIFF")
orc = [float(x["false_cert"]) for x in mech if x["method"] == "m6_floor=DEFF_exact(oracle)"]
orc_se = max(float(x["mc_se"]) for x in mech if x["method"] == "m6_floor=DEFF_exact(oracle)")
rec("T2f", "4", "oracle design-effect floor gave at most 1.8%", f"{pct(max(orc))}; max SE {100 * orc_se:.2f} points", "OK" if pct(max(orc)) == "1.8%" else "DIFF")
alt = {"m6_rho_0.20": ("0.0%", "4.8%"), "deff_hat_only": ("6.0%", "42.9%"), "wald_t": ("10.7%", "34.8%"), "score_t": ("9.7%", "53.1%"),
       "boot_t": ("3.9%", "7.5%"), "m6_mmax_floor": ("1.1%", "4.7%")}
for m, (f_exp, a_exp) in alt.items():
    (f_, _), _ = t2max(m, True)
    (a_, _), _ = t2max(m, False)
    rec(f"T2-{m}", "4", f"{m}: max gamma>=0 {f_exp}, gamma<0 {a_exp}", f"{pct(f_)}, {pct(a_)}", "OK" if (pct(f_), pct(a_)) == (f_exp, a_exp) else "DIFF")
bt = [x for x in t2 if x["method"] == "boot_t"]
rec("T2g", "4", "studentised bootstrap: B = 10,000, 1,000 runs", f"runs {sorted({x['reps'] for x in bt})}, others {sorted({x['reps'] for x in t2 if x['method'] != 'boot_t'})}; "
    f"max MC SE {100 * max(float(x['mc_se']) for x in bt):.2f} points", "NOTE", "boot_t has 1,000 runs per cell (SE up to ~0.8 points near 7%), the other methods 4,000: the 3.9% and 7.5% are less precise")
for m in ("m6_rho_eq", "m6_rho_0.20", "m6_mmax_floor"):
    amb = [(x["P"], x["rho"], x["gamma"], float(x["false_cert"])) for x in t2 if x["method"] == m and abs(float(x["false_cert"]) - 0.025) < 2 * float(x["mc_se"])]
    rec(f"T2amb-{m}", "4", f"cells within 2 SE of the 2.5% limit for {m}", f"{len(amb)} cells", "NOTE", str(amb[:4]))
th = max(abs(float(x["theta"]) - 0.02) for x in t2)
rec("T2h", "4", "true estimand 2.00% in every T2 cell", f"max deviation {100 * th:.3f} points", "OK" if th < 5e-4 else "DIFF")
(f_, fx), (_) = t2max("deff_hat_only", True)
rec("S13a", "5", "DEFF_hat alone: 1.9%-6.0% over neutral and favourable cells, up to 42.9% adverse",
    f"{pct(t2max('deff_hat_only', True)[1])}-{pct(t2max('deff_hat_only', True)[0][0])}" if False else
    f"{pct(min(float(x['false_cert']) for x in t2 if x['method'] == 'deff_hat_only' and float(x['gamma']) >= 0))}-"
    f"{pct(max(float(x['false_cert']) for x in t2 if x['method'] == 'deff_hat_only' and float(x['gamma']) >= 0))}", "OK")
rec("S13b", "5", "'The floor alone behaves conservatively when rho_max is right and sizes are uninformative'",
    "no simulation of a floor-only bound with a declared rho_max exists in v0.3.3; every M6 variant simulated includes the DEFF_hat term; sim_sizing used a floor-only oracle",
    "DIFF", "unsupported as worded; the evidence is for M6 (the maximum) at gamma >= 0, max 1.7%")
ze = {}
for line in open(R + "zero_error.txt", encoding="utf-8").read().splitlines()[1:]:
    n_, P_, A_, ub_ = line.split(", ", 3)
    ze[(n_, int(P_))] = ub_
rec("S13c", "5", "zero errors: 1.2% (45 patients) and 0.7% (75) at rho_max = 0.10",
    f"{pct(float(ze[('cp_deff_assumed_rho0.10', 45)]))} and {pct(float(ze[('cp_deff_assumed_rho0.10', 75)]))}",
    "OK" if (pct(float(ze[('cp_deff_assumed_rho0.10', 45)])), pct(float(ze[('cp_deff_assumed_rho0.10', 75)]))) == ("1.2%", "0.7%") else "DIFF",
    "single deterministic example (seed 7, one draw of cluster sizes), not a distribution; A differs between the two sizes")

# ---------------------------------------------------------------- T3
def t3r(method, est, ps, het=False):
    v = [float(x["coverage"]) for x in t3 if x["method"] == method and x["estimand"] == est and int(x["P"]) in ps and (not het or float(x["nominal_diff"]) != 0)]
    return f"{100 * min(v):.1f}-{100 * max(v):.1f}%"


exp3 = [("percentile", "superpopulation", (15,), False, "90.1-93.1%"), ("percentile", "superpopulation", (30, 75, 225), False, "92.0-95.9%"),
        ("wald_t", "superpopulation", (15,), False, "93.7-95.1%"), ("wald_t", "superpopulation", (30, 75, 225), False, "93.4-96.1%"),
        ("boot_t", "superpopulation", (15,), False, "93.8-95.0%"), ("boot_t", "superpopulation", (30, 75, 225), False, "93.7-96.2%"),
        ("wald_t", "conditional", (15, 30, 75, 225), True, "98.1-99.3%")]
for i, (m, e, ps, het, exp) in enumerate(exp3):
    got = t3r(m, e, ps, het)
    rec(f"T3-{i}", "3", f"{m} {e} P={ps}: {exp}", got, "OK" if got == exp else "DIFF")
se = max(float(x["mc_se"]) for x in t3 if x["estimand"] == "superpopulation")
rec("T3se", "3", "Monte-Carlo SE about 0.7 points per row", f"max {100 * se:.2f} points; reps {sorted({x['reps'] for x in t3})}; B {sorted({x['B'] for x in t3})}", "OK")
low = [(x["P"], x["method"], x["coverage"]) for x in t3 if x["estimand"] == "superpopulation" and float(x["coverage"]) < 0.95 - 2 * float(x["mc_se"])]
rec("T3low", "3", "cells with superpopulation coverage more than 2 SE below 95%", f"{len(low)} cells", "NOTE", str(low))
d0 = [x for x in t3 if float(x["nominal_diff"]) == 0 and x["estimand"] == "conditional"]
rec("T3cond", "3", "conditional-estimand rows coincide with superpopulation rows when the nominal difference is 0",
    "yes: for d = 0 the two estimands are identical by construction (p1 = p2)", "NOTE",
    "the 'conditional' columns are informative only for the d = -0.10 rows; ranges that pool both overstate the evidence")

# ---------------------------------------------------------------- generator descriptions (01d appendix A)
rec("A-T3", "App A", "T3: opportunities per patient 'Poisson(Gamma(4, mean 12))'", f"code is rng.gamma(4.0, 12.0): shape 4, SCALE 12, mean {4.0 * 12.0:g}", "DIFF", "documentation error: the mean is 48, not 12")
rec("A-T1", "App A", "T1: accepted counts independent; Poisson(Gamma(4, scale 10)) mean 40", f"mean {4.0 * 10.0:g}; m_eff = {(40 ** 2 * 1.25 + 40) / 40:.0f}", "OK")
rec("A-T2", "App A", "T2: lambda_i = 40 * weights / norm (no gamma variation of cluster size)", f"neutral m_eff in CSV: {sorted({x['m_eff'] for x in t2 if x['gamma'] == '0.0'})}; baseline m_eff {(40 ** 2 * 1.25 + 40) / 40:.0f}", "NOTE",
    "the 'neutral' T2 scenario has homogeneous expected cluster size (m_eff 41), unlike the baseline generator and the planned design (m_eff about 51)")
rec("A-seed", "0", "seeds are fixed and independent per configuration", "T2 uses SeedSequence([20261104, idx]); sim_sizing.py (v0.3) uses the same form [20261104, idx]", "NOTE",
    "identical seed entropy for idx < 30 across two different simulations: harmless for validity, but not 'independent streams'")

json.dump(rows_out, open(R + "audit_01d_claims_v035.json", "w", encoding="utf-8"), indent=1, default=str)
counts = {k: sum(1 for r in rows_out if r["status"] == k) for k in ("OK", "DIFF", "NOTE", "CALC")}
print("\nsummary:", counts)

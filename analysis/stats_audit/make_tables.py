"""Build the markdown tables quoted in docs/stage0/01b-statistical-design.md from the simulation CSVs.

Every number in that document comes from these files. Usage: python make_tables.py  (run from this folder)
"""
import csv
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
OUT = {}


def load(path, floats):
    if not os.path.exists(path):
        return None
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    for r in rows:
        for k in floats:
            if k in r:
                r[k] = float(r[k])
    return rows


def pct(x, d=1):
    return "n/a" if x != x else f"{100 * x:.{d}f}%"


def scen(r):
    return "contam" if r["model"] == "contam" else f"{float(r['rho']):.2f}"


METHOD_LABEL = {
    "cp_indep": "CP, independent",
    "boot_pct": "Patient bootstrap, percentile",
    "max_cp_boot(v0.2)": "**max(CP, bootstrap) (v0.2 rule)**",
    "wald_cluster_t": "Cluster-robust Wald, t",
    "cp_deff_est": "CP, estimated design effect",
    "cp_deff_assumed_rho0.10": "CP, design effect assumed rho_max = 0.10",
    "cp_deff_assumed_rho0.20": "CP, design effect assumed rho_max = 0.20",
    "bayes_betabin": "Hierarchical beta-binomial (Bayes)",
}
ORDER = ["cp_indep", "boot_pct", "max_cp_boot(v0.2)", "wald_cluster_t", "cp_deff_est",
         "cp_deff_assumed_rho0.10", "cp_deff_assumed_rho0.20", "bayes_betabin"]

ft = load("results/fixed_threshold.csv", ["P", "p", "certify_rate", "cover_rate", "mean_ucb", "zero_rate", "n_reps"])
if ft:
    cols = ["0.00", "0.02", "0.05", "0.10", "0.20", "0.40", "contam"]
    for P in (45, 75):
        lines = [f"| Method | " + " | ".join(("rho = " + c) if c != "contam" else "contaminated" for c in cols) + " |",
                 "|---|" + "---|" * len(cols)]
        for m in ORDER:
            vals = []
            for c in cols:
                r = [x for x in ft if x["P"] == P and x["method"] == m and x["p"] == 0.02 and scen(x) == c][0]
                vals.append(pct(r["certify_rate"]))
            lines.append(f"| {METHOD_LABEL[m]} | " + " | ".join(vals) + " |")
        OUT[f"typeI_P{P}"] = "\n".join(lines)
    for P in (45, 75):
        for rho in ("0.05", "0.10", "0.20"):
            lines = [f"| Method | true IAR 1.5% | 1.0% | 0.75% | 0.5% |", "|---|---|---|---|---|"]
            for m in ORDER:
                if m in ("boot_pct", "wald_cluster_t"):
                    continue
                v = []
                for p in (0.015, 0.01, 0.0075, 0.005):
                    r = [x for x in ft if x["P"] == P and x["method"] == m and x["p"] == p and scen(x) == rho][0]
                    v.append(pct(r["certify_rate"], 0))
                lines.append(f"| {METHOD_LABEL[m]} | " + " | ".join(v) + " |")
            OUT[f"power_P{P}_rho{rho}"] = "\n".join(lines)
    lines = ["| Method | rho = 0.05 | 0.10 | 0.20 | 0.40 | contaminated |", "|---|---|---|---|---|---|"]
    for m in ORDER:
        v = []
        for c in ("0.05", "0.10", "0.20", "0.40", "contam"):
            r = [x for x in ft if x["P"] == 45 and x["method"] == m and x["p"] == 0.01 and scen(x) == c][0]
            v.append(pct(r["cover_rate"], 1))
        lines.append(f"| {METHOD_LABEL[m]} | " + " | ".join(v) + " |")
    OUT["coverage_P45_p1"] = "\n".join(lines)

ze = "results/zero_error.txt"
if os.path.exists(ze):
    rows = [l.strip().split(", ", 3) for l in open(ze, encoding="utf-8").read().splitlines()[1:] if l.strip()]
    d = {}
    for name, P, A, ub in rows:
        d.setdefault(name, {})[int(P)] = (int(A), float("nan") if ub.startswith("undefined") else float(ub))
    lines = ["| Method | 45 patients (A = %d) | 75 patients (A = %d) |" % (d["cp_indep"][45][0], d["cp_indep"][75][0]), "|---|---|---|"]
    for m in ORDER:
        if m in d:
            f = lambda v: "undefined (never certifies)" if v != v else pct(v, 2)
            lines.append(f"| {METHOD_LABEL[m]} | {f(d[m][45][1])} | {f(d[m][75][1])} |")
    OUT["zero_error"] = "\n".join(lines)

sz = load("results/sizing.csv", ["P", "rho", "p", "mean_acc", "certify_rate"])
if sz:
    ora = [r for r in sz if r["method"] == "cp_deff_known_rho"]
    Ps = sorted({r["P"] for r in ora})
    # type I of the oracle method
    worst = max(r["certify_rate"] for r in ora if r["p"] == 0.02 and r["rho"] > 0)
    OUT["oracle_typeI_max"] = pct(worst)
    for acc in (40.0, 15.0):
        lines = ["| true IAR | rho | " + " | ".join(f"P = {int(P)}" for P in Ps) + " |", "|---|---|" + "---|" * len(Ps)]
        for p in (0.01, 0.0075, 0.005):
            for rho in (0.02, 0.05, 0.10, 0.20):
                v = []
                for P in Ps:
                    r = [x for x in ora if x["mean_acc"] == acc and x["P"] == P and x["rho"] == rho and x["p"] == p][0]
                    v.append(pct(r["certify_rate"], 0))
                lines.append(f"| {pct(p, 2)} | {rho:.2f} | " + " | ".join(v) + " |")
        OUT[f"sizing_acc{int(acc)}"] = "\n".join(lines)
    # minimum patients for 80% power
    lines = ["| true IAR | rho = 0.02 | 0.05 | 0.10 | 0.20 |", "|---|---|---|---|---|"]
    for acc in (40.0,):
        for p in (0.01, 0.0075, 0.005):
            v = []
            for rho in (0.02, 0.05, 0.10, 0.20):
                ok = [P for P in Ps if [x for x in ora if x["mean_acc"] == acc and x["P"] == P and x["rho"] == rho and x["p"] == p][0]["certify_rate"] >= 0.80]
                v.append(str(int(min(ok))) if ok else f"> {int(max(Ps))}")
            lines.append(f"| {pct(p, 2)} | " + " | ".join(v) + " |")
    OUT["min_patients_80"] = "\n".join(lines)
    bb = [r for r in sz if r["method"] == "bayes_betabin"]
    if bb:
        lines = ["| true IAR | " + " | ".join(f"P = {int(P)}" for P in Ps) + " |", "|---|" + "---|" * len(Ps)]
        for p in (0.02, 0.01, 0.0075, 0.005):
            v = []
            for P in Ps:
                r = [x for x in bb if x["P"] == P and x["p"] == p]
                v.append(pct(r[0]["certify_rate"], 1 if p == 0.02 else 0) if r else "n/a")
            lines.append(f"| {pct(p, 2)} | " + " | ".join(v) + " |")
        OUT["sizing_bayes_rho10"] = "\n".join(lines)

SEL_FLOATS = ["c_star", "phi", "p_qualify", "mean_cov_sel", "p_sel_truly_bad", "p_certified", "p_false_cert", "p_cert_given_qual"]
sel = []
for path, default_pv in (("results/selection.csv", None),):
    part = load(path, SEL_FLOATS)
    if part:
        have = {(r["c_star"], r["phi"], r.get("n_val_patients", default_pv), r["val_bound"], r["test_bound"], r["procedure"]) for r in sel}
        for r in part:
            r["n_val_patients"] = int(r.get("n_val_patients") or default_pv)
            key = (r["c_star"], r["phi"], r["n_val_patients"], r["val_bound"], r["test_bound"], r["procedure"])
            if key not in have:
                sel.append(r)
                have.add(key)
if sel:
    show = [("cp_indep", "cp_indep", "naive"),
            ("cp_deff_est", "cp_deff_est", "naive"), ("cp_deff_est", "cp_deff_est", "naive_1.5"),
            ("cp_deff_est", "cp_deff_est", "fixed_seq_from5%"), ("cp_deff_est", "cp_deff_est", "fixed_seq_from25%"),
            ("cp_deff_est", "cp_deff_assumed_rho0.10", "naive"), ("cp_deff_est", "cp_deff_assumed_rho0.10", "naive_1.5"),
            ("cp_deff_assumed_rho0.10", "cp_deff_assumed_rho0.10", "naive"), ("cp_deff_assumed_rho0.10", "cp_deff_assumed_rho0.10", "naive_1.5"),
            ("cp_deff_assumed_rho0.10", "cp_deff_assumed_rho0.10", "fixed_seq_from25%"),
            ("cp_deff_est", "bayes_betabin", "naive")]
    for cs, phi in ((0.7, 0.0), (0.7, 10.0), (0.5, 10.0)):
        lines = ["| Screening patients | Screening bound → test bound | Procedure | P(qualifies) | Mean coverage chosen | P(chosen τ truly violates 2%) | P(test certifies) | P(test certifies a violating τ) |",
                 "|---|---|---|---|---|---|---|---|"]
        for pv in (45, 225):
            for (vm, tm, proc) in show:
                r = [x for x in sel if x["c_star"] == cs and x["phi"] == phi and x["n_val_patients"] == pv and x["val_bound"] == vm and x["test_bound"] == tm and x["procedure"] == proc]
                if not r:
                    continue
                r = r[0]
                lines.append(f"| {pv} | {vm} → {tm} | {proc} | {pct(r['p_qualify'], 0)} | {pct(r['mean_cov_sel'], 0)} | {pct(r['p_sel_truly_bad'], 0)} | {pct(r['p_certified'], 0)} | {pct(r['p_false_cert'], 1)} |")
        OUT[f"sel_c{int(cs * 100)}_phi{int(phi)}"] = chr(10).join(lines)

with open("results/tables.md", "w", encoding="utf-8") as f:
    for k, v in OUT.items():
        f.write(f"<!-- {k} -->\n{v}\n\n")
print("tables:", ", ".join(OUT))

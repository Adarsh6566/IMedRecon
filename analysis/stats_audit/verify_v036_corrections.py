"""v0.3.6: verify every corrected number against its source CSV and check that the superseded wording is gone.
Independent of the builders: it re-reads fixed_threshold.csv, sizing.csv, t2_informative_counts.csv, the audit JSON, and parses the documents.
Usage (from analysis/stats_audit): python verify_v036_corrections.py   (exit 1 on failure)"""
import csv
import json
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
D = "../../docs/stage0/"
FILES = ("01d-statistical-review-package.md", "01b-statistical-design.md", "01-benchmark-specification.md",
         "01c-statistical-addendum.md", "02e-owner-decision-register.md", "02f-scorer-policy-resolutions.md")
txt = {f: open(D + f, encoding="utf-8").read() for f in FILES}
fails = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  " + str(detail)))
    if not ok:
        fails.append(name)


sz = list(csv.DictReader(open("results/sizing.csv", encoding="utf-8")))
ft = list(csv.DictReader(open("results/fixed_threshold.csv", encoding="utf-8")))
t2 = list(csv.DictReader(open("results/t2_informative_counts.csv", encoding="utf-8")))
audit = {a["id"]: a for a in json.load(open("results/audit_01d_claims_v035.json", encoding="utf-8"))}


def orc(P, rho, p):
    return [float(x["certify_rate"]) for x in sz if x["P"] == str(P) and abs(float(x["rho"]) - rho) < 1e-9 and abs(float(x["p"]) - p) < 1e-9
            and x["method"] == "cp_deff_known_rho" and x["mean_acc"] == "40.0"][0]


def m6(P, rho, p, rmax):
    return [float(x["certify_rate"]) for x in ft if x["P"] == str(P) and x["model"] == "bb" and abs(float(x["rho"]) - rho) < 1e-9
            and abs(float(x["p"]) - p) < 1e-9 and x["method"] == "cp_deff_assumed_rho%.2f" % rmax][0]


pc1 = lambda v: "%.1f%%" % (100 * v)
d01 = txt["01d-statistical-review-package.md"]
b = txt["01b-statistical-design.md"]
spec = txt["01-benchmark-specification.md"]
e02 = txt["02e-owner-decision-register.md"]

# S-1: figures quoted in prose
for label, val in (("83.0%", orc(75, 0.10, 0.005)), ("78.8%", m6(75, 0.10, 0.005, 0.10)), ("33.6%", orc(75, 0.10, 0.01)),
                   ("32.6%", m6(75, 0.10, 0.01, 0.10)), ("97.5%", orc(75, 0.05, 0.005)), ("86.4%", m6(75, 0.05, 0.005, 0.10)),
                   ("62.1%", orc(75, 0.05, 0.01)), ("24.9%", m6(75, 0.05, 0.01, 0.10))):
    check("01d quotes %s and the CSV gives %s" % (label, pc1(val)), pc1(val) == label and label in d01)
check("11-point and 37-point differences", round(100 * (orc(75, 0.05, 0.005) - m6(75, 0.05, 0.005, 0.10))) == 11
      and round(100 * (orc(75, 0.05, 0.01) - m6(75, 0.05, 0.01, 0.10))) == 37)
check("1-4 points lost with rho_max = rho", 0.9 < 100 * (orc(75, 0.10, 0.005) - m6(75, 0.10, 0.005, 0.10)) < 4.3
      and 0.9 < 100 * (orc(75, 0.10, 0.01) - m6(75, 0.10, 0.01, 0.10)) < 4.3)
tab = open("results/v036_power_table.md", encoding="utf-8").read().strip()
check("power table rows present verbatim in 01d", all(l in d01 for l in tab.splitlines()[2:]))
check("power table present verbatim in 01b", tab in b)
rows = [l.split("|")[1:-1] for l in tab.splitlines()[2:]]
ok = True
for r in rows:
    P, p, rho = int(r[0]), float(r[1].strip().rstrip("%")) / 100, float(r[2])
    exp = (round(100 * orc(P, rho, p)), round(100 * m6(P, rho, p, 0.10)), round(100 * m6(P, rho, p, 0.20)))
    got = tuple(int(re.match(r"\s*(\d+)", c).group(1)) for c in r[3:6])
    ok = ok and exp == got
check("all %d table cells equal the CSV values (rounded)" % len(rows), ok and len(rows) == 16)
check("01b 7.3 quotes M6 51% and 15% at 45 patients",
      round(100 * m6(45, 0.10, 0.005, 0.10)) == 51 and round(100 * m6(45, 0.10, 0.01, 0.10)) == 15 and "51% and 15%" in b)
check("01b 7.4 quotes 79%/33% and 86%/25%",
      (round(100 * m6(75, 0.10, 0.005, 0.10)), round(100 * m6(75, 0.10, 0.01, 0.10)), round(100 * m6(75, 0.05, 0.005, 0.10)),
       round(100 * m6(75, 0.05, 0.01, 0.10))) == (79, 33, 86, 25)
      and "79% at a true IAR of 0.5% and 33% at 1%" in b and "86% and 25%" in b)
check("02e quotes 33%, 25%, 79%, 86%", all(x in e02 for x in ("33%", "25%", "79%", "86%")))
# S-4
check("S-4 realised targets 1.972 / 1.979 (audit JSON) stated in 01d and 01c",
      "1.972" in audit["T1h2"]["recomputed"] and "1.979" in audit["T1h5"]["recomputed"] and "1.972%" in d01 and "1.979%" in d01
      and "1.972%" in txt["01c-statistical-addendum.md"])
# S-3, S-5
check("S-3 gamma mean 4 x 12 = 48 stated; 'mean 12' removed", "scale 12" in d01 and "mean of 48" in d01 and "mean 12)" not in d01)
m_neutral = sorted({float(x["m_eff"]) for x in t2 if x["gamma"] == "0.0"})
m_fav = [float(x["m_eff"]) for x in t2 if float(x["gamma"]) >= 0]
check("S-5 neutral m_eff = 41, favourable range, baseline 51",
      m_neutral == [41.0] and "%d–%d" % (round(min(m_fav)), round(max(m_fav))) in d01 and (40 ** 2 * 1.25 + 40) / 40 == 51 and "`m_eff` = 41" in d01,
      (m_neutral, min(m_fav), max(m_fav)))
# wording
check("S-2 old sentence removed", "The floor alone behaves conservatively" not in d01 and "No bound consisting of the floor alone was simulated" in d01)
check("S-8 'is valid in the neutral scenarios' removed", "valid in the neutral scenarios" not in d01)
for f in ("01d-statistical-review-package.md", "01c-statistical-addendum.md", "01-benchmark-specification.md"):
    body = txt[f].split("## 8. Corrections made in v0.3.6")[0]  # the corrections table itself quotes the old phrases
    check("'valid only if' / 'cannot be shown valid' removed from " + f, "valid only if" not in body and "cannot be shown valid" not in body)
check("01b: 'valid in those', 'valid-ish', 'both valid and powerful', 'invalid ones' removed",
      all(x not in b for x in ("(valid in those)", "valid-ish", "both valid and powerful", "are the invalid ones", "Each method that is valid")))
check("specification qualifies the power figures as oracle (10.4.2, C2, C13)", spec.count("oracle bound") >= 3)
check("02e covers E1, E4, E14, E15, E17, TR-24, TR-P2, TR-P3, R1, C13",
      all(x in e02 for x in ("### 1.4 E1", "### 1.5 E4", "### 1.6 E14", "### 1.7 E15", "E17", "TR-24", "TR-P2", "TR-P3", "R1", "C13")))
check("02f covers TR-01, TR-04, TR-06, TR-16, TR-24", all("## %d. TR-" % i in txt["02f-scorer-policy-resolutions.md"] for i in range(2, 7)))
print("\n%d failure(s)" % len(fails) if fails else "\nall verifications passed")
sys.exit(1 if fails else 0)

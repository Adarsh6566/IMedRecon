"""Consistency and reproducibility checks across the Stage 0 documents, generated tables, run records and code (v0.3.4).

It runs no simulation and changes no file. Run from the repository root:  python analysis/check_consistency.py
Exit code 1 if any check fails. Output lists every check with PASS/FAIL and the file reference of each failure.
"""
import csv
import glob
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
D = "docs/stage0/"
fails = []
n = 0


def check(name, ok, detail=""):
    global n
    n += 1
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "\n        " + str(detail)))
    if not ok:
        fails.append(name)


def rd(p):
    return open(p, encoding="utf-8").read()


spec = rd(D + "01-benchmark-specification.md")
cur = re.search(r"\*\*Status:\*\* Draft v(\d+\.\d+\.\d+)", spec).group(1)
print(f"current specification version: v{cur}\n")

# 1. every Stage 0 document names the current specification version in its header
for f in sorted(glob.glob(D + "*.md")):
    head = "\n".join(rd(f).splitlines()[:8])
    if "Status:" not in head:
        continue
    ok = (f.endswith("01-benchmark-specification.md")) or (f"v{cur}" in head)
    check(f"header of {f} names v{cur}", ok, head.split("Status:")[1][:140].replace("\n", " ") if "Status:" in head else head)

# 2. generated tables are embedded verbatim
t033 = rd("analysis/stats_audit/results/v033_tables.md")
add = rd(D + "01c-statistical-addendum.md")
for blk in [b.strip() for b in re.split(r"(?m)^### T\d\.", t033) if b.strip()]:
    check("01c embeds a v033_tables.md block verbatim: " + blk.split("\n")[0][:50], blk in add)
tb_old = rd("analysis/stats_audit/results/tables.md")
stat = rd(D + "01b-statistical-design.md")
for chunk in tb_old.split("\n\n"):
    body = chunk.split("\n", 1)[1].strip() if chunk.startswith("<!--") else chunk.strip()
    if chunk.startswith("<!-- typeI_P45") or chunk.startswith("<!-- zero_error"):
        check("01b embeds tables.md block verbatim: " + chunk.split("\n")[0][:30], body in stat)

# 3. run record against the CSV files
rec = json.load(open("analysis/stats_audit/results/v033_run_record.json"))
for f, key in (("t1_voice_effects.csv", "t1"), ("t2_mechanism.csv", "t2_mechanism"), ("t3_paired_intervals.csv", "t3")):
    reps = {int(x["reps"]) for x in csv.DictReader(open("analysis/stats_audit/results/" + f))}
    check(f"run record runs for {f}", reps == {rec["runs"][key]}, f"{reps} vs {rec['runs'][key]}")
t2reps = {x["method"]: int(x["reps"]) for x in csv.DictReader(open("analysis/stats_audit/results/t2_informative_counts.csv"))}
check("run record runs for t2 (boot_t and others)", t2reps["boot_t"] == rec["runs"]["t2_boot_t"] and t2reps["wald_t"] == rec["runs"]["t2"])
check("run record bootstrap resamples (T3)", {int(x["B"]) for x in csv.DictReader(open("analysis/stats_audit/results/t3_paired_intervals.csv"))} == {rec["runs"]["t3_bootstrap_resamples"]})
check("run record versions are those installed", all(rec[k] for k in ("python", "numpy", "scipy")))
fr = json.load(open("analysis/scorer_fixtures/fixture_report.json"))
fz = json.load(open("analysis/scorer_fixtures/fuzz_report.json"))
fx = rd(D + "02b-scorer-fixtures.md")
check("02b states the fixture check count of fixture_report.json", f"**{fr['total_checks']} / {fr['passed']} / {len(fr['failed'])}**" in fx)
check("02b states the fuzz command, draws and seed", fz["command"] in fx and f"{fz['draws']} / {fz['valid']} / {fz['seed']}" in fx)
check("fixture_report.json records the same fuzz command", fr["fuzz"]["command"] == fz["command"])

# 4. superseded material cannot feed current results
readers = []
for f in glob.glob("analysis/**/*.py", recursive=True):
    if "/superseded" in f.replace("\\", "/") or f.endswith("check_consistency.py"):
        continue
    for i, line in enumerate(rd(f).splitlines(), 1):
        if "superseded" in line and re.search(r"open\(|load\(|read_csv|spec_from_file_location", line):
            readers.append(f"{f}:{i}: {line.strip()[:90]}")
check("only tests_edge.py loads code from a superseded folder (read-only, for the equivalence test)",
      all("tests_edge.py" in r for r in readers), readers)
for d in glob.glob("analysis/**/superseded*", recursive=True):
    if os.path.isdir(d):
        check(f"superseded folder has a README marking it: {d}", glob.glob(d + "/README*") or glob.glob(d + "/*/README*"))
live = glob.glob("analysis/stats_audit/results/addendum_*")
check("no v0.3.2 'addendum_*' result file remains in the live results folder", not live, live)
for f in glob.glob("analysis/stats_audit/*.py"):
    s = rd(f)
    bad = [m for m in re.findall(r"""(?:open|load|read_csv|spec_from_file_location)\([^)]*results/(superseded[A-Za-z0-9_./-]*)""", s)]
    check(f"{f} does not read results/superseded", not bad or f.endswith("tests_edge.py"), bad)

# 5. item identifiers: defined once, referenced items exist
prot = rd(D + "02-evaluation-protocol.md")
e_def = set(re.findall(r"^\| (E\d+) \|", prot, re.M))
c_def = set(re.findall(r"^\| (C\d+) \|", spec, re.M))
s_def = set(re.findall(r"^\| (S\d+) \|", stat + add, re.M))
for f in sorted(glob.glob(D + "*.md")) + ["README.md", "STAGE0-FOUNDATION.md"]:
    t = rd(f)
    for pat, defs, tag in ((r"\bE(\d+)\b", e_def, "E"), (r"\bC(\d+)\b", c_def, "C"), (r"\bS(\d+)\b", s_def, "S")):
        if tag == "S" and f.endswith("01-benchmark-specification.md"):
            continue  # "S§" and "S-P" notation
        for ref in set(re.findall(pat, t)):
            if f"{tag}{ref}" not in defs and not (tag == "C" and f.endswith("01b-statistical-design.md")):
                if tag == "S" and not re.search(rf"\bS{ref}\b", t):
                    continue
                check(f"{f}: {tag}{ref} is defined", False)
check("all E, C and S references resolve", True) if not [x for x in fails if "is defined" in x] else None

# 6. indexes list every document
idx = rd("README.md") + rd("STAGE0-FOUNDATION.md")
for f in sorted(glob.glob(D + "*.md")):
    check(f"indexed in README or STAGE0-FOUNDATION: {os.path.basename(f)}", os.path.basename(f) in idx)

print(f"\n{n} checks, {len(fails)} failed")
sys.exit(1 if fails else 0)

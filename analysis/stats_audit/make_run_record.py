"""Writes results/v033_run_record.json: versions, commands, seeds and run counts for the v0.3.3 simulations."""
import json
import platform
import subprocess

import numpy
import scipy

CMDS = [
    "python sim_fixed_threshold.py 2000 results/fixed_threshold.csv     # base seed 20261102, per-task SeedSequence",
    "python zero_error.py > results/zero_error.txt                      # seed 7",
    "python make_tables.py",
    "python sim_t2.py 4000 1000 results/t2_informative_counts.csv       # base seed 20261104, 1000 runs for boot_t with B = 10000",
    "python sim_t2_mechanism.py 4000 results/t2_mechanism.csv           # seeds [20261104, 2, config]",
    "python sim_t1.py 4000 results/t1_voice_effects.csv                 # seeds [20261104, 1, config]",
    "python sim_t3.py 1000 results/t3_paired_intervals.csv              # seeds [20261104, 3, config], B = 10000",
    "python tests_deff.py",
    "python tests_edge.py",
    "python make_v033_tables.py",
    "python make_run_record.py",
    "python build_01c.py",
]
rec = dict(python=platform.python_version(), numpy=numpy.__version__, scipy=scipy.__version__, platform=platform.platform(),
           seed_bases="20261102 for fixed_threshold, 20261104 for T1, T2, T3", workers=8,
           env="OPENBLAS_NUM_THREADS=1, SIM_WORKERS=8 (10 for sim_t3)", commands=CMDS,
           runs=dict(fixed_threshold=2000, t1=4000, t2=4000, t2_boot_t=1000, t2_bootstrap_resamples=10000, t2_mechanism=4000,
                     t3=1000, t3_bootstrap_resamples=10000))
try:
    rec["git_head_before_commit"] = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
except Exception:
    rec["git_head_before_commit"] = None
json.dump(rec, open("results/v033_run_record.json", "w", encoding="utf-8"), indent=1)
print(json.dumps(rec, indent=1))

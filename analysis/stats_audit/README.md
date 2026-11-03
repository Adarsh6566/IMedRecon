# Statistical audit simulations

Monte-Carlo studies that support `docs/stage0/01b-statistical-design.md` and specification §10.4.2.
They contain **no benchmark generator, no model code and no data**. They characterise statistical methods under assumed
correlation structures and nothing else. Every table in the design document is produced from the CSV files below by
`make_tables.py`.

Python 3.11, numpy 2.4.6, scipy 1.17.1. Seeds are fixed with `numpy.random.SeedSequence`, so a rerun with the same
arguments reproduces the numbers. Run from this folder.

| Script | Question | Output | Typical run |
|---|---|---|---|
| `common.py` | Generators for clustered accepted/incorrect counts and the bound methods M1–M7 | — | — |
| `sim_fixed_threshold.py` | At a fixed threshold, how often does each bound certify (bound ≤ 2%) a system with a given true IAR? (type-I error at 2%, power below) | `results/fixed_threshold.csv` | `python sim_fixed_threshold.py 2000` (about 1 min on 22 workers) |
| `sim_selection.py` | Screening on validation, one-shot confirmation on test, end to end, for several screening procedures and cohort sizes | `results/selection.csv` | `python sim_selection.py 1000 results/selection.csv 45,225 6` |
| `sim_sizing.py` | How many patients are needed for a given power, with an oracle design effect | `results/sizing.csv` | `python sim_sizing.py 2000` |
| `zero_error.py` | Bounds produced when no error is observed | `results/zero_error.txt` | seconds |
| `make_tables.py` | Builds `results/tables.md` (the tables quoted in the design document) | `results/tables.md` | seconds |
| `sim_addendum.py` | v0.3.1: `source` (fixed vs random voice effect), `ratio` (accepted count tied to error propensity), `paired` (coverage of paired review-rate intervals) | `results/addendum_{source,ratio,paired}.csv` | `python sim_addendum.py source 4000 results/addendum_source.csv` (seconds); `ratio 2000` (about 1 min; v0.3.2 recalibrated every row to a 2.00% population IAR); `paired 500` (several minutes) |
| `deff_reference.py`, `tests_deff.py` | v0.3.2: exact one-dataset implementation of the IAR bound (spec 10.4.2 step 2) and 8 checks, including agreement with `common.ucb_cp_deff_assumed` on 10,800 random datasets | stdout | `python tests_deff.py` (seconds) |
| `make_addendum_tables.py` | Builds `results/addendum_tables.md` (the tables quoted in `01c-statistical-addendum.md`) | `results/addendum_tables.md` | seconds |

Notes

- The multiprocessing scripts start one process per worker. Running two of them at once with many workers can exhaust
  memory (this happened once while preparing v0.3). Set `OPENBLAS_NUM_THREADS=1` and use a modest worker count.
- Monte-Carlo error: about ±0.3 percentage points near a 2.5% rate at 2,000 replicates, ±0.5 at 1,000.
- `results/superseded/` holds earlier runs of `sim_selection.py` made while the study was being designed (same
  bound for screening and confirmation, 45-patient screening only, and a 400-replicate 225-patient run). They are not read
  by `make_tables.py` and are kept for the record. The final `selection.csv` covers all of their scenarios with more
  replicates. The two `*_with_memory_errors.log` files are console logs of
  duplicate launches that ran out of memory; the CSV files they refer to were written by the earlier, complete runs and are valid.
- The bootstrap inside `common.ucb_boot` uses 2,000 resamples for speed.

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
| `sim_t1.py` | v0.3.3 T1: shared voice effects under a clipped, calibrated 2% estimand; induced pooled correlation; fixed-voice versus random-voice | `results/t1_voice_effects.csv` | `python sim_t1.py 4000 results/t1_voice_effects.csv` (seconds) |
| `sim_t2.py`, `sim_t2_mechanism.py` | v0.3.3 T2: informative accepted counts; M6 against sandwich, score, studentised-bootstrap and conservative alternatives; the size-weighted mechanism | `results/t2_informative_counts.csv`, `results/t2_mechanism.csv` | `python sim_t2.py 4000 1000 ...` (several minutes) |
| `sim_t3.py` | v0.3.3 T3: paired review-rate intervals, corrected pairing, superpopulation versus conditional estimands, B = 10,000 | `results/t3_paired_intervals.csv` | `python sim_t3.py 1000 ...` (about 1 min) |
| `tests_edge.py` | v0.3.3: zero accepted, fewer than two patients, zero-error Wald/bootstrap undefined, unchanged decisions versus v0.3.2 | stdout | seconds |
| `make_v033_tables.py`, `make_run_record.py`, `build_01c.py` | Build `results/v033_tables.md`, `results/v033_run_record.json` and `docs/stage0/01c-statistical-addendum.md` | | seconds |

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

v0.3.3: `results/superseded/v0.3.2/` holds the v0.3.2 outputs and code replaced in this round (see its README). Do not use them.
The undefined-bound rules of `common.py` (NaN, `certified()`) mean the `sim_fixed_threshold.py` certify rates keep undefined bounds in the
denominator; `selection.csv` and `sizing.csv` were not rerun because `tests_edge.py` shows their certification decisions are unchanged.

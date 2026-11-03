# Superseded v0.3.2 outputs (do not use)

Kept for the record only. Everything here was produced by code that v0.3.3 corrected. Nothing in the current documents reads it,
except `tests_edge.py`, which loads `common_v0.3.2.py` to prove that certification decisions on the selection and sizing paths are unchanged.

| File | Why superseded |
|---|---|
| `addendum_ratio.csv`, `sim_addendum_v0.3.2.py` (ratio part) | T2: tabulated against the unclipped/uncalibrated scenarios; replaced by `sim_t2.py` and `sim_t2_mechanism.py` |
| `addendum_source.csv`, `sim_addendum_v0.3.2.py` (source part) | T1: unclipped target, voice multipliers redrawn each run, nominal `rho_max` compared with a base rho; replaced by `sim_t1.py` |
| `addendum_paired.csv`, `sim_addendum_v0.3.2.py` (paired part) | T3: shared-versus-independent decision drawn separately for each system, 500 runs, B = 1,000, one estimand; replaced by `sim_t3.py` |
| `t3_first_attempt_no_effect_heterogeneity.csv` | A first v0.3.3 run of `sim_t3.py` without patient-level effect heterogeneity, which made the two estimands coincide |
| `addendum_tables.md`, `make_addendum_tables_v0.3.2.py`, `addendum_run.log` | Tables and logs for the files above |
| `common_v0.3.2.py` | Bound functions before the explicit NaN rules |
| `fixed_threshold.csv`, `fixed_threshold.log`, `zero_error.txt`, `tables.md` | Counted a zero-error Wald or percentile-bootstrap result (a bound of 0) as a certification and dropped undefined bounds from the denominator; regenerated |

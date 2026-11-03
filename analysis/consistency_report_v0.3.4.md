# Consistency and reproducibility report, v0.3.4

Scope: documents, generated tables, run records and code at commit `2de37be` (v0.3.3) plus the v0.3.4 additions. No simulation was run in this
round (the few figures re-derived from existing CSV files are listed). Checks are in `analysis/check_consistency.py` (54 checks, run from the repository root) and the
older cross-reference checker used in earlier rounds (0 problems). Regeneration check: re-running `make_tables.py`, `make_v033_tables.py`, `build_01c.py`, `run_fixtures.py` and
`build_doc.py` on the committed v0.3.3 files produced **no change** in any tracked file (`git status` empty), so the generated tables and documents agree with their inputs.

## Inconsistencies found and fixed (documentation and markers only)

| # | Where | Problem | Fix |
|---|---|---|---|
| 1 | `docs/stage0/02-evaluation-protocol.md`, header (line 3) | Said it accompanies specification Draft v0.3.1; the specification was v0.3.3 | Header now names the current version |
| 2 | `docs/stage0/02b-scorer-fixtures.md`, header; generator `analysis/scorer_fixtures/build_doc.py` | Said it accompanies specification Draft v0.3.2 | Generator and document updated (the document is regenerated, never edited by hand) |
| 3 | `analysis/scorer_fixtures/superseded_v0.3.2/` | Held v0.3.2 fuzz and fixture reports with no marker that they are superseded | README added; `check_consistency.py` now fails if a superseded folder lacks one |
| 4 | `docs/stage0/01-benchmark-specification.md`, header date (2026-11-03) against the v0.3.3 changelog row (2026-11-04) | Date mismatch | Header date corrected |
| 5 | `docs/stage0/01b-statistical-design.md`, header | "Accompanies specification Draft v0.3" with no pointer to the current version | Pointer to v0.3.4 added; the document itself is unchanged in content |

## Checked and found consistent

- Quoted simulation figures in specification 10.4.2 step 2 (false certification at most 0.8% for ρ ≤ ρ_max, 0.1–4.2% at twice ρ_max, 10.5–11.7% at four times ρ_max) agree with the regenerated `results/fixed_threshold.csv` (re-derived from the CSV: 0.8%, 0.1–4.2%, 11.7%/10.5%).
- Tables embedded in `01b` (type-I, zero-error) and `01c` (T1–T3) equal the generated blocks of `results/tables.md` and `results/v033_tables.md` verbatim.
- `results/v033_run_record.json` run counts (4,000 / 1,000 / 4,000 / 1,000, B = 10,000) match the `reps` and `B` columns of the CSV files.
- Fixture counts (101 checks, 0 failed), the fuzz command (`python fuzz_gaming.py 20000 1`), draws, valid draws and seed in `02b` equal `fixture_report.json` and `fuzz_report.json`.
- All E, C and S identifiers referenced anywhere are defined; every Stage 0 document is indexed in `README.md` or `STAGE0-FOUNDATION.md`.
- **Superseded outputs cannot silently feed current results:** the only code that opens anything under a `superseded` folder is `tests_edge.py`, which imports `common_v0.3.2.py` to compare certification decisions; no CSV there is read by any script; no v0.3.2 `addendum_*` file remains in the live results folder; both superseded folders carry a README.

## Residual observations (not changed: changing them would alter scoring, methods or policy, or is history)

| # | Where | Observation |
|---|---|---|
| a | `analysis/scorer_fixtures/ref_scorer.py` against `docs/stage0/01-benchmark-specification.md` §1.3 | The reference scorer applies interval IoU ≥ 0.5 to abstract intervals; §1.3 gives "≥ 0.5 s overlap or containment" for audio. Protocol §4.3 says overlap is the largest over the fields two events share; §4.4 uses the identity locator. Recorded as an open point in `02d` §7.1 items 2–3. |
| b | `01b` §7.3–§7.4; specification 10.4.2 "Sample size" paragraph; `02e` C13 | The power figures come from the v0.3 sizing simulation (`results/sizing.csv`, not rerun) and assume neutral cluster sizes with ρ known; `01c` §2 shows neutral sizes are not guaranteed. The `selection.csv` and `sizing.csv` outputs predate the NaN rules; `tests_edge.py` shows their certification decisions are unchanged, but the files were not regenerated. |
| c | `analysis/stats_audit/results/v033_run_record.json` | `git_head_before_commit` is `d958123`, the HEAD when the record was written; the committed v0.3.3 state is `2de37be`. The T3 run used 10 workers and the others 8; results do not depend on the worker count (per-configuration seeds). |
| d | Specification changelog row 0.3.2 | Quotes "88.3% and 94.5%" coverage for the adverse T2 rows; these are v0.3.2 figures from the superseded simulation. They are history; the v0.3.3 row and `01c` §2 give the current figures. |
| e | `01b` §3 prose (M1–M7 "Found" sentences) | Written for the v0.3 simulations. Only the ρ = 0.40 columns of the regenerated type-I table changed in v0.3.3 (e.g. bootstrap 25.4% to 24.8%, Wald 27.1% to 26.6%); no prose sentence quotes those cells. |
| f | `02d` §7 | Ten points where the protocol is silent (canonical serialisation byte format, multi-locator overlap, audio and history overlap, rank score of an empty event, `canonical_order`, `R_unavoidable`/`R_unnecessary` for unmatched and disputed fields, frequency details beyond slots, duration, partial strengths, invalid scores). They are for the independent implementer to raise. |

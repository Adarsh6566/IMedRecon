# Statistical Review Package Audit (v0.3.5)

**Status:** audit record on `01d-statistical-review-package.md` as committed in v0.3.4 (`de900e3`). The package was not edited. Nothing is frozen.
**Date:** 2026-11-05

## 1. What was checked and how

Every number in `01d` was re-derived by `analysis/stats_audit/audit_01d_claims_v035.py`, which re-reads the v0.3.3 CSV files with its own code (it does not import the
builder that wrote the package) and the run record. Denominators (runs per cell), scenario labels (γ sign, voice profiles, estimand names), Monte-Carlo standard
errors and the generator descriptions of Appendix A were checked against the simulation code. **No simulation of any studied method was rerun**; two deterministic
calculations of an estimand (marked CALC) and the comparison of existing power figures with existing fixed-threshold results were the only fresh numerical work.

Result: **38 items reproduced exactly, 2 differ from the data or the code, 13 are reproduced but need a qualification, 2 are calculations.**
The conclusions of the package (M6 fails when error-prone patients contribute more accepted fields; ρ_max must cover the pooled voice-induced correlation; no
alternative held in every cell; the paired Wald-t and bootstrap-t intervals are consistent with nominal within sampling error) are supported by the CSV files.
The findings below concern wording, missing qualifications and two statements that the evidence does not support.

## 2. Findings

Totals: 13 findings (documentation/wording 12, missing test or note 1). Severity H 2, M 4, L 7.
None changes a simulated result. S-1 and S-2 could mislead a reviewer on S2/S13 and on the cohort-size decision.

| ID | Class | Sev. | Where | Finding | Evidence | Proposed correction (not applied) |
|---|---|---|---|---|---|---|
| S-1 | Documentation ambiguity | H | 01d §2 (Evidence, first bullet); also 01b §7.4 and 02e C13 | The power figures quoted (83% / 98% at a true IAR of 0.5%; 34% / 62% at 1%; 87% at ρ = 0.02) come from `sim_sizing.py`, whose bound uses the design effect built from the TRUE ρ with no DEFF_hat term. That is an oracle floor-only bound, not M6. The package says 'known ρ, neutral cluster sizes' but not that the bound differs from M6. | Recomputed from sizing.csv: reproduced exactly. For M6 as specified (maximum with DEFF_hat, ρ_max = 0.10) the fixed-threshold results give 78.8% (ρ = 0.10, 0.5%), 32.6% (ρ = 0.10, 1%), 86.4% (ρ = 0.05, 0.5%) and 24.9% (ρ = 0.05, 1%): ρ_max = ρ costs 1–4 points, and declaring ρ_max = 0.10 when ρ = 0.05 costs 11–37 points. | State that the quoted figures are for the oracle bound and add the M6 figures; the register's C13 evidence needs the same qualification. |
| S-2 | Documentation ambiguity | H | 01d §5 (Evidence, second bullet) | 'The floor alone behaves conservatively when ρ_max is right and sizes are uninformative' is not supported by any simulation. Every simulated M6 variant is the maximum of DEFF_hat and the floor; the one floor-only bound (sim_sizing) was run only for the power study and is not evidence about false certification. The evidence is for M6 at γ ≥ 0 (at most 1.7%). | audit_01d_claims_v035.json S13b. | Reword to what was simulated. |
| S-3 | Documentation ambiguity | M | 01d Appendix A (T3 bullet) | 'Opportunities per patient Poisson(Gamma(4, mean 12))' is wrong: the code is `rng.gamma(4.0, 12.0)` (shape 4, scale 12), mean 48. | sim_t3.py gen(); audit item A-T3. | Correct the appendix. |
| S-4 | Documentation ambiguity | M | 01d §1 (third bullet); results/t1_voice_effects.csv column `estimand` | The random-voice target was calibrated on 200 voice multipliers drawn once, while the simulation draws new multipliers each run. The realised population mean is 1.972% (ρ_param 0.02) and 1.979% (0.05), not 2.00%, and the CSV `estimand` column reports the fitted value (0.01999, 0.02), not the realised one. A target below 2% makes certification more likely, so the reported 12.4–16.4% are slightly higher than they would be at exactly 2.00%; the direction is conservative for the statement that the random-voice claim fails, the size is not known without a rerun. | audit_01d_claims_v035.json T1h2, T1h5 (a deterministic estimand calculation, SE 0.002 points). | Say so in 01d and label the CSV column; a rerun is optional and was not done. |
| S-5 | Documentation ambiguity | M | 01d §4 and Appendix A (T2); 01c T2 | The 'neutral' T2 scenario (γ = 0) has constant expected cluster size (λ = 40), m_eff = 41, whereas the baseline generator and the planned design have gamma-distributed expected sizes (m_eff ≈ 51). The M6 result 'at most 1.7% for γ ≥ 0' therefore holds for a milder size distribution than the baseline; its transfer to m_eff ≈ 51 is untested in v0.3.3. | t2_informative_counts.csv m_eff = 41.0 for γ = 0; analytic baseline m_eff = (40²·1.25 + 40)/40 = 51. | State the difference where the neutral result is quoted. |
| S-6 | Documentation ambiguity | L | 01d §1 (first bullet) | 'Above the 2.5% limit in several' understates: with ρ_max at the base correlation, 19 of 24 non-neutral cells exceed 2.5% and 18 exceed it by more than two Monte-Carlo SE. | audit item T1a2. | Reword. |
| S-7 | Documentation ambiguity | M | 01d §1 (second bullet) | 'ρ_max set to those pooled correlations' uses ρ_cond and ρ_total computed from the generator (oracle values). They are not what a pilot would have, which is S2. The sentence 'conservative in the strong-effect scenarios' is true, and the maximum cell (2.1%) is within two SE of 2.5%. | audit items T1c, T1c2. | Mark them as oracle values and the 2.1% as 'not contradicted'. |
| S-8 | Documentation ambiguity | L | 01d §2 (first bullet of Evidence) | 'A bound with the right ρ_max is valid in the neutral scenarios' uses 'valid', which the package's own §0 forbids, and relies on v0.3 simulations that were not rerun and that predate the NaN rules. | 01d §0 vs §2. | Reword to 'was not contradicted'. |
| S-9 | Documentation ambiguity | L | 01d §3; 01c T3 | The stated Monte-Carlo SE ('about 0.7 points per row') is the value for 95% coverage with 1,000 runs; the maximum over the table is 0.94 points. Eight superpopulation cells lie more than 2 SE below 95%, of which one is Wald-t (93.4%, SE 0.8, at the 2 SE boundary) and the rest percentile-bootstrap; one bootstrap-t cell lies at the 2 SE boundary above (96.2%, SE 0.6). With 16 cells per method, about one cell outside ±2 SE is expected by chance. | audit items T3se, T3low. | Quote the maximum SE and the count of outliers. |
| S-10 | Documentation ambiguity | L | 01d §5 (zero errors); zero_error.py | The zero-error bounds (1.2%, 0.7%) come from one deterministic draw of cluster sizes (seed 7), and the accepted-field totals differ between the two sizes (1,603 and 2,778). They are an illustration, not a distribution. | zero_error.txt. | Say 'single illustrative draw'. |
| S-11 | Missing test coverage | L | run record; sim_t2.py, sim_sizing.py | Informational: `sim_t2.py` and the v0.3 `sim_sizing.py` build seeds as SeedSequence([20261104, idx]) with the same form, so streams for idx < 30 are identical across two different simulations. This does not affect either result, but the package's phrase 'fixed seeds' should not be read as 'independent streams across all simulations'. | audit item A-seed. | None needed; note in the run record. |
| S-12 | Documentation ambiguity | L | 01c-statistical-addendum.md heading of T2 | The heading renders as `### T2.False-certification…` (missing space), produced by the table splitter. | 01c line 147. | Fix the builder. |
| S-13 | Documentation ambiguity | L | 01d §0, §1–§5 ('no coverage guarantee') | The package consistently separates simulation from guarantee, which is correct. Residual wording that could be read as a guarantee: 'valid' in 01d §2 (S-8), the phrase 'conservative' for results of single runs (S-7), and the section headings of 01c that say 'holds'. The audit found no statement claiming a proof. | Whole-document reading. | Wording only. |

## 3. Statements checked for overstatement

| Statement in `01d` | Verdict |
|---|---|
| '§0: no method has a coverage theorem; "held" means not contradicted' | Appropriate. Retain. |
| '§1: conservative in the strong-effect scenarios' | True of the simulated cells; the ρ values are oracle values (S-7). |
| '§2: a bound with the right ρ_max is valid in the neutral scenarios' | Overstated ('valid'; v0.3 simulations not rerun) (S-8). |
| '§2: power examples' | True of the oracle bound only (S-1). |
| '§4: M6 at most 1.7% for γ ≥ 0' | Reproduced; holds for m_eff = 41 neutral sizes, not shown for m_eff ≈ 51 (S-5). |
| '§4: none held in every cell' | Reproduced; the studentised bootstrap has 1,000 runs per cell, so its 3.9% / 7.5% are less precise (SE up to 0.83 points). |
| '§5: the floor alone behaves conservatively' | Not supported (S-2). |
| '§3: Wald-t, bootstrap-t consistent with nominal' | Supported within sampling error: 1 of 16 cells per method lies just outside ±2 SE (S-9). |

## 4. Ledger of re-derived items

Status: OK reproduced; DIFF differs; NOTE reproduced with a qualification; CALC fresh calculation of an estimand.

| Item | 01d § | Claim checked | Re-derived | Status |
|---|---|---|---|---|
| R1 | 0 | Python 3.11.9, numpy 2.4.6, scipy 1.17.1 | 3.11.9, 2.4.6, 1.17.1 | OK |
| T1a | 1 | rho_max = base rho: 1.1%-11.6% across non-neutral profiles | 1.1%-11.6% | OK |
| T1a2 | 1 | 'above the 2.5% limit in several' | 19 of 24 cells above 2.5%, 18 by more than 2 SE | OK |
| T1b | 1 | pooled rho 0.026-0.309 (within) and 0.032-0.325 (total) | 0.026-0.309 and 0.032-0.325 | OK |
| T1c | 1 | rho_cond: 0.0-2.1%; rho_total: 0.0-1.6% (all fixed-voice rows) | 0.0%-2.1%; 0.0%-1.6% | OK |
| T1c2 | 1 | with rho_cond the maximum is 2.1% (limit 2.5%) | max 2.1%; non-neutral max 2.1%; SE of the maximum cell 0.2 points — one cell at 2.1% is within 2 SE of 2.5%; 'was not contradicted' is the correct reading, 'valid' is not | NOTE |
| T1d | 1 | random-voice rows 12.4%-16.4% | 12.4%-16.4% | OK |
| T1e | 1 | clipped target differs from unclipped by under 0.04 points | 0.031 points | OK |
| T1f | 1 | 4,000 runs per row; 45 or 75 patients | runs ['4000']; patients ['45', '75'] | OK |
| T1g | 1 | true estimand 2.00% after calibration (fixed-voice rows) | max deviation 0.000 points | OK |
| T1h2 | 1 | random-voice target is 2.00% (rho_param 0.02) | calibrated on 200 voice draws; population mean 1.972% (SE 0.002) — the target was fitted on a small voice sample; see report finding S-4 | CALC |
| T1h5 | 1 | random-voice target is 2.00% (rho_param 0.05) | calibrated on 200 voice draws; population mean 1.979% (SE 0.002) — the target was fitted on a small voice sample; see report finding S-4 | CALC |
| S2-0.10-0.005 | 2 | power 83% at 75 patients, rho 0.10, true IAR 0.5% (01b 7.4) | 83.0% — bound = design effect from the TRUE rho, no DEFF_hat term (sim_sizing.ucb_known), 2000 runs | OK |
| S2-0.05-0.005 | 2 | power 98% at 75 patients, rho 0.05, true IAR 0.5% (01b 7.4) | 97.5% — bound = design effect from the TRUE rho, no DEFF_hat term (sim_sizing.ucb_known), 2000 runs | OK |
| S2-0.10-0.01 | 2 | power 34% at 75 patients, rho 0.10, true IAR 1% (01b 7.4) | 33.6% — bound = design effect from the TRUE rho, no DEFF_hat term (sim_sizing.ucb_known), 2000 runs | OK |
| S2-0.05-0.01 | 2 | power 62% at 75 patients, rho 0.05, true IAR 1% (01b 7.4) | 62.1% — bound = design effect from the TRUE rho, no DEFF_hat term (sim_sizing.ucb_known), 2000 runs | OK |
| S2-0.02-0.01 | 2 | power 87% at 75 patients, rho 0.02, true IAR 1% (01b 7.4) | 86.6% — bound = design effect from the TRUE rho, no DEFF_hat term (sim_sizing.ucb_known), 2000 runs | OK |
| S2m-0.1-0.005 | 2 | M6 as specified (max with DEFF_hat, rho_max = 0.10): power at 75 patients, rho 0.1, IAR 0.5% | 78.8% — compare the oracle 83.0%; the power figures quoted in 01d are for the oracle bound, not for M6 | NOTE |
| S2m-0.1-0.01 | 2 | M6 as specified (max with DEFF_hat, rho_max = 0.10): power at 75 patients, rho 0.1, IAR 1% | 32.6% — compare the oracle 33.6%; the power figures quoted in 01d are for the oracle bound, not for M6 | NOTE |
| S2m-0.05-0.005 | 2 | M6 as specified (max with DEFF_hat, rho_max = 0.10): power at 75 patients, rho 0.05, IAR 0.5% | 86.4% — compare the oracle 97.5%; the power figures quoted in 01d are for the oracle bound, not for M6 | NOTE |
| S2m-0.05-0.01 | 2 | M6 as specified (max with DEFF_hat, rho_max = 0.10): power at 75 patients, rho 0.05, IAR 1% | 24.9% — compare the oracle 62.1%; the power figures quoted in 01d are for the oracle bound, not for M6 | NOTE |
| T2a | 4 | M6 (rho_max = rho): at most 1.7% for gamma >= 0 | 1.7% | OK |
| T2b | 4 | M6: up to 16.7% (P=45, rho=0.1, gamma=-0.5) for gamma < 0 | 16.7% (P=45, rho=0.1, gamma=-0.5) | OK |
| T2c | 4 | variance ratio 1.03-2.18 when gamma < 0 | 1.03-2.18 | OK |
| T2d | 4 | true design effect 1.06-2.30 times the floor | 1.06-2.30 | OK |
| T2e | 4 | rho_w 0.022-0.237, up to 2.4 times the base rho | 0.022-0.237; max ratio 2.37 | OK |
| T2f | 4 | oracle design-effect floor gave at most 1.8% | 1.8%; max SE 0.21 points | OK |
| T2-m6_rho_0.20 | 4 | m6_rho_0.20: max gamma>=0 0.0%, gamma<0 4.8% | 0.0%, 4.8% | OK |
| T2-deff_hat_only | 4 | deff_hat_only: max gamma>=0 6.0%, gamma<0 42.9% | 6.0%, 42.9% | OK |
| T2-wald_t | 4 | wald_t: max gamma>=0 10.7%, gamma<0 34.8% | 10.7%, 34.8% | OK |
| T2-score_t | 4 | score_t: max gamma>=0 9.7%, gamma<0 53.1% | 9.7%, 53.1% | OK |
| T2-boot_t | 4 | boot_t: max gamma>=0 3.9%, gamma<0 7.5% | 3.9%, 7.5% | OK |
| T2-m6_mmax_floor | 4 | m6_mmax_floor: max gamma>=0 1.1%, gamma<0 4.7% | 1.1%, 4.7% | OK |
| T2g | 4 | studentised bootstrap: B = 10,000, 1,000 runs | runs ['1000'], others ['4000']; max MC SE 0.83 points — boot_t has 1,000 runs per cell (SE up to ~0.8 points near 7%), the other methods 4,000: the 3.9% and 7.5% are less precise | NOTE |
| T2amb-m6_rho_eq | 4 | cells within 2 SE of the 2.5% limit for m6_rho_eq | 4 cells — [('45', '0.02', '-1.0', 0.0253), ('45', '0.02', '-0.5', 0.0283), ('45', '0.05', '-1.0', 0.0225), ('75', '0.02', '-1.0', 0.0222)] | NOTE |
| T2amb-m6_rho_0.20 | 4 | cells within 2 SE of the 2.5% limit for m6_rho_0.20 | 1 cells — [('45', '0.1', '-0.5', 0.0217)] | NOTE |
| T2amb-m6_mmax_floor | 4 | cells within 2 SE of the 2.5% limit for m6_mmax_floor | 0 cells — [] | NOTE |
| T2h | 4 | true estimand 2.00% in every T2 cell | max deviation 0.000 points | OK |
| S13a | 5 | DEFF_hat alone: 1.9%-6.0% over neutral and favourable cells, up to 42.9% adverse | 1.9%-6.0% | OK |
| S13b | 5 | 'The floor alone behaves conservatively when rho_max is right and sizes are uninformative' | no simulation of a floor-only bound with a declared rho_max exists in v0.3.3; every M6 variant simulated includes the DEFF_hat term; sim_sizing used a floor-only oracle — unsupported as worded; the evidence is for M6 (the maximum) at gamma >= 0, max 1.7% | DIFF |
| S13c | 5 | zero errors: 1.2% (45 patients) and 0.7% (75) at rho_max = 0.10 | 1.2% and 0.7% — single deterministic example (seed 7, one draw of cluster sizes), not a distribution; A differs between the two sizes | OK |
| T3-0 | 3 | percentile superpopulation P=(15,): 90.1-93.1% | 90.1-93.1% | OK |
| T3-1 | 3 | percentile superpopulation P=(30, 75, 225): 92.0-95.9% | 92.0-95.9% | OK |
| T3-2 | 3 | wald_t superpopulation P=(15,): 93.7-95.1% | 93.7-95.1% | OK |
| T3-3 | 3 | wald_t superpopulation P=(30, 75, 225): 93.4-96.1% | 93.4-96.1% | OK |
| T3-4 | 3 | boot_t superpopulation P=(15,): 93.8-95.0% | 93.8-95.0% | OK |
| T3-5 | 3 | boot_t superpopulation P=(30, 75, 225): 93.7-96.2% | 93.7-96.2% | OK |
| T3-6 | 3 | wald_t conditional P=(15, 30, 75, 225): 98.1-99.3% | 98.1-99.3% | OK |
| T3se | 3 | Monte-Carlo SE about 0.7 points per row | max 0.94 points; reps ['1000']; B ['10000'] | OK |
| T3low | 3 | cells with superpopulation coverage more than 2 SE below 95% | 8 cells — [('15', 'percentile', '0.931'), ('15', 'percentile', '0.901'), ('15', 'percentile', '0.916'), ('15', 'percentile', '0.919'), ('30', 'percentile', '0.934'), ('30', 'wald_t', '0.934'), ('30', 'percentile', '0.92'), ('75', 'percentile', '0.934')] | NOTE |
| T3cond | 3 | conditional-estimand rows coincide with superpopulation rows when the nominal difference is 0 | yes: for d = 0 the two estimands are identical by construction (p1 = p2) — the 'conditional' columns are informative only for the d = -0.10 rows; ranges that pool both overstate the evidence | NOTE |
| A-T3 | App A | T3: opportunities per patient 'Poisson(Gamma(4, mean 12))' | code is rng.gamma(4.0, 12.0): shape 4, SCALE 12, mean 48 — documentation error: the mean is 48, not 12 | DIFF |
| A-T1 | App A | T1: accepted counts independent; Poisson(Gamma(4, scale 10)) mean 40 | mean 40; m_eff = 51 | OK |
| A-T2 | App A | T2: lambda_i = 40 * weights / norm (no gamma variation of cluster size) | neutral m_eff in CSV: ['41.0']; baseline m_eff 51 — the 'neutral' T2 scenario has homogeneous expected cluster size (m_eff 41), unlike the baseline generator and the planned design (m_eff about 51) | NOTE |
| A-seed | 0 | seeds are fixed and independent per configuration | T2 uses SeedSequence([20261104, idx]); sim_sizing.py (v0.3) uses the same form [20261104, idx] — identical seed entropy for idx < 30 across two different simulations: harmless for validity, but not 'independent streams' | NOTE |

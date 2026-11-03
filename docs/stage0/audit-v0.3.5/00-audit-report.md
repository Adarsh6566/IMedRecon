# Pre-Review Traceability Audit: Report (v0.3.5)

**Status:** audit record against the committed v0.3.4 state (`de900e3` on `main`). v0.3.4 was preserved: no existing document, result, script or fixture was
modified; this audit only adds files. The corrections it proposes are **not applied**. Nothing is frozen, and no external review has taken place.
**Date:** 2026-11-05
**Question:** are the statistical review package (`01d`) and the independent-scorer package (`02d` + `fixtures_export.json`) ready to hand to independent reviewers?

## 1. Answer

| Package | Ready to send? | Why |
|---|---|---|
| Statistical review package | **Not as it stands; ready after seven specific text corrections, no new simulation.** | Its numbers reproduce (38 of 55 audited items exactly, 13 more with a qualification) and its conclusions are supported by the CSV files. Two statements are not: the quoted power figures are for an oracle floor-only bound, not for M6 (S-1); and 'the floor alone behaves conservatively' has no simulation behind it (S-2). A further five corrections are missing qualifications or a documentation error (S-3, S-4, S-5, S-7, S-8) |
| Independent-scorer package | **No.** Needs documentation corrections, additional test data, and a decision on how to treat E17 | The contract, the reference scorer and the fixtures disagree or are silent in 31 places (five of them could change a reported number or a reviewer's conclusion). The fixtures state only four of the nine scored fields (identity, strength, `dose_quantity`, `frequency`). The gaming requirements G1–G9 are not part of the exported test data. E17 is undecided and affects matching |

## 2. What was inspected

`docs/stage0/`: `02-evaluation-protocol.md` (read in full), `02d-scorer-contract.md`, `02b-scorer-fixtures.md`, `02c-e17-decision-note.md`, `02e-owner-decision-register.md`, `01d-statistical-review-package.md` (read in full),
`01-benchmark-specification.md` §1.3, §10.4–§10.8, `01b-statistical-design.md` §7. `analysis/scorer_fixtures/`: `ref_scorer.py` (read in full), `cases.py`, `run_fixtures.py`, `fuzz_gaming.py`, `fixtures_export.json`, `export_fixtures.py`.
`analysis/stats_audit/`: `results/{t1_voice_effects,t2_informative_counts,t2_mechanism,t3_paired_intervals,sizing,fixed_threshold}.csv`, `zero_error.txt`, `v033_run_record.json`, `sim_t1.py`, `sim_t2.py`, `sim_t2_mechanism.py`, `sim_t3.py`, `sim_sizing.py`, `common.py`, `make_tables.py`.

## 3. Checks actually performed

| Check | Result |
|---|---|
| Requirement-by-requirement trace of the protocol against the contract, the reference scorer and the fixtures | 46 rows, `01-traceability-matrix.md` §2 |
| Coverage scan of the exported fixtures (`trace_coverage_v035.py`) | gaps listed in TR-07, TR-08, TR-09 |
| 15 read-only probes of the unmodified reference scorer (`audit_probes_v035.py`) | 5 behaviours differ from the protocol text or are undefined (P1, P2, P9, P13, P14), 1 changes counts through an unspecified tie-break (P11), others in TR-03, TR-10, TR-11, TR-17, TR-20 |
| Independent re-derivation of every figure in `01d` from the CSV files (`audit_01d_claims_v035.py`) | 55 items: 38 reproduced, 2 differ, 13 reproduced with a qualification, 2 fresh calculations |
| Existing regression suites, unchanged and still run | `run_fixtures.py` 101 / 101; `export_fixtures.py` 0 fidelity failures; `analysis/check_consistency.py` 55 / 55; `tests_edge.py`, `tests_deff.py` pass |

No simulation of any studied method was rerun. No scoring behaviour, statistical method, policy or cohort design was changed.

## 4. Findings in numbers

**Scorer package (31):** documentation ambiguity 16, implementation mismatch 5, missing test coverage 5, owner policy 5. Severity H 5, M 17, L 9. Register: `01-traceability-matrix.md` §4.
**Statistical package (13):** documentation or wording 12, missing note 1. Severity H 2, M 4, L 7. Register: `02-statistical-package-audit.md` §2.

The findings that matter most:

| ID | Package | What |
|---|---|---|
| S-1 | statistical | Power figures in `01d` §2 (also `01b` §7.4, `02e` C13) are for the oracle bound with the true ρ and no DEFF_hat. For M6 as specified at 75 patients: 78.8% vs 83.0% (ρ = 0.10, true IAR 0.5%); 24.9% vs 62.1% when ρ_max = 0.10 is declared for ρ = 0.05 and the true IAR is 1% |
| S-2 | statistical | 'The floor alone behaves conservatively' is unsupported: no floor-only bound was simulated for false certification |
| TR-01 | scorer | The anchor-overlap rule differs by locator type in the protocol (IoU for boxes, ≥ 0.5 s or containment for audio, equality for history); the reference and every fixture use 1-D IoU. Fixture F22 flips under the audio rule |
| TR-04 | scorer | The hash tie-break is not specified byte for byte, and different serialisations give different counts for equal-rank variants (I = 5 vs 4 in the probe). B2 gives every field the score 1.0, so exact ties are expected |
| TR-06 | scorer | Protocol 4.3 and 5.3 give different outcomes for an UNMAPPED gold event matched in pass 2 (`unsupported` vs `accepted_disputed`); the counts agree, the labels do not |
| TR-24 | scorer / policy | Oracles are 'not given gold locators' (2.2); under anchor-only matching a locator-free oracle is penalised in ambiguous encounters and is not an upper bound |
| TR-21 | scorer | G1–G9 exist only as code in `run_fixtures.py`, not in the exported test data |
| TR-08 | scorer | Besides identity and strength, only `frequency` and `dose_quantity` are ever stated by a fixture's gold; `formulation`, `route`, `food_timing`, `duration` and `status` never are; `degraded` evidence, `unresolved` and `unobservable` markers, IU / % / mg/ml, and decimals normalisation have no fixture either |
| TR-16 | scorer | The reference compares `dose_quantity` and `duration` as strings (`1.0 tab` ≠ `1 tab`, `7 day` ≠ `1 week`); the protocol says decimals and week↔day arithmetic |

The statistical conclusions stand on the data: M6's failure with informative accepted counts (up to 16.7%), the voice-induced correlation, and the paired-interval coverage all
reproduce. What the audit does not support is any reading of the package as saying more than 'not contradicted in the scenarios tried'; `01d` §0 already says so, and the corrections of S-8 and S-2 remove
the places where the text slips.

## 5. Unresolved decisions (none made here)

| Decision | Where | Effect of leaving it open |
|---|---|---|
| E17 evidence locators and matching (with TR-24, oracle locators) | `02c`, `02e` | The matching of ambiguous events, the oracle bounds and every E17-dependent fixture stay provisional; the scorer package cannot be completed |
| C13 cohort size | `01b` §8.3, `02e` | Power evidence is for an oracle bound and neutral cluster sizes (S-1, S-5); no sample size can be recommended |
| Tie-break and canonical gold order (TR-P2) | protocol 4.3 | Two correct implementations can report different counts for tied variants |
| Reporting labels for UNMAPPED in pass 2 and for routed disputed fields (TR-P3) | protocol 4.3, 4.6, 5.3 | Reported tables differ; counts of A and I do not |
| Protocol CONFIRM items missing from the owner register (TR-P4: E1, E4, E14, E15 and others) | `02e` | The owner has not been asked about choices that change reported numbers |
| External statistics S1, S2, S11, S12, S13 | `01d` | Remain blockers; the audit says nothing about their answers |
| Independent scorer implementation | `02d` | Not done; the reference and the fixtures share an author |

## 6. Proposed next steps (for the owner to accept or reject)

1. Apply the seven text corrections of `03-reviewer-handoff-checklist.md` §A to the statistical package, then send it to the external statistician.
2. For the scorer package, decide E17 (and TR-24) first, then apply the corrections of §C.1, extend the fixtures (TR-07, TR-08, TR-09, TR-21) and correct or narrow the reference where it disagrees with the protocol (TR-15, TR-16), then send to an implementer who has not seen the reference.
3. Keep v0.3.4 tagged as the pre-audit state; make the corrections as a new version so that the history shows what changed and why.

## 7. Files added by this audit

`docs/stage0/audit-v0.3.5/` (`00` to `03`), `analysis/build_audit_v035.py` (builds `01` and `02` from their finding registers), `analysis/scorer_fixtures/{audit_probes_v035,trace_coverage_v035}.py` and their JSON outputs,
`analysis/stats_audit/audit_01d_claims_v035.py` and `results/audit_01d_claims_v035.json`. No existing file was modified.

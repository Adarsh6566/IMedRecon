# Owner Decision Register

**Status:** Draft v0.1, prepared in v0.3.4. Accompanies specification Draft v0.3.4. **No decision in this register has been taken.**
**Date:** 2026-11-04

This register lists the decisions that genuinely need the benchmark owner. For each: the options, the evidence, a recommendation **only where the evidence supports one**, and
what happens if it stays open. A recommendation is not a decision. "Evidence" means what this repository's documents and simulations show; the simulations are of invented
data (`01d` §0) and are not evidence about the real benchmark.

Decisions that are *not* in this register because they are statistical judgements for the external reviewer (the bound, the paired interval, `ρ_max` estimation, clustering, S1, S2, S11–S13)
are in `01d-statistical-review-package.md`. The owner may not close them by choosing; they can be closed only by the review and, where needed, a new simulation.

## 1. Decisions that need the owner now

| # | Decision | Options | Evidence | Recommendation | If left unresolved |
|---|---|---|---|---|---|
| **E17** | Evidence locators and primary event matching | **A.** Every system, including B0 and B1-local, must supply locators (a benchmark-supplied adapter for systems that cannot is a separate, undesigned item). **B.** Locators optional and the primary matching changed (B1 value-assisted as primary; B2 reading order; B3 supplied segmentation). Detail: `02c-e17-decision-note.md` | A flawless system with no locators gets IAR equal to the share *f* of encounters containing two gold events of one ingredient set (stylised, `e17_impact.json`); with *f* above 2% the 2% target is unattainable for it. No value-free rule can credit a locator-free system for getting the strengths right, so B reintroduces value dependence (fuzz: value-assisted matching let hedging, duplicating and splitting lower both rates in 140, 132 and 373 of 15,487 comparable cases, versus 168, 0 and 0 under anchors). The real share *f*, and whether B1-local can emit usable locators, are **unmeasured** | **Option A**, conditional: confidence is moderate because the evidence is a structural argument plus a stylised calculation. Two things should be established before it is final: the generator's share *f* of ambiguous encounters, and whether B1-local can produce usable locators (or an adapter is acceptable) | The scorer stays on v0.3.3 behaviour (anchor-only), so any locator-free system is penalised in ambiguous encounters; independent scorer validation cannot be completed; the fixtures marked E17-dependent (`02d` §8) may change later. Freeze checklist item stays open |
| **C13** | Cohort size and split for the primary endpoint | **O1** keep 300 and accept "inconclusive"; **O2** enlarge the programmatic cohort (patients are synthetic, so the cost is compute); **O3** re-allocate within 300; **O4** add out-of-fold training scores to screening; **O5** change what "supported" requires; **O6** many single-encounter patients plus fewer multi-encounter; **O7** cap accepted fields per patient (rejected in `01b`). `01b` §8.3 | With 75 test patients, 80% power is reached only for a true IAR near 0.5% (known ρ ≤ 0.10), and rarely at 1%; 45 validation patients cannot support certification-grade inference (`01b` §7.3–§7.4, v0.3 simulations, not rerun). Those power figures assume **neutral cluster sizes and a known ρ**, which `01c` §2 shows is not guaranteed. More patients sharing the same 8–12 voices and layouts do not add independence along those factors (S1) | **Direction only: O2 together with O4** (enlarge, and screen on up to 225 patients). **No number is recommended**: the required N depends on ρ, S2 and S11, which await the external review. Option O5 (loosening "supported") changes the claim and is not recommended without the statistician | The planned 300 patients stay "not shown adequate"; the likely headline for a system near 1% is "inconclusive"; the generator cannot be sized; D3 (number of voices) and E17 (share of ambiguous encounters) remain unsized |
| **C2** | Does "Supported" require the category "Target demonstrated" (strict reading)? | Strict (current); relax to "Point estimate meets target" with intervals; relax the confidence level | Relaxing raises the false-support rate above the 2.5% design level (`01b` §8.3 O5, S7); the bound is not validated under informative cluster sizes (S11) | **Keep strict.** Do not relax before the external review | The current strict rule applies; with 75 test patients "Supported" is attainable only for a true IAR about half the target |
| **R1** | Whether the S11-restricted claim is acceptable as the primary claim | Accept "Target demonstrated is conditional on cluster sizes not being positively associated with error propensity"; require a design change (for example standardising accepted fields per patient); wait for the reviewer | `01c` §2: M6 failed up to 16.7% when error-prone patients contribute more accepted fields; no alternative method held | **None.** This is a joint owner and statistician call, to be made after the review | The restricted wording stays in the specification; every "Target demonstrated" carries the condition |
| **R2** | Sequencing: start Deliverable 2 (literature and baseline audit) before the external reviews, or wait | Start now (it does not depend on the open items); wait | The freeze checklist forbids reconciliation-engine development before the freeze, not literature work. Open statistical items do not block a literature audit | **Start Deliverable 2 in parallel**; keep Deliverable 3 gated by the freeze | Nothing is lost, but time is; external reviews are on the critical path |

## 2. Decisions that need the owner later (not blocking the next step)

| # | Decision | Status and consequence if left open |
|---|---|---|
| D2 | Number of handwriting volunteers and dictation speakers | Open. Proposed ≥ 6 each. Determines S-H and S-T size and the writer/speaker generalisation claim (C6); without it the human-rendered stratum cannot be planned |
| D3 | TTS model and number of voices (≥ 8 proposed) | Open. Interacts with C13 and S1: the number of voices and layouts, not the number of patients, bounds the factor-level inference |
| D6 | Adjudicator for the transfer set | Open. The transfer set cannot be annotated to the κ target without it |
| D7 | Brand lexicon source | Open until the licence check (§12). IMR-DrugLex cannot be built without it |
| C4, C5, C6 | Hosted-baseline data scope, human-rendered stratum size, evidence for writer/speaker generalisation | Proposed values stand; confirm before freeze |
| C10 | Weights for the natural-mix reweighting | Source to be agreed; the reweighted result stays unreported until then |
| C11 | Transfer-set author | An outside person is proposed; the independence requirement (D5) is unmet until one is named |
| C12 | `c_start`, margin and grid of the screening step | Needs the statistician first (S2, S12); the owner approves afterwards |
| Share of ambiguous encounters in the generator | A generator design parameter that decides how much E17 matters; it should be set deliberately and reported, and is currently unspecified |

## 3. Decisions already taken and not reopened

D1 (field-level IAR ≤ 2%), D4 (hosted baseline on S-P only; B1-local is the primary end-to-end baseline), D5 (independent semi-synthetic transfer set).

## 4. External reviews needed before any section can be frozen

1. **External statistician**: S1, S2, S11, S12, S13 (and S3, S5, S7, S9, S10 of `01b` §10). Package: `01d-statistical-review-package.md`.
2. **Independent scorer implementation** by a person who has not read the reference scorer, against `02d-scorer-contract.md` and `fixtures_export.json`; plus the decision on E17 first, because it changes the matching.
3. **Native Hindi and Telugu speakers** for the frequency and food-timing phrase tables ([VERIFY] in the specification).
4. **A pharmacist or clinician** for any clinical equivalence outside the four closed sources of the protocol, and for the transfer-set adjudication (D6).
5. **Licence checks** for datasets, models and the brand lexicon (§12), none of which has been done.

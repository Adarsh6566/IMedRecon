# Proposed Resolutions for Five Scorer-Policy Findings

**Status:** Draft v0.1, prepared in v0.3.6 from the v0.3.5 audit findings TR-01, TR-04, TR-06, TR-16 and TR-24. Accompanies specification Draft v0.3.6. **Nothing here is adopted.**
The reference scorer (`ref_scorer.py`), the fixture expectations and all scoring behaviour are unchanged. Every resolution below is a proposal for the owner to accept, change or reject.
**Date:** 2026-11-06

**How the consequences were obtained.** "Run" means the existing, unmodified reference scorer was run on that input in the v0.3.5 audit (`analysis/scorer_fixtures/audit_probes_v035.json`).
"Hand-derived" means derived from the written rules for an alternative the reference does not implement; it was **not** run. Counts are the patient-table counts of protocol §5.4
(`N_opp` opportunities, `A` accepted, `I` incorrect accepted, `A_opp` accepted opportunities, `R` routed).

## 1. Summary

| Finding | What is unclear | Needs owner approval? | Proposed resolution (not adopted) | Blocks the independent scorer? |
|---|---|---|---|---|
| TR-01 | Overlap measure and ranking per locator type | **No** if S§1.3 is applied as written per type; **yes** if the reference's single IoU rule is kept for audio (a departure from S§1.3) | Apply S§1.3 per type; declare the locator type of every fixture; define the ranking measure; add bbox, audio, history fixtures | Yes (the implementer needs one rule) |
| TR-04 | Byte format of the tie-break hash; arbitrary outcome for tied variants | **Clarifying the serialisation: no.** Replacing the rule: **yes** | Specify the serialisation exactly (minimum); decide separately whether tied variants should be matched arbitrarily at all | Yes (results differ between implementations) |
| TR-06 | Label of an UNMAPPED event matched in pass 2 (4.3 vs 5.3) | **Yes** (a reporting-label policy; counts unchanged) | Let 5.3 govern and strike the 4.3 sentence | Yes (contradictory text) |
| TR-16 | Decimal and week↔day normalisation not implemented in the reference | **No** for implementing the protocol as written; **yes** (E5) only if the rule is narrowed | Implement and fixture what the protocol says; the reference is the part that is wrong | No for the implementer (the protocol is clear); yes for fixture completeness |
| TR-24 | Oracles "not given gold locators" under anchor-only matching | **Yes** (tied to E17) | Follow E17: if locators are mandatory, oracles emit their own; if matching changes, oracles use the same matching | Yes (the oracle conditions cannot be implemented) |

## 2. TR-01: locator overlap

**Where:** protocol 4.3 rule 2, 4.4; S§1.3. **The text** gives thresholds by type (IoU ≥ 0.5 for boxes; ≥ 0.5 s overlap *or containment* for audio; equal `record_id` and column for history) and then ranks candidates by "greatest anchor overlap" without saying how overlap is compared across types.
**The reference** applies one-dimensional IoU ≥ 0.5 to every locator; all 15 fixtures with locators use abstract intervals.

| Alternative | Scoring consequence | Evidence |
|---|---|---|
| **A1. Apply S§1.3 per type** (audio: overlap in seconds ≥ 0.5, containment counts; ranking by the overlap measure of that type; history: binary) | A short span inside a long gold span anchors. F22a (system [0, 4] against gold [0, 10], two gold events) would be **anchored** if the locators are audio: the result becomes that of F22b: `N_opp` 8, `A` 4, `I` 0, `A_opp` 4, `R` 4. Under the image rule it stays unanchored (`N_opp` 8, `A` 4, `I` 4, `A_opp` 0, `R` 8) | Hand-derived from F22a/F22b (run for the image reading) |
| **A2. One IoU ≥ 0.5 rule for all types** (the reference) | A system whose audio span is shorter than half the gold span, though fully inside it, is unanchored: more unanchored events for systems with tight spans | Run (probe P1) |
| **A3. Containment or overlap ≥ 0.5 s for all types** | Looser for boxes than S§1.3; more false anchors between neighbouring events in a crowded prescription | Hand-derived |

**Type of decision.** A1 only restates S§1.3 and fixes the missing ranking rule: **documentation clarification**. A2 and A3 change S§1.3: **owner approval**.
**Proposed (not adopted):** A1; add a `locator_type` to each fixture and add box, audio and history fixtures.

## 3. TR-04: tie-break for equal rank scores

**Where:** protocol 4.3 (claim order); 02d §4 step 4, §7.1(1). Events are ordered by rank score, then by SHA-256 of a canonical serialisation of the event. The serialisation is unspecified.
**Why it matters:** when two variants of one event have equal rank scores and compete for one gold event, which one matches decides the counts. B2 scores every field 1.0; B1's agreement fraction takes five values.

| Alternative | Scoring consequence on the audit input (gold `metformin 500` BD; variants A = correct, B = strength 250, both score 0.9) | Evidence |
|---|---|---|
| **A. Hash with an exactly specified serialisation** | Deterministic across implementations, but arbitrary. With the reference's layout B matches: `A` 8, `I` 5 (strength of B wrong, A's four fields surplus). With A matching: `A` 8, `I` 4 | Run (probe P11 gives both orders under different serialisations) |
| **B. Systems must supply distinct rank scores** (a registered tie-break such as source order, validated by the scorer) | Moves the arbitrariness into the system's registration; B2 would need a registered rule | Hand-derived |
| **C. Equal-rank variants of different content are void** (none matches) | Both variants surplus, gold event missed: `A` 8, `I` 8, `A_opp` 0, `R` 4 for the input above. Gaming-proof but penalises honest ties | Hand-derived |

**Type of decision.** A is a **documentation clarification** (but it leaves counts dependent on an arbitrary choice for tied, differing variants). B and C change the scoring rule: **owner approval**.
**Proposed (not adopted):** A as the minimum so that two implementations agree; the owner decides separately whether to accept arbitrary matching of tied variants or move to B or C.
The related `canonical_order` (TR-03) is covered in the decision register (TR-P2).

## 4. TR-06: UNMAPPED event matched in pass 2

**Where:** protocol 4.3 ("Unmapped brand": identity `unsupported` if matched in pass 2) against 5.3 (an UNMAPPED identity and every field of the event are disputed: `accepted_disputed` / `routed_disputed`).

| Alternative | Scoring consequence | Evidence |
|---|---|---|
| **A. 4.3 governs:** identity `unsupported` | `N_opp`, `A`, `I`, `A_opp` unchanged. A routed (not accepted) identity counts in `R` but not in `R_dispute`; the field enters the calibration target as incorrect | Hand-derived |
| **B. 5.3 governs** (the reference) | Same `N_opp`, `A`, `I`, `A_opp` (probe: `A` 3, `I` 3, `A_opp` 2 for an accepted composition guess). A routed identity counts in `R_dispute`; the field is excluded from the calibration target | Run (probe P2) |

**Counts of IAR and the review rate are identical under both**; only labels, `R_dispute` and the calibration table differ.
**Type of decision.** It is a reporting-label choice: **owner approval**, although low stakes.
**Proposed (not adopted):** B, because 5.3 and E14 already treat UNMAPPED as review-required; strike the 4.3 sentence. A fixture (pass-2 match of an UNMAPPED event) is needed whichever is chosen.

## 5. TR-16: numeric normalisation

**Where:** protocol 4.8 (numeric strings compared as decimals; `duration` week↔day by arithmetic; `month` only with `month`). **The reference** compares `dose_quantity` and `duration` as raw strings.

| Alternative | Scoring consequence | Evidence |
|---|---|---|
| **A. Implement the protocol as written** | `1.0 tab` for gold `1 tab`: `correct` (I unchanged). `1 week` for `7 day`: `correct` | Hand-derived from the protocol |
| **B. Keep the reference's string comparison** | `1.0 tab` for `1 tab`: `misrecognised`, `I` +1 (IAR 0.25 instead of 0 on the probe). `1 week` for `7 day`: `misrecognised`, IAR 0.20 instead of 0 | Run (probes P13, P14) |
| **C. Narrow the protocol** (for example drop week↔day) | Same as B for that case, by rule; changes E5 | Hand-derived |

**Type of decision.** A is **not** a policy change: the protocol is already clear, and the reference is the artefact that disagrees with it (an implementation mismatch). C changes the protocol and E5 is a CONFIRM item: **owner approval** for C only.
**Proposed (not adopted):** A in a later version that is allowed to change the reference scorer and add fixtures; this version does not.

## 6. TR-24: oracle conditions and locators

**Where:** protocol 2.2 (last bullet: O1 and O2 "are not given gold locators"), 3.7, 4.3 and E17.
**The problem:** under anchor-only matching a system with no locators cannot be matched in an encounter with two gold events of one ingredient set. A locator-free oracle is then penalised where a bound should be flawless; with a share *f* of such encounters a flawless system without locators has IAR = *f* (stylised, `e17_impact.json`).

| Alternative | Scoring consequence | Evidence |
|---|---|---|
| **a. Oracles emit their own locators** | Oracle bounds are unaffected by ambiguity; consistent with "same rule for every system" if E17 makes locators mandatory | Hand-derived |
| **b. Oracles are given the gold locators** | Restores the upper-bound property but contradicts protocol 2.2 | Hand-derived |
| **c. Oracles are matched by gold identity** (they know which event they output) | Bypasses the matching; the oracle result no longer shows the effect of matching at all; departs from "scored by the same code" | Hand-derived |
| **d. Status quo (no locators)** | O1 and O2 are not upper bounds when *f* > 0; flawless IAR = *f* | Run (`e17_impact.py`) |

**Type of decision.** **Owner approval**, tied to E17: only the status quo (d) is excluded by the evidence; choosing among a, b and c is a design call.
**Proposed (not adopted):** conditional on E17: if locators are mandatory (E17 = A), alternative a; if the matching changes (E17 = B), the oracles use the same matching as every other system.

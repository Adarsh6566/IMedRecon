# Scorer Contract for Independent Implementation

**Status:** Draft v0.1, prepared in v0.3.4. Accompanies evaluation protocol v0.2 and specification Draft v0.3.6. Nothing is frozen.
**Date:** 2026-11-04
**Purpose:** let a second person implement the benchmark scorer **without reading the reference scorer** (`analysis/scorer_fixtures/ref_scorer.py`),
so that agreement between the two is evidence that the written rules are unambiguous.
**What this is not:** an independent scorer. None exists. The reference scorer and the expected fixture values were written by the same author,
so a pass of the reference scorer on the fixtures proves nothing about independence. **E17 (evidence locators and matching) is an unresolved policy choice**
(§8). Nothing here implements Option A or Option B or designs a locator adapter.

**Authority.** `02-evaluation-protocol.md` is normative. This document restates it in implementer's order and lists the points where the protocol is silent (§7).
If this document and the protocol disagree, the protocol wins and the disagreement is a defect to report.

## 1. Scope

The scorer reads (a) the gold annotation of an evaluation split and (b) one output document per system run, and produces per-patient count tables and diagnostics.
It never reads system internals, benchmark metadata about corruption, or other systems' outputs, and its behaviour must not depend on which system produced an output.
Relationship scoring (protocol §6), calibration (§7.2) and lineage (§4.7) are in the protocol but **not** covered by the reference scorer or the fixtures (§7.3).

## 2. Inputs

### 2.1 Gold (per patient, per encounter)

| Item | Detail |
|---|---|
| `patient_id`, `encounter_ref` | `encounter_ref` is an encounter id or `HISTORY` |
| `event_id` | Gold event id; `canonical_order` index (the generator's fixed order, used only for exact ties) |
| `ingredients` | List of `{generic_id or "UNMAPPED", strength_value, strength_unit}` |
| Field values | For `formulation`, `route`, `dose_quantity`, `frequency`, `food_timing`, `duration`, `status`: the intended value, or none |
| `evidence_state` | Per field: `clear`, `degraded`, `destroyed`, `absent` (best state over the mentions that state it; `absent` means never stated, so not an opportunity) |
| Review-required markers | `disputed_values` per field (two or more intended values, no single value), `unresolved_fields`, `unmapped` (identity), `unobservable` (every defining field destroyed) |
| Locators | Per field, for anchoring (S§1.3): image `{page, bbox}`, audio `{t_start, t_end}`, history `{record_id, column}` |
| Stratum | S-P, S-H or S-T; never shown to a system |

Scored fields: `identity` (set of `generic_id`), `strength` (per ingredient), `formulation`, `route`, `dose_quantity`, `frequency`, `food_timing`, `duration`, `status`.
A **field opportunity** is a (gold event, scored field) whose evidence state is not `absent`.

### 2.2 System output (per run; protocol §2)

`run` (`system_id`, `system_version_hash`, `encounter_id`, `patient_id`); `events[]`, each with `event_id` (opaque), `encounter_ref`, `ingredients`, `brand` (not scored),
`fields` (one entry per scored field: `value`, `score` in [0, 1], `abstain`, `flag_review`, `evidence` locators), a `conflict` object `{present, fields}`;
`pairs[]` (optional); declared at registration: `emits_pairs`, `provides_evidence`, threshold τ.
A run that lists inputs other than the manifest (protocol §1.1) is rejected. Free text is dropped and counted (`unparseable_output_rate`).

### 2.3 Parameters

τ (one scalar per system, locked), the matching policy (§8), the options `use_pass2` (default on) and `strict_evidence` (default off), and the severity weights of S§10.6 for weighted counts.

## 3. Outputs

**Per-patient table** (one row per system × stratum × patient × τ): `N_opp`, `A`, `I`, `A_opp`, `R`, `R_unavoidable`, `R_unnecessary`, `R_dispute`, and the severity-weighted versions
(protocol §5.4). **Derived, never stored as truth:** IAR = I / A, coverage = A_opp / N_opp, review rate = R / N_opp.
**Undefined values are explicit:** if `A = 0`, IAR is *undefined* (a status, e.g. `null`/`NaN`), never 0. No downstream step may treat it as 0 (v0.3.3 correction).
**Per-field outcome records:** (gold event, field) → one of `correct`, `misrecognised`, `unsupported`, `correct_abstention`, `missed_extraction`, `accepted_disputed`, `routed_disputed`; plus surplus-event fields (`unsupported`).
**Diagnostics:** `unparseable_output_rate`, `unstable_event_dropped`, `value_assisted_matches` (sensitivity variant only), `unanchored_unmatched`, `duplicate_unmerged`, `split_combination`, `merged_combination`, `self_made_conflict`, `masked_conflict`, `frequency_coarser`, evidence-not-provided share.

## 4. Algorithm, in order

1. **Validate** the run against the manifest and registration; reject on violation.
2. **Normalise** values for comparison (protocol §4.8): mass units exactly (1 g = 1000 mg, 1 mg = 1000 mcg; no conversion between mass, volume, concentration, `IU`, `%`);
   numeric strings as decimals; `dose_quantity` value and unit equal, no `tab`↔`ml`; `duration` week↔day by arithmetic, `month` only with `month`; enums exactly.
3. **Acceptance.** A field is auto-accepted iff `value` is non-null, `abstain` is false, `flag_review` is false, the field is not listed in an event's `conflict.fields` when `conflict.present` is true, and `score ≥ τ` (equality accepts).
4. **Claim order** of an event's output: descending *event rank score* = the **minimum** `score` over its non-null fields (0 if it has none), ties broken by the SHA-256 of the event's canonical serialisation with `event_id` and `mention_ids` removed. `event_id` is never used.
5. **Pass 1.** Group by (patient, `encounter_ref`, ingredient set); a predicted and a gold event are compatible iff their ingredient sets are equal (same `generic_id`s, same count; `UNMAPPED` matches only `UNMAPPED`). Within a group, events claim gold events in claim order:
   - `|G| = 1`: the first claimer takes it; all other predicted events of the group are surplus. No value is consulted.
   - `|G| > 1`: a claimer takes the free gold event with the greatest locator overlap (≥ the S§1.3 threshold); exact ties by `canonical_order`. If no gold event is anchored, the claimer is **unmatched** (`unanchored_unmatched`) and the next claimer proceeds. **[E17-dependent]**
6. **Pass 2** (default on). Among still-unmatched events of the same (patient, `encounter_ref`), a predicted and a gold event are eligible iff their identity locators overlap at threshold and their ingredient sets are **not nested** (neither a proper subset of the other). Assign in claim order, greatest overlap first. **[E17-dependent]**
7. **Outcomes for a matched pair, per field** with a gold opportunity (protocol §5.2, §5.3):
   - Disputed or unresolved field, or any field of an `UNMAPPED` or unobservable event: accepted → `accepted_disputed` (counts in `A`, `A_opp`, `I`); otherwise → `routed_disputed` (counts in `R` and `R_dispute`).
   - Evidence recoverable (`clear`, `degraded`): no value or abstain → `missed_extraction` (routed); value equal to the intended value → `correct`; otherwise `misrecognised`. **Frequency is directional:** equal count and slots → `correct`; same count, prediction omits slots the gold states → `correct` (diagnostic `frequency_coarser`); same count, prediction adds slots the gold does not state → `unsupported`; different count or different slots → `misrecognised`.
   - Evidence `destroyed`: value (equal or not) → `unsupported`; abstain or no value → `correct_abstention`.
   - Evidence `absent` (not an opportunity): an output value is `unsupported` and, if accepted, counts in `A` and `I`; no value → not scored.
   - `strict_evidence`: a field that would be `correct` becomes `unsupported` unless the system supplied a locator overlapping the gold locator (sensitivity only).
8. **Identity dominance.** If a matched event's identity outcome is `misrecognised` or `unsupported`, every auto-accepted field of the event counts in `I`, whatever its own outcome. In pass 2 the strength is compared by sorted (value, unit class) ignoring `generic_id`.
9. **Surplus events** (predicted, unmatched): every non-null field is `unsupported`; accepted ones count in `A` and `I`, not in `A_opp`, and add no opportunity.
10. **Missed gold events** (unmatched): each opportunity is routed (`R`): `missed_extraction` if recoverable, `correct_abstention` if destroyed; disputed fields count in `R_dispute`.
11. **Counts per patient:** `N_opp` = opportunities; `A` = all accepted output fields, including surplus; `I` = accepted fields that are `misrecognised`, `unsupported`, `accepted_disputed` or on a wrong-identity event; `A_opp` = accepted fields that correspond to an opportunity; `R = N_opp − A_opp`.
12. **Diagnostics:** `duplicate_unmerged` = predicted events beyond the number of gold events in a group; `split_combination`/`merged_combination` for nested sets.

## 5. Edge cases the implementation must handle

| Case | Required behaviour |
|---|---|
| Score exactly τ | Accepted |
| No accepted field | IAR undefined, never 0; `R = N_opp` |
| Output event for a `encounter_ref` with no gold counterpart | Surplus; matching never crosses `encounter_ref` |
| Same ingredient, two strengths, no locators | Unmatched in the primary matching (fixture F02b) **[E17]** |
| Misleading locator (overlaps a different gold event) | Matched to that event and scored on its values (F21) |
| Overlap below threshold | Unanchored (F22a); exactly at threshold anchors (F22b) |
| Duplicate output | One copy matches, the other is surplus (F07) |
| Hedge variants | Only the best claimer can match; others surplus; below-τ variants are inert (F04a–c) |
| Combination split or merge | Unmatched, diagnostics `split_combination`/`merged_combination` (F05) |
| Identity misread with and without locator | Pass 2 pairs it by anchor only (F06, F06c) |
| `UNMAPPED` identity | Review-required; a composition guess is surplus (F11a–c) |
| Destroyed evidence | Guess equal to the intended value is `unsupported` (F12a) |
| Volunteer deviation / disputed value | Disputed fields never `correct`/`misrecognised`; accepted = incorrect (F08, F10) |
| Frequency `BD`, `1-0-1`, `1-1-0`, `1-1-1`, `TDS` | The 25-case directional matrix (`FQ_*`) |
| Unit arithmetic | 0.5 g equals 500 mg; 500 mcg does not equal 500 mg (F15) |
| Reordering, id relabelling, identical twins | No change in the result (G1) |

## 6. Expected behaviour: fixtures

The fixtures are exported as language-neutral JSON: `analysis/scorer_fixtures/fixtures_export.json` (67 cases, 9 B1 agreement-fraction cases, 3 event-presence cases), generated by
`export_fixtures.py`, which also verifies that the export reproduces the expectations. Each case has gold, system output, τ (0.5), the matching policy and options, and the hand-derived
expected counts, matches, per-field outcomes and diagnostics. A readable table is in `02b-scorer-fixtures.md` §3. The structures in the export are the reference scorer's simplified model
(event-level identity locator; frequency by count and slots only); mapping to the full protocol schema is the implementer's task and any mapping problem should be reported (§7).

**Metamorphic properties to check as well** (protocol §4.9, `02b` §3.2): G1 reorder/relabel ids: no change; G2 split, G3 merge, G4 duplicate, G5 hedge, G6 invented event: not better (neither IAR nor review rate improves; apply
to constructed cases, including hedges that copy a locator); G7 dropping a below-τ field equals leaving it; G8 one monotone recalibration of all scores with τ transformed: same matches and counts; G9 moving a field value between events of one ingredient set changes only the moved fields.
**B1 agreement fraction** (protocol §3.4) is specified for the system adapter, not the scorer; the 9 cases are provided for whoever implements the B1 adapter.

**Acceptance criterion proposed for "independent implementation validated":** the independent scorer reproduces every expectation in the export and satisfies G1–G9, written by a person who has not read `ref_scorer.py`, and every disagreement is
resolved by amending the protocol or this contract (with a version bump), not by copying code. **Not yet met.** Optional extra: agreement with the reference scorer on the random cases of `fuzz_gaming.py` (command `python fuzz_gaming.py 20000 1`).

## 7. Where the protocol is silent, and where the reference scorer simplifies

### 7.1 Points the implementer must raise, not decide

1. **Byte format of the canonical serialisation** used for the hash tie-break (field order, number formatting, separators). Only exact rank ties between events of different content depend on it; the fixtures contain only identical twins.
2. **Locator overlap for multi-locator events.** Protocol 4.3 says "the largest overlap over the fields the two share"; pass 2 uses the identity locator only. How fields without gold locators are treated, and how several system locators per field combine, is not stated.
3. **Audio and history overlap.** S§1.3 gives "≥ 0.5 s overlap or containment" for audio; the reference scorer applies an interval IoU ≥ 0.5 to abstract intervals. History anchors are `record_id` plus column equality; partial matches are not defined.
4. **Event rank score for an event with no non-null field** (the reference uses 0).
5. **`canonical_order`** is assumed to exist in the gold; its definition (reading order? generation order?) is not in the protocol.
6. **`R_unavoidable` and `R_unnecessary`** (protocol §5.4) for unmatched gold events, for disputed fields and for `UNMAPPED` events are defined only implicitly.
7. **Frequency details other than slots** (`interval_hours`, `prn`, `stat`, `days_of_week`): the directional rule is written, not tested.
8. **Duration and other non-strength normalisations** (E5): week↔day arithmetic is written, not fixtured.
9. **Strengths with a missing value on some ingredients**, and brand-only events, are not specified.
10. **A missing or out-of-range `score`** (not in [0, 1]): rejection versus treatment as 0 is not stated.

### 7.2 Where the reference scorer is simpler than the protocol

One event-level identity locator; strength compared as normalised numbers with unit class; frequency by count and slots; no severity weights; no `R_unavoidable`/`R_unnecessary` split; no pair scoring; no lineage; no calibration; no stratification; `HISTORY` handled only as an `encounter_ref` value.

### 7.3 Coverage gaps (no fixture, no reference implementation)

Relationship scoring and cause attribution (protocol §6); calibration metrics (§7.2); risk–coverage (§7.4); per-stratum tables (§8); B0 merge and threshold-vector reduction (§3.3); oracle conditions; severity-weighted counts; relationship pairs with history mentions; `strict_evidence` beyond three fixtures.

## 8. E17: the unresolved policy choice (do not implement either option)

E17 asks whether **every system must supply evidence locators** (Option A) or **locators stay optional and the primary matching changes** so that locator-free systems are not disadvantaged by ambiguous events (Option B). The options, their consequences and a recommendation are in
`02c-e17-decision-note.md` and `02e-owner-decision-register.md`. **No decision has been taken.** Until it is, the contract is:

- Implement the **current v0.3.3 behaviour** exactly as in §4 (anchor-only primary matching) as the default policy, and the **value-assisted variant** of protocol 4.10 as a named sensitivity policy. Expose the policy as a parameter.
- Do **not** implement a locator adapter, a mandatory-locator check, class-level matching, reading-order matching, supplied segmentation or any other candidate of the decision note.
- The following contract elements and fixtures are **E17-dependent** and may change when the owner decides: §4 steps 5 (`|G| > 1` branch) and 6; `provides_evidence` and `unanchored_unmatched`; fixtures F02, F02b, F02c, F03, F04c, F06–F06d, F14–F14c, F21, F22a, F22b; the fuzz results of `02b` §4; and `analysis/scorer_fixtures/e17_impact.py`.
- Elements **not** E17-dependent: acceptance, outcomes, identity dominance, disputed fields, frequency direction, units, surplus and missed handling, counts, edge cases not listed above.

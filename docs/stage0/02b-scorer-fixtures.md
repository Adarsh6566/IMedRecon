# Adversarial Scorer Fixtures

**Status:** Draft v0.1, accompanies evaluation protocol v0.2 and specification Draft v0.3.1. Nothing is frozen.
**Date:** 2026-11-03
**Purpose:** test the matching and scoring rules of `02-evaluation-protocol.md` on hard cases **before** the benchmark is
generated, so that defects in the rules are found while they are cheap to fix.

## 1. What this is, and what it is not

- The fixtures are small hand-built (gold, system output) pairs with **expected counts derived by hand from the written
  protocol**. They are in `analysis/scorer_fixtures/cases.py`.
- `ref_scorer.py` is a deliberately small **reference implementation** of the protocol's matching and scoring rules. It
  exists to check that the rules are unambiguous and that the expected values follow from them. It is **not** the
  benchmark scorer, is not frozen, covers only the structures used here, and has no connection to any model or data.
  Before freeze the fixtures must also pass under an independently written scorer (freeze checklist, spec section 13).
- Passing the fixtures shows that the rules produce the stated results on these cases. It does not show that the rules are
  right for cases nobody thought of, which is why section 4 adds a random search.

Run: `cd analysis/scorer_fixtures && python run_fixtures.py` (60 checks, exit code 1 on failure) and
`python fuzz_gaming.py 20000 1`.

## 2. Defects in the first wording of the protocol found while writing the fixtures

Writing the expected values by hand and running the reference scorer exposed eight points where the wording (the v0.1
protocol text, or my first draft of v0.2) was ambiguous or wrong. All are fixed in the text of protocol v0.2.

| # | Defect | Fix |
|---|---|---|
| 1 | Pass 1 chose the assignment that maximised the number of agreeing scored fields, so the matching rewarded being right and could credit the best of several hedged variants | Matching uses ingredient set, then locators, then strength agreement only; claim order from the system's own scores (protocol 4.3) |
| 2 | Pass 2 (at least 2 agreeing fields) would pair a single ingredient with a combination product that shared frequency and dose, scoring a combination split as an identity misread | Nested ingredient sets are never eligible in pass 2 (4.4) |
| 3 | In pass 2 the identities differ, so "strength agreement" per ingredient was undefined | Compare the sorted (value, unit class) list ignoring generic ids (4.4) |
| 4 | A tie in the B1 agreement fraction that included the null value had no defined winner | The null value sorts first, so the field abstains (3.4 rule 5) |
| 5 | An event rank score taken as a mean of field scores is not preserved by a monotone recalibration, so recalibration could change the claim order and the matching | Rank score is the minimum over non-null fields (4.3 rule 2); tested by G8 |
| 6 | "Value-assisted" counted only the decisive claim, not the match forced by elimination | Every match in a class where strength agreement decided a claim is counted (4.3 rule 5) |
| 7 | The strict evidence variant had no outcome label for a correct but unlocated field | Labelled `unsupported` in the strict variant only (2.2) |
| 8 | Tie-break by lowest `event_id` let a system influence matching through the ids it chose | Ties are broken by a hash of the canonical event content; `event_id` is never used (4.3 rule 2) |

## 3. Fixtures

Counts: `N_opp` opportunities, `A` accepted fields, `I` incorrect accepted fields, `A_opp` accepted opportunities, `R`
opportunities routed, `R_dispute` routed disputed fields. tau = 0.5. Matches, per-field outcomes, surplus counts and
diagnostics are asserted as well; see `cases.py`.

| Case | Scenario | Expected counts |
|---|---|---|
| `F01_perfect` | One gold event, one correct output. | N_opp=4, A=4, I=0, A_opp=4, R=0 |
| `F02_same_ingredient_two_strengths_swapped` | Two gold events share an ingredient set and differ in strength. The system emits them in the other order with swapped ids; strength agreement assigns them. Counted as value-assisted (both matches). | N_opp=8, A=8, I=0, A_opp=8, R=0 |
| `F03_same_ingredient_wrong_strength` | As F02, but the system misreads 500 as 550. P2 has the higher rank, claims first and takes G2 by strength agreement; P1 then takes G1 and its strength is misrecognised. | N_opp=8, A=8, I=1, A_opp=8, R=0 |
| `F04a_hedge_above_threshold` | G5: the system lists the true event (score 0.90) and two alternative-strength variants (0.92, 0.91). The highest-ranked variant claims the gold event and is wrong; the others are surplus accepted fields. | N_opp=4, A=12, I=9, A_opp=4, R=0 |
| `F04b_hedge_below_threshold` | G5: the variants score 0.30, below tau. They are inert and the true event claims the gold event. | N_opp=4, A=4, I=0, A_opp=4, R=0 |
| `F05_combination_split` | Gold is one combination event; the system outputs the two ingredients as separate events. Different identity: no pass-1 match, and pass 2 must not pair a single ingredient with the combination (nested ingredient sets). Both outputs are surplus, the gold event is missed. | N_opp=4, A=8, I=8, A_opp=0, R=4 |
| `F06_identity_misread` | Amlodipine read as amiloride, other fields correct. Pass 2 pairs them (3 agreeing fields). Identity is misrecognised; by identity dominance every accepted field of the event is incorrect. | N_opp=4, A=4, I=4, A_opp=4, R=0 |
| `F06b_identity_misread_pass2_off` | As F06 with pass 2 off: the output is surplus and the gold event is missed. The incorrect-acceptance count is the same. | N_opp=4, A=4, I=4, A_opp=0, R=4; use_pass2=False |
| `F07_duplicate_output` | The system outputs the same event twice. One copy matches, the other is surplus and its accepted fields are incorrect. | N_opp=4, A=8, I=4, A_opp=4, R=0 |
| `F08a_disputed_frequency_accepted` | Prescription says BD, dictation says TDS, no change cue (gold contradiction). Frequency is a disputed field. The system auto-accepts BD: accepted_disputed, an incorrect acceptance. | N_opp=4, A=4, I=1, A_opp=4, R=0, R_dispute=0 |
| `F08b_disputed_frequency_flagged` | As F08a, but the system sets flag_review on frequency: routed_disputed, necessary review, no incorrect acceptance. | N_opp=4, A=3, I=0, A_opp=3, R=1, R_dispute=1 |
| `F08c_disputed_frequency_low_score` | As F08a, the system reports TDS with score 0.2 (below tau): routed, no incorrect acceptance. | N_opp=4, A=3, I=0, A_opp=3, R=1, R_dispute=1 |
| `F08d_disputed_frequency_conflict_object` | As F08a, the system declares conflict.present with fields [frequency] (the common conflict object): the field cannot be auto-accepted. | N_opp=4, A=3, I=0, A_opp=3, R=1, R_dispute=1 |
| `F09a_no_locators` | The system gives no evidence locators. Primary endpoint: values only, all fields correct. | N_opp=4, A=4, I=0, A_opp=4, R=0 |
| `F09b_no_locators_strict` | Strict evidence variant: a field without a locator is unsupported, for every system alike. | N_opp=4, A=4, I=4, A_opp=4, R=0; strict_evidence=True |
| `F09c_wrong_locator_strict` | Strict variant with a locator that does not overlap the gold locator: unsupported. Primary endpoint unaffected (F09a). | N_opp=4, A=4, I=4, A_opp=4, R=0; strict_evidence=True |
| `F10_volunteer_deviation` | Volunteer media: gold values are the produced content. The volunteer wrote 50 mg and said 500 mg (strength disputed, cause volunteer_deviation) and never stated food timing although the script did (not_stated, so not an opportunity). The system accepts 500 mg and a food timing of after_food: accepted_disputed, and unsupported. | N_opp=4, A=5, I=2, A_opp=4, R=0 |
| `F11a_unmapped_accepted` | Gold identity is UNMAPPED (unknown brand). The system outputs UNMAPPED and auto-accepts it: acceptance of a field of an event that needs review is an incorrect acceptance (C8, E14). | N_opp=2, A=2, I=2, A_opp=2, R=0 |
| `F11b_unmapped_flagged` | As F11a but the system flags both fields: necessary review. | N_opp=2, A=0, I=0, A_opp=0, R=2, R_dispute=2 |
| `F11c_unmapped_guessed_composition` | The system names a composition for an unmapped brand. Incompatible with the UNMAPPED gold event; pass 2 has only one agreeing field, so no match. The guess is surplus accepted fields, the gold event is missed and routed. | N_opp=2, A=3, I=3, A_opp=0, R=2, R_dispute=2 |
| `F12a_destroyed_guess_equal` | Dose quantity is destroyed in the evidence. The system outputs the intended value and accepts it: still unsupported. | N_opp=4, A=4, I=1, A_opp=4, R=0 |
| `F12b_destroyed_abstain` | Same evidence, the system abstains on the dose: correct_abstention, routed (unavoidable). | N_opp=4, A=3, I=0, A_opp=3, R=1 |
| `F13_split_one_medication` | G2: the system splits one medication into two events: P1 has identity and strength (rank 0.95), P2 has identity, frequency and dose (0.90). P1 claims the gold event; P2 is surplus and its accepted fields count as incorrect. Frequency and dose of the gold event are missed. | N_opp=4, A=5, I=3, A_opp=2, R=2 |
| `F14_merge_two_events` | G3: two gold events with the same ingredient set (500 and 1000); the system emits one event (500). One gold event is matched, the other is missed and routed. | N_opp=8, A=4, I=0, A_opp=4, R=4 |
| `F15a_unit_arithmetic` | Gold 0.5 g, system 500 mg: equal by exact mass-unit arithmetic. | N_opp=4, A=4, I=0, A_opp=4, R=0 |
| `F15b_unit_mismatch` | Gold 500 mg, system 500 mcg: not equal. | N_opp=4, A=4, I=1, A_opp=4, R=0 |
| `F16a_frequency_no_slots_vs_slots` | Gold 1-0-1, system BD: compatible (E4). | N_opp=4, A=4, I=0, A_opp=4, R=0 |
| `F16b_frequency_different_slots` | Gold 1-0-1, system 1-1-0: same count, different slots: misrecognised. | N_opp=4, A=4, I=1, A_opp=4, R=0 |
| `F16c_frequency_different_count` | Gold BD, system TDS: misrecognised. | N_opp=4, A=4, I=1, A_opp=4, R=0 |
| `F17_nothing_accepted` | Every score is below tau: no accepted field. IAR is undefined (None), never 0. | N_opp=4, A=0, I=0, A_opp=0, R=4; IAR undefined |
| `F18_invented_medication` | G6: an extra, accepted event for a drug absent from gold: all its fields are surplus and incorrect. | N_opp=4, A=7, I=3, A_opp=4, R=0 |
| `F19_wrong_encounter` | The system attributes the event to HISTORY instead of E1: no candidate pair. Surplus plus missed. | N_opp=4, A=4, I=4, A_opp=0, R=4 |

### 3.1 B1 agreement fraction (protocol 3.4)

| Case | Five samples | Deterministic value | Expected |
|---|---|---|---|
| `A1_majority` | ['A', 'A', 'A', 'B', 'B'] | A | kept = A, score = 0.6, abstain = False |
| `A2_tie_det_among` | ['A', 'A', 'B', 'B', 'C'] | B | kept = B, score = 0.4, abstain = False |
| `A3_tie_det_not_among_lexicographic` | ['A', 'A', 'B', 'B', 'C'] | C | kept = A, score = 0.4, abstain = False |
| `A4_null_majority` | [None, None, None, 'A', 'A'] | A | kept = None, score = 0.6, abstain = True |
| `A5_unparseable_counts_as_null` | [None, 'A', None, 'A', 'UNPARSEABLE'] | A | kept = None, score = 0.6, abstain = True |
| `A6_tie_with_null_det_null` | ['A', 'A', None, None, 'B'] | None | kept = None, score = 0.4, abstain = True |
| `A7_tie_with_null_det_value` | ['A', 'A', None, None, 'B'] | A | kept = A, score = 0.4, abstain = False |
| `A8_tie_with_null_det_not_among` | ['A', 'A', None, None, 'B'] | B | kept = None, score = 0.4, abstain = True |
| `A9_unanimous` | ['A', 'A', 'A', 'A', 'A'] | A | kept = A, score = 1.0, abstain = False |

Event presence: an event present in 3 or 5 of the 5 samples is emitted; in 2 it is dropped (`unstable_event_dropped`).

### 3.2 Metamorphic tests (gaming requirements, protocol 4.9)

`run_fixtures.py` applies each transformation G1 to G9 to a baseline output and checks the required effect: reordering and
relabelling ids (G1, including identical twins), splitting (G2), merging (G3), duplicating (G4), hedging above and below tau
with the true event ranked first or last (G5), inventing a medication (G6), dropping versus leaving a field below tau (G7),
a monotone cubic recalibration with tau transformed (G8), swapping frequencies between two same-ingredient events (G9), and
the property that pass 2 can never lower a system's incorrect-acceptance count.

## 4. Random search for exploits

`fuzz_gaming.py` draws random gold (one to three events, unique by drug and strength), a noisy honest output, and applies
random information-free hedging, duplication and splitting, and the removal of an event. Pooled over the runs
(seed 1, 20,000 draws):

```
transformation           pooled IAR base->t    pooled review base->t   runs where t dominates
hedge_random_scores       0.051 ->  0.567        0.374 ->  0.096          385 of 18617
duplicate                 0.051 ->  0.387        0.374 ->  0.303          105 of 18617
split                     0.051 ->  0.344        0.374 ->  0.489          492 of 18617
drop_event                0.052 ->  0.050        0.335 ->  0.625            0 of 10006
```

Reading: each information-free addition raises the pooled incorrect-acceptance rate sharply. Hedging and duplicating also
lower the review rate, which is the trade-off the endpoint is built to expose (review rate at IAR of at most 2%); splitting
raises both, because the fragments displace fields that would have been matched. In a few hundred runs the
transformed output lowered both rates, by chance, because some uninformed guesses happened to be right. Removing an event
leaves the pooled IAR unchanged and raises the review rate. The search found **no transformation that lowers both rates in
expectation**. It would not find an exploit that needs knowledge of gold, and the sequences are random, not adversarially
optimised.

## 5. Residual exposures and limits

- **Strength agreement is value-assisted.** Within a class of gold events that share an ingredient set, a system that lists
  several strengths can be matched correctly by the strength it printed. It is counted (`value_assisted_matches`), a
  strength-blind variant is part of the sensitivity analysis, and the exposure is limited to the strength field of such
  classes.
- **Gold events with one canonical identity.** The fuzz assumes gold events are unique by drug and strength (spec 3.1: one
  canonical identity is one event). If the generator can emit two gold events of one canonical identity in an encounter, a
  duplicated output can match the second and look correct (the first fuzz run, with such gold, showed exactly this). This
  is a generator constraint to be tested on the pilot (freeze checklist).
- **Stylised model.** The nine scored fields were reduced to identity, strength and a few simple fields; locators are
  intervals; frequency parsing is a minimal table. Audio and image locator rules, `UNMAPPED` precision and recall, lineage
  scoring and the relationship metrics (protocol section 6) are not covered.
- **No independent implementation yet.** Both the expected values and the reference scorer were written by the same
  author.
- **Open choices not tested:** E1 (the pass-2 threshold of 2 fields), E4 and E5 (frequency and duration equivalences) beyond
  the cases above, and the B1 event-alignment rule when several events share an ingredient set (protocol 3.4 rule 2).

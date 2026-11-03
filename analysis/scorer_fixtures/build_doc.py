"""Builds docs/stage0/02b-scorer-fixtures.md from cases.py and fuzz_results.txt (so the tables cannot drift from the fixtures)."""
import sys

from cases import AGREEMENT, CASES

sys.stdout.reconfigure(encoding="utf-8")
NL = chr(10)
rows = []
for n, c in CASES.items():
    e = c["expect"]
    cnt = ", ".join(f"{k}={e[k]}" for k in ("N_opp", "A", "I", "A_opp", "R", "R_dispute") if k in e)
    extra = []
    if "IAR" in e:
        extra.append("IAR undefined")
    if c["opts"]:
        extra.append(", ".join(f"{k}={v}" for k, v in c["opts"].items()))
    rows.append(f"| `{n}` | {c['desc']} | {cnt}{('; ' + '; '.join(extra)) if extra else ''} |")
agr = [f"| `{n}` | {s} | {d} | kept = {k[0]}, score = {k[1]}, abstain = {k[2]} |" for n, s, d, k in AGREEMENT]
fuzz = open("fuzz_results.txt", encoding="utf-8").read().strip()
n_checks = sys.argv[1] if len(sys.argv) > 1 else "N"

doc = f"""# Adversarial Scorer Fixtures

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

Run: `cd analysis/scorer_fixtures && python run_fixtures.py` ({n_checks} checks, exit code 1 on failure) and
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
{NL.join(rows)}

### 3.1 B1 agreement fraction (protocol 3.4)

| Case | Five samples | Deterministic value | Expected |
|---|---|---|---|
{NL.join(agr)}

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
{fuzz}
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
"""
open("../../docs/stage0/02b-scorer-fixtures.md", "w", encoding="utf-8").write(doc)
print("written", len(doc.splitlines()))

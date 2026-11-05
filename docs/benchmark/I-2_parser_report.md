# I-2 - parser information-loss fixes

> **SYNTHETIC - not evidence of clinical or real-world performance.** Every number is measured on the invented I-1 audit probes and on the I-1 synthetic corpus. A change that closes the audit
> cases is not evidence that unseen text is handled; "zero silent drops" remains an acceptance criterion on the versioned audit corpus only.

Scope: `src/imedrecon/ingest/parse.py` only (plus the benchmark tooling `imrbench/delta.py` and two CLI commands). Not touched: E1, E2, E3, the reference scorer, the statistical methodology, reconciliation
code and semantics, DrugLex, the schema, the I-1 baseline files and the audit corpus/scorer. No model, no fuzzy matching, no new dependency. The I-1 baseline was produced by the parser at commit `a1ff934`
(tag `i1-baseline`); it is kept as it was and the I-2 results are stored beside it in `imrbench/baselines/i2-parser/`.

## 1. The 16 cases

`COMPREHENSIVE_ARCHITECTURE.md` section 0.2 lists the failing sentence classes; the I-1 audit measured them. The 16 concrete sentences used as the regression set (`tests/test_ingest_i2.py::SixteenCases`) are:

| # | audit probe | sentence | class | before | after |
|---|---|---|---|---|---|
| 1 | B001 | Take half a tablet of metformin 500 mg twice daily | fraction | "half a" silently dropped | dose 0.5 tab, raw `half a tablet` |
| 2 | B004 | Take one and a half tablets of aspirin 75 mg once a day | fraction | dropped | dose 1.5 tab |
| 3 | B005 | ... 1-0-1 after breakfast and dinner | meal list | "and dinner" lost | whole phrase is the food-timing evidence |
| 4 | B006 | ... OD before lunch and dinner | meal list | "and dinner" lost | same |
| 5 | B008 | metformin 500 BD and amlodipine 5 OD | unitless strength | `500`, `5` dropped | each reported as unresolved `unitless_strength` (not a strength) |
| 6 | B009 | Tab Losartan 50 OD | unitless strength | dropped | unresolved `unitless_strength` |
| 7 | B011 | ... twice daily for 3/12 | duration shorthand | dropped | 3 months (flag `duration_shorthand`) |
| 8 | B012 | ... 1 BD x 1/52 | duration shorthand | dropped | 1 week |
| 9 | B013 | ... TDS x 7/7 | duration shorthand | dropped | 7 days |
| 10 | B015 | Stopped metformin two weeks ago | relative date | duration = 2 weeks (wrong) | unresolved `past_time_reference`, status stays stopped |
| 11 | B016 | Patient stopped aspirin 3 months ago | relative date | duration = 3 months (wrong) | unresolved `past_time_reference` |
| 12 | B018 | Metformin 500 mg BD, review in 2 weeks | follow-up interval | duration = 2 weeks (wrong) | unresolved `future_time_reference` |
| 13 | B019 | Tab Amlodipine 5mg + Telmisartan 40mg OD | combination | first component's frequency lost | both flagged `combination_with:`, first component has unresolved `combination_shared_schedule` pointing at `OD` |
| 14 | B020 | Tab Telmisartan 40 mg + Hydrochlorothiazide 12.5 mg OD | combination | same | same |
| 15 | B021 | No history of aspirin allergy; continue aspirin 75 mg OD | allergy clause | spurious extra aspirin statement | clause excluded as `allergy_or_intolerance`; one live statement |
| 16 | C006 | Stop atorvastatin but continue amlodipine 5 mg OD | two cues | name run "atorvastatin but": 1 spurious + 1 missing statement | two statements, each with its own cue |

Also fixed because the same audit showed them (variations, all tested): "Do not stop X" (whole negated phrase kept as unresolved text, never read as stopped; was silently dropped, C004),
dose and frequency ranges (`1-2 tabs` was stated as 2 tabs, `2 to 3 times a day` as 3; both now unresolved, C013/C014), "in the morning" and "morning and night" (frequency was dropped, D009).

## 2. Rules implemented (and what is deliberately not guessed)

* **Fractions**: half, quarter, `1/2`, `1/4`, `3/4`, `½ ¼ ¾`, `N and a half`, `1 1/2`. Any other fraction (`2/3 tab`) is unresolved `unsupported_fraction`. The quantity in front of the form word joins the statement window ("2 tablets of aspirin").
* **Unitless strength**: a number directly after the name that is not followed by a unit, a form word, `-`, `/`, `:` or `%` is unresolved `unitless_strength`. It is never stated as a strength or a dose.
* **Shorthand**: `n/7`, `n/52`, `n/12` are a duration only after `for`, `x` or `over`; without an introducer they are unresolved `ambiguous_duration_shorthand` with the reading as a candidate. Dates (`12/12/2020`) and `40/12.5 mg` are not touched.
* **Time references**: `<n> <unit> ago`, `since ...`, `review/follow up in|after ...`, `in|within <n> <unit>` are unresolved (`past_time_reference`, `start_time_reference`, `future_time_reference`); they never become a duration.
* **Ranges** (`1-2 tabs`, `2 to 3 times a day`, `for 2-3 days`, `every 4-6 hours`): unresolved `dose_range`, `frequency_range`, `duration_range`.
* **Meals and time of day**: meal lists share one food-timing phrase (`before X and after Y` is still a conflict, reported). `in the morning` = `1-0-0`; `morning and night` = `1-0-1`; `morning afternoon and night` = `1-1-1` (the same notations the pilot catalogue uses); a time of day refines a compatible reading (`OD in the morning`), otherwise it conflicts and is reported.
* **Combination**: two names joined by `+`, `plus` or `&` are linked. A schedule, duration, food timing, route or dose written once is attached to the statement that carries it; the other component receives an unresolved item with the same text and span. No value is copied to a medication that did not state it, and the two are not merged into one product (that would be an identity decision for the lexicon, not the parser).
* **Allergy / negation**: an allergy word immediately after the name excludes the statement; a later clause does not. Conjunctions (`but`, `yet`, `however` ...) can no longer extend a medication name.
* **Evidence**: every stated field and every new unresolved item carries the original text (`raw`) and its character span (and locator); tests assert `text[start:end] == raw`.

## 3. Extraction audit, before and after (same 66 probes, 160 attributes, same scorer and definitions)

| measure | before (I-1) | after (I-2) |
|---|---|---|
| silent drops (silent_drop + correct_partial_drop) | **14 (8.75%)** | **1 (0.6%)** |
| of which silent_drop | 12 | 1 |
| of which correct_partial_drop | 2 | 0 |
| wrong values | 5 | **0** |
| spurious statements | 2 | **0** |
| missing statements | 1 | **0** |
| flagged (explicit, conservative) | 7 | 16 |
| resolved (allowed value stated) | 2 | 4 |
| correct | 132 | 139 |
| probes with a silent drop | 13 | 1 |

Per-attribute changes (19 attributes) are in `imrbench/baselines/i2-parser/delta.md` and `delta.json`; raw per-probe results in `audit_results_before.json` / `audit_results_after.json`.

**The one remaining "silent drop" is a scorer artefact, not a parser loss, and is reported as measured.** Probe B008 `metformin 500 BD and amlodipine 5 OD`: the scorer locates the expected surface `5` with `str.find`, which finds the `5` inside `500`,
so it checks the amlodipine statement against the wrong characters. The parser does report the second number (unresolved `unitless_strength`, raw `5`, span at the right place - asserted in `test_parser_reports_every_unitless_number_of_the_artefact_probe`).
I did not change the corpus or the scorer (the task fixes them), so the audit still reads 1 / 160. A corpus v1.1 with an occurrence index is the right fix and is left for review. The trade-off to note: 9 more attributes are now *flagged* (review burden), by design.

## 4. End to end, re-scored from the same stored engine outputs

`python -m imrbench rescore` re-runs only the extraction/scoring over the I-1 stored OCR and ASR outputs (nothing is re-recognised), so differences are due to the parser alone. 2,247 gold fields per condition.

| condition | correct | wrong | missed, silent | no statement | E3 metrics |
|---|---|---|---|---|---|
| TXT-clean | 98.4 -> 99.6% | 0.0 -> 0.0 | 1.2 -> 0.0% | 0.2 -> 0.2 | unchanged |
| TXT-observed | 96.1 -> 97.3% | 1.9 -> 1.9 | 1.3 -> 0.1% | 0.4 -> 0.4 | unchanged |
| IMG-P0 / P1 / P2 | 93.8 / 94.8 / 93.0 -> 95.0 / 96.0 / 94.3% | 0.0 | 4.6 / 3.9 / 5.3 -> 3.2 / 2.6 / 3.8% | unchanged | unchanged |
| IMG-P3 | 82.0 -> 83.2% | 0.0 | 3.5 -> 2.2% | 14.3 -> 14.3 | unchanged |
| AUD-A0 / A1 / A2 | 96.6 / 96.0 / 94.7 -> 97.7 / 96.9 / 95.6% | 0.0 / 0.0 / 0.1 | 1.6 / 1.4 / 2.0 -> 0.4 / 0.4 / 1.0% | unchanged | unchanged |
| MM-mild / MM-heavy | 92.3 / 78.3 -> 93.3 / 79.2% | 0.0 / 0.1 | 4.0 / 4.3 -> 3.0 / 3.2% | unchanged | unchanged |

Wrong-value counts, extra statements, spurious statements and all E3 scores (event, lineage, relationship F1, provenance validity, invented status) are identical before and after. Silent loss on clean text is now 0.0%.
What remains under engine output (2.2-3.8% silent) is the engines' loss: OCR drops tokens at line ends and reads `1` as `I`, so the parser never sees the words and cannot flag them. That needs a recognition-side signal, not a parser rule.

## 5. Tests

`tests/test_ingest_i2.py` (32 tests): the 16 cases, 15 variation tests (fraction forms, unsupported fractions, slash strengths and dates not misread, unitless variants and non-variants, shorthand with/without introducer,
ordinary durations unchanged, each time-reference form, ranges, meal lists incl. conflicts, time-of-day frequencies incl. conflicts, allergy and negation variants, combination variants incl. "each states its own" and "and"),
and the audit corpus after I-2 (zero wrong values, partial drops and statement errors; the single remaining silent drop pinned to the B008 artefact). Full suite: 521 tests pass (489 before + 32), which includes the E1, E2, E3
and I-1 benchmark tests unchanged.

## 6. Limits

Rules were written against the audit probes and the synthetic pilot phrasing; unseen phrasings can still be dropped or misread, and new rules can misfire on text they were not tested on (false "unitless" flags on a dose count such as
`Metformin 1 BD` are expected and intended: flagged, not guessed). No real-world text was used. Shorthand `n/12` as months and `n/52` as weeks is a convention that is read only after an introducer and is marked `duration_shorthand`. The scorer artefact above is open.

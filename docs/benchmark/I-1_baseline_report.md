# I-1 baseline report - IMR multimodal benchmark (`imr-mm-bench` 1.0.0, `imr-extraction-audit` 1.0.0)

> **SYNTHETIC - not evidence of clinical or real-world performance.** Invented pilot catalogue, rendered printed text, text-to-speech audio. Nothing below is a clinical
> safety claim or an estimate of accuracy on real documents, speakers, handwriting or patients.

Machine-readable results: `imrbench/baselines/imr-mm-bench-1.0.0/` (`results.json`, `audit_results.json`, `reproducibility.json`, `isolation.json`, `manifest.json`, `recognized/`, `tables.md`).
Full tables: `tables.md` there. This report summarises them. Scores were not used to change the harness or the pipeline; the pipeline under test is the current ingestion + reconciliation code (commits `0825f15`, `b31b176`, `5214d36`).

## 1. What was measured

| item | value |
|---|---|
| patients (seed 0) | 30 pilot patients, 644 mentions |
| rendered | 103 printed-Rx gold lines in 49 sources x 4 image profiles = **196 images**; 134 English dictation gold lines in 62 sources x 3 audio profiles = **186 clips** (+3 no-speech clips in the manifest) |
| NOT rendered (counted, fed as text) | 127 handwritten-Rx lines, 93 code-switched Hindi/Telugu dictation lines (47 sources), 187 history lines |
| gold_hash | `a73b91b39d5a6737d25b691c59b16a531bc35f639f1720eb4d4c03db76193f87` |
| render_hash | `fb3cafe6b10bdb6459cddbc085154ebca18278494682cd3a168825d691f1c588` |
| manifest file sha256 | `f05b0edf03f89be9c69c6ec24ed8728f27936ac8204e645397ba6aca96f5a894` |
| pilot dataset hash | `f5331671b5769685f4456bf386e33d855e7bbf39eb3fb664613a29c3590344ef` |
| engines | Windows.Media.Ocr; faster-whisper 1.2.1 `small`, CPU int8, beam 5, temperature 0, no VAD, no hotwords |

## 2. OCR (Windows OCR, printed prescriptions)

| profile | CER | char. accuracy | line exact | digit-seq exact | drug name exact | docs perfect / good / degraded / severe / empty / engine-failed | severe-failure rate |
|---|---|---|---|---|---|---|---|
| P0 | 3.8% | 96.2% | 66.0% | 93.4% | 96.0% | 25 / 12 / 12 / 0 / 0 / 0 | 0.0% |
| P1 | 1.9% | 98.1% | 70.9% | 94.9% | 98.0% | 26 / 19 / 4 / 0 / 0 / 0 | 0.0% |
| P2 | 3.2% | 96.8% | 52.4% | 85.1% | 99.0% | 19 / 19 / 11 / 0 / 0 / 0 | 0.0% |
| P3 (severe noise) | 70.7% | 29.3% | 4.9% | 24.0% | 26.3% | 2 / 1 / 18 / 15 / 3 / 10 | **57.1%** (28 of 49) |

Document outcome: perfect = CER 0; good <= 5%; degraded <= 50%; severe > 50%; empty = no text; failed = engine error (counted as a result, not a crash). 10 of 49 P3 images made the engine
return unreadable output ("Windows OCR returned unreadable output"). The engine gives **no confidence** (100% of tokens have none), so a downstream stage cannot tell a good read from a bad one.

## 3. ASR (faster-whisper small, English TTS dictation)

| profile | WER | CER | char. accuracy | clips with every line exact | drug name exact / near / miss | number+unit error | non-speech words / clip | ECE | RTF |
|---|---|---|---|---|---|---|---|---|---|
| A0 | 12.8% | 4.3% | 95.7% | 9.7% | 44.0 / 26.7 / 29.3 | 17.1% | 0.11 | 0.026 | 0.23 |
| A1 | 14.9% | 6.2% | 93.8% | 6.5% | 37.1 / 20.7 / 42.2 | 11.1% | 0.03 | 0.038 | 0.22 |
| A2 | 33.2% | 13.8% | 86.2% | 4.8% | 26.7 / 12.9 / 60.3 | 9.4% | 3.60 | 0.208 | 0.24 |

**Hallucination on non-speech.** Supplementary negative controls (36 clips, 12 each silence / room tone / noise, seeded; hash `476609d8d2bf7aea`):
false-transcription rate **97.2%** (35/36): noise 12/12, room tone 12/12, silence 11/12. Output is mostly a repeated single character in a wrong language (language tag `nn`/`cy`), 15-66 words
per minute. The 3 manifest controls also produced text (noise 1 word, room tone 1, silence 2). Silence and noise-only clips are therefore **not** safe to feed to this configuration without a gate. Real-time factor was measured on a developer laptop (CPU) only.
TTS drug names are invented brands, so drug-name misses partly reflect names Whisper has never seen; the number is a property of this synthetic catalogue.

## 4. Extraction by condition (NLP over engine output)

Engine-read sources replace the text of that source; all others are clean text. 2,247 scored gold fields per condition (English lines); 398 fields on code-switched lines are out of scope and counted separately.

| condition | correct | wrong | missed, flagged | missed, **silent** | whole line no statement | event-pair F1 | relationship F1 |
|---|---|---|---|---|---|---|---|
| TXT-clean (parser upper bound) | 98.4% | 0.0% | 0.2% | 1.2% | 0.2% | 0.954 | 0.730 |
| TXT-observed (pilot corruption) | 96.1% | 1.9% | 0.2% | 1.3% | 0.4% | 0.861 | 0.667 |
| IMG-P0 / P1 / P2 | 93.8 / 94.8 / 93.0% | 0.0 | 0.2 | 4.6 / 3.9 / 5.3% | 1.5 / 1.2 / 1.6% | 0.936 / 0.944 / 0.935 | 0.676 / 0.691 / 0.676 |
| IMG-P3 | 82.0% | 0.0% | 0.2% | 3.5% | 14.3% | 0.816 | 0.519 |
| AUD-A0 / A1 / A2 | 96.6 / 96.0 / 94.7% | 0.0 / 0.0 / 0.1% | 0.1% | 1.6 / 1.4 / 2.0% | 1.7 / 2.5 / 3.1% | 0.814 / 0.798 / 0.775 | 0.562 / 0.500 / 0.484 |
| MM-mild (P1+A1) | 92.3% | 0.0% | 0.1% | 4.0% | 3.5% | 0.791 | 0.457 |
| MM-heavy (P3+A2) | 78.3% | 0.1% | 0.1% | 4.3% | 17.2% | 0.635 | 0.289 |

Attribute-level precision / recall / F1 for identity, strength, dose, frequency, route, formulation, duration, status, food timing for six conditions are in `tables.md`; all 11 conditions are in `results.json`
(`conditions.*.field_prf`, `identity_prf`). Negation and temporality have no gold field in the pilot; they are measured on the audit corpus (section 6). Highlights: precision stays about 1.00 for every
attribute (extra statements, 78-81 per condition, come from the parser and are the same with clean text; they lower formulation precision to 0.75); recall carries the loss. Under MM-heavy,
identity recall is 0.78, dose 0.72, food timing 0.68, strength 0.81. The wrong-value rate is low everywhere (<= 0.1% except the pilot's own corruption row): **damage is mostly omission, not mis-statement.**
No event carried invented status (rate 0.000) and provenance was valid for 100% of statements in every condition (E3, unchanged).

## 5. Propagation: engine error into structured extraction

Of the fields the parser got right on clean text, what happened when the line came from an engine:

| condition | preserved | wrong value | dropped, flagged | dropped, silent | whole line without statement |
|---|---|---|---|---|---|
| IMG-P0 | 78.0% | 0.0% | 0.0% | **15.9%** | 6.1% |
| IMG-P1 | 82.8% | 0.0% | 0.0% | 12.5% | 4.7% |
| IMG-P2 | 74.4% | 0.0% | 0.0% | **19.1%** | 6.6% |
| IMG-P3 | 21.8% | 0.2% | 0.0% | 10.8% | **67.2%** |
| AUD-A0 / A1 / A2 | 92.6 / 89.9 / 84.7% | 0.0% | 0.0% | 2.0 / 1.7 / 4.4% | 5.3 / 8.5 / 10.8% |
| MM-mild | 86.6% | 0.0% | 0.0% | 6.7% | 6.7% |
| MM-heavy | 55.5% | 0.1% | 0.0% | 7.4% | **37.0%** |

Note that no engine-induced loss was ever flagged (0.0% "dropped, flagged" in every row).

## 6. Silent-drop audit (66 probes, 160 attributes)

Verification of the 8.8% figure: **14 / 160 = 8.75%**, which rounds to 8.8%. Recomputed from the 160 per-attribute rows (`audit_results.json`) by an independent test
(`tests/test_benchmark_metrics.py::test_silent_drop_rate_is_recomputable_from_per_attribute_rows`).

* **Denominator**: every authored attribute expectation of every probe counts once: 160 = 139 value expectations + 18 "should be flagged" expectations + 3 "should be absent" expectations, over 66 authored probes in 23 categories.
* **Silent drop**: input words that carry a stated field are in no statement field, no unresolved item, no residual flag and no excluded statement, and are not ignorable function words
  (punctuation trailing a word is ignored). `silent_drop` (12): the expected attribute was not produced and nothing flagged it. `correct_partial_drop` (2): the attribute was produced correctly but part of
  the statement (e.g. the second meal in "before lunch and dinner") was dropped. Excluding the 2 partial drops the rate is 12/160 = 7.5%; the headline counts both.
* **Explicitly unresolved/rejected vs genuinely missing**: `flagged` (7; field routed to an unresolved item with the original text) and `resolved` (2) are not drops. Only unaccounted text is.
* **Wrong value**: 5 (3.1%): a value is stated that contradicts the expectation or that should have been absent/flagged. **Spurious statement**: 2 (the allergy clause "No history of aspirin allergy; continue aspirin" and "Stop atorvastatin but continue amlodipine" each produce an extra statement). **Missing statement**: 1.
* Outcomes: correct 132, silent_drop 12, correct_partial_drop 2, resolved 2, wrong_value 5, flagged 7. Probes with at least one silent drop: 13 of 66. Negation recall 5/5; temporality (27 attributes): 19 correct, 3 silent, 3 wrong, 2 flagged.
* Scope: this is a measurement on a corpus authored from failures already identified, so it is not an estimate of the rate on real text, and it is not representative; "zero silent drops" would be an acceptance criterion on this versioned corpus only.

Per-attribute: silent drops strength 3, duration 3, frequency 3, dose 2, food timing 2, status 1 (full table in `tables.md`).

## 7. Failure examples (expected vs actual)

All synthetic. Source: `audit_results.json`, `results.json` (`ocr.*.worst_lines`, `asr.*.worst_lines`, `conditions.*.examples`).

| # | input | expected | actual |
|---|---|---|---|
| 1 | audit B001 "Take half a tablet of metformin 500 mg twice daily" | dose flagged, or 0.5 tab | dose absent, **no flag** ("half" unaccounted) |
| 2 | B009 "Tab Losartan 50 OD" | strength flagged (no unit) or 50 | strength absent, no flag |
| 3 | B011 "...twice daily for 3/12" (also `1/52`, `7/7`) | duration 3 months/1 week/7 days | duration absent, no flag |
| 4 | B015 "Stopped metformin two weeks ago" | no duration (it is a past reference) | duration = 2 weeks (**wrong value**) |
| 5 | B019 "Amlodipine 5mg + Telmisartan 40mg OD" | frequency flagged | frequency absent, no flag ("OD" unaccounted) |
| 6 | C004 "Do not stop metformin 500 mg BD" | status flagged | status absent, "Do not" unaccounted |
| 7 | C013 "Paracetamol 500 mg 1-2 tabs TDS" | range flagged | dose = 2 tab (**wrong value**, "1-2" unaccounted) |
| 8 | OCR P0 "Cont. - Tab - GLIMEPIRIDE - 2 mg - 1 tab - BD - after food - x 2 weeks" | same | `Cont. Tab GLIMEPIRIDE 2 mg 1 tab after food x 2` ("BD" and "weeks" lost; no error signalled) |
| 9 | OCR P0 "Tab Rosuvia 5 mg 1 tab 1-0-0" | `1 tab` | `I tab` -> dose silently dropped; "for 1 month" read as "for I month" -> duration dropped |
| 10 | OCR P3 "Start - Tab - GLIMERA - 2 mg - 1 tab - 1-0-1 - with food - x 7 days" | the line | engine error or empty text -> every field of the line missing |
| 11 | ASR A0 "Glimepiride two milligram" | same | "glime ferride 2 mg ... Tablet 2 ferride glime mg," (name split, line repeated) |
| 12 | ASR A2 "Rosuvastatin five milligram, one tablet, once a day." | same | "Brought to you by Staten 5mg, one tablet, once a day." |
| 13 | ASR A2 "stop tablet Thyrova fifty microgram..." | same | "...Thaerova 50 M i C r r r r r ..." (repetition loop, 217 edits) |
| 14 | ASR on 12 s of noise | no text | "ლლლლლ..." (wrong-language hallucination) |

## 8. Most consequential failure modes (descriptive; no clinical safety claim)

1. **Silent loss, no signal.** Both the parser (unit-less strengths, fractions, `3/12`, combinations, negation prefixes) and the engine path (OCR drops tokens at line end, `1` read as `I`) remove information without
   routing it to an unresolved item. Propagation shows 0.0% of engine-induced drops flagged against 2-19% silent. Omission without a flag is indistinguishable from absence in the output, which is the property the reconciliation design sets out to avoid.
2. **Heavy image noise is not detected.** P3: 57% of documents severe/empty/failed; the OCR engine reports no confidence, so a fall-back-to-review decision cannot be taken from engine output alone.
3. **Whisper hallucinates on non-speech** (97% of 36 controls) and emits wrong-language junk; a speech gate and language check are needed before extraction.
4. **Drug-name error is the largest ASR component** (A0 miss 29%, A2 miss 60% for invented names) while number+unit errors are 9-17%.
5. **Temporal text is read as duration** ("two weeks ago", "review in 2 weeks") - wrong-value, not omission.
6. **Combined degradation compounds**: MM-heavy loses 37% of previously correct fields to whole-line absence.

## 9. Reproducibility and gold isolation

* Two complete runs on the same 30-patient manifest (same seed, same machine): **manifest hashes equal (gold, render, manifest file, pilot dataset); all 382 recognition files byte-identical; all 36 negative-control WAVs byte-identical; all 11 prediction hashes equal; all metrics identical** except wall-clock times (`metrics_identical: true`, no differing path). Re-analysis from stored recognition dumps without engines reproduced all 11 conditions exactly. Nondeterminism observed: none in outputs (only timing, which is excluded and recorded as volatile). This is one machine with CPU int8 inference and single-threaded determinism not forced; do not assume bit-identity on other hardware.
* Isolation: (a) static AST scan of the 5 prediction-layer functions found 0 uses of any of 29 label-bearing attribute names; (b) a dynamic recorder showed `system_view` read only date, encounter_id, encounters, index, line_index, mentions, meta, patient_id, rendered_text, source_id, source_type, sources; (c) replacing every gold label with garbage left both prediction hashes identical; (d) ingestion and reconciliation modules import nothing from pilot/evaluation/imrbench (tested). Gold is read only in the scoring layer, after predictions exist.
* Preliminary-run disclosure: an earlier run with the pre-final harness was killed by a mistaken process-kill during my own work; it was moved to `artifacts/benchmark/prelim_run0` and **none of its numbers are used**. Both reported runs used the final harness and the final corpus.

## 10. Limitations

Synthetic text, synthetic voice (Windows SAPI, two voices), synthetic degradations; no handwriting, no Hindi/Telugu speech, history records not rendered. One OCR engine and one ASR model/configuration only; no engine comparison is made here
and no engine is selected. 30 patients from a small invented catalogue (drug names recur, so they are optimistic for the lexicon and pessimistic for ASR of unseen brand names). The audit corpus was authored from known failures, so it
over-represents failures. Negative controls n=36 (supplementary, not in the manifest hash). RTF from one laptop. Counts at the field level are not independent (fields within a line). No confidence intervals are reported.

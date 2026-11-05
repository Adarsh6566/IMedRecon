> **SYNTHETIC - not evidence of clinical or real-world performance**

### Corpus `imr-mm-bench` 1.0.0 (seed 0, 30 pilot patients)

gold_hash `a73b91b39d5a6737`, render_hash `fb3cafe6b10bdb64`, manifest file sha256 `f05b0edf03f89be9`, pilot dataset hash `f5331671b5769685`

| item | count |
|---|---|
| pilot mentions (all sources) | 644 |
| printed-prescription gold lines rendered | 103 |
| English dictation gold lines rendered | 134 |
| images (sources x profiles) | 196 |
| audio clips (sources x profiles) | 186 |
| handwritten-prescription lines NOT rendered | 127 |
| non-English dictation lines NOT rendered | 93 (47 sources) |
| history-record lines NOT rendered (text path) | 187 |

### OCR (Windows OCR) by image profile

| profile | images | engine failures | gold lines | CER | character accuracy | WER | line exact | digit-seq exact | drug name exact / near / miss | docs perfect | good (<=5% CER) | degraded (<=50%) | severe (>50%) | empty | failed | severe-failure rate | spurious tokens / image | tokens without confidence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P0 | 49 | 0 | 103 | 3.8% | 96.2% | 8.6% | 66.0% | 93.4% | 96.0% / 0.0% / 4.0% | 25 | 12 | 12 | 0 | 0 | 0 | 0.0% | 0.00 | 100% |
| P1 | 49 | 0 | 103 | 1.9% | 98.1% | 6.4% | 70.9% | 94.9% | 98.0% / 0.0% / 2.0% | 26 | 19 | 4 | 0 | 0 | 0 | 0.0% | 0.00 | 100% |
| P2 | 49 | 0 | 103 | 3.2% | 96.8% | 8.7% | 52.4% | 85.1% | 99.0% / 0.0% / 1.0% | 19 | 19 | 11 | 0 | 0 | 0 | 0.0% | 0.00 | 100% |
| P3 | 49 | 10 | 103 | 70.7% | 29.3% | 77.7% | 4.9% | 24.0% | 26.3% / 5.1% / 68.7% | 2 | 1 | 18 | 15 | 3 | 10 | 57.1% | 0.00 | 100% |

### ASR (faster-whisper small) by audio profile

| profile | clips | failures | gold lines | WER | CER | character accuracy | clips with every line exact | drug name exact / near / miss | number+unit error | median start err (s) | median end err (s) | non-speech words / clip | language=en | ECE | real-time factor |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A0 | 62 | 0 | 134 | 12.8% | 4.3% | 95.7% | 9.7% | 44.0% / 26.7% / 29.3% | 17.1% | 0.44 | 0.85 | 0.11 | 100% | 0.026 | 0.23 |
| A1 | 62 | 0 | 134 | 14.9% | 6.2% | 93.8% | 6.5% | 37.1% / 20.7% / 42.2% | 11.1% | 0.50 | 0.87 | 0.03 | 100% | 0.038 | 0.22 |
| A2 | 62 | 0 | 134 | 33.2% | 13.8% | 86.2% | 4.8% | 26.7% / 12.9% / 60.3% | 9.4% | 0.49 | 0.87 | 3.60 | 100% | 0.208 | 0.24 |

### ASR negative controls (audio with no speech; any word is a false transcription)

Supplementary set of 36 clips (12 per kind, seeded durations 3-10 s and levels), hash `476609d8d2bf7aea`; plus the 3 controls of the main manifest: noise 1 words; room_tone 1 words; silence 2 words.

| kind | clips | clips with text | false-transcription rate | words / minute | characters in total | languages reported | example output |
|---|---|---|---|---|---|---|---|
| noise | 12 | 12 | 100.0% | 14.9 | 1073 | nn 12 | `ლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლ` |
| room_tone | 12 | 12 | 100.0% | 15.5 | 1116 | nn 12 | `ლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლლ` |
| silence | 12 | 11 | 91.7% | 66.5 | 909 | cy 3, en 1, nn 7 | `Rwy'n meddwl, mae'n meddwl, mae'n meddwl` |
| **all** | 36 | 35 | 97.2% | | | | |

### Extraction and end to end, by condition

Engine-read sources replace the text of that source; every other source is clean (or, in the first row, observed) text. Counts are over gold fields of English lines with an aligned statement or none; code-switched (Hindi/Telugu) dictation lines are out of scope for the English parser and are counted separately, not scored.

| condition | gold fields | correct | wrong | missed, flagged | missed, SILENT | no statement for the line | extra | spurious statements | unsupported-language fields (not scored) |
|---|---|---|---|---|---|---|---|---|---|
| AUD-A0 | 2247 | 96.6% | 0.0% | 0.1% | 1.6% | 1.7% | 79 | 0 | 398 |
| AUD-A1 | 2247 | 96.0% | 0.0% | 0.1% | 1.4% | 2.5% | 81 | 0 | 398 |
| AUD-A2 | 2247 | 94.7% | 0.1% | 0.1% | 2.0% | 3.1% | 78 | 0 | 398 |
| IMG-P0 | 2247 | 93.8% | 0.0% | 0.2% | 4.6% | 1.5% | 80 | 0 | 398 |
| IMG-P1 | 2247 | 94.8% | 0.0% | 0.2% | 3.9% | 1.2% | 80 | 0 | 398 |
| IMG-P2 | 2247 | 93.0% | 0.0% | 0.2% | 5.3% | 1.6% | 80 | 0 | 398 |
| IMG-P3 | 2247 | 82.0% | 0.0% | 0.2% | 3.5% | 14.3% | 80 | 0 | 398 |
| MM-heavy | 2247 | 78.3% | 0.1% | 0.1% | 4.3% | 17.2% | 78 | 0 | 398 |
| MM-mild | 2247 | 92.3% | 0.0% | 0.1% | 4.0% | 3.5% | 81 | 0 | 398 |
| TXT-clean | 2247 | 98.4% | 0.0% | 0.2% | 1.2% | 0.2% | 80 | 0 | 398 |
| TXT-observed | 2247 | 96.1% | 1.9% | 0.2% | 1.3% | 0.4% | 79 | 0 | 398 |

Attribute-level precision / recall / F1 (TP = correct; FP = wrong + extra; FN = wrong + missed + no statement; identity: positives are resolved gold identities):

| attribute | AUD-A0 | AUD-A2 | IMG-P0 | IMG-P3 | MM-heavy | TXT-clean |
|---|---|---|---|---|---|---|
| identity | 1.00 / 0.83 / 0.91 | 1.00 / 0.81 / 0.89 | 1.00 / 0.93 / 0.96 | 1.00 / 0.92 / 0.96 | 1.00 / 0.78 / 0.88 | 1.00 / 0.93 / 0.96 |
| strength | 1.00 / 0.98 / 0.99 | 1.00 / 0.96 / 0.98 | 1.00 / 0.96 / 0.98 | 1.00 / 0.84 / 0.91 | 0.99 / 0.81 / 0.89 | 1.00 / 0.99 / 1.00 |
| dose_quantity | 1.00 / 0.97 / 0.98 | 1.00 / 0.95 / 0.97 | 1.00 / 0.89 / 0.94 | 1.00 / 0.77 / 0.87 | 1.00 / 0.72 / 0.84 | 1.00 / 0.99 / 1.00 |
| frequency | 1.00 / 0.93 / 0.97 | 1.00 / 0.92 / 0.96 | 1.00 / 0.90 / 0.95 | 1.00 / 0.79 / 0.88 | 1.00 / 0.76 / 0.87 | 1.00 / 0.95 / 0.97 |
| route | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 | 1.00 / 0.96 / 0.98 | 1.00 / 0.81 / 0.89 | 1.00 / 0.81 / 0.89 | 1.00 / 1.00 / 1.00 |
| formulation | 0.75 / 0.96 / 0.84 | 0.75 / 0.95 / 0.84 | 0.75 / 0.97 / 0.84 | 0.71 / 0.79 / 0.75 | 0.70 / 0.74 / 0.72 | 0.75 / 1.00 / 0.86 |
| duration | 1.00 / 0.98 / 0.99 | 1.00 / 0.97 / 0.98 | 1.00 / 0.94 / 0.97 | 1.00 / 0.85 / 0.92 | 1.00 / 0.82 / 0.90 | 1.00 / 1.00 / 1.00 |
| status | 1.00 / 0.98 / 0.99 | 1.00 / 0.95 / 0.97 | 1.00 / 0.98 / 0.99 | 1.00 / 0.90 / 0.95 | 1.00 / 0.85 / 0.92 | 1.00 / 1.00 / 1.00 |
| food_timing | 1.00 / 0.97 / 0.99 | 1.00 / 0.93 / 0.96 | 1.00 / 0.89 / 0.94 | 1.00 / 0.76 / 0.86 | 1.00 / 0.68 / 0.81 | 1.00 / 1.00 / 1.00 |
| **all fields (excluding identity)** | 0.96 / 0.97 / 0.97 | 0.96 / 0.95 / 0.96 | 0.96 / 0.94 / 0.95 | 0.96 / 0.82 / 0.88 | 0.96 / 0.78 / 0.86 | 0.97 / 0.98 / 0.97 |

Identity resolution (aligned mentions): correct / wrong (false merge or false resolution) / left unresolved / gold UNMAPPED correctly unmapped:

| condition | correct | wrong | left unresolved | unmapped correct |
|---|---|---|---|---|
| AUD-A0 | 519 | 1 | 103 | 10 |
| AUD-A1 | 510 | 0 | 110 | 10 |
| AUD-A2 | 498 | 1 | 118 | 10 |
| IMG-P0 | 581 | 0 | 47 | 9 |
| IMG-P1 | 585 | 0 | 45 | 9 |
| IMG-P2 | 582 | 0 | 46 | 9 |
| IMG-P3 | 519 | 0 | 48 | 8 |
| MM-heavy | 430 | 1 | 120 | 8 |
| MM-mild | 508 | 0 | 109 | 9 |
| TXT-clean | 587 | 0 | 46 | 10 |
| TXT-observed | 541 | 1 | 88 | 10 |

End-to-end (E3 timeline evaluation of the full patient records, unchanged E3):

| condition | event-pair F1 | lineage-pair F1 | relationship F1 | provenance valid | invented status | schema problems |
|---|---|---|---|---|---|---|
| AUD-A0 | 0.814 | 0.829 | 0.562 | 1.000 | 0.000 | 0 |
| AUD-A1 | 0.798 | 0.813 | 0.500 | 1.000 | 0.000 | 0 |
| AUD-A2 | 0.775 | 0.794 | 0.484 | 1.000 | 0.000 | 0 |
| IMG-P0 | 0.936 | 0.943 | 0.676 | 1.000 | 0.000 | 0 |
| IMG-P1 | 0.944 | 0.945 | 0.691 | 1.000 | 0.000 | 0 |
| IMG-P2 | 0.935 | 0.943 | 0.676 | 1.000 | 0.000 | 0 |
| IMG-P3 | 0.816 | 0.830 | 0.519 | 1.000 | 0.000 | 0 |
| MM-heavy | 0.635 | 0.658 | 0.289 | 1.000 | 0.000 | 0 |
| MM-mild | 0.791 | 0.803 | 0.457 | 1.000 | 0.000 | 0 |
| TXT-clean | 0.954 | 0.955 | 0.730 | 1.000 | 0.000 | 0 |
| TXT-observed | 0.861 | 0.869 | 0.667 | 1.000 | 0.000 | 0 |

### Propagation of engine errors into structured extraction

Gold fields of engine-read lines that the clean-text parser got right, and what became of each under the engine's output:

| condition | fields | preserved | misread (wrong value) | dropped, flagged | dropped, silently | whole line without statement |
|---|---|---|---|---|---|---|
| AUD-A0 | 544 | 92.6% | 0.0% | 0.0% | 2.0% | 5.3% |
| AUD-A1 | 544 | 89.9% | 0.0% | 0.0% | 1.7% | 8.5% |
| AUD-A2 | 544 | 84.7% | 0.0% | 0.0% | 4.4% | 10.8% |
| IMG-P0 | 472 | 78.0% | 0.0% | 0.0% | 15.9% | 6.1% |
| IMG-P1 | 472 | 82.8% | 0.0% | 0.0% | 12.5% | 4.7% |
| IMG-P2 | 472 | 74.4% | 0.0% | 0.0% | 19.1% | 6.6% |
| IMG-P3 | 472 | 21.8% | 0.2% | 0.0% | 10.8% | 67.2% |
| MM-heavy | 1016 | 55.5% | 0.1% | 0.0% | 7.4% | 37.0% |
| MM-mild | 1016 | 86.6% | 0.0% | 0.0% | 6.7% | 6.7% |

### Extraction audit corpus `imr-extraction-audit` 1.0.0 (authored probes)

Denominator: 160 attributes in 66 probes (absent 3, flag 18, value 139). **Silent drops: 14 = 12 silent_drop + 2 correct_partial_drop, 8.75% of 160.** Wrong values: 5 (3.12%). Spurious statements: 2. Missing statements: 1. Probes with at least one silent drop: 13 of 66.

| attribute | attributes | expected values | correct | wrong value (on a value) | wrong value (on a flag/absent expectation) | flagged | resolved (allowed) | silent drops | precision of stated values | recall of expected values |
|---|---|---|---|---|---|---|---|---|---|---|
| dose_quantity | 8 | 4 | 4 | 0 | 1 | 0 | 1 | 2 | 100.0% | 100.0% |
| duration | 13 | 7 | 4 | 0 | 3 | 3 | 0 | 3 | 100.0% | 57.1% |
| food_timing | 7 | 7 | 7 | 0 | 0 | 0 | 0 | 2 | 100.0% | 100.0% |
| formulation | 2 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| frequency | 57 | 50 | 49 | 0 | 1 | 3 | 1 | 3 | 100.0% | 98.0% |
| route | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| status | 14 | 13 | 12 | 0 | 0 | 1 | 0 | 1 | 100.0% | 92.3% |
| strength | 58 | 55 | 55 | 0 | 0 | 0 | 0 | 3 | 100.0% | 100.0% |

Negation (probes where the text says the medication is NOT prescribed: 5): correctly produced no prescribed statement in 5 (recall 100.0%). Temporality (past_reference, duration_abbrev, duration_forms): 27 attributes, correct 19, flagged 2, silent_drop 3, wrong_value 3; wrong-value rate 11.1%.

| category | attributes | correct | silent drop (incl. partial) | wrong value | flagged / resolved |
|---|---|---|---|---|---|
| allergy | 5 | 5 | 0 | 0 | 0 |
| combination | 6 | 4 | 2 | 0 | 0 |
| control_dictation | 9 | 9 | 0 | 0 | 0 |
| control_standard | 21 | 21 | 0 | 0 | 0 |
| decimal | 4 | 4 | 0 | 0 | 0 |
| dictation_numbers | 7 | 6 | 1 | 0 | 0 |
| dose_fraction | 12 | 9 | 2 | 0 | 1 |
| duration_abbrev | 12 | 9 | 3 | 0 | 0 |
| duration_forms | 6 | 5 | 0 | 0 | 1 |
| frequency_forms | 4 | 4 | 0 | 0 | 0 |
| hedge | 4 | 4 | 0 | 0 | 0 |
| meal_list | 9 | 7 | 2 | 0 | 0 |
| multi_statement | 8 | 8 | 0 | 0 | 0 |
| negation | 7 | 5 | 1 | 0 | 1 |
| noise_text | 0 | 0 | 0 | 0 | 0 |
| past_reference | 9 | 5 | 0 | 3 | 1 |
| prn | 3 | 2 | 0 | 0 | 1 |
| range | 5 | 3 | 0 | 2 | 0 |
| release_type | 3 | 3 | 0 | 0 | 0 |
| route | 4 | 4 | 0 | 0 | 0 |
| status_cues | 8 | 7 | 0 | 0 | 1 |
| strength_unitless | 8 | 5 | 3 | 0 | 0 |
| unsupported_schedule | 6 | 3 | 0 | 0 | 3 |

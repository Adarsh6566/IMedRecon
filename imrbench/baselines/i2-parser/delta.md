> **SYNTHETIC - not evidence of clinical or real-world performance**

### Extraction audit `imr-extraction-audit` 1.0.0, before and after (same 66 probes, 160 attributes, same scorer)

| measure | before | after |
|---|---|---|
| silent drops (silent_drop + correct_partial_drop) | 14 | 1 |
|   of which silent_drop | 12 | 1 |
|   of which correct_partial_drop | 2 | 0 |
| wrong values | 5 | 0 |
| spurious statements | 2 | 0 |
| missing statements | 1 | 0 |
| flagged (explicit, conservative) | 7 | 16 |
| resolved (allowed value stated) | 2 | 4 |
| correct | 132 | 139 |
| probes with a silent drop | 13 | 1 |
| silent-drop rate | 8.75% | 0.62% |

Attributes whose outcome changed:

| probe | text | field | before | after |
|---|---|---|---|---|
| B001 | Take half a tablet of metformin 500 mg twice daily | dose_quantity (half a tablet) | silent_drop | resolved |
| B004 | Take one and a half tablets of aspirin 75 mg once a day | dose_quantity (one and a half tablets) | silent_drop | resolved |
| B005 | Tab Metformin 500mg 1-0-1 after breakfast and dinner | food_timing (after breakfast and dinner) | correct_partial_drop | correct |
| B006 | Tab Glimepiride 2 mg OD before lunch and dinner | food_timing (before lunch and dinner) | correct_partial_drop | correct |
| B008 | metformin 500 BD and amlodipine 5 OD | strength (500) | silent_drop | flagged |
| B009 | Tab Losartan 50 OD | strength (50) | silent_drop | flagged |
| B011 | Rx metformin 500mg twice daily for 3/12 | duration (3/12) | silent_drop | correct |
| B012 | Tab Metformin 500 mg 1 BD x 1/52 | duration (1/52) | silent_drop | correct |
| B013 | Tab Amoxicillin 500 mg TDS x 7/7 | duration (7/7) | silent_drop | correct |
| B015 | Stopped metformin two weeks ago | duration (two weeks ago) | wrong_value | flagged |
| B016 | Patient stopped aspirin 3 months ago | duration (3 months ago) | wrong_value | flagged |
| B018 | Metformin 500 mg BD, review in 2 weeks | duration (review in 2 weeks) | wrong_value | flagged |
| B019 | Tab Amlodipine 5mg + Telmisartan 40mg OD | frequency (OD) | silent_drop | flagged |
| B020 | Tab Telmisartan 40 mg + Hydrochlorothiazide 12.5 mg OD | frequency (OD) | silent_drop | flagged |
| C004 | Do not stop metformin 500 mg BD | status (Do not stop) | silent_drop | flagged |
| C006 | Stop atorvastatin but continue amlodipine 5 mg OD | status (Stop) | flagged | correct |
| C013 | Tab Paracetamol 500 mg 1-2 tabs TDS | dose_quantity (1-2 tabs) | wrong_value | flagged |
| C014 | Tab Paracetamol 500 mg 2 to 3 times a day | frequency (2 to 3 times a day) | wrong_value | flagged |
| D009 | Levothyroxine twenty five microgram in the morning. | frequency (in the morning) | silent_drop | correct |

### End-to-end conditions re-scored from the same stored engine outputs (share of 2247 gold fields)

| condition | correct before -> after | wrong | missed, flagged | missed, SILENT | no statement for the line | extra statements | E3 unchanged |
|---|---|---|---|---|---|---|---|
| AUD-A0 | 96.6% -> 97.7% | 0.0% -> 0.0% | 0.1% -> 0.1% | 1.6% -> 0.4% | 1.7% -> 1.7% | 79 -> 79 | True |
| AUD-A1 | 96.0% -> 96.9% | 0.0% -> 0.0% | 0.1% -> 0.1% | 1.4% -> 0.4% | 2.5% -> 2.5% | 81 -> 81 | True |
| AUD-A2 | 94.7% -> 95.6% | 0.1% -> 0.1% | 0.1% -> 0.2% | 2.0% -> 1.0% | 3.1% -> 3.1% | 78 -> 78 | True |
| IMG-P0 | 93.8% -> 95.0% | 0.0% -> 0.0% | 0.2% -> 0.3% | 4.6% -> 3.2% | 1.5% -> 1.5% | 80 -> 80 | True |
| IMG-P1 | 94.8% -> 96.0% | 0.0% -> 0.0% | 0.2% -> 0.2% | 3.9% -> 2.6% | 1.2% -> 1.2% | 80 -> 80 | True |
| IMG-P2 | 93.0% -> 94.3% | 0.0% -> 0.0% | 0.2% -> 0.4% | 5.3% -> 3.8% | 1.6% -> 1.6% | 80 -> 80 | True |
| IMG-P3 | 82.0% -> 83.2% | 0.0% -> 0.0% | 0.2% -> 0.3% | 3.5% -> 2.2% | 14.3% -> 14.3% | 80 -> 80 | True |
| MM-heavy | 78.3% -> 79.2% | 0.1% -> 0.1% | 0.1% -> 0.3% | 4.3% -> 3.2% | 17.2% -> 17.2% | 78 -> 78 | True |
| MM-mild | 92.3% -> 93.3% | 0.0% -> 0.0% | 0.1% -> 0.1% | 4.0% -> 3.0% | 3.5% -> 3.5% | 81 -> 81 | True |
| TXT-clean | 98.4% -> 99.6% | 0.0% -> 0.0% | 0.2% -> 0.2% | 1.2% -> 0.0% | 0.2% -> 0.2% | 80 -> 80 | True |
| TXT-observed | 96.1% -> 97.3% | 1.9% -> 1.9% | 0.2% -> 0.2% | 1.3% -> 0.1% | 0.4% -> 0.4% | 79 -> 79 | True |


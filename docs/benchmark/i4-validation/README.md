# I-4 validation artifacts (Day 7b, synthetic)

Report: `../I-4_asr_validation.md` (final). The interim version is commit `186d81f`.

| path | content |
|---|---|
| `results/` | **19 result files, one per run of the validation matrix** (`python -m imrbench.asr_validate matrix`); file name = suite + configuration (`vad`, `prompt`, `cond`). Suites: `i1` x5, `neg` x3, `lasa` x3, `unseen` x2, `vad` x3, `nonspeech` x3. All executed completely; byte-identical to the scratch outputs they were copied from. Never overwritten. |
| `all_runs_table.py`, `all_runs_table.md` | one row per run with headline metrics and a completeness check |
| `final_tables.py`, `final_tables.txt` | negation and VAD-stress tables |
| `negation_analysis.py`, `negation_analysis.json`, `negation_analysis.txt` | polarity flips vs negation-word retention vs status cues; ASR failure vs parser interaction (unchanged parser, same transcript with the drug-name span repaired) |
| `vocab_audit.py`, `vocab_audit.json` | where the per-case prompt names come from, and which of them would not yet exist when the dictation is transcribed |
| `leakage_examples.py`, `leakage_examples_catalogue_prompt.json` | the four lines in which the catalogue prompt put an unspoken term into a transcript (from the Day 7 saved transcripts of the identical decoding) |
| `verify_report_numbers.py` | asserts the numbers quoted in the report against the artifacts above (exit status 0 = no mismatch) |
| `container/` | report, log and versions of the real-model Linux container check (GitHub Actions run 43160148328, 19 of 19 checks passed) |

The scripts take their inputs from this directory except `vocab_audit.py`, `leakage_examples.py` and `negation_analysis.py`, which also import the unchanged `imedrecon` / `imrbench` code (`PYTHONPATH="src;."`); `leakage_examples.py` additionally needs the Day 7 saved transcripts, which are not in the repository (only its output is). Run no engine and change no benchmark, parser or scorer.

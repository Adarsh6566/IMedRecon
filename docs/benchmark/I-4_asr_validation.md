# I-4 (Day 7b): validation of `faster-whisper small + VAD + initial_prompt` - final report

> **SYNTHETIC - not evidence of clinical or real-world performance.** Windows-SAPI text-to-speech (two voices), seeded degradations, invented brand names plus real generic names, a 40-term benchmark catalogue.
> The scorer, parser and metrics are the unchanged `imrbench` / `imedrecon` code; no production code, E1/E2/E3, benchmark definition, scorer, parser or frozen baseline was modified, and nothing was trained.
> This report supersedes the interim report of commit `186d81f` (kept in git history). **All 19 runs of the validation matrix finished.**

## 0. Recommendation

| use | recommendation |
|---|---|
| **Controlled research integration** (transcripts reviewed by a person; evidence spans and uncertainty shown; synthetic and de-identified data only) | **CONDITIONAL GO** |
| **Unattended medication-status extraction** (a "stop", "hold" or "do not take" must be right without a reviewer) | **NO-GO** |

**Why a conditional go.** On this synthetic benchmark the configuration removes the two largest failures of the current adapter: non-speech is no longer transcribed (0 of 108 non-speech clips with VAD; 55 of 72 with the same prompt and no VAD), and drug names are far better (exact 41/35/24% → 89/90/82% with a per-case vocabulary; A0/A1/A2). The negation word survives transcription in every run, and polarity flips of negated sentences in noise fall from 18.8% (current decoding) to **3.1%**. It runs inside the real worker container under Landlock with modest resources.

**Why no unattended use.** The **10 of 56 noisy status-cue sentences (17.9%) whose status word was misheard are not fixed by the provisional configuration**: "stop" became "stock" in 7 of 8 noisy sentences, "hold" became "whole" (2) and "start" became "stark" (1). The current decoding has exactly the same 10. A transcript that says "Stock tablet metformin 500 milligram" carries no status, so a stopped medication is silently indistinguishable from an unspecified one. The prompt does not address this because it contains drug names, not instruction words; whether adding them helps is **untested** and is not claimed.

**Conditions for the conditional go** (section 10): speech gate always on; per-case vocabulary built only from documents already recognised when the job runs; no `hotwords`; the model and two read-only Landlock additions provisioned as described in section 8; richer provenance recorded; reviewer-visible warning when a statement has no status or a drug name is unresolved; every statement remains synthetic evidence until real speech is evaluated.

### Executed is not the same as passed
All **19 of 19 runs executed completely** (every expected clip scored; section 1). That says nothing about safety. Against the 11 acceptance criteria of section 9: **8 pass** (with the caveats given there), **1 fails** (silent status-word loss in noise), **2 are open** (provenance in the production adapter, vocabulary timing). A passing run is not a passing criterion, and the failing criterion blocks the unattended use above.

## 1. The 19 runs (all executed completely; results in `docs/benchmark/i4-validation/results/`)

| # | suite | configuration | executed completely | wall s | headline metrics (A0 = clean, A1 = telephone, A2 = noisy room) |
|---|---|---|---|---|---|
| 1 | i1 | VAD, prompt = catalogue | yes | - | WER 4.3 / 5.7 / 6.9; exact names 87.9 / 86.2 / 78.4; unspoken prompt term in 1 / 1 / 2 of 134 lines; wrong fields 1 / 1 / 2; event F1 0.923 / 0.921 / 0.911; controls with text 0 of 36 |
| 2 | i1 | VAD, prompt = half of the dictated names removed | yes | - | WER 5.5 / 6.7 / 9.9; exact names 79.3 / 75.0 / 57.8; unspoken term 3 / 6 / 4; wrong fields 1 / 1 / 2; F1 0.903 / 0.897 / 0.867; controls 0 |
| 3 | i1 | VAD, no prompt | yes | - | WER 12.5 / 13.8 / 18.9; exact names 41.4 / 35.3 / 24.1; unspoken term 0 / 0 / 0; wrong fields 1 / 1 / 2; F1 0.814 / 0.792 / 0.756; controls 0 |
| 4 | i1 | VAD, prompt = per-case vocabulary | yes | - | WER 3.9 / 5.1 / 6.6; exact names 88.8 / 89.7 / 81.9; unspoken term 0 / 1 / 5; wrong fields 0 / 1 / 0; F1 0.926 / 0.925 / 0.917; controls 0 |
| 5 | i1 | VAD, prompt = a wrong case's vocabulary | yes | - | WER 9.3 / 11.2 / 15.6; exact names 50.0 / 48.3 / 37.1; unspoken term 2 / 1 / 2; wrong fields 1 / 1 / 1; F1 0.825 / 0.818 / 0.794; controls 0 |
| 6 | neg | VAD, prompt = catalogue (provisional) | yes | 3256 | polarity flips on 64 negated sentences A0 0.0% / A2 3.1%; negation word retained 100% / 100%; status cue recorded by the parser on 56 cue sentences A0 56 / A2 46 |
| 7 | neg | VAD, no prompt | yes | 2750 | flips A0 0.0% / A2 20.3%; negation word retained 100% / 100%; status cue recorded A0 49 / A2 33 |
| 8 | neg | no VAD, no prompt, conditioning on previous text (current adapter) | yes | 5257 | flips A0 0.0% / A2 18.8%; negation word retained 100% / 100%; status cue recorded A0 47 / A2 30 |
| 9 | lasa | VAD, prompt = catalogue | yes | 426 | spoken look-alike exact A0 68.8% / A2 37.5%; prompt member emitted instead 0 / 0 of 16; WER 5.8 / 18.3 |
| 10 | lasa | VAD, prompt = catalogue + the other pair members | yes | 447 | exact 62.5% / 43.8%; prompt member emitted instead 0 / 1 of 16; WER 5.4 / 14.3 |
| 11 | lasa | VAD, no prompt | yes | 319 | exact 62.5% / 31.2%; 0 / 0; WER 14.7 / 29.5 |
| 12 | unseen | VAD, prompt = catalogue | yes | 757 | exact names A0 50.0% / A2 22.5%; WER 9.4 / 16.9; lines containing a catalogue term 0 / 0 |
| 13 | unseen | VAD, no prompt | yes | 480 | exact names 47.5% / 7.5%; WER 12.2 / 24.4; 0 / 0 |
| 14 | vad | default VAD, prompt = catalogue | yes | 3674 | no text at all: 0.0% of 480 clips; under half the words recovered: short 10.8%, sentence 0.4% |
| 15 | vad | no VAD, prompt = catalogue | yes | 3677 | no text at all: 0.0%; under half recovered: short 12.1%, sentence 0.8% |
| 16 | vad | sensitive VAD (`threshold 0.3`), prompt = catalogue | yes | 3679 | no text at all: 0.0%; under half recovered: short 10.8%, sentence 0.4% |
| 17 | nonspeech | default VAD, prompt = catalogue | yes | 273 | clips with text 0 of 72; clips emitting a catalogue drug name 0 |
| 18 | nonspeech | no VAD, prompt = catalogue | yes | 1351 | clips with text **55 of 72**; clips emitting a catalogue drug name **8** |
| 19 | nonspeech | sensitive VAD, prompt = catalogue | yes | 273 | clips with text 0 of 72; drug names 0 |

Generated by `all_runs_table.py` (also saved as `all_runs_table.md`). "Executed completely" = the expected number of profiles or scored clips is present (i1: 3 profiles; neg 368 clips; lasa 64; unseen 80; vad 480; nonspeech 72). Every run: `small`, int8, CPU, beam 5, temperature 0, `condition_on_previous_text=False` except #8.
Wall times of the neg/vad runs are inflated about 3x because six decoders shared 24 threads (oversubscription), not a property of the configuration.

**Provenance of the runs.** The matrix was launched twice. The first launch (previous day) produced runs 1-5, 9-11, 13 and 8, and its process was lost when the session ended; the second launch resumed the matrix, skipped the existing results and produced the other nine. Between the launches only code that does not affect scoring changed (line-level leakage capture for `i1`, which the first-launch `i1` runs therefore lack; skip-existing in the matrix; the clip export for CI). Scratch results and repository copies were compared byte for byte: all 19 identical, none overwritten.

## 2. Method (unchanged from the interim report)

I-1 audio (186 clips, A0 clean / A1 telephone + 20 dB noise / A2 echo + 10 dB noise + clipping; 134 dictation lines) re-rendered on this machine, all 189 files byte-identical to the I-1 manifest; unchanged `asr_item_metrics`, `summarize_asr`, `run_condition`. New synthetic sets in `imrbench/corpus/imr-asr-validation-1.0.0.zip` (304 items, 240 clean recordings; all degradations are seeded pure Python, so Linux CI regenerates the clips): negation/status minimal pairs, look-alike pairs, 20 real drug names absent from the catalogue, VAD stress, non-speech. Prompts: *none*; *catalogue* (the 40 IMR-DrugLex terms); *half* (deterministic half of the dictated names removed from the catalogue: a stress case); *per-case* (names the unchanged parser finds in the same patient's non-dictation documents); *wrong-case* (another patient's per-case list). Polarity is scored with the unchanged parser (section 4).

## 3. Prompt leakage and names absent from the prompt

| prompt | WER % (A0/A1/A2) | exact drug names % | event-pair F1 | lines with an unspoken prompt term (of 134) | wrong extracted values |
|---|---|---|---|---|---|
| none | 12.5 / 13.8 / 18.9 | 41.4 / 35.3 / 24.1 | 0.814 / 0.792 / 0.756 | 0 / 0 / 0 | 1 / 1 / 2 |
| **per-case vocabulary** | **3.9 / 5.1 / 6.6** | **88.8 / 89.7 / 81.9** | **0.926 / 0.925 / 0.917** | 0 / 1 / 5 | **0 / 1 / 0** |
| catalogue (40 terms) | 4.3 / 5.7 / 6.9 | 87.9 / 86.2 / 78.4 | 0.923 / 0.921 / 0.911 | 1 / 1 / 2 | 1 / 1 / 2 |
| catalogue, half the dictated names removed | 5.5 / 6.7 / 9.9 | 79.3 / 75.0 / 57.8 | 0.903 / 0.897 / 0.867 | 3 / 6 / 4 | 1 / 1 / 2 |
| wrong case's list | 9.3 / 11.2 / 15.6 | 50.0 / 48.3 / 37.1 | 0.825 / 0.818 / 0.794 | 2 / 1 / 2 | 1 / 1 / 1 |

Names in vs absent from the prompt (exact %, A0 / A1 / A2): per-case in-prompt 90 / 91 / 84 (n=110), absent 67 / 67 / 50 (n=6); catalogue in-prompt 87 / 86 / 79 (n=105), absent 55 / 45 / 36 (n=11); half-catalogue in-prompt 96 / 93 / 81 (n=54), absent 65 / 60 / 37 (n=62); wrong-case in-prompt 81 / 88 / 81 (n=16), absent 45 / 42 / 30 (n=100) against 41 / 35 / 24 with no prompt.

**Real drug names not in the catalogue** (20 names × 2 voices, the same lines with and without the prompt): exact 47.5% → 50.0% (A0) and 7.5% → 22.5% (A2); no catalogue term appeared in any of the 80 transcripts; the misses are non-words ("searcher line" for sertraline), which the pipeline leaves unresolved.
**Look-alike pairs** (8 pairs, 16 spoken-member lines per profile): with all prompt members present the prompt's member replaced the spoken one in 0 of 16 clean and 1 of 16 noisy lines; the spoken member's exact rate was unchanged at A0 (62.5%) and rose at A2 (31% → 44%).

### Classification of the leakage lines (what the saved artifacts allow)
Line-level transcripts were saved only for the Day 7 probe `small-vad-prompt`, whose decoding is identical to run 1 (same options, same 40-term prompt text; all aggregate numbers equal). Scanning its 402 lines (`leakage_examples.py`, `leakage_examples_catalogue_prompt.json`) finds **4 lines**, matching run 1's counts (1 / 1 / 2):

| lines | spoken → transcript | classification |
|---|---|---|
| 3 (A0, A1, A2) | "Telmira-H" → "Telmira H" | **harmless** - the spoken name is present; the detector counted "telmira" because the hyphen was lost. Same identity (the lexicon treats hyphen and space alike) |
| 1 (A2) | brand "Aspira" → "aspirin" | **brand replaced by its own generic: not a cross-identity substitution.** "Aspira" is a catalogue brand whose generic is aspirin; the unchanged lexicon resolves both "Aspira" and "aspirin" to the identity `aspirin`, which is also the gold identity of that mention. Without the prompt the same noisy clip was transcribed "asks for a" (unresolved) and the clean clips "Aspera" (unresolved); the prompt turned an unresolved name into the correct identity. The cost is fidelity: the transcript shows the generic where the speaker said the brand |

So of 402 scanned lines: **0 harmful substitutions and 0 unsupported medication insertions**. **Not classifiable:** the per-case, half-catalogue and wrong-case runs (counts only: 6, 13 and 5 lines in total) were not saved line by line, so I do not classify them; the 5 per-case lines at A2 (3.7%) remain an unexplained risk.

## 4. Negation and polarity (runs 6-8)

Two noise levels were measured (clean A0 and noisy room A2); there is no finer noise gradient for negation. 64 negated sentences (8 wordings × 4 drugs × 2 voices) and their 64 affirmative twins per profile.

**Polarity flip rate** (the unchanged parser marks a negation in the spoken sentence but not in the transcript) is reported separately from **negation-word retention** (the word "not", "never" or "no longer" is present in the transcript):

| configuration | A0: flips / retention | A2: flips / retention | A2: drug name exact in the 64 negated lines | A2: affirmative sentences flipped or given a negation word |
|---|---|---|---|---|
| current adapter (no VAD, no prompt) | 0/64 (0%) / 64/64 (100%) | **12/64 (18.8%)** / 64/64 (100%) | 24 | 0 |
| VAD, no prompt | 0/64 / 64/64 | **13/64 (20.3%)** / 64/64 | 22 | 0 |
| **VAD + catalogue prompt** | 0/64 / 64/64 | **2/64 (3.1%)** / 64/64 | **56** | 0 |

**Every flip coincided with a garbled drug name and with the negation word being present.** The negation word was never lost, never added to an affirmative sentence, and no affirmative sentence ever flipped. Affected medications: Amlodipine (9, 10 and 0 flips in the three configurations) and Glimepiride (3, 3 and 2); Metformin and Clopidogrel never. Examples (spoken → transcript):
* "Do not take tablet Amlodipine five milligram, once a day." → "Do not take tablet **M low to feed** 5 milligram once a day."
* "Patient is not taking tablet Amlodipine ..." → "Patient is not taking tablet **M load of heme** 5 milligram once a day."
* "Do not take tablet Glimepiride two milligram ..." → "Do not take tablet, **blind your eye** 2 milligram, once a day."
* "No longer taking tablet Glimepiride ..." → "No longer taking tablet, **glide your ride** 2mg, once a day."
* (provisional configuration) "Never take tablet Glimepiride ..." → "Never take tablets, **blind your eye**, two milligram, once a day."; "Do not take tablet Glimepiride ..." → "Do not take tablets **or under eye** 2 milligram ...".

### ASR failure vs parser interaction (the parser and scorer were not changed)
* **ASR failure:** the drug name is garbled by noise. This is the only ASR fault in these flips.
* **Parser interaction:** with a garbled name the frozen parser no longer records the negation although the negation word is in the transcript. Test with the unchanged parser, same transcript, drug-name span repaired to the spoken name: the parser records the negation in **23 of 23 testable flips** (11 of 11, 11 of 11, 1 of 1; 4 of the 27 flips could not be repaired automatically). So the loss is created by the combination "garbled name + parser", not by the missing negation word.
* The prompt acts on the ASR side (names correct: 56 of 64 vs 22-24), which is why the flip rate falls to 3.1%. Garbling does not always flip: of the negated sentences with a garbled name, 28-29 of 64 (A2) were still parsed as negated without the prompt.
* **Residual risk:** 2 flips remain with the provisional configuration. What the system then shows is a statement with an unresolved name and no negation mark, not a known drug.

## 5. Status cues (stop, hold, continue, start, increase, decrease, resume): 56 sentences per profile

A cue is "recorded" when the unchanged parser produces the same status for the transcript as for the spoken sentence.

| configuration | A0 recorded | A2 recorded | A2: unrecorded because the cue word was **misheard (ASR)** | A2: unrecorded although the cue word is present (**parser interaction** with a garbled name) |
|---|---|---|---|---|
| current adapter | 47 / 56 | 30 / 56 | 10 | 16 |
| VAD, no prompt | 49 / 56 | 33 / 56 | 9 | 14 |
| **VAD + catalogue prompt** | **56 / 56** | **46 / 56** | **10** | **0** |

* The prompt removes every parser-interaction failure (the names are right) and leaves **only the misheard cue words: stop → "stock" (7 of 8 noisy sentences), hold → "whole" (2), start → "stark" (1)**. All ten are sound-alike words in the noisy profile; none occurs on clean audio. The counts are the same as in the current adapter (10): **the provisional configuration does not fix them.**
* Inflected forms ("Increased", "Decreased": 3 on clean, 7 on noisy audio) are not failures: the parser still records the change. A word-exact count would wrongly call them lost (39 of 56 exact at A2); the table uses the parser's result.
* Consequence: "Stock tablet metformin 500 milligram, once a day." is a well-formed statement without status. Nothing in the transcript marks it as suspicious (word confidences were not examined for these words). This is why status extraction is **no-go without a reviewer**.

## 6. VAD: false rejection and false acceptance (runs 14-19)

**False acceptance (non-speech, 72 new clips + the 36 I-1 controls, catalogue prompt):** with VAD 0 of 108 clips produced text. Without VAD 55 of 72 produced text and 8 of them listed drug names ("Ramipex, Amlodipine, Telmira-H, Amlodipine, ..." up to 290 words per minute from silence). The `sensitive` setting (threshold 0.3) was also 0 of 72.

**False rejection (24 short utterances of 0.5-1.5 s and 24 sentences under 10 conditions = 480 clips per setting). "No text at all" occurred in 0 of 480 clips for all three settings,** including 40 dB quieter speech, 10× clipping and 0 dB signal-to-noise. Clips with fewer than half of the spoken words recovered (%; no VAD / default VAD / sensitive VAD):

| condition | short utterances | sentences |
|---|---|---|
| clean | 0.0 / 4.2 / 4.2 | 0 / 0 / 0 |
| 20 dB quieter | 4.2 / 0.0 / 0.0 | 0 / 0 / 0 |
| 30 dB quieter | 4.2 / 4.2 / 0.0 | 0 / 0 / 0 |
| 40 dB quieter | 8.3 / 8.3 / 8.3 | 0 / 0 / 0 |
| clipped ×4 | 4.2 / 0.0 / 4.2 | 0 / 0 / 0 |
| clipped ×10 | 4.2 / 8.3 / 8.3 | 0 / 0 / 0 |
| SNR 10 dB | 16.7 / 8.3 / 8.3 | 0 / 0 / 0 |
| SNR 5 dB | 29.2 / 25.0 / 25.0 | 0 / 0 / 0 |
| SNR 0 dB | 29.2 / 33.3 / 33.3 | 0 / 0 / 0 |
| quiet speech in noise (-20 dB, 0 dB SNR) | 20.8 / 16.7 / 16.7 | 8.3 / 4.2 / 4.2 |
| all conditions | 12.1 / 10.8 / 10.8 | 0.8 / 0.4 / 0.4 |

* VAD does not worsen word recovery overall (10.8% vs 12.1% of short utterances) and rescued 10 clips that decoding without VAD got wrong. Five clips fall below the line **only** with VAD; three are artefacts of my recall measure (the transcript "5mg", "75mg" or "After-Fruit" joins tokens; the words are there or equally wrong without VAD), **two are real: "Hold" → "Old" under 10× clipping and "Twice a day" → "Quite the day" at 0 dB**.
* Default and sensitive VAD are indistinguishable at this sample size (24 per cell). The default is kept; no tuning was done.
* The cost seen in Day 7 (default VAD dropped speech at the noisy I-1 profile before any prompt: event F1 0.775 → 0.756) is not contradicted here, but with the prompt the same profile reaches 0.911.
* The VAD removes 5-12% of each clip's duration (silence margins); the Day 7 timing check showed word times staying on the original timeline (not re-measured here).

## 7. Vocabulary: what the per-case prompt may legitimately use (audit, `vocab_audit.py`)

**Rule applied in the benchmark and the exact restrictions it needs in the product**
1. Allowed sources: the lexicon, and the medication names the unchanged parser extracts from the **same patient's non-dictation documents** (printed/handwritten prescriptions, history rows). The dictation itself is never read (audit: 0 dictation sources read; 108 document and 81 history sources parsed), and nothing from the gold labels reaches the list; gold names were used only afterwards to count coverage. The "half" list, which removes dictated names, is an experimental manipulation, not a vocabulary a system could build.
2. **Temporal restriction (not enforced in the benchmark):** at inference time a worker may use only documents of the case that are **already recognised when the dictation job starts**. The benchmark allowed all non-dictation documents of the patient, including later encounters.
3. Measured effect of that difference: of the 116 dictated drug-name occurrences, **93 (80.2%)** appear in a non-dictation document of the same encounter, **11 (9.5%)** only in earlier encounters, **6 (5.2%)** only in later encounters, **6 (5.2%)** nowhere. The 6 later-only names used information that might not exist yet: an upper bound of about **5 points of exact-name accuracy** (88.8 / 89.7 / 81.9 → at worst about 84 / 85 / 77) and not measured.
4. The same-encounter and earlier documents were **clean benchmark text**; in the product they are OCR output, so real coverage will be lower. Coverage here also reflects a generator that writes the same regimen into prescriptions, history and dictation.
5. Design consequence: the job queue gives no guarantee that the prescriptions are recognised before a dictation. Either process documents first, or re-transcribe when new vocabulary becomes available; with no vocabulary the configuration falls back to VAD without a prompt (run 3 behaviour: names 41 / 35 / 24%).

## 8. Real model, real sandbox, Linux container (CI run `43160148328`; `docs/benchmark/i4-validation/container/`)

Worker image + speech layer (faster-whisper 1.2.1, CTranslate2 4.8.4, onnxruntime 1.20.1, PyAV 18.1.0); model `Systran/faster-whisper-small` revision `536b0662742c...`, every file's SHA-256 verified against the pin; `--network none --read-only --cap-drop ALL --no-new-privileges --memory 4g --cpus 2 --pids-limit 128`, uid 10001, Landlock ABI 8, runner kernel 7.0.0-azure. **19 of 19 checks pass.** (Seven CI iterations were needed; each earlier failure was either a defect of my harness - a missing mount, a directory hashed as a file, a variable shadowing the model name - or one of the genuine findings listed below.)

| finding | result |
|---|---|
| unmodified production policy with the model mounted | explicit `asr_unavailable` (not a crash), but for the wrong reason |
| `whisper_available(path)` | **treats a path as a Hugging Face repo name**: a baked-in model directory is always "unavailable". It works when the model is referenced by **name** and resolved from a Hugging Face cache layout (`HF_HOME`, snapshot directory named by the revision) |
| read-only Landlock additions needed | **(1) the model cache directory, (2) `/proc/cpuinfo`.** Without the second, ONNX Runtime (the VAD) aborts the process ("failed to parse processor information"). `/sys/devices/system/cpu` and `/proc/meminfo` were not needed |
| with those two, the unchanged production child | reads the model and transcribes under Landlock |
| probes inside the widened policy | model files readable; model dir not writable; `/models`, other mounted files, `/proc/self/status`, `/etc/passwd`, `/app`, `/scratch` listing and outbound TCP all denied |
| address space (`RLIMIT_AS`) | fails at 1 GiB; works at 2, 3 and 6 GiB (production audio limit 6 GiB) |
| 469 s synthetic dictation, 2 CPUs | wall 116 s (real-time factor **0.25**); an earlier iteration of the same check on another runner (run `43158648405`) 72 s (**0.15**). Max RSS 831 MB; container peak **880 MB of 4 GiB**; no OOM |
| clips through the provisional configuration inside the sandbox | clean WER 0.0-0.14; the four negated sentences kept polarity; silence, noise and hum produced no units |
| failure modes | missing model → explicit `asr_unavailable`; corrupt audio → explicit failure; no empty success |
| provenance | the harness records library versions, options, prompt hash, model revision and per-file hashes (equal to the pin). **The production adapter's `engine_version` is still just "faster-whisper model=small int8"** |

## 9. Acceptance criteria and results

Criteria 1, 3, 5, 8 and 9 were proposed before measuring (Day 7 report, section 5.6); those marked † (2, 4, 6, 7) were fixed in Day 7b after seeing earlier results and are weaker evidence; 10 and 11 are requirements found during the validation.

| # | criterion | result | status |
|---|---|---|---|
| 1 | non-speech false transcription ≤ 1 of 36 and no invented drug name | 0 of 36 (I-1) and 0 of 72 (new) with VAD; without VAD 55 of 72 and 8 drug-name lists | **PASS** |
| 2† | unspoken prompt terms in ≤ 2% of lines at A0/A1 for the recommended lists | catalogue 0.7% / 0.7%; per-case 0% / 0.7%; at A2 1.5% (catalogue) and 3.7% (per-case); 50%-coverage stress list 2.2% / 4.5% | **PASS** at A0/A1; A2 above 2% for the per-case list (open risk) |
| 3 | names absent from the prompt not worse than with no prompt | unseen names 47.5 → 50 and 7.5 → 22.5; wrong list ≈ no prompt (100 lines); 0 catalogue terms in 80 transcripts | **PASS** (small n) |
| 4† | look-alike silent substitutions ≤ 5% of spoken-member lines | 0 of 16 (A0), 1 of 16 (A2) | **PASS, inconclusive** (n = 16) |
| 5 | negation polarity flips ≤ the current decoding; every flip reported | 0 vs 0 (A0); 3.1% vs 18.8% (A2); negation word retained 100%; all flips listed | **PASS** |
| 6† | no silent loss of status words ("stop", "hold", "start") in noise | **10 of 56 (17.9%) at A2 misheard (stop → stock ×7, hold → whole ×2, start → stark ×1); same as the current adapter; 0 on clean audio** | **FAIL** |
| 7† | VAD false rejection: no empty output; no worse than no VAD | 0 of 480 empty in every setting; 10.8% vs 12.1% (short), 0.4% vs 0.8% (sentence); 2 real VAD-caused word losses vs 10 rescues | **PASS** (n = 24 per cell) |
| 8 | no worsening of wrong extracted values | per-case 0 / 1 / 0; catalogue 1 / 1 / 2 (= no prompt) | **PASS** |
| 9 | real-time factor ≤ 0.5 on 2 CPUs; memory inside the container; Landlock on; explicit outcomes | RTF 0.15-0.25; 880 MB of 4 GiB; ABI 8; all failure modes explicit | **PASS** |
| 10 | provenance sufficient to reproduce a transcript | achievable (harness records it); **not in the production adapter** | **OPEN** |
| 11 | vocabulary uses only information available when the job runs | benchmark list used later encounters' documents for 6 of 116 names (about 5 points at most); queue ordering not guaranteed | **OPEN** (design requirement) |

## 10. Conditions and next implementation steps (no production change has been made)

1. VAD always on; never a prompt without it; no `hotwords` (a prompt without VAD turned silence into drug lists in 8 of 72 clips).
2. Per-case vocabulary from documents already recognised when the job runs, fallback to no prompt (not the whole catalogue); list hash, size and source recorded.
3. The model supplied as a pinned Hugging Face-layout cache, read-only, referenced by name; or `whisper_available` fixed to accept a path. Landlock policy extended by exactly the model cache and `/proc/cpuinfo`; a real-ASR container test added to the deploy smoke test; `engine_version` extended with library versions, options, prompt hash, model revision and file hashes; explicit `no_text_found` for VAD-silent audio; a maximum audio duration.
4. **For status words:** show every statement without a status, and every unresolved drug name, to a reviewer; do not act on absence of "stop". Whether adding instruction words ("stop, hold, start ...") to the prompt, or a word-confidence rule for cue words, helps is an experiment that has **not** been done.
5. Real speech is required before any claim beyond synthetic audio.

## 11. Reproduce and verify

```
PYTHONPATH="src;." python -m imrbench.asr_validate build --out imrbench/corpus/imr-asr-validation-1.0.0.zip     # Windows: SAPI voices Zira and David Desktop
PYTHONPATH="src;." python -m imrbench.asr_validate matrix --out OUT --corpus I1_AUDIO_DIR --jobs 3             # the 19 runs (use 3 jobs or fewer)
python docs/benchmark/i4-validation/all_runs_table.py docs/benchmark/i4-validation/results
python docs/benchmark/i4-validation/negation_analysis.py docs/benchmark/i4-validation/results                  # needs PYTHONPATH="src;."
python docs/benchmark/i4-validation/final_tables.py docs/benchmark/i4-validation/results
python docs/benchmark/i4-validation/vocab_audit.py --json docs/benchmark/i4-validation/vocab_audit.json
python docs/benchmark/i4-validation/verify_report_numbers.py                                                    # asserts the numbers quoted in this report against the saved artifacts
# container check: GitHub Actions workflow asr-container
```

## 12. Limits

Synthetic TTS (one vendor, two voices), a 40-term catalogue that is also the source of the dictated names, 134 + 304 distinct sentences, one model, two noise levels for negation and status cues, 24 clips per VAD cell, several comparisons on 11-100 lines, per-case lists built from clean text, six prompt-variant runs of which only one was saved line by line, no real recordings, accents or overlapping speech. The 18.8%/20.3%/3.1% flip rates and the 10-of-56 cue failure are properties of this synthetic noisy profile and will differ on real audio. **Real-world clinical accuracy is unknown; no readiness claim is made.**

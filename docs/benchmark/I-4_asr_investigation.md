# I-4 (Day 7): speech recognition - investigation, recommendation and plan

> **SYNTHETIC - not evidence of clinical or real-world performance.** All numbers come from the I-1 corpus: invented drug brands plus real generic names, spoken by Windows SAPI text-to-speech (two voices),
> degraded by seeded filters. Nothing here says how the system performs on real clinicians, real accents, real rooms or real phones. **Status: investigation only. No production code, E1/E2/E3, scorer or frozen baseline was changed.**
> Probe scripts and compact results: `docs/benchmark/i4-asr-investigation/` (scratch tooling, not part of the product).

## 1. Summary

* The existing integration (faster-whisper `small`, int8, CPU) works but is a bare-minimum configuration: **no speech gate, no vocabulary bias, no provenance beyond model name**. Its baseline reproduces exactly (section 3).
* Two measured problems matter most: **(a) 35 of 36 non-speech clips (silence, room tone, noise) are transcribed as text** and stored as evidence; **(b) 29-60% of dictated drug names are missed** (A0-A2), 11-17% of number+unit pairs are wrong on clean/telephone audio.
* Measured on cached models only (`small`, `base`): a speech gate (VAD) removes the hallucination (36/36 → 0 false transcriptions) and a **short list of medication names given as an `initial_prompt`** lifts exact drug names from 44/37/27% to 88/86/78% and word error rate from 12.8/14.9/33.2% to 4.3/5.7/6.9% (A0/A1/A2), with extraction at the event level rising from 0.81/0.80/0.78 to 0.92/0.92/0.91.
* **Vocabulary biasing through `hotwords` is unsafe as a default**: without VAD it turns silence and noise into lists of drug names (36/36 clips, 500-740 words/min of lexicon terms); with VAD it still drops status words ("stop", "hold") and degrades badly on the noisy profile.
* **Recommended configuration (provisional, section 6):** keep `faster-whisper small` int8 on CPU; add VAD, `condition_on_previous_text=False`, a deterministic per-case candidate-name prompt built only from system-visible sources, and richer provenance. **Larger models (medium, large-v3-turbo, distil-large-v3) were not measured** (not cached; nothing was downloaded); the model-size decision stays open until the pre-registered CI comparison in section 5 has run.
* Gaps that must be closed before the speech path can be called reliable: Landlock read access to the model files, a real-ASR container test, a corpus without Windows-only synthesis, a negation test set (the corpus has none), real-speech data.

## 2. Audit of the existing integration

Inspected: `src/imedrecon/ingest/adapters/whisper_asr.py`, `contract.py`, `pipeline.py`, `to_schema.py`, `clinixmr/clinical/{worker,isolated,sandbox,fs_policy}.py`, `clinixmr/processing/runner.py`, `deploy/Dockerfile`, `requirements/engines.txt`, I-1 report and baselines, `imrbench/{render_audio,evaluate,profiles}.py`, `docs/platform/*` and the I-4 row of the roadmap ("audio normalisation, VAD, lexicon-driven hotwords/prompt, model-size comparison, per-engine confidence calibration").

| # | Finding | Evidence |
|---|---|---|
| 1 | Decoding is fixed in code: model `small`, beam 5, temperature 0 only, `vad_filter=False`, `condition_on_previous_text` left at its default (on), no prompt/hotwords, no loudness normalisation, language detected per file, `cpu_threads` not set. | `whisper_asr.py:47` |
| 2 | **Non-speech is transcribed.** 35/36 negative controls produced text (noise 12/12, room tone 12/12, silence 11/12), mostly repeated characters tagged as other languages. `no_speech_prob` is stored in the unit extras but **nothing reads it**; the only gate is the language check (`min_language_probability` 0.6, English only). Such text is stored as a recognition artefact and handed to the parser; it is the speech counterpart of the OCR "blank page vs unreadable page" problem fixed on Day 6. | I-1 report section 3; `grep no_speech_prob` |
| 3 | `whisper_available()` catches **every** exception and returns False, so a missing package, a missing model, a corrupt cache or a sandbox denial all surface as the same `asr_unavailable` non-result. | `whisper_asr.py:17-23` |
| 4 | **The worker image has no faster-whisper and no model**, so in the deployed stack every audio file is an explicit `asr_unavailable` non-result (documented since Day 2/4). The web image correctly has neither. | `Dockerfile`, P4/P5 docs |
| 5 | **The Landlock policy has no path for model files.** The decoder may read the system directories, the interpreter, the two code packages and its one input file; the Hugging Face cache or any model directory is not listed. Read from the policy; **not executed** (P5 states the audio path was never run under the policy). Expect the model load to be denied until a read-only model path is added. | `fs_policy.py` |
| 6 | Limits: audio gets 5x wall/CPU and at least 6 GB address space (`RLIMIT_AS`); the worker container has 4 GB and 2 CPUs. Measured resident peak for `small` is 0.75 GB; **virtual size under `RLIMIT_AS` was not tested** (CTranslate2 and onnxruntime map more address space than they use). There is **no maximum audio duration**. | `isolated.py`, `compose.yaml`, section 3 |
| 7 | Formats: upload routes accept wav, mp3, m4a, flac, ogg; the adapter's suffix list also names opus, aac, wma, webm, mp4. Decoding (PyAV/FFmpeg) of untrusted audio happens inside the sandboxed child, good, but has never run under Landlock. | `worker.py:25`, `whisper_asr.py:14` |
| 8 | Evidence spans are good: every word has a `time_span` locator and probability; segments without word times fall back to a segment locator with a note. Units carry `t_start`/`t_end`. | `whisper_asr.py:52-74` |
| 9 | **Provenance is thin:** `engine_version` is "faster-whisper model=small int8". It omits the faster-whisper and CTranslate2 versions, the model revision or file hash, VAD/prompt settings and the language hint. (Day 6 recorded the Tesseract build and the language-data hash; speech has nothing comparable.) | `whisper_asr.py:75` |
| 10 | Confidence is calibrated on clean audio (ECE 0.03) and **not on noise (ECE 0.21 at A2)**. | I-1 report |
| 11 | No real-ASR test exists on Linux/CI: tests use a static transcriber or an injected model object. | P2 doc, `tests/` |
| 12 | The audio corpus cannot be rebuilt off Windows (SAPI) and the audio files are not in the repository (only the images zip is). | `render_audio.py`, `imrbench/corpus/` |

## 3. Measurements (what was actually run)

**Setup.** The I-1 audio was re-rendered on this machine (same two SAPI voices) from the committed plan: **all 189 files are byte-identical to the I-1 manifest hashes**. 186 clips (134 dictation lines, A0 clean / A1 telephone + 20 dB noise / A2 echo + 10 dB noise + clipping) plus the 36 negative controls. Scoring uses the unchanged `imrbench` code (`asr_item_metrics`, `summarize_asr`, `run_condition`, parser as of Day 6). faster-whisper 1.2.1, CTranslate2 4.8.4, CPU int8, beam 5, temperature 0. Intel Core Ultra 9 275HX (24 threads) for accuracy runs; timing in section 3.3. The bias list was the 40 terms of IMR-DrugLex (21 generics, 19 invented brands); 11 of the 116 dictated drug-name occurrences are brands **not** in that list (held-out).

**Reproduction check.** Re-running the I-1 configuration gives results identical to the stored I-1 recognition dumps in every metric (WER 12.8 / 14.9 / 33.2%, name and number outcomes, every extraction count): CPU int8 decoding is deterministic here. Cross-hardware determinism was not tested.

### 3.1 Accuracy (A0 clean / A1 telephone / A2 noisy room)

| configuration | WER % | exact drug names % | number+unit errors % | event-pair F1 (condition) | non-speech clips with text | status words kept (A0 / A2, of 59) |
|---|---|---|---|---|---|---|
| **baseline `small`** (I-1) | 12.8 / 14.9 / 33.2 | 44.0 / 37.1 / 26.7 | 17.1 / 11.1 / 9.4 | 0.814 / 0.798 / 0.775 | **35 of 36** | 57 / 55 |
| `small` + VAD | 12.5 / 13.8 / 18.9 | 41.4 / 35.3 / 24.1 | 17.1 / 6.0 / 10.3 | 0.814 / 0.792 / 0.756 | **0 of 36** | 57 / 55 |
| `small` + hotwords (no VAD) | 6.3 / 6.8 / 10.2 | 87.9 / 85.3 / 75.9 | 15.4 / 12.8 / 18.8 | 0.919 / 0.923 / 0.902 | **36 of 36** (514-744 words/min of drug names) | 50 / 42 |
| `small` + VAD + hotwords | 5.8 / 7.3 / 18.9 | 87.9 / 84.5 / 71.6 | 17.1 / 15.4 / 13.7 | 0.929 / 0.921 / **0.436** | 0 of 36 | 52 / 42 |
| **`small` + VAD + prompt** | **4.3 / 5.7 / 6.9** | **87.9 / 86.2 / 78.4** | **9.4 / 10.3 / 6.0** | 0.923 / 0.921 / 0.911 | **0 of 36** | **58 / 48** |
| `base` + VAD | 23.1 / 25.4 / 37.0 | 19.0 / 14.7 / 5.2 | 47.0 / 41.9 / 45.3 | 0.755 / 0.744 / 0.693 | 0 of 36 | 57 / 55 |

(VAD and prompt runs also set `condition_on_previous_text=False`. "Event-pair F1 (condition)" is the end-to-end E3 score when only the dictation sources are replaced by recognition output and everything else is clean text; the clean-text ceiling is 0.954. "Prompt" = `initial_prompt = "Medication dictation: <the 40 terms>."`; "hotwords" = the same terms through the `hotwords` argument.)

Field-level extraction (2,247 gold fields, A0): correct 2195 → 2223, silent misses 10 → 6, whole line without a statement 39 → 13 (baseline → VAD + prompt); **wrong values 0 → 1** (A0), 1 → 1 (A1), 2 → 2 (A2). `base` is clearly worse (5 wrong values, 68-176 lines without a statement).

What the numbers say, and do not say:
* **VAD** removes the false transcriptions completely and fixes the noisy profile's WER (33 → 19%), but at A2 it also loses speech (lines without a statement 69 → 107, event F1 0.775 → 0.756) with default parameters. VAD parameters need tuning on held-out data, not on this set.
* **Prompt beats hotwords** here on every safety measure (non-speech, status words, noisy-profile behaviour). Hotwords appear to bias decoding far more strongly, which is what hallucinates names on silence.
* **The bias list is the benchmark's own catalogue**, i.e. the best case: coverage is 100% for in-list names. The 11 held-out dictation lines (A0) went 3 exact / 4 near / 4 miss → 6 / 3 / 2 with the prompt, and **none was converted into a different lexicon name** (0 of 11 in every configuration); 11 lines is far too few to conclude anything about real unseen drugs.
* Medication-name outcome "near" (one edit) is not a safe outcome: a near miss can be another real drug. The corpus has few confusable pairs; a dedicated look-alike/sound-alike set is part of the plan.

### 3.2 Not measured
Larger or English-only models (medium, medium.en, large-v3, large-v3-turbo, distil-large-v3), other engines, GPU (CTranslate2 reports one CUDA device on this laptop; compatibility with its GPU was not tried and the target is a CPU container), accents, real recordings, real noise, speaker overlap, long files (the longest clip is about 30 s).

### 3.3 Runtime and memory (12 A0 clips = 193 s of audio, run alone, warm model cache)

| configuration | CPUs | real-time factor | peak working set | model load |
|---|---|---|---|---|
| `small` | 24 threads | 0.22 | 745 MB | 1.2 s |
| `small` | 2 (the worker container's limit) | 0.26 | 744 MB | 1.3 s |
| `small` + VAD + prompt | 2 | 0.32 | 745 MB | 1.2 s |
| `base` + VAD | 2 | 0.09 | 349 MB | 0.7 s |

A 10-minute dictation therefore takes about 3 minutes on the container's 2 CPUs. Cold-cache load, virtual memory, larger models and a 2-CPU *container* (cgroup, not thread affinity) were not measured. The full 6-configuration accuracy runs were executed in parallel, so their wall times are not reported.

## 4. Timestamps, uncertainty, punctuation, negation, medication errors

* **Timestamps.** Word-level start/end are kept as time-span locators. With VAD the words stayed on the original timeline (median start error 0.25 s against 0.44 s without), so the replayable audio span is the one in the stored file. The measured errors (start 0.25-0.50 s, end 0.85 s) are **against the synthesis span including its padded silence, so they are an upper bound on the true word-timing error, not a validated accuracy**. A proper check needs word-level gold times (SAPI can emit word-boundary events) - planned.
* **Uncertainty.** Word probability is informative on clean audio (ECE 0.026) and wrong on noise (0.208). Prompting and VAD changed ECE to 0.066 at all profiles (better at A2, worse at A0), so any confidence threshold must be calibrated per configuration and stored with it. The segment-level `no_speech_prob` is available and unused. The language tag is an additional, weak non-speech signal (hallucinated text was tagged `nn`/`cy`).
* **Punctuation and casing.** Whisper adds punctuation, capitals and digits; typical outputs include "40 -12 .5 mg" for "forty slash twelve point five milligram" and "for one month's". The parser uses commas as statement boundaries, so punctuation noise is a risk; its net effect is inside the extraction numbers above but was **not isolated**. A normalisation or punctuation-off ablation is planned.
* **Negation.** **The audio corpus contains no negation**: none of its 133 distinct dictated lines has "not", "no", "never", "without" or "avoid". Status cues exist (start 22, continue 17, stop 14, change 7, hold 6). Status words survive well with VAD + prompt (58/59 on A0, 48/59 on A2) and are lost more often with hotwords (50 and 42 of 59). **Whether Whisper preserves "do not" / "no longer" is untested**, and a dropped negation turns "do not take X" into "take X": the highest-risk error class for this component. The plan includes a minimal-pair set.
* **Medication-specific errors.** Observed failure shapes: phonetic distortion ("Telmisserton"), brand-for-brand swaps (Glumera → "glimera", a different invented drug), and combination names split ("40 -12 .5"). With the prompt, exact names rise sharply, but the failure that matters (a different **valid** name) was rare in this set (1-3 of 105 in-list lines per profile in every `small` configuration, none for `base`; crude detector that also counts legitimate combination products) and needs the dedicated set to be measured properly.

## 5. Reproducible evaluation plan (same principles as I-1/I-3)

1. **Corpus portability.** Commit the 134 per-line SAPI recordings (about 21 MB zipped) with their hashes; the A0-A2 degradations are pure Python and seeded, so Linux CI regenerates the 186 clips byte-for-byte (verify against the manifest hashes). Negative controls are already generated from the seed. Keep SAPI only for building new lines.
2. **New synthetic sets (all labelled synthetic):** (a) *negation/status minimal pairs*: ~40 pairs ("take X" vs "do not take X", "stop", "no longer", "hold", "never", "without") × 3 profiles; metric = polarity flip rate and cue-word loss; (b) *look-alike/sound-alike* names (real LASA pairs and the invented brands), with the bias list containing only one member of each pair; metric = silent substitution rate (a different valid name emitted); (c) *held-out names* at several list coverages (100/50/0%); (d) *long and multi-speaker* clips (2-10 min, pauses, fillers); (e) *non-speech and wrong-language controls*, music, speech in another language; (f) *word-level gold times* from synthesis events.
3. **Real speech** is required for any claim beyond the synthetic one: licensed, consented or public medical-dictation material (candidate public sets to be checked for content and licence before use, e.g. PriMock57 mock consultations); a small clinician-recorded, de-identified set under whatever approvals apply. Out of scope for the next step; stated as the dominant open risk.
4. **Candidates (pre-registered, one run each on a GitHub runner, like `ocr-eval.yml`, no training):** `small` (control), `medium` and `medium.en`, `large-v3-turbo`, `distil-large-v3` (English only), each with the section-3 recommended decoding options; plus `small` with 2-3 VAD parameter settings and with prompt on/off. Models downloaded in CI by pinned revision; hashes recorded. A non-Whisper engine is not proposed: no evidence yet that it would help, and it would add a dependency and a second adapter.
5. **Metrics:** unchanged I-1 ASR metrics (WER, CER, name exact/near/miss, number+unit error, calibration, real-time factor, non-speech false transcription) + the new ones above + field-level extraction through `run_condition`, reported per profile, with regressions listed next to improvements, as on Day 6.
6. **Acceptance thresholds, fixed before measuring** (proposed): false transcription on non-speech ≤ 1 of 36 and 0 invented drug names; negation polarity flips ≤ baseline and each one reported; silent look-alike substitutions not higher than the baseline's; held-out-name accuracy not worse than baseline at 0% coverage; no worsening of wrong extracted values; real-time factor ≤ 0.5 on 2 CPUs; peak memory within the container limit with the Landlock policy on.
7. **Provenance of every run:** library versions, model revision and file hashes, decoding options, bias-list hash, corpus and manifest hashes (as in the Day 6 report).

## 6. Proposed integration design (no contract change)

* **Contract and evidence.** Keep `RecognizedSource`/`TextUnit`/`Token` as they are: one unit per segment, word tokens with `time_span` locators on the **original file's timeline**, probability as confidence. Any audio pre-processing must be time-preserving (resample/normalise/decode only; never trim or cut), with a test that tokens land on the right gold spans in the original file (the speech counterpart of the Day 6 coordinate-mapping test). The review UI plays the stored original file at the span.
* **Explicit outcomes** (mirroring Day 6): no speech found by the gate → `recognised / no_text_found` (no units); speech detected but no words recognised → `AdapterError` (`failed / recognition_failed`); engine or model missing → `engine_unavailable`, now **distinguishing** "package missing", "model missing" and "denied by sandbox" instead of one swallowed exception; over-long file → explicit refusal; non-English → existing unsupported-language handling. Low-probability words are kept, never dropped. Hallucination screening may use `no_speech_prob`, compression ratio and the language tag, all recorded in the unit extras.
* **Biasing.** An `initial_prompt` of candidate medication names, **deterministic** (sorted, capped to the prompt-token limit, hashed), assembled only from system-visible sources: the lexicon plus names already present in the same case (prescription text, history). No gold access (the existing isolation tests apply). The list is per case because a whole formulary will not fit in the prompt; its hash and size go into the provenance. Hotwords are **not** used.
* **Provenance** in `engine_version`/notes: faster-whisper and CTranslate2 versions, model name + revision + `model.bin` hash, compute type, VAD and decoding options, prompt-list hash and lexicon version, language hint/detected language.
* **Worker and sandbox.** faster-whisper, CTranslate2, PyAV and onnxruntime (VAD) in the **worker image only**; model files baked in at build time at a pinned revision and mounted read-only at a fixed path; `local_files_only` stays on; the Landlock policy gets that one read-only path (nothing else, no cache directory); the container network stays internal. Test under the real limits: Landlock on, `RLIMIT_AS`, 4 GB / 2 CPUs, with a maximum duration and a per-minute-of-audio time budget. A real-ASR check joins the deploy smoke test with synthetic dictation, silence and noise.
* **Downstream.** The English-only language gate stays; negation handling stays in the parser (frozen); no medication information is inferred from audio beyond what the parser extracts from the transcript.

## 7. Decisions and unresolved questions

**Decided by the measurements (provisional):** stay on faster-whisper (no new dependency, same adapter); speech gate required; prompt, not hotwords; `condition_on_previous_text=False`; per-case candidate list; `base` rejected.

**Needs a decision from you / further evidence:**
1. Model size: `small` vs a larger one (accuracy gain vs 2-CPU runtime and memory) - open until the CI comparison; do we allow model downloads in CI and bake the result into the image?
2. Where candidate names come from in real use (lexicon only, or also the patient's own record) and what happens for names outside the list (measured only on 11 lines).
3. VAD parameters: default settings lose speech at the noisy profile; tuning needs data separate from this set.
4. Maximum audio duration and the time budget per minute of audio.
5. Real speech: which data, under what approval; until then every claim stays synthetic.
6. Languages: Hindi/Telugu and code-switched dictation (roadmap I-8) are unsupported and unmeasured; the English gate keeps them explicit.
7. Whether a hallucination screen beyond VAD is wanted (compression ratio / `no_speech_prob`) - measure first.
8. Whether to keep `asr_unavailable` as one code or split it (recommended).

## 8. Next implementation steps (for the next day, after your approval)

1. Make the corpus portable (commit the line recordings; regenerate on Linux; verify hashes). 2. Add the negation, look-alike, held-out, long-form and non-speech sets and word-level gold times. 3. Run the pre-registered model/option comparison in CI (`asr-eval.yml`, modelled on `ocr-eval.yml`), report improvements and regressions. 4. Implement the chosen configuration behind the existing adapter: VAD gate, prompt builder, explicit outcomes, provenance, split unavailable codes. 5. Worker image: dependencies and read-only model path; Landlock policy entry; real-ASR container tests and smoke-test phase; limits test. 6. Update the Day 4/5 notes ("speech models are not in the worker image").

## 9. Reproduce this investigation

```
python -I docs/benchmark/i4-asr-investigation/build_audio.py        # rebuilds the 189 audio files into a scratch folder (Windows, SAPI voices Zira and David Desktop); prints how many match the I-1 hashes
python -I docs/benchmark/i4-asr-investigation/asr_probe.py NAME small [--vad --nocond] [--hotwords | --prompt]   # one configuration, scored with the unchanged imrbench code
python -I docs/benchmark/i4-asr-investigation/asr_probe.py i1-stored small --stored imrbench/baselines/imr-mm-bench-1.0.0/recognized   # re-score the stored I-1 dumps
```
The scripts expect their own folder layout (the scratch directory used here; paths at the top of each file) and are investigation tooling, not part of the product. Compact results of every configuration: `docs/benchmark/i4-asr-investigation/summary.json`.

## 10. Limits of this investigation

Synthetic voices from one vendor (two voices, three speaking rates), 133 distinct dictated lines, 35 distinct names, the bias list equals the benchmark's catalogue, six configurations chosen and compared on the same data (no held-out split, so the ranking is indicative, and VAD/prompt settings were not tuned further to avoid overfitting), accuracy runs on one machine, only models already in the local cache. Real-world clinical accuracy is **unknown**; no readiness claim is made.

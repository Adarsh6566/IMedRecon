# I-4 (Day 7b): bounded validation of `faster-whisper small + VAD + initial_prompt`

> **SYNTHETIC - not evidence of clinical or real-world performance.** Windows-SAPI text-to-speech (two voices), seeded degradations, invented brand names plus real generic names, a 40-term benchmark catalogue.
> Nothing here was trained or tuned beyond the single decoding configuration of Day 7. No production code, E1/E2/E3, scorer or frozen baseline was changed; the scorer, parser and metrics are the unchanged `imrbench` / `imedrecon` code.
> Tooling: `imrbench/asr_validate.py` (+ zip `imrbench/corpus/imr-asr-validation-1.0.0.zip`, 304 items / 240 clean recordings), `deploy/asr_check/` and `.github/workflows/asr-container.yml`. Results: `docs/benchmark/i4-validation/`.

## 0. Verdict and status

**The provisional configuration is justified for implementation, with conditions (section 7), on the evidence that is complete. Two of the six requested questions are only partly answered because five runs of the local matrix had not finished when this report was written (section 8): the negation/status-cue minimal pairs under the provisional configuration and the VAD false-rejection stress runs.** Everything marked "complete" below finished; nothing was re-run, narrowed or discarded.

| question | status | answer in one line |
|---|---|---|
| 1. prompt leakage: none / full catalogue / per-case vocabulary | **complete** | a prompt lifts exact drug names from 41/35/24% to 88-90/86-90/78-82% (A0/A1/A2); unspoken prompt terms appear in 0.7-1.5% of lines for the catalogue and 0-3.7% for the per-case list; a *wrong* list is no worse than no prompt |
| 2. names absent from the prompt | **complete** | not harmed relative to no prompt (same-line comparison: 47.5→50% clean, 7.5→22.5% noisy); no catalogue term leaked into 80 transcripts of unseen real drug names; look-alike substitutions: 0 of 16 clean, 1 of 16 noisy |
| 3. negation / stop / hold / continue / not minimal pairs | **partly** | baseline decoding fully measured (clean: no flips; noisy: **18.8% of negated lines flip polarity**, "stop" lost in 7 of 8 lines); provisional configuration: 4 negated clips in the container, no flips; the full 184-item run was **still running** |
| 4. VAD false rejection vs non-speech false acceptance | **partly** | false acceptance complete: **0 of 72** new + 0 of 36 old non-speech clips with VAD (55 of 72 without it, 8 emitting drug-name lists); false rejection: full stress run **still running**; known cost from Day 7: default VAD loses speech at the noisy profile |
| 5. real model in the Linux worker container under Landlock | **complete** | works with two read-only additions to the policy; 19/19 checks pass (section 5) |
| 6. acceptance criteria and regressions | **complete (criteria), partial (evaluation)** | section 6 |

## 1. Method

* **I-1 audio** (186 clips, A0 clean / A1 telephone+20 dB / A2 echo+10 dB+clipping, 134 dictation lines) re-rendered on this machine: all 189 files are byte-identical to the I-1 manifest hashes. Unchanged `asr_item_metrics`, `summarize_asr`, `run_condition` (parser as of Day 6). Every configuration: `small`, int8, CPU, beam 5, temperature 0, `condition_on_previous_text=False`, VAD (faster-whisper's bundled Silero VAD, default parameters) unless stated.
* **Prompts** (`initial_prompt = "Medication dictation: <terms>."`):
  * *none*;
  * *catalogue*: the 40 IMR-DrugLex terms (21 generics, 19 invented brands);
  * *half*: the catalogue with a deterministic half (parity of the SHA-256 of the term) of the **dictated** names removed: a 50%-coverage stress case;
  * *per-case*: names found by the **unchanged parser** in the same patient's **non-dictation** sources (prescription text, history rows), i.e. information a real case would legitimately have. Here those sources are clean benchmark text; in the product they would be OCR output (optimistic). Lists have 2-8 names and cover **110 of the 116** dictated drug-name occurrences;
  * *wrong-case* (adversarial control): another patient's per-case list.
* **Leakage** = a transcript line that contains a prompt term which is **not** in the spoken reference line. It is not necessarily an error (a term may be a harmless repetition), but it is the pathway for a silent wrong-drug substitution. Row-level examples were not stored for the I-1 runs (see section 8).
* **New synthetic sets** (SAPI line recordings in the zip; the A0-A2 and stress degradations are pure Python and seeded, so Linux CI regenerates them bit-for-bit): negation/status minimal pairs (8 frames × 4 drugs × 2 voices × affirmative/negated = 128 items, plus 7 status cues × 4 drugs × 2 voices = 56), look-alike/sound-alike drug pairs (8 pairs, both members spoken, 32 lines), 20 real generic names absent from the catalogue (40 lines), VAD stress (24 short phrases/words 0.5-1.5 s + 24 sentences, under 10 conditions), and 72 non-speech clips (silence, room tone, white noise, 50/60 Hz hum, clicks, a sustained chord, 12 each).
* Polarity is scored with the **unchanged parser**: the gold sentence and the transcript are parsed; "negated" = the parser marks a negated or excluded statement or keeps a negated status cue as unresolved text.

## 2. Prompt leakage and the effect of the vocabulary (I-1 audio, complete)

| prompt | WER % (A0/A1/A2) | exact drug names % | number+unit errors % | event-pair F1 | lines with an unspoken prompt term | wrong extracted values (A0/A1/A2) |
|---|---|---|---|---|---|---|
| none (VAD only) | 12.5 / 13.8 / 18.9 | 41.4 / 35.3 / 24.1 | 17.1 / 6.0 / 10.3 | 0.814 / 0.792 / 0.756 | 0 / 0 / 0 of 134 | 1 / 1 / 2 |
| **per-case vocabulary** | **3.9 / 5.1 / 6.6** | **88.8 / 89.7 / 81.9** | 5.1 / 7.7 / 6.0 | **0.926 / 0.925 / 0.917** | 0 / 1 / 5 | **0 / 1 / 0** |
| full catalogue (40 terms) | 4.3 / 5.7 / 6.9 | 87.9 / 86.2 / 78.4 | 9.4 / 10.3 / 6.0 | 0.923 / 0.921 / 0.911 | 1 / 1 / 2 | 1 / 1 / 2 |
| catalogue, half the dictated names removed | 5.5 / 6.7 / 9.9 | 79.3 / 75.0 / 57.8 | 8.5 / 7.7 / 6.8 | 0.903 / 0.897 / 0.867 | 3 / 6 / 4 | 1 / 1 / 2 |
| **wrong** case's list | 9.3 / 11.2 / 15.6 | 50.0 / 48.3 / 37.1 | 8.5 / 7.7 / 7.7 | 0.825 / 0.818 / 0.794 | 2 / 1 / 2 | 1 / 1 / 1 |
| (clean-text ceiling: event-pair F1 0.954) | | | | | | |

Names, split by whether the name is in the prompt (A0 / A1 / A2, exact %):

| prompt | name **in** the prompt | name **absent** from the prompt |
|---|---|---|
| per-case | 90 / 91 / 84 (n = 110) | 67 / 67 / 50 (n = 6, too few) |
| full catalogue | 87 / 86 / 79 (n = 105) | 55 / 45 / 36 (n = 11) |
| half catalogue | 96 / 93 / 81 (n = 54) | 65 / 60 / 37 (n = 62) |
| wrong case | 81 / 88 / 81 (n = 16) | 45 / 42 / 30 (n = 100); no-prompt on the same population: 41 / 35 / 24 |

* The per-case list performs **as well as or better than** the full catalogue with a smaller prompt, and gives the fewest wrong extracted values. Its best property is that it needs no formulary-sized list.
* A **wrong list does no measurable harm** relative to no prompt for the names it does not contain (45/42/30 vs 41/35/24, 100 lines) and does not lower extraction F1 (0.825 vs 0.814 at A0), but it also yields almost none of the benefit (the 16 coincidental in-list names are the gain). Leakage was 1-2 lines of 134.
* Leakage of unspoken prompt terms is 0-1.5% of lines at A0/A1 for the recommended lists; the highest rate is the per-case list on the noisy profile (**5 of 134 lines = 3.7%**) and the 50%-coverage stress list (6 of 134 = 4.5% at A1). Without row-level examples these cannot be classified as repetition vs substitution; they are carried into the acceptance table as an open risk.
* Non-speech with the prompts on (I-1 controls, 36 clips): **0 of 36** text for every prompt variant (VAD on).

## 3. Names absent from the prompt (complete)

**Real generic names not in the catalogue** (20 names × 2 voices, 40 lines per profile; the *same* lines in both configurations):

| | WER A0 / A2 | exact % A0 / A2 | near % | miss % | lines containing a catalogue term |
|---|---|---|---|---|---|
| VAD, no prompt | 12.2 / 24.4 | 47.5 / 7.5 | 7.5 / 12.5 | 45.0 / 80.0 | 0 / 0 |
| VAD + catalogue prompt | 9.4 / 16.9 | **50.0 / 22.5** | 12.5 / 22.5 | 37.5 / 55.0 | **0 / 0** |

The prompt does not hurt unseen names and no catalogue term was emitted in any of the 80 transcripts. The misses remain phonetic distortions ("searcher line" for sertraline, "Peronolactone", "listenapril"): non-words, which the pipeline leaves unresolved, not other valid drugs. A clean-speech exact rate of 50% for unseen names also shows the limit of this approach: names that are neither in the list nor easy for the model are mostly wrong.

**Look-alike / sound-alike pairs** (8 pairs; for each pair the prompt contains one member, the other is spoken; 16 spoken-member lines per profile):

| prompt | spoken member exact % (A0 / A2) | prompt member emitted instead of the spoken one | prompt-member lines exact % (A0 / A2) |
|---|---|---|---|
| none | 62.5 / 31.3 | 0 / 0 (by construction) | 37.5 / 25.0 |
| catalogue (contains 4 of the 8 prompt members) | 68.8 / 37.5 | 0 of 16 / 0 of 16 | 81.3 / 50.0 |
| **LASA-prompt** (all 8 prompt members present) | 62.5 / 43.8 | **0 of 16 / 1 of 16 (6.3%)** | 100 / 87.5 |

One silent look-alike substitution in 32 spoken-member lines; the prompt's own members are transcribed far better (37.5→100%). n is small.

## 4. Non-speech false acceptance (complete) and VAD

72 new non-speech clips (467 s) with the catalogue prompt:

| VAD | clips with text | clips emitting a catalogue drug name | silence / room tone / noise / hum / clicks / chord |
|---|---|---|---|
| **none** | **55 of 72** | **8** | 11 / 12 / 11 / 11 / 2 / 8 |
| default | **0 of 72** | 0 | 0 each |
| sensitive (`threshold=0.3`) | **0 of 72** | 0 | 0 each |

Without VAD a prompted model turns silence into lists such as "Ramipex, Amlodipine, Telmira-H, Amlodipine, ..." (up to 290 words/min). **A speech gate is mandatory when a medication prompt is used.** (The Day 7 finding for `hotwords` was the same, only stronger: 36 of 36.)

VAD false rejection (short, quiet, clipped, noisy speech): see section 8; known so far: default VAD lost speech at the noisy I-1 profile (lines without a statement 69 → 107, Day 7), and in the container the 2.5 s "Stop." at -30 dB and a 5 dB-SNR sentence were kept (2.0 of 2.46 s retained).

## 5. Real model, real sandbox, Linux worker container (complete; CI run 43160148328)

Worker image + the speech layer (`deploy/asr_check/Dockerfile`: faster-whisper 1.2.1, CTranslate2 4.8.4, onnxruntime 1.20.1, PyAV 18.1.0); model `Systran/faster-whisper-small` at revision `536b0662742c...`, files verified against pinned SHA-256; run with `--network none --read-only --cap-drop ALL --no-new-privileges --memory 4g --cpus 2 --pids-limit 128`, non-root uid 10001, Landlock ABI 8 (runner kernel 7.0.0-azure). **19 of 19 checks pass; 0 failed.** Report: `docs/benchmark/i4-validation/container/report.json`.

| finding | result |
|---|---|
| **Production policy as it is** | with the model mounted, the unmodified policy gives `asr_unavailable`: an explicit non-result, but for the wrong reason |
| **Real defect found** | `whisper_available(path)` treats a *path* as a Hugging Face repo name, so a baked-in model directory is always "unavailable". It works with the model **name** resolved from a Hugging Face cache layout (`HF_HOME`, snapshot directory named by the revision) |
| **Policy additions required** (read-only) | (1) the model cache directory; (2) **`/proc/cpuinfo`**: without it ONNX Runtime (the VAD) aborts the process ("failed to parse processor information from /proc/cpuinfo"). `/sys/devices/system/cpu` was **not** needed |
| after those two, the *unchanged* production child | reads the model and transcribes under Landlock |
| adversarial probes inside the widened policy | model files readable; model dir not writable; `/models` listing, other mounted files, `/proc/self/status`, `/etc/passwd`, `/app`, `/scratch` listing, outbound TCP: all denied |
| address space (`RLIMIT_AS`) | fails at 1 GiB, works at 2, 3 and 6 GiB (production audio limit 6 GiB) |
| 469 s synthetic dictation, 2 CPUs | wall 116 s (RTF **0.25**; an earlier run of the same check 72 s, RTF **0.15**: runner variance), max RSS 831 MB, container peak **880 MB of 4 GiB**, no OOM |
| clips (provisional configuration, inside the sandbox) | clean clips WER 0.0-0.14; 4 negated sentences keep polarity; silence, noise and hum: no units (VAD kept 0.0 s); look-alike clip "hydroxyzine" → "near" |
| failure modes | missing model → explicit `asr_unavailable`; corrupt audio → explicit failure; no empty "success" |
| provenance | harness provenance includes library versions, decoding options, prompt hash, model revision and per-file hashes (= pin). **The production adapter's `engine_version` is still just "faster-whisper model=small int8"** |

## 6. Acceptance criteria and status

Criteria 1, 3 and 5 are the thresholds proposed **before** measuring in the Day 7 report (section 5.6). Criteria marked † were fixed in Day 7b after seeing the I-1 leakage numbers and are therefore weaker evidence.

| # | criterion | result | status |
|---|---|---|---|
| 1 | non-speech false transcription ≤ 1 of 36 and no invented drug name | 0 of 36 (I-1) and 0 of 72 (new) with VAD | **PASS** |
| 2† | unspoken prompt terms in ≤ 2% of speech lines at A0/A1 for the recommended lists | catalogue 0.7% / 0.7%; per-case 0% / 0.7%; (A2: 1.5% / 3.7%; 50%-coverage stress list 2.2% / 4.5%) | **PASS** for recommended lists at A0/A1; A2 and stress list **above** 2% (open risk) |
| 3 | names absent from the prompt not worse than no prompt | unseen names 47.5 → 50 (A0), 7.5 → 22.5 (A2); wrong list ≈ no prompt (100 lines) | **PASS** (small n) |
| 4† | look-alike silent substitutions ≤ 5% of spoken-member lines and no loss of correctly read names | 0 of 16 (A0), 1 of 16 (A2); spoken-member exact unchanged at A0, +12 points at A2 | **PASS, inconclusive** (n = 16 per profile) |
| 5 | negation polarity flips ≤ baseline; every flip reported | baseline decoding: 0% (A0), **18.8%** (A2). Provisional configuration: 0 of 4 container clips; full run **pending** | **NOT EVALUATED** |
| 6 | VAD false rejection acceptable alongside the 0/72 false acceptance | stress run **pending**; known loss at A2 with default VAD | **NOT EVALUATED** |
| 7 | no worsening of wrong extracted values | per-case 0 / 1 / 0; catalogue 1 / 1 / 2 vs 1 / 1 / 2 without a prompt | **PASS** |
| 8 | real-time factor ≤ 0.5 on 2 CPUs; memory within the container; Landlock on | RTF 0.15-0.25; 880 MB of 4 GiB; Landlock ABI 8 | **PASS** (two runners' worth of variance only) |
| 9 | explicit outcomes for missing model, corrupt audio, no speech | all explicit in the container | **PASS** |
| 10 | provenance sufficient to reproduce a transcript | achievable (harness records it); **not yet in the production adapter** | **OPEN for implementation** |

### Regressions and risks, stated plainly
1. **VAD costs speech in noise** (Day 7: event F1 at A2 fell 0.775 → 0.756 with default VAD before any prompt). The prompt more than recovers it (0.911), but the VAD sensitivity setting is not yet chosen.
2. The prompt **adds** a risk the baseline does not have: a different valid name from the list can replace the spoken one. Measured rates are low (≤ 3.7% of lines contain an unspoken list term, 1 of 32 look-alike lines) but not zero and, at A2, not yet explained.
3. Unseen drug names are still mostly wrong in noise (78% miss/near at A2) and are non-words, not other drugs.
4. The per-case list is only as good as the other documents of the case, which in the product are OCR output; it covered 95% of dictated names with clean text.
5. Baseline decoding flips the polarity of **18.8% of negated sentences at A2** and loses "stop" in 7 of 8 noisy lines. Whether the provisional configuration fixes or worsens this is not yet measured (criterion 5).

## 7. Is the provisional configuration justified for implementation?

**Yes, on the following conditions, and not for a clinical claim:**
* the speech gate (VAD) is not optional; the prompt is never used without it;
* prefer the **per-case vocabulary** (names parsed from the case's other sources) over the whole catalogue; fall back to the catalogue only when the case has none; **no hotwords**;
* before the implementation is accepted, complete criteria 5 and 6 (the five pending runs, section 8) and choose the VAD setting from them; a failure there changes the recommendation;
* implementation must include: the model supplied as a pinned Hugging Face-layout cache, read-only, referenced by **name** (no adapter change needed) or `whisper_available` fixed to accept a path; the Landlock policy extended by exactly the model cache and `/proc/cpuinfo`; `engine_version`/notes extended with library versions, options, prompt-list hash, model revision and file hashes; explicit `no_text_found` for VAD-silent audio; a real-ASR container test in the deploy smoke test; a maximum audio duration;
* every statement stays synthetic until a real-speech set exists.

## 8. Incomplete experiments (documented, not hidden)

State at the time of writing (11:08 local; started 10:30; the matrix also lost its first attempt when the earlier session ended, so results from `i1`, `lasa`, `neg` baseline and `unseen/none` date from the first attempt and the rest from the resumed one):

| run | progress | status |
|---|---|---|
| `neg`, VAD + catalogue prompt (184 items × A0/A2 = 368 clips) | 290 / 368 clips, files being written | running, not stalled |
| `neg`, VAD, no prompt | 237 / 368 | running, not stalled |
| `vad` (48 items × 10 conditions = 480 clips), VAD off | 285 / 480 | running, not stalled |
| `vad`, default VAD | 286 / 480 | running, not stalled |
| `vad`, sensitive VAD | 286 / 480 | running, not stalled |

None was stalled, none was killed or restarted, and nothing was added. These runs are the 3 VAD-stress and 2 negation runs of the original matrix of 19; 14 of 19 are complete. The slowness comes from running six decoders at once (CTranslate2 thread oversubscription): the baseline negation run (no VAD) alone took 88 minutes.
Also not captured: row-level examples for the I-1 leakage runs (the code to record them was added after those runs and was not used, to avoid expanding the scope), and a held-out split for any of the choices above.

## 9. Reproduce

```
# build the validation corpus (Windows, SAPI voices Zira and David Desktop): 
PYTHONPATH="src;." python -m imrbench.asr_validate build --out imrbench/corpus/imr-asr-validation-1.0.0.zip
# the matrix (needs the rebuilt I-1 audio directory, see docs/benchmark/i4-asr-investigation/build_audio.py):
PYTHONPATH="src;." python -m imrbench.asr_validate matrix --out OUT --corpus I1_AUDIO_DIR --jobs 3
# one run:  python -m imrbench.asr_validate run --suite {i1,neg,lasa,unseen,vad,nonspeech} --config "vad=default,prompt=catalogue,cond=0" --out OUT
# the container check: GitHub Actions workflow asr-container (builds the worker image + speech layer, downloads the pinned model, runs deploy/asr_check/check.py with the production hardening flags)
```
Use `--jobs 3` or fewer on a laptop: six simultaneous decoders took about three times longer than necessary.

## 10. Limits

Synthetic TTS (one vendor, two voices) and a 40-term catalogue that is also the source of the dictated names; 134 + 304 distinct sentences; one model (`small`) on one CPU type plus two GitHub runners; the per-case lists use clean other-source text; several comparisons rest on 11-100 lines; no real recordings, no accents, no overlapping speech, no long free-form dictation beyond a concatenation of the test sentences. **Real-world clinical accuracy is unknown and no readiness claim is made.**

# I-4 validation artifacts (Day 7b, synthetic)

* `results/` - one JSON per completed run of the validation matrix (`python -m imrbench.asr_validate matrix`). File name = suite + configuration (`vad`, `prompt`, `cond`).
  Completed: `i1` x5 (no prompt, catalogue, half catalogue, per-case, wrong-case), `lasa` x3, `unseen` x2, `nonspeech` x3, `neg` baseline (no VAD, no prompt).
* `container/` - the report, log and versions of the real-model Linux container check (GitHub Actions run 43160148328, 19 of 19 checks passed).

**Not in `results/` because the runs had not finished when the report was written (all were progressing, none stalled, none restarted):**

| run | clips done at the time | of |
|---|---|---|
| `neg`, `vad=default,prompt=catalogue,cond=0` | 290 | 368 |
| `neg`, `vad=default,prompt=none,cond=0` | 237 | 368 |
| `vad`, `vad=none,prompt=catalogue,cond=0` | 285 | 480 |
| `vad`, `vad=default,prompt=catalogue,cond=0` | 286 | 480 |
| `vad`, `vad=sensitive,prompt=catalogue,cond=0` | 286 | 480 |

The report (`../I-4_asr_validation.md`) therefore leaves acceptance criteria 5 (negation under the provisional configuration) and 6 (VAD false rejection) NOT EVALUATED.

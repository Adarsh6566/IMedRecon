# imrbench - IMR multimodal benchmark (milestone I-1, "measure first")

> **SYNTHETIC - not evidence of clinical or real-world performance.** Everything here is built from the invented E1 pilot catalogue, synthetic speech and rendered images.
> The numbers describe regression, engine comparison and failure modes under controlled conditions. They say nothing about accuracy on real documents, speakers,
> handwriting, scanners or patients, and must not be cited as clinical evidence. Only an authorised, de-identified real sample could support such a claim.

Read-only consumer of the frozen modules (E1 generator/schema, E2, E3, ingestion, reconciliation): nothing in `src/imedrecon` is changed. Outside `src/` so the
repository's stdlib-only guard is untouched; uses Pillow (already used by the ingestion demo) and, for speech, the Windows System.Speech engine. No training.

## Commands (repository root, `PYTHONPATH="src;."` on Windows)

```
python -m imrbench plan --patients 30 --check       # plan hash vs the committed plan (drift detection)
python -m imrbench build --out artifacts/benchmark/corpus --patients 30
python -m imrbench audit                             # extraction audit corpus on the current parser
python -m imrbench evaluate --corpus artifacts/benchmark/corpus --out artifacts/benchmark/run1
python -m imrbench tables --results artifacts/benchmark/run1/results.json   # set PYTHONIOENCODING=utf-8 on Windows
python -m imrbench compare --a artifacts/benchmark/run1 --b artifacts/benchmark/run2 --out artifacts/benchmark/reproducibility.json
python -m imrbench reanalyse --corpus artifacts/benchmark/corpus --run artifacts/benchmark/run1   # re-score from stored recognition dumps, no engines
python -m imrbench isolation --out artifacts/benchmark/isolation.json
python -m imrbench audit --json artifacts/benchmark/audit_full.json
```

The baseline from the I-1 run is committed in `imrbench/baselines/imr-mm-bench-1.0.0/`; the findings are in `docs/benchmark/I-1_baseline_report.md`. A full evaluation takes about
45 minutes on a laptop CPU (Windows OCR + faster-whisper small) and needs Windows (System.Speech, Windows.Media.Ocr).

## What is built

* **Corpus `imr-mm-bench` 1.0.0** from `generate_pilot(seed 0, 30 patients)`. Printed-prescription sources become images, English dictation sources become speech. The gold line
  is the pilot mention's `rendered_text` (the clean text, never the pilot's simulated corruption) with its intended fields, so recognition errors come from the real engines.
  Handwritten prescriptions, code-switched (Hindi/Telugu) dictations and history records are **not rendered**; they are counted in the manifest (`not_rendered`) and, in the
  end-to-end conditions, enter as text. Nothing is silently dropped.
* **Controlled degradations**, parameters drawn from a SHA-256 stream keyed by (seed, item, profile): image profiles P0-P3 (rotation, resolution loss, contrast, illumination
  gradient, blur, additive noise, JPEG) with the gold line boxes transformed alongside the pixels; audio profiles A0-A2 (telephone band, additive noise at a stated SNR, room echo,
  clipping) with exact per-line time spans; three no-speech control clips for hallucination.
* **Extraction audit corpus `imr-extraction-audit` 1.0.0**: authored probes with explicit per-attribute expectations (`data/extraction_audit_v1.json`). Outcomes: correct,
  correct with dropped words, wrong value, flagged (conservative), resolved, **silent drop**. "Zero silent drops" is an acceptance criterion on this versioned corpus only,
  not a universal guarantee.
* **Metrics** (`metrics.py`, hand-verified in tests): CER, WER, digit-sequence exact match, drug-name accuracy (exact / one edit / miss), number+unit error, calibration error (ECE),
  box IoU and containment, line-boundary time error, hallucination on silence, real-time factor, per-field accuracy with silent versus flagged misses, identity correct / wrong /
  unresolved, and the unchanged E3 timeline evaluation of the full patient records.
* **Conditions** (`evaluate.py`): observed-text (existing pilot harness), clean text (parser upper bound), each image profile, each audio profile, and two combined conditions.

## Reproducibility

* The PLAN (what is rendered, gold text, gold fields, geometry-independent) is machine independent and hashed (`gold_hash`); `imr-mm-bench-1.0.0.plan.json` is committed and a test fails
  if the pilot generator or the plan drifts.
* The RENDERS (pixels, waveforms) depend on the fonts, Pillow version and speech engine of the machine; the manifest records their hashes (`render_hash`) and the font file hashes.
  Rebuilding on the same machine reproduces them bit for bit (tested); another machine reproduces the plan and gold exactly and the renders only if fonts and engines match.
* Engine outputs (Windows OCR, faster-whisper) were run twice and compared; see the baseline report.

## Definitions (as scored)

* **Audit denominator**: every authored attribute expectation of every probe counts once (`imr-extraction-audit` 1.0.0: 66 probes, 160 attributes = 139 value + 18 flag + 3 absent).
* **Silent drop**: words of the input that carry a stated field end up in no statement field, unresolved item, residual flag or excluded statement (function words and trailing punctuation
  are ignorable). `silent_drop` = expected attribute not produced and unflagged; `correct_partial_drop` = attribute correct but part of the statement dropped. Silent drops = both (14/160 = 8.75%
  on the I-1 baseline; 12/160 if partial drops are excluded). `flagged`/`resolved` are explicit outcomes, not drops.
* **Wrong value**: a value stated that contradicts the expectation, or that should have been flagged/absent. **Spurious statement**: a statement with no expected counterpart. **Missing statement**: expected, not produced.
* **Per-field PRF**: TP = correct; FP = wrong + extra; FN = wrong + missed (flagged or silent) + no statement for the line. Identity PRF uses resolved-correct / wrong / left-unresolved.
* **Propagation**: among fields correct under clean text, the share preserved / misread / dropped flagged / dropped silently / lost with the whole line when the line is engine-read.
* **OCR document outcome**: perfect (CER 0), good (<=5%), degraded (<=50%), severe (>50%), empty, engine failure (counted, not a crash). **ASR false transcription**: any word from a no-speech clip.

## Gold isolation

Prediction code (`system_view`, `build_inputs`, `predict`, `_history_source`, `_text_source`) receives ids, dates, source types, line indexes and line text only. Gold is read by the scoring layer after
predictions exist. Evidence: static AST scan, dynamic attribute recorder, poison-all-labels test (`python -m imrbench isolation`, `tests/test_benchmark_isolation.py`).

## Tests

`PYTHONPATH="src;." python -m unittest discover -s tests -p "test_benchmark_*.py"` (metric hand-calculations, seed determinism, ground-truth integrity, isolation, audit scoring).

## I-2 (parser fixes) and the baseline

The I-1 baseline in `baselines/imr-mm-bench-1.0.0/` was produced by the parser at tag `i1-baseline` and is not rewritten. After parser changes, `python -m imrbench audit --json F` re-runs the audit,
`python -m imrbench rescore --corpus DIR --run RUN --out F` re-scores the stored engine outputs with the current parser (no engines), and `python -m imrbench delta ...` prints the before/after tables
(`baselines/i2-parser/`, report in `docs/benchmark/I-2_parser_report.md`). `reanalyse` verifies a run against ITS parser version, so run it from the `i1-baseline` tag.

## I-3 (Linux OCR)

`python -m imrbench.ocr_compare` compares OCR engines on the committed I-1 images (`corpus/imr-mm-bench-1.0.0.images.zip`, bit-identical to the I-1 renders) with the unchanged scoring code, and `python -m imrbench.ocr_stress` runs a
12-case failure set (`corpus/imr-ocr-stress-1.0.0.zip`) with the critical tokens (drug name, strength, quantity, frequency, duration) tracked separately. Results of the evaluation rounds are in `baselines/i3-linux-ocr/`;
the report is `docs/benchmark/I-3_linux_ocr_report.md`; the workflow is `.github/workflows/ocr-eval.yml`. Candidate adapters live in `candidates/` (evaluation only); the shipped adapter is `imedrecon.ingest.adapters.tesseract_ocr`.

# I-3: Linux OCR - engine comparison, selection and integration

> **SYNTHETIC - not evidence of clinical or real-world performance.** Every number below comes from invented prescription text rendered with three fonts (Arial, Courier New, Times New Roman) and
> controlled degradations, plus a 12-case stress set built the same way. It measures the engines against each other and against the I-1 baseline under controlled conditions. It says nothing about
> real scans, handwriting, other languages, other fonts, other scanners or patients, and must not be quoted as clinical accuracy. Only an authorised, de-identified real sample could support such a claim.
> The engine settings were chosen on this same synthetic data, so the numbers for the chosen configuration are optimistic by construction.

## 1. Question and method

The Linux worker had no image reader (the project's only OCR adapter was Windows-only), so every PNG/JPEG on Linux ended as "reader not available". I-3 asks which Linux engine to ship.
Candidates: **Tesseract 5** (command line, English data) and **RapidOCR** (PP-OCR detection/recognition models run through ONNX Runtime). *PaddleOCR proper* (the PaddlePaddle runtime) was not run:
RapidOCR is its ONNX deployment form, and the Paddle runtime would add a very large dependency for no expected accuracy advantage; that is a judgement, not a measurement.

* **Same pixels as the I-1 baseline.** The 196 I-1 images (49 printed-prescription sources x profiles P0 clean, P1 mild, P2 moderate, P3 heavy scan) were re-rendered and are bit-identical to the I-1
  renders (checked file by file against the baseline manifest's SHA-256); they are committed as `imrbench/corpus/imr-mm-bench-1.0.0.images.zip`. The Windows engine was **not re-run**: its stored I-1 output
  (`imrbench/baselines/imr-mm-bench-1.0.0/recognized/`) is re-scored by the same code as the new engines.
* **Same scoring code, unchanged.** `imrbench/ocr_compare.py` calls `imrbench.evaluate` (`ocr_item_metrics`, `summarize_ocr`, `run_condition`) without modification; extraction impact is measured with the
  CURRENT parser for every engine (so the Windows rows here differ slightly from the I-1 tables, which used the parser of that time; the I-2 parser fixes are included). No E1/E2/E3, scorer or baseline file was changed.
* **Failure-case set** (`imrbench/ocr_stress.py`, `imrbench/corpus/imr-ocr-stress-1.0.0.zip`): 12 cases - clean 30 px, small 18 px, very small 14 px Courier, low resolution (30 px text shrunk to 0.4), skew 8 and 12
  degrees, fax-like binarised with speckle, heavy noise + blur + low contrast + JPEG 30, a table with grid lines, an image-only 3-page PDF at 200 dpi, and look-alike drug names / strengths / dosage codes
  (Glimepiride/Glipizide, Amlodipine/Atenolol, 500/850 mg, 2/2.5 mg, 1-0-1 vs 0-0-1 ...) at 30 and 16 px. For every line the CRITICAL tokens are tracked separately: drug name, strength, quantity, frequency, duration.
  Skewed pages are scored against the tilted line polygons (the bounding boxes of neighbouring tilted lines overlap; an earlier scoring by bounding box mis-assigned words and was replaced).
* **Where it ran.** Engines: GitHub-hosted `ubuntu-latest` runner (2 vCPU, 7.7 GB, AMD EPYC 9V45), Tesseract 5.3.4 (Ubuntu), `rapidocr-onnxruntime` 1.4.4 + onnxruntime 1.31.1, Python 3.11.18. The shipped adapter was
  also run inside the worker container image (Debian Tesseract), see section 7. Speed and memory are for that runner, not for your hardware.
* The workflow is `.github/workflows/ocr-eval.yml`; all result files are in `imrbench/baselines/i3-linux-ocr/` (round 1: engine grid; round 2: pre-processing variants; round 3: the shipped adapter, final).

## 2. Recognition quality on the I-1 corpus (Windows = stored I-1 run, same scoring code)

| profile | engine | CER | line exact | digit sequences exact | drug name exact | documents perfect / good / degraded / severe / empty / failed |
|---|---|---|---|---|---|---|
| P0 clean | Windows OCR | 3.8% | 66.0% | 93.4% | 96.0% | 25 / 12 / 12 / 0 / 0 / 0 |
| | **Tesseract + straightening (shipped)** | **0.3%** | **90.3%** | **97.4%** | **100%** | 42 / 7 / 0 / 0 / 0 / 0 |
| | RapidOCR (scale 2) | 10.4% | 80.6% | 93.4% | 88.9% | 34 / 5 / 9 / 1 / 0 / 0 |
| P1 mild | Windows OCR | 1.9% | 70.9% | 94.9% | 98.0% | 26 / 19 / 4 / 0 / 0 / 0 |
| | **Tesseract + straightening** | 1.1% | 85.4% | 95.4% | 100% | 37 / 10 / 2 / 0 / 0 / 0 |
| | RapidOCR | 13.6% | 71.8% | 89.4% | 85.9% | 34 / 5 / 4 / 5 / 1 / 0 |
| P2 moderate | Windows OCR | 3.2% | 52.4% | 85.1% | 99.0% | 19 / 19 / 11 / 0 / 0 / 0 |
| | **Tesseract + straightening** | **0.6%** | **79.6%** | **96.3%** | 99.0% | 33 / 16 / 0 / 0 / 0 / 0 |
| | RapidOCR | 19.1% | 11.7% | 94.9% | 80.8% | 5 / 6 / 36 / 2 / 0 / 0 |
| P3 heavy noise | Windows OCR | 70.7% | 4.9% | 24.0% | 26.3% | 2 / 1 / 18 / 15 / 3 / **10** |
| | Tesseract + straightening | 100% | 0% | 0% | 0% | 0 / 0 / 0 / 0 / 6 / **43** |
| | RapidOCR | 29.3% | 1.9% | 71.1% | 30.3% | 1 / 2 / 39 / 6 / 1 / 0 |

Reading it: on clean, mild and moderate scans Tesseract is clearly better than the Windows engine (CER 0.3-1.1% vs 1.9-3.8%; digit sequences and drug names almost always exact). On heavy noise (P3) it cannot read
the page: 43 of 49 documents are an **explicit failure** (section 6) and 6 return only low-confidence garbage. RapidOCR is the only engine that still reads something on P3, but it is much worse on the other three profiles.

## 3. Extraction impact (printed prescriptions read by the engine, every other source clean text; current parser)

2,247 gold fields per condition. "Missed, silent" = a field that was lost with no flag; "no statement" = the whole line produced nothing.

| condition | engine | correct | wrong | missed, flagged | missed, **silent** | no statement for the line | all-field F1 | event-pair F1 | relationship F1 |
|---|---|---|---|---|---|---|---|---|---|
| clean text (upper bound) | - | 99.6% | 0.00% | 0.2% | 0.0% | 0.2% | 0.981 | 0.954 | 0.730 |
| IMG-P0 | Windows | 95.0% | 0.00% | 0.3% | 3.2% | 1.5% | 0.957 | 0.936 | 0.676 |
| | **Tesseract** | **99.2%** | 0.00% | 0.2% | **0.5%** | 0.2% | **0.978** | **0.954** | **0.730** |
| | RapidOCR | 95.9% | 0.00% | 0.3% | 0.9% | 2.9% | 0.962 | 0.936 | 0.672 |
| IMG-P1 | Windows | 96.0% | 0.00% | 0.2% | 2.6% | 1.2% | 0.962 | 0.944 | 0.691 |
| | **Tesseract** | 98.8% | **0.09%** | 0.2% | 0.8% | 0.2% | 0.976 | 0.954 | 0.730 |
| | RapidOCR | 96.0% | 0.00% | 0.2% | 0.6% | 3.3% | 0.962 | 0.926 | 0.703 |
| IMG-P2 | Windows | 94.3% | 0.00% | 0.4% | 3.8% | 1.6% | 0.953 | 0.935 | 0.676 |
| | **Tesseract** | 98.2% | 0.04% | 0.2% | 0.8% | 0.8% | 0.973 | 0.946 | 0.730 |
| | RapidOCR | 89.6% | 0.00% | 0.3% | 1.7% | 8.4% | 0.928 | 0.841 | 0.532 |
| IMG-P3 | Windows | **83.2%** | 0.04% | 0.3% | 2.2% | **14.3%** | **0.891** | **0.816** | **0.519** |
| | Tesseract | 78.6% | 0.00% | 0.2% | 0.0% | 21.2% | 0.863 | 0.765 | 0.481 |
| | RapidOCR | 85.3% | 0.09% | 0.4% | 4.0% | 10.2% | 0.903 | 0.782 | 0.477 |

On readable scans Tesseract brings the pipeline to the clean-text upper bound (event-pair F1 0.954 = 0.954) and cuts silent misses from 2.6-3.8% to 0.5-0.8%. Per field (IMG-P0, F1): strength 0.993 vs 0.981, frequency
0.999 vs 0.976, dose quantity 0.972 vs 0.943, food timing 0.996 vs 0.943, duration 0.998 vs 0.967 (Tesseract vs Windows).

## 4. Speed, memory, deployment complexity, confidence, locators

| | Tesseract 5.3.4 (shipped) | RapidOCR scale 2 | Windows OCR |
|---|---|---|---|
| mean per page (warm), p95 | 0.17 s (with straightening), p95 0.26 s | 0.86 s, p95 1.6 s | not re-measured |
| first page (cold start) | 0.14 s | 1.5 s | - |
| peak memory (this process / child) | 43 MB (engine in a child process) | **690 MB** | - |
| installation | operating-system package `tesseract-ocr` + `tesseract-ocr-eng` (~50 MB in the image), no Python dependency, no model download | Python wheels (onnxruntime, OpenCV, numpy, shapely ...), models inside the wheel, a native graphics library on the host | Windows only |
| word confidence | **yes, per word** | per line only | **none** |
| licence | Apache-2.0 (engine and `eng` data) | Apache-2.0 | OS component |

Confidence is informative for Tesseract: **96-97% of words are at or above the pipeline's CLEAR threshold (0.85) and only about 1% of those are wrong; below the threshold 40-45% are wrong** (ECE 0.047). The Windows engine
gives no confidence at all (every word is "unknown", which the pipeline treats as degraded evidence). Locator quality (union of the reported word boxes per line vs the true line box): mean IoU 0.941 for
Tesseract, 0.863 RapidOCR, 0.837 Windows; no recognised word fell outside every gold line for any engine.

## 5. Failure cases (12-case stress set, 492 critical tokens)

| engine | exact | wrong value | missing | wrong or missing with **no** low-confidence signal | wrong or missing but flagged by low confidence |
|---|---|---|---|---|---|
| Windows OCR | 73.8% | 1.4% | 24.8% | 129 | 0 (no confidence exists) |
| Tesseract, no straightening | 82.1% | 2.6% | 15.2% | 44 | 44 |
| **Tesseract + straightening (shipped)** | **91.9%** | 2.2% | **5.9%** | **8** | 32 |
| RapidOCR (scale 2) | 80.7% | 6.1% | 13.2% | 78 | 17 |

By class (exact, shipped): strength 90%, quantity 90%, frequency 92%, duration 93%, drug name 94.6%.

| case | Windows | Tesseract + straightening | RapidOCR |
|---|---|---|---|
| clean 30 px / small 18 px | 100% / 100% | 100% / 100% | 100% / 100% |
| very small 14 px Courier | **engine failure** | 90% | 65% |
| low resolution (0.4) | 90% | 85% | 40% |
| skew 8 degrees | 75% | 85% (62.5% without straightening) | 95% |
| skew 12 degrees | 32.5% | **97.5%** (without straightening: unreadable, explicit failure) | 47.5% |
| fax-like binarised | 100% | 87.5% | 82.5% |
| heavy noise + blur + low contrast | **engine failure** | 75% | 37.5% |
| **table with grid lines** | 96.9% | **75%** | 100% |
| 3-page image-only PDF (200 dpi) | 100% | 100% | 100% |
| look-alike names/strengths/codes, 30 px / 16 px | 100% / 82.5% | 100% / **100%** | 100% / 95% |

(share of critical tokens exact. The look-alike pairs - Glimepiride vs Glipizide, Amlodipine vs Atenolol, 500 vs 850 mg, 2 vs 2.5 mg, 1-0-1 vs 0-0-1 - were read correctly by Tesseract at both sizes; the cases where Tesseract is weaker are layout (table) and binarised/low-resolution pages, not look-alike names.)

## 6. Decision, improvements, regressions

**Selected: Tesseract 5 (page segmentation mode 3, English data) with automatic straightening of skewed pages. One production engine. RapidOCR is not shipped.**
* Why: best accuracy on the readable bulk of the corpus, the best extraction result (reaches the clean-text bound), by far the smallest and fastest, a per-word confidence that actually separates good from bad words, simplest deployment
  (a package, a subprocess that fits the existing sandbox), and the best look-alike-name behaviour. RapidOCR was worse on three of four profiles, 5x slower, 16x the memory, and a heavier dependency; its advantages
  (heavy noise, 8 degree skew, tables) do not outweigh that, and **there is no evidence that running two engines helps** (not tested, so not shipped).
* Settings were compared (psm 3/4/6 x scale 1/2 x median-filter cleaning x straightening); `psm 6` and scale 2 are slower and not better; **median-filter cleaning was rejected** (it destroys small text: the 14 px case fell from 90% to 0%);
  **straightening was kept**: +9.8 points of critical tokens on the stress set (82.1 -> 91.9%), neutral on the main corpus (P1 CER 0.6 -> 1.1% on two images, P2 1.0 -> 0.6%).
* **Improvements over the Windows baseline:** on P0-P2 correct fields 94.3-96.0% -> 98.2-99.2%; silent misses 2.6-3.8% -> 0.5-0.8%; digit sequences exact (P2) 85.1 -> 96.3%; drug names exact 96 -> 100% (P0); event-pair F1 up to 0.954;
  tiny text and heavy-noise-with-blur no longer fail outright; skew up to 12 degrees handled; confidence available.
* **Regressions you should know about:**
  1. **Heavy scan noise (P3)**: Tesseract reads nothing (43 of 49 documents fail, explicitly) where Windows read part of the text. Extraction on P3 is worse: correct 78.6% vs 83.2%, whole lines without a statement 21.2% vs 14.3%, event-pair F1 0.765 vs 0.816.
  2. **Tables**: 75% of critical tokens on the grid-lines case (Windows 96.9%, RapidOCR 100%) - cells of a row are not reliably read as one line.
  3. **Fax-like binarised pages** 87.5% (Windows 100%); **low resolution** 85% (Windows 90%).
  4. **A few wrong values on the main corpus**: 0.04-0.09% of fields (1-2 of 2,247) on P1/P2 where Windows had 0.00%; on the stress set 2.2% of critical tokens wrong (Windows 1.4%) - but only 8 wrong-or-missing tokens carried no low-confidence signal, against 129 for the Windows engine, which has no confidence to offer.
  5. P1 CER is slightly higher with straightening (1.1% vs 0.6%): small spurious rotations on two near-straight pages.
* **Not measured:** handwriting (not supported), other languages, rotated by 90/180 degrees pages, colour or textured backgrounds, mixed layouts, real scanners.

## 7. Integration

* `src/imedrecon/ingest/adapters/tesseract_ocr.py` implements the existing `DocumentReader` protocol; `dispatch.default_image_reader()` picks Windows OCR on Windows and Tesseract elsewhere (one engine per machine); the worker's "reader not
  available" check (`ocr_unavailable`) now asks "is any image reader available".
* **Pre-processing keeps the coordinate system:** `ocr_prep.py` (clean, straighten, scale) returns every word box in the pixel grid of the ORIGINAL image through one conversion (inverse scale, inverse rotation, axis-aligned box of the four corners,
  clipped to the page, at least 1 px). Tested against Pillow's own rotation, and end to end: in the real container the words of a skewed page fall on the gold lines of the original page (section 8). Scanned PDFs: Ghostscript rasterises each
  page at 200 dpi, the image reader reads it, the page number is set and the units are recorded as `px@200dpi`.
* **Explicit outcomes:** missing engine or language data, an unreadable or oversized image, a crash, a time-out -> `AdapterError` -> document `failed / recognition_failed`; a **blank** page -> `recognised / no_text_found` (no units);
  a **non-blank page on which no word could be recognised** -> failure (never mistaken for an empty page); a PDF page that cannot be read is recorded in the artefact notes and the document shows `partly_read: N pages not read`
  (a document of which no page could be read fails); low-confidence words are kept with their confidence (never dropped or corrected) and the extraction stage marks evidence below 0.85 as degraded. Unsupported file types are unchanged.
* **Sandbox:** the adapter runs inside the existing decoder child (Landlock policy: the tesseract binary and its data sit under `/usr`, the scratch copy is private, no network). The container's Tesseract is exactly the one
  measured in section 8 (the sandbox self-test and the Landlock tests are unchanged and still pass).

## 8. Verification in the real Linux container (CI `deploy` job, synthetic documents)

* Upload -> queue -> worker (Landlock on) -> Tesseract -> artefacts, via the web interface: four stress cases (clean, 8 degree skew, 3-page scanned PDF, look-alike pairs) and the I-1 prescription image; blank page = `no_text_found`; a heavily noisy scan =
  `failed / recognition_failed` with no artefact. Checks: engine and confidences in [0, 1]; word boxes on the gold lines in the original page's pixels; page numbers 1-3 and `px@200dpi`; critical tokens exact (100% / >=97% / >=70% / >=95%).
* The whole benchmark was also run inside the worker image (`--network none`, read-only root, results in `imrbench/baselines/i3-linux-ocr/container/`). The image carries Debian's **Tesseract 5.3.0** (`tesseract-ocr 5.3.0-2`, `tesseract-ocr-eng 1:4.1.0-2`,
  Leptonica 1.82.0, Ghostscript 10.0.0); the hosted-runner comparison above used Ubuntu's 5.3.4. **The two reproduce each other:** identical CER on P0-P2 (0.26 / 1.14 / 0.59% with straightening), identical extraction rows for P0-P2 (correct 99.2 / 98.8 / 98.2%),
  identical stress result (91.9% exact, 8 wrong-or-missing tokens without a low-confidence signal, 32 flagged), identical P3 (78.6% correct; 42 documents fail explicitly and 7 return unusable text, against 43 and 6 on 5.3.4). The language data pinned for this image:
  `eng.traineddata` SHA-256 `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`. Speed in the container on its hosted runner: 0.20 s per page (p95 0.31 s) with straightening, 0.14 s without; peak memory 43 MB.
* The deployment smoke test (`deploy/smoke_test.py`) now has 122 checks. Results across the runs of this work: run 42854265552 (commit 7f58983) 122/122 passed; run 42856310072 (commit b8f71bb) **120 checks, 3 failed**
  (see "Unresolved intermittent failure" below); run 42858057375 (commit 4d37b8a, the final commit) 122 checks, 0 failed, and all five CI jobs (test, web, postgres, sandbox-linux, deploy) green.

### Unresolved intermittent failure (not fixed, cause unknown)

In run 42856310072 the upload of the fourth OCR test document (S11-ambiguous-pairs, a PNG, sent right after three other uploads) returned **HTTP 500** ("Something went wrong"); the following uploads succeeded, the worker processed the other documents
normally, and the two further checks that failed (`every synthetic scan was recognised`, `artefact of S11 present`) are consequences of that one failed upload. That run predates the diagnostics, and the job's containers were removed afterwards, so
**no exception class, stack or database error was captured**. The same commit's code passed in run 42854265552 (same code except documentation/CI files) and in the later run 42858057375, whose smoke test now attaches the web container's
error records to a failed upload (`web_errors()`); that run did not fail, so the diagnostics have not yet shown anything. It has **not been reproduced**, and no code was changed in response: a lock-order or deadlock interaction between the upload and the
worker is one possibility, but nothing observed supports it over others, and a concurrency change made without evidence could introduce its own faults. If it recurs, the CI log of the failed check now carries the web container's error record. Until it is
explained, treat the upload path as having **one unexplained transient server error in the three runs listed above**, and do not read the green final run as proof that it is gone.

## 9. Reproduce

```
PYTHONPATH="src;." python -m imrbench.ocr_compare windows --out OUT/windows               # stored Windows output, same scoring
PYTHONPATH="src:." python -m imrbench.ocr_compare run --engine production --psm 3 --deskew --out OUT/tess    # the shipped adapter (needs tesseract + eng data)
PYTHONPATH="src:." python -m imrbench.ocr_compare run --engine rapidocr --scale 2 --out OUT/rapid            # needs requirements/ocr-eval.txt
PYTHONPATH="src:." python -m imrbench.ocr_stress run --engine production --psm 3 --deskew --out OUT/stress-tess
python -m imrbench.ocr_compare report --runs OUT/windows OUT/tess OUT/rapid ;  python -m imrbench.ocr_stress report --runs OUT/stress-*
```
Tests: `tests/test_benchmark_ocr.py`, `tests/test_ocr_prep.py`, `tests/test_tesseract_adapter.py` (stand-in program + the real engine where installed), `clinixmr/tests/test_partly_read.py`.

## 10. Limits and what remains open

Synthetic text and three Windows fonts only; no handwriting; English only; tuned on the data it is scored on; speed/memory from a 2-vCPU hosted runner; Tesseract 5.3.4 (Ubuntu) was benchmarked, the image carries Debian's package (section 8); tables are a known weak
spot; heavy noise is unreadable; 90/180 degree pages are not detected; partly-read documents are flagged in the status list but not yet in the analysis snapshot. An intermittent HTTP 500 on one upload in one container run is unexplained (section 8). All figures in this report come from synthetic documents; they say how the engines compare on that material and **nothing about real-world clinical accuracy, which is unknown**. Production readiness is not claimed.

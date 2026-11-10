# OCR engine comparison (SYNTHETIC benchmark; see the report for scope)

SYNTHETIC - not evidence of clinical or real-world performance

* **windows-media-ocr (stored I-1 run)** - Windows.Media.Ocr, run once for the I-1 baseline (not re-run; scored here by the same code); hardware: AMD EPYC 9V45 96-Core Processor
* **tesseract [production-psm3]** - tesseract 5.3.4, language eng, production-psm3; hardware: AMD EPYC 9V45 96-Core Processor
* **tesseract [production-psm3-deskew]** - tesseract 5.3.4, language eng, production-psm3-deskew; hardware: AMD EPYC 9V45 96-Core Processor
* **rapidocr [scale2]** - rapidocr-onnxruntime 1.4.4, onnxruntime 1.31.1 [scale2]; hardware: AMD EPYC 9V45 96-Core Processor

## Recognition quality by profile

| engine | profile | CER | line exact | digit sequences exact | drug name exact | docs perfect/good/degraded/severe/empty/failed | severe-failure rate | words without confidence |
|---|---|---|---|---|---|---|---|---|
| windows-media-ocr (stored I-1 run) | P0 | 3.8% | 66.0% | 93.4% | 96.0% | 25/12/12/0/0/0 | 0.0% | 100.0% |
| windows-media-ocr (stored I-1 run) | P1 | 1.9% | 70.9% | 94.9% | 98.0% | 26/19/4/0/0/0 | 0.0% | 100.0% |
| windows-media-ocr (stored I-1 run) | P2 | 3.2% | 52.4% | 85.1% | 99.0% | 19/19/11/0/0/0 | 0.0% | 100.0% |
| windows-media-ocr (stored I-1 run) | P3 | 70.7% | 4.9% | 24.0% | 26.3% | 2/1/18/15/3/10 | 57.1% | 100.0% |
| tesseract [production-psm3] | P0 | 0.3% | 90.3% | 97.4% | 100.0% | 42/7/0/0/0/0 | 0.0% | 0.0% |
| tesseract [production-psm3] | P1 | 0.6% | 86.4% | 96.3% | 100.0% | 38/11/0/0/0/0 | 0.0% | 0.0% |
| tesseract [production-psm3] | P2 | 1.0% | 73.8% | 94.9% | 97.0% | 30/18/1/0/0/0 | 0.0% | 0.0% |
| tesseract [production-psm3] | P3 | 100.0% | 0.0% | 0.0% | 0.0% | 0/0/0/0/6/43 | 100.0% | 0.0% |
| tesseract [production-psm3-deskew] | P0 | 0.3% | 90.3% | 97.4% | 100.0% | 42/7/0/0/0/0 | 0.0% | 0.0% |
| tesseract [production-psm3-deskew] | P1 | 1.1% | 85.4% | 95.4% | 100.0% | 37/10/2/0/0/0 | 0.0% | 0.0% |
| tesseract [production-psm3-deskew] | P2 | 0.6% | 79.6% | 96.3% | 99.0% | 33/16/0/0/0/0 | 0.0% | 0.0% |
| tesseract [production-psm3-deskew] | P3 | 100.0% | 0.0% | 0.0% | 0.0% | 0/0/0/0/6/43 | 100.0% | 0.0% |
| rapidocr [scale2] | P0 | 10.4% | 80.6% | 93.4% | 88.9% | 34/5/9/1/0/0 | 2.0% | 0.0% |
| rapidocr [scale2] | P1 | 13.6% | 71.8% | 89.4% | 85.9% | 34/5/4/5/1/0 | 12.2% | 0.0% |
| rapidocr [scale2] | P2 | 19.1% | 11.7% | 94.9% | 80.8% | 5/6/36/2/0/0 | 4.1% | 0.0% |
| rapidocr [scale2] | P3 | 29.3% | 1.9% | 71.1% | 30.3% | 1/2/39/6/1/0 | 14.3% | 0.0% |

## Extraction impact (printed Rx via OCR, rest clean text; CURRENT parser)

| engine | condition | correct | wrong | missed, flagged | missed, SILENT | no statement for the line | all-field F1 | event-pair F1 | relationship F1 |
|---|---|---|---|---|---|---|---|---|---|
| windows-media-ocr (stored I-1 run) | IMG-P0 | 95.0% | 0.0% | 0.3% | 3.2% | 1.5% | 0.957 | 0.936 | 0.676 |
| windows-media-ocr (stored I-1 run) | IMG-P1 | 96.0% | 0.0% | 0.2% | 2.6% | 1.2% | 0.962 | 0.944 | 0.691 |
| windows-media-ocr (stored I-1 run) | IMG-P2 | 94.3% | 0.0% | 0.4% | 3.8% | 1.6% | 0.953 | 0.935 | 0.676 |
| windows-media-ocr (stored I-1 run) | IMG-P3 | 83.2% | 0.0% | 0.3% | 2.2% | 14.3% | 0.891 | 0.816 | 0.519 |
| windows-media-ocr (stored I-1 run) | TXT-clean | 99.6% | 0.0% | 0.2% | 0.0% | 0.2% | 0.981 | 0.954 | 0.730 |
| tesseract [production-psm3] | IMG-P0 | 99.2% | 0.0% | 0.2% | 0.5% | 0.2% | 0.978 | 0.954 | 0.730 |
| tesseract [production-psm3] | IMG-P1 | 99.0% | 0.0% | 0.2% | 0.6% | 0.2% | 0.977 | 0.954 | 0.730 |
| tesseract [production-psm3] | IMG-P2 | 98.0% | 0.1% | 0.2% | 0.9% | 0.8% | 0.972 | 0.945 | 0.721 |
| tesseract [production-psm3] | IMG-P3 | 78.6% | 0.0% | 0.2% | 0.0% | 21.2% | 0.863 | 0.765 | 0.481 |
| tesseract [production-psm3] | TXT-clean | 99.6% | 0.0% | 0.2% | 0.0% | 0.2% | 0.981 | 0.954 | 0.730 |
| tesseract [production-psm3-deskew] | IMG-P0 | 99.2% | 0.0% | 0.2% | 0.5% | 0.2% | 0.978 | 0.954 | 0.730 |
| tesseract [production-psm3-deskew] | IMG-P1 | 98.8% | 0.1% | 0.2% | 0.8% | 0.2% | 0.976 | 0.954 | 0.730 |
| tesseract [production-psm3-deskew] | IMG-P2 | 98.2% | 0.0% | 0.2% | 0.8% | 0.8% | 0.973 | 0.946 | 0.730 |
| tesseract [production-psm3-deskew] | IMG-P3 | 78.6% | 0.0% | 0.2% | 0.0% | 21.2% | 0.863 | 0.765 | 0.481 |
| tesseract [production-psm3-deskew] | TXT-clean | 99.6% | 0.0% | 0.2% | 0.0% | 0.2% | 0.981 | 0.954 | 0.730 |
| rapidocr [scale2] | IMG-P0 | 95.9% | 0.0% | 0.3% | 0.9% | 2.9% | 0.962 | 0.936 | 0.672 |
| rapidocr [scale2] | IMG-P1 | 96.0% | 0.0% | 0.2% | 0.6% | 3.3% | 0.962 | 0.926 | 0.703 |
| rapidocr [scale2] | IMG-P2 | 89.6% | 0.0% | 0.3% | 1.7% | 8.4% | 0.928 | 0.841 | 0.532 |
| rapidocr [scale2] | IMG-P3 | 85.3% | 0.1% | 0.4% | 4.0% | 10.2% | 0.903 | 0.782 | 0.477 |
| rapidocr [scale2] | TXT-clean | 99.6% | 0.0% | 0.2% | 0.0% | 0.2% | 0.981 | 0.954 | 0.730 |

## Speed, memory, locator quality, confidence

| engine | mean s/image (warm) | median | p95 | first image (cold) | peak RSS MB (self / children) | line-union IoU (mean) | words outside every gold line | CLEAR words wrong | below-threshold words wrong | ECE |
|---|---|---|---|---|---|---|---|---|---|---|
| windows-media-ocr (stored I-1 run) | - | - | - | - | - / - | 0.837 | 0.0% | - | - | - |
| tesseract [production-psm3] | 0.116 | 0.112 | 0.162 | 0.129 | 38.4 / 43.6 | 0.9331 | 0.0% | 0.9% | 40.4% | 0.046 |
| tesseract [production-psm3-deskew] | 0.169 | 0.16 | 0.256 | 0.143 | 43.1 / 43.1 | 0.9408 | 0.0% | 1.0% | 44.9% | 0.047 |
| rapidocr [scale2] | 0.863 | 0.802 | 1.625 | 1.496 | 690.4 / 0.0 | 0.8633 | 0.0% | 9.4% | 55.2% | 0.091 |

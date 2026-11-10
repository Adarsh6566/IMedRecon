# OCR engine comparison (SYNTHETIC benchmark; see the report for scope)

SYNTHETIC - not evidence of clinical or real-world performance

* **windows-media-ocr (stored I-1 run)** - Windows.Media.Ocr, run once for the I-1 baseline (not re-run; scored here by the same code); hardware: AMD EPYC 9V74 80-Core Processor
* **tesseract [psm3-scale1]** - tesseract 5.3.4 [psm3-scale1]; hardware: AMD EPYC 9V74 80-Core Processor
* **tesseract [psm3-scale2]** - tesseract 5.3.4 [psm3-scale2]; hardware: AMD EPYC 9V74 80-Core Processor
* **tesseract [psm4-scale1]** - tesseract 5.3.4 [psm4-scale1]; hardware: AMD EPYC 9V74 80-Core Processor
* **tesseract [psm4-scale2]** - tesseract 5.3.4 [psm4-scale2]; hardware: AMD EPYC 9V74 80-Core Processor
* **tesseract [psm6-scale1]** - tesseract 5.3.4 [psm6-scale1]; hardware: AMD EPYC 9V74 80-Core Processor
* **tesseract [psm6-scale2]** - tesseract 5.3.4 [psm6-scale2]; hardware: AMD EPYC 9V74 80-Core Processor
* **rapidocr [scale1]** - rapidocr-onnxruntime 1.4.4, onnxruntime 1.31.1 [scale1]; hardware: AMD EPYC 9V74 80-Core Processor
* **rapidocr [scale2]** - rapidocr-onnxruntime 1.4.4, onnxruntime 1.31.1 [scale2]; hardware: AMD EPYC 9V74 80-Core Processor

## Recognition quality by profile

| engine | profile | CER | line exact | digit sequences exact | drug name exact | docs perfect/good/degraded/severe/empty/failed | severe-failure rate | words without confidence |
|---|---|---|---|---|---|---|---|---|
| windows-media-ocr (stored I-1 run) | P0 | 3.8% | 66.0% | 93.4% | 96.0% | 25/12/12/0/0/0 | 0.0% | 100.0% |
| windows-media-ocr (stored I-1 run) | P1 | 1.9% | 70.9% | 94.9% | 98.0% | 26/19/4/0/0/0 | 0.0% | 100.0% |
| windows-media-ocr (stored I-1 run) | P2 | 3.2% | 52.4% | 85.1% | 99.0% | 19/19/11/0/0/0 | 0.0% | 100.0% |
| windows-media-ocr (stored I-1 run) | P3 | 70.7% | 4.9% | 24.0% | 26.3% | 2/1/18/15/3/10 | 57.1% | 100.0% |
| tesseract [psm3-scale1] | P0 | 0.3% | 90.3% | 97.4% | 100.0% | 42/7/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm3-scale1] | P1 | 0.6% | 86.4% | 96.3% | 100.0% | 38/11/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm3-scale1] | P2 | 1.0% | 73.8% | 94.9% | 97.0% | 30/18/1/0/0/0 | 0.0% | 0.0% |
| tesseract [psm3-scale1] | P3 | 100.0% | 0.0% | 0.0% | 0.0% | 0/0/0/0/49/0 | 100.0% | 0.0% |
| tesseract [psm3-scale2] | P0 | 0.3% | 90.3% | 96.9% | 100.0% | 42/7/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm3-scale2] | P1 | 1.3% | 81.6% | 95.4% | 100.0% | 34/12/3/0/0/0 | 0.0% | 0.0% |
| tesseract [psm3-scale2] | P2 | 2.5% | 70.9% | 91.4% | 97.0% | 29/17/2/1/0/0 | 2.0% | 0.0% |
| tesseract [psm3-scale2] | P3 | 100.0% | 0.0% | 0.0% | 0.0% | 0/0/0/1/48/0 | 100.0% | 0.0% |
| tesseract [psm4-scale1] | P0 | 0.3% | 90.3% | 97.4% | 100.0% | 42/7/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm4-scale1] | P1 | 0.6% | 86.4% | 96.3% | 100.0% | 38/11/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm4-scale1] | P2 | 1.2% | 73.8% | 94.3% | 97.0% | 30/17/2/0/0/0 | 0.0% | 0.0% |
| tesseract [psm4-scale1] | P3 | 100.0% | 0.0% | 0.0% | 0.0% | 0/0/0/0/49/0 | 100.0% | 0.0% |
| tesseract [psm4-scale2] | P0 | 0.3% | 90.3% | 96.9% | 100.0% | 42/7/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm4-scale2] | P1 | 1.3% | 81.6% | 95.4% | 100.0% | 34/12/3/0/0/0 | 0.0% | 0.0% |
| tesseract [psm4-scale2] | P2 | 2.7% | 70.9% | 91.4% | 97.0% | 28/18/2/1/0/0 | 2.0% | 0.0% |
| tesseract [psm4-scale2] | P3 | 99.5% | 0.0% | 0.0% | 0.0% | 0/0/0/3/46/0 | 100.0% | 0.0% |
| tesseract [psm6-scale1] | P0 | 0.3% | 90.3% | 97.4% | 100.0% | 42/7/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm6-scale1] | P1 | 0.5% | 87.4% | 96.3% | 100.0% | 39/10/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm6-scale1] | P2 | 1.0% | 73.8% | 94.6% | 97.0% | 30/18/1/0/0/0 | 0.0% | 0.0% |
| tesseract [psm6-scale1] | P3 | 170.1% | 1.0% | 24.9% | 20.2% | 0/1/2/46/0/0 | 93.9% | 0.0% |
| tesseract [psm6-scale2] | P0 | 0.2% | 91.3% | 97.1% | 100.0% | 43/6/0/0/0/0 | 0.0% | 0.0% |
| tesseract [psm6-scale2] | P1 | 1.3% | 81.6% | 95.4% | 100.0% | 34/12/3/0/0/0 | 0.0% | 0.0% |
| tesseract [psm6-scale2] | P2 | 1.2% | 74.8% | 92.9% | 100.0% | 31/15/3/0/0/0 | 0.0% | 0.0% |
| tesseract [psm6-scale2] | P3 | 1076.6% | 0.0% | 18.6% | 11.1% | 0/0/0/49/0/0 | 100.0% | 0.0% |
| rapidocr [scale1] | P0 | 10.1% | 71.8% | 92.6% | 89.9% | 27/9/11/2/0/0 | 4.1% | 0.0% |
| rapidocr [scale1] | P1 | 27.1% | 5.8% | 91.4% | 57.6% | 2/2/41/4/0/0 | 8.2% | 0.0% |
| rapidocr [scale1] | P2 | 23.7% | 9.7% | 91.7% | 69.7% | 3/4/39/3/0/0 | 6.1% | 0.0% |
| rapidocr [scale1] | P3 | 28.8% | 0.0% | 77.4% | 38.4% | 0/2/42/4/1/0 | 10.2% | 0.0% |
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

## Speed, memory, locator quality, confidence

| engine | mean s/image (warm) | median | p95 | first image (cold) | peak RSS MB (self / children) | line-union IoU (mean) | words outside every gold line | CLEAR words wrong | below-threshold words wrong | ECE |
|---|---|---|---|---|---|---|---|---|---|---|
| windows-media-ocr (stored I-1 run) | - | - | - | - | - / - | 0.837 | 0.0% | - | - | - |
| tesseract [psm3-scale1] | 0.154 | 0.148 | 0.216 | 0.165 | 37.0 / 43.5 | 0.9331 | 0.0% | 0.9% | 40.4% | 0.046 |
| tesseract [psm3-scale2] | 0.43 | 0.384 | 0.798 | 0.235 | 62.0 / 66.4 | 0.9311 | 0.6% | 1.2% | 45.0% | 0.048 |
| tesseract [psm4-scale1] | 0.152 | 0.145 | 0.22 | 0.163 | 36.7 / 43.4 | 0.9332 | 0.0% | 0.9% | 41.5% | 0.048 |
| tesseract [psm4-scale2] | 0.426 | 0.378 | 0.809 | 0.234 | 61.8 / 66.4 | 0.9243 | 1.5% | 1.2% | 51.4% | 0.048 |
| tesseract [psm6-scale1] | 0.311 | 0.168 | 1.014 | 0.169 | 39.4 / 48.9 | 0.8009 | 19.2% | 1.1% | 92.4% | 0.094 |
| tesseract [psm6-scale2] | 1.123 | 0.386 | 4.471 | 0.223 | 73.1 / 86.0 | 0.8026 | 38.0% | 1.8% | 98.7% | 0.145 |
| rapidocr [scale1] | 1.028 | 0.89 | 1.777 | 1.72 | 638.0 / 0.0 | 0.8645 | 0.0% | 22.3% | 61.3% | 0.204 |
| rapidocr [scale2] | 1.25 | 1.146 | 2.224 | 1.913 | 711.2 / 0.0 | 0.8633 | 0.0% | 9.4% | 55.2% | 0.091 |

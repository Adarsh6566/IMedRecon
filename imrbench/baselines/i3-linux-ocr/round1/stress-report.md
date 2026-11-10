# OCR failure-case set (SYNTHETIC)

SYNTHETIC - not evidence of clinical or real-world performance

## Critical tokens (drug name, strength, quantity, frequency, duration)

| engine | critical tokens | exact | wrong value | missing | wrong/missing with NO low-confidence signal | wrong/missing flagged by low confidence |
|---|---|---|---|---|---|---|
| rapidocr [scale1] | 492 | 76.0% | 7.9% | 16.1% | 117 | 1 |
| rapidocr [scale2] | 492 | 84.6% | 5.1% | 10.4% | 59 | 17 |
| tesseract [psm3-scale1] | 492 | 82.1% | 2.6% | 15.2% | 44 | 44 |
| tesseract [psm3-scale2] | 492 | 73.8% | 2.4% | 23.8% | 90 | 39 |
| tesseract [psm4-scale1] | 492 | 81.3% | 3.0% | 15.7% | 42 | 50 |
| tesseract [psm4-scale2] | 492 | 75.0% | 2.4% | 22.6% | 80 | 43 |
| tesseract [psm6-scale1] | 492 | 79.1% | 5.1% | 15.9% | 12 | 91 |
| tesseract [psm6-scale2] | 492 | 74.0% | 3.5% | 22.6% | 52 | 76 |

## By class (exact %)

| engine | strength | quantity | frequency | duration | name |
|---|---|---|---|---|---|
| rapidocr [scale1] | 63.0% | 69.0% | 97.0% | 64.0% | 88.0% |
| rapidocr [scale2] | 82.0% | 81.0% | 94.0% | 81.0% | 84.8% |
| tesseract [psm3-scale1] | 79.0% | 82.0% | 84.0% | 80.0% | 85.9% |
| tesseract [psm3-scale2] | 73.0% | 74.0% | 77.0% | 74.0% | 70.7% |
| tesseract [psm4-scale1] | 77.0% | 84.0% | 83.0% | 80.0% | 82.6% |
| tesseract [psm4-scale2] | 76.0% | 76.0% | 77.0% | 73.0% | 72.8% |
| tesseract [psm6-scale1] | 75.0% | 77.0% | 88.0% | 68.0% | 88.0% |
| tesseract [psm6-scale2] | 73.0% | 67.0% | 82.0% | 68.0% | 80.4% |

## By scenario (CER; critical tokens exact)

| scenario | rapidocr [scale1] | rapidocr [scale2] | tesseract [psm3-scale1] | tesseract [psm3-scale2] | tesseract [psm4-scale1] | tesseract [psm4-scale2] | tesseract [psm6-scale1] | tesseract [psm6-scale2] |
|---|---|---|---|---|---|---|---|---|
| S01-clean-30px clean, 30 px text | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% |
| S02-small-18px small text, 18 px | 20.2% / 45.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% |
| S03-small-14px-courier very small text, 14 px, Courier | 7.3% / 70.0% | 10.9% / 65.0% | 1.5% / 90.0% | 0.6% / 100.0% | 1.2% / 90.0% | 0.0% / 100.0% | 1.5% / 87.5% | 0.0% / 100.0% |
| S04-lowres-0.4 low resolution (30 px text shrunk to 0.4, kept small) | 0.0% / 100.0% | 22.3% / 40.0% | 2.4% / 85.0% | 0.0% / 100.0% | 2.4% / 85.0% | 0.0% / 100.0% | 2.1% / 85.0% | 0.0% / 100.0% |
| S05-skew-8deg skew 8 degrees | 0.0% / 100.0% | 0.0% / 100.0% | 11.8% / 62.5% | 100.0% / 0.0% | 15.5% / 52.5% | 100.0% / 0.0% | 11.3% / 65.0% | 10.4% / 60.0% |
| S06-skew-12deg skew 12 degrees | 0.0% / 100.0% | 13.3% / 90.0% | 100.0% / 0.0% | 100.0% / 0.0% | 100.0% / 0.0% | 100.0% / 0.0% | 51.9% / 37.5% | 52.8% / 30.0% |
| S07-fax-binarised fax-like: binarised, speckle | 8.1% / 77.5% | 3.1% / 82.5% | 3.7% / 87.5% | 13.0% / 55.0% | 3.7% / 87.5% | 13.0% / 55.0% | 3.7% / 87.5% | 6.8% / 62.5% |
| S08-noisy-blurred heavy noise + blur + low contrast + JPEG 30 | 18.5% / 30.0% | 18.2% / 37.5% | 5.0% / 75.0% | 54.5% / 25.0% | 5.0% / 75.0% | 25.4% / 40.0% | 10.0% / 57.5% | 100.0% / 0.0% |
| S09-table table with grid lines and columns | 2.4% / 90.6% | 0.7% / 100.0% | 11.2% / 75.0% | 7.5% / 96.9% | 15.3% / 75.0% | 7.5% / 96.9% | 76.9% / 3.1% | 74.9% / 9.4% |
| S10-pdf-3-pages image-only PDF, 3 pages, 200 dpi | 21.8% / 40.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% |
| S11-ambiguous-pairs look-alike names, strengths and codes, 30 px | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% |
| S12-ambiguous-pairs-small look-alike names, strengths and codes, 16 px | 11.0% / 80.0% | 0.6% / 95.0% | 0.3% / 100.0% | 0.0% / 100.0% | 0.3% / 100.0% | 0.0% / 100.0% | 0.3% / 100.0% | 0.0% / 100.0% |

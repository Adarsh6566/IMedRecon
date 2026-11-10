# OCR failure-case set (SYNTHETIC)

SYNTHETIC - not evidence of clinical or real-world performance

## Critical tokens (drug name, strength, quantity, frequency, duration)

| engine | critical tokens | exact | wrong value | missing | wrong/missing with NO low-confidence signal | wrong/missing flagged by low confidence |
|---|---|---|---|---|---|---|
| windows-media-ocr [default] | 492 | 73.8% | 1.4% | 24.8% | 129 | 0 |
| tesseract [production-psm3] | 492 | 82.1% | 2.6% | 15.2% | 44 | 44 |
| tesseract [production-psm3-deskew] | 492 | 91.9% | 2.2% | 5.9% | 8 | 32 |
| rapidocr [scale2] | 492 | 80.7% | 6.1% | 13.2% | 78 | 17 |

## By class (exact %)

| engine | strength | quantity | frequency | duration | name |
|---|---|---|---|---|---|
| windows-media-ocr [default] | 77.0% | 61.0% | 80.0% | 74.0% | 77.2% |
| tesseract [production-psm3] | 79.0% | 82.0% | 84.0% | 80.0% | 85.9% |
| tesseract [production-psm3-deskew] | 90.0% | 90.0% | 92.0% | 93.0% | 94.6% |
| rapidocr [scale2] | 75.0% | 75.0% | 94.0% | 74.0% | 85.9% |

## By scenario (CER; critical tokens exact)

| scenario | windows-media-ocr [default] | tesseract [production-psm3] | tesseract [production-psm3-deskew] | rapidocr [scale2] |
|---|---|---|---|---|
| S01-clean-30px clean, 30 px text | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% |
| S02-small-18px small text, 18 px | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% |
| S03-small-14px-courier very small text, 14 px, Courier | 100.0% / 0.0% FAILED | 1.5% / 90.0% | 1.5% / 90.0% | 10.9% / 65.0% |
| S04-lowres-0.4 low resolution (30 px text shrunk to 0.4, kept small) | 1.8% / 90.0% | 2.4% / 85.0% | 2.4% / 85.0% | 22.3% / 40.0% |
| S05-skew-8deg skew 8 degrees | 8.5% / 75.0% | 7.0% / 62.5% | 1.7% / 85.0% | 6.8% / 95.0% |
| S06-skew-12deg skew 12 degrees | 50.1% / 32.5% | 100.0% / 0.0% FAILED | 15.3% / 97.5% | 37.2% / 47.5% |
| S07-fax-binarised fax-like: binarised, speckle | 0.0% / 100.0% | 3.7% / 87.5% | 3.7% / 87.5% | 3.1% / 82.5% |
| S08-noisy-blurred heavy noise + blur + low contrast + JPEG 30 | 100.0% / 0.0% FAILED | 5.0% / 75.0% | 5.0% / 75.0% | 18.2% / 37.5% |
| S09-table table with grid lines and columns | 1.0% / 96.9% | 11.2% / 75.0% | 11.2% / 75.0% | 0.7% / 100.0% |
| S10-pdf-3-pages image-only PDF, 3 pages, 200 dpi | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% |
| S11-ambiguous-pairs look-alike names, strengths and codes, 30 px | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% | 0.0% / 100.0% |
| S12-ambiguous-pairs-small look-alike names, strengths and codes, 16 px | 2.6% / 82.5% | 0.3% / 100.0% | 0.3% / 100.0% | 0.6% / 95.0% |

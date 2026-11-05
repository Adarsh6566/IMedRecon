"""IMR multimodal benchmark (I-1 "measure first"): deterministic, seeded synthetic prescription images and synthetic speech rendered from the E1 pilot's mentions, an
extraction audit corpus, stage metrics for OCR / ASR / extraction / end to end, and a recorded baseline of the current pipeline.

EVERYTHING produced here is SYNTHETIC. Results measure regression, engine comparison and failure-mode discovery under controlled conditions. They are not evidence of
clinical accuracy, safety or generalisation to real documents, speakers, handwriting, scanners or patients (docs/platform/COMPREHENSIVE_ARCHITECTURE.md, B.7).

This package only READS the frozen modules (E1 generator and schema, E2, E3, ingestion, reconciliation); it never modifies them.
"""
CORPUS_ID = "imr-mm-bench"
CORPUS_VERSION = "1.0.0"
AUDIT_ID = "imr-extraction-audit"
AUDIT_VERSION = "1.0.0"
SYNTHETIC_LABEL = "SYNTHETIC - not evidence of clinical or real-world performance"

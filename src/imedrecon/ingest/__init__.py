"""Ingestion layer: documents (images, PDFs), dictations and structured history records -> E1 typed events with evidence, ready for E2 and E3.
Replaceable OCR / ASR adapters; conservative, explicit handling of everything unresolved. See src/imedrecon/README.md (Ingestion)."""
from .contract import AdapterError, DocumentReader, RecognizedSource, SpeechTranscriber, TextUnit, Token  # noqa: F401
from .history import parse_date, read_history, rows_to_source  # noqa: F401
from .parse import ExtractionConfig, extract_statements  # noqa: F401
from .pipeline import EncounterInput, IngestPipeline, IngestReport, IngestResult, RecognizedEncounter  # noqa: F401
from .to_schema import Lexicon  # noqa: F401

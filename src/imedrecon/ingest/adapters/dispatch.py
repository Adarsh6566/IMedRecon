"""Choose a reader by file type. Images go to the image reader, PDFs to the PDF reader (text layer first, image reader for pages without text)."""
from __future__ import annotations

import os

from ..contract import AdapterError, DocumentReader, RecognizedSource
from .ghostscript_pdf import GhostscriptPdfReader, ghostscript_available
from .windows_ocr import IMAGE_SUFFIXES, WindowsOcrReader, windows_ocr_available


class DocumentDispatcher:
    name = "document-dispatcher"

    def __init__(self, image_reader: DocumentReader | None = None, pdf_reader: DocumentReader | None = None):
        self.image_reader, self.pdf_reader = image_reader, pdf_reader

    def read(self, path: str, source_id: str) -> RecognizedSource:
        suffix = os.path.splitext(path)[1].lower()
        if suffix == ".pdf":
            reader = self.pdf_reader
        elif suffix in IMAGE_SUFFIXES:
            reader = self.image_reader
        else:
            raise AdapterError("unsupported document type %r (images and PDFs only)" % suffix)
        if reader is None:
            raise AdapterError("no reader is configured for %s files" % (suffix or "this"))
        return reader.read(path, source_id)


def default_document_reader() -> DocumentDispatcher:
    """Windows OCR for images, Ghostscript for PDFs (with Windows OCR for pages without text) when those components exist on this machine."""
    image = WindowsOcrReader() if windows_ocr_available() else None
    pdf = GhostscriptPdfReader(image_reader=image) if ghostscript_available() else None
    return DocumentDispatcher(image, pdf)

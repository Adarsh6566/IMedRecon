"""A document with an unread page is shown as read with a visible detail, never as fully read."""
import os  # noqa: F401

from .test_processing import Base, engines_for_fixtures, fixture  # noqa: E402


class PartlyReadDocuments(Base):
    def test_the_detail_names_the_number_of_pages_not_read(self):
        from clinixmr.documents.models import Document
        from clinixmr.processing.models import RecognitionArtifact
        d = self.upload("rx1.png", fixture("rx_e1.png"), "E1", "2025-01-06")
        eng = engines_for_fixtures()
        orig = eng.read_document

        def with_note(path, sid):
            rs = orig(path, sid)
            rs.notes.append("page 2 could not be read: no text could be recognised")
            rs.notes.append("page 4 could not be read: no text could be recognised")
            return rs
        eng.read_document = with_note
        self.work(eng)
        d.refresh_from_db()
        self.assertEqual((d.state, d.status_detail), (Document.State.RECOGNISED, "partly_read: 2 pages not read"))
        self.assertTrue(any("page 2 could not be read" in n for n in RecognitionArtifact.objects.get(document=d).source_json["notes"]))

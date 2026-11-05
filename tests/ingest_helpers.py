"""Small builders for ingestion tests: recognised sources from plain text, no OCR or ASR."""
import e1_common as C  # noqa: F401
from imedrecon.ingest.adapters.static import StaticDocumentReader, StaticTranscriber
from imedrecon.ingest.history import rows_to_source
from imedrecon.ingest.pipeline import IngestPipeline, RecognizedEncounter


def encounter(eid, date, rx=None, speech=None, history=None, rx_conf=None, speech_conf=None, columns=None, exact=False):
    """rx: list of lines; speech: list of segment texts; history: list of rows (lists, positional start,drug,strength,frequency,duration,status,stop)."""
    srcs = []
    if rx is not None:
        srcs.append(StaticDocumentReader({eid + ".png": [rx]}, confidence=rx_conf, exact=exact).read(eid + ".png", "S-%s-RX" % eid))
    if speech is not None:
        segs = [(t, speech_conf) if speech_conf is not None else t for t in speech]
        srcs.append(StaticTranscriber({eid + ".wav": segs}).transcribe(eid + ".wav", "S-%s-DI" % eid))
    if history is not None:
        srcs.append(rows_to_source(history, "S-%s-HI" % eid, eid + ".csv", "h" + eid, columns=columns))
    return RecognizedEncounter(eid, date, srcs)


def ingest(encs, pipeline=None, patient="PT"):
    return (pipeline or IngestPipeline()).ingest_recognized(patient, encs)


def event_of(result, name, enc=None):
    """The own event whose lineage ends with the given name (and, optionally, in the given encounter)."""
    hits = [e for e in result.record.events if e.lineage_id.endswith(name) and (enc is None or e.encounter_ref == enc)]
    assert len(hits) == 1, [(e.event_id, e.lineage_id) for e in result.record.events]
    return hits[0]


def basis(result, event):
    return next(n.status_basis for n in result.report.events if n.event_id == event.event_id)

"""Worker-side only (imports the intelligence package). Serialise a RecognizedSource to JSON and back, so a document is read once and every later analysis uses the stored artefact.

The dump holds everything the pipeline reads: text units, token character spans, locators, confidences, language, extras, exactness and the engine identity. `rebind` renames the source
id inside a stored artefact (source ids depend on the encounter and position a document has in a particular analysis, which can change as documents are added).
"""
import hashlib
import json
import os

from imedrecon.ingest.contract import CONTRACT_VERSION, RecognizedSource, TextUnit, Token
from imedrecon.schema import Locator, LocatorKind, Status, to_jsonable


def dump_source(rs: RecognizedSource) -> dict:
    return {"source_id": rs.source_id, "modality": rs.modality, "path": os.path.basename(rs.path), "sha256": rs.sha256, "engine": rs.engine, "engine_version": rs.engine_version,
            "text_exact": rs.text_exact, "page_units": {str(k): v for k, v in rs.page_units.items()}, "notes": list(rs.notes), "contract": CONTRACT_VERSION,
            "units": [{"unit_id": u.unit_id, "index": u.index, "text": u.text, "language": u.language, "language_probability": u.language_probability, "confidence": u.confidence,
                       "extras": to_jsonable(u.extras), "tokens": [{"start": t.start, "end": t.end, "conf": t.confidence, "loc": to_jsonable(t.locator)} for t in u.tokens]} for u in rs.units]}


def _locator(x):
    if x is None:
        return None
    x = dict(x)
    x["kind"] = LocatorKind(x["kind"])
    return Locator(**x)


def _extras(extras: dict) -> dict:
    """JSON turns enum values into strings; the pipeline reads a few extras as enums (a history row's status), so those are restored."""
    out = dict(extras)
    if out.get("row_status") is not None:
        out["row_status"] = Status(out["row_status"])
    return out


def load_source(d: dict) -> RecognizedSource:
    units = [TextUnit(u["unit_id"], u["index"], u["text"], [Token(t["start"], t["end"], _locator(t["loc"]), t["conf"]) for t in u["tokens"]], u["confidence"], u["language"],
                      u["language_probability"], _extras(u["extras"])) for u in d["units"]]
    return RecognizedSource(d["source_id"], d["modality"], d["path"], d["sha256"], d["engine"], d["engine_version"], units, d["text_exact"],
                            {int(k): v for k, v in d["page_units"].items()}, d["notes"])


def rebind(d: dict, new_source_id: str) -> dict:
    """The same artefact under another source id (every occurrence of the old id, which is a unique opaque token, is replaced)."""
    old = d["source_id"]
    return json.loads(json.dumps(d).replace(json.dumps(old)[1:-1], json.dumps(new_source_id)[1:-1]))


def config_hash(d: dict) -> str:
    ident = {"engine": d["engine"], "engine_version": d["engine_version"], "contract": d.get("contract"), "modality": d["modality"]}
    return hashlib.sha256(json.dumps(ident, sort_keys=True).encode("utf-8")).hexdigest()

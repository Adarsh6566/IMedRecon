"""Behavioural probe run against an INSTALLED imedrecon (and against the source tree for comparison); prints one JSON object. Standard library only.

Imports every module of the package, loads the packaged lexicon, hashes the seeded pilot dataset, and hashes the extraction of fixed sentences, so that the installed wheel can be compared
with the source tree byte for byte in behaviour, not just by file listing."""
import hashlib
import importlib
import json
import pkgutil
import sys

import imedrecon


def main():
    mods = sorted(m.name for m in pkgutil.walk_packages(imedrecon.__path__, "imedrecon.") if not m.name.endswith("__main__"))
    for m in mods:
        importlib.import_module(m)
    from imedrecon.ingest.adapters.static import text_unit_with_geometry
    from imedrecon.ingest.druglex import DrugLex
    from imedrecon.ingest.parse import ExtractionConfig, extract_statements
    from imedrecon.pilot.generate import dataset_hash, generate_pilot
    from imedrecon.schema import to_jsonable
    lex = DrugLex.load()
    cfg = ExtractionConfig(known_name=lex.knows)
    sentences = ["Take half a tablet of metformin 500 mg twice daily", "Tab Amlodipine 5mg + Telmisartan 40mg OD", "Stopped metformin two weeks ago",
                 "Rx metformin 500mg twice daily for 3/12", "metformin 500 BD and amlodipine 5 OD", "Tab Metformin 500mg 1-0-1 after breakfast and dinner"]
    stmts = [[{"text": s.text, "excluded": s.excluded_reason, "flags": s.flags, "fields": {k: [v.raw, v.start, v.end, repr(v.value)] for k, v in s.fields.items()},
               "unresolved": [[u.field, u.reason, u.raw, u.start, u.end] for u in s.unresolved]} for s in extract_statements(text_unit_with_geometry("P", 0, t, "document"), cfg)] for t in sentences]
    out = {"modules": len(mods), "lexicon_knows_metformin": lex.knows("metformin"), "schema": imedrecon.SCHEMA_VERSION, "pilot_hash": dataset_hash(generate_pilot(0, 6)),
           "parse_hash": hashlib.sha256(json.dumps(to_jsonable(stmts), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest(),
           "location": imedrecon.__file__ if "--show-location" in sys.argv else "omitted"}
    print(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    main()

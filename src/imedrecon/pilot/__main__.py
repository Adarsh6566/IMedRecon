"""python -m imedrecon.pilot [--seed 0] [--patients 20] [--out DIR]  (default: print the summary and the dataset hash only)."""
import argparse
import json

from ..schema import validate_dataset
from .generate import dataset_hash, generate_pilot, summary, write_outputs


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m imedrecon.pilot")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--patients", type=int, default=20)
    ap.add_argument("--out", default=None, help="directory for pilot_dataset.json and manifest.json")
    a = ap.parse_args(argv)
    ds = generate_pilot(a.seed, a.patients)
    problems = validate_dataset(ds)
    print(json.dumps({"sha256": dataset_hash(ds), "validation_problems": problems, "summary": summary(ds)}, indent=2, sort_keys=True))
    if a.out:
        write_outputs(ds, a.out)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())

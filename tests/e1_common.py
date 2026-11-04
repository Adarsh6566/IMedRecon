"""Shared helpers for the E1 tests (stdlib unittest). Run from the repository root: python -m unittest discover -s tests -v"""
import functools
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from imedrecon.pilot.generate import generate_pilot  # noqa: E402


@functools.lru_cache(maxsize=None)
def dataset(seed=0, n=20):
    return generate_pilot(seed, n)


def all_mentions(ds):
    return [m for p in ds.patients for m in p.mentions]


def all_events(ds):
    return [e for p in ds.patients for e in p.events]


def all_pairs(ds):
    return [q for p in ds.patients for q in p.pairs]

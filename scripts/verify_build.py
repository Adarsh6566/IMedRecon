"""Reproducible build check, standard library only: build the wheel from a clean `git clone` of HEAD, install it into a fresh virtual environment, prove the package data is inside it,
and run the committed test suite from the clean clone. Exits non-zero on any failure.

    python scripts/verify_build.py [--isolated] [--skip-tests]

By default the wheel is built with the already-installed setuptools (--no-build-isolation) and installed with --no-index, so nothing is downloaded. --isolated lets pip fetch the build backend (CI).
Test-only dependencies (requirements/ci.txt) are not installed by this script; tests that need them are reported by the test run itself.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def run(cmd, **kw):
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--isolated", action="store_true")
    ap.add_argument("--skip-tests", action="store_true")
    n = ap.parse_args()
    work = tempfile.mkdtemp(prefix="imedrecon-verify-")
    try:
        clone = os.path.join(work, "clone")
        run(["git", "clone", "--quiet", ROOT, clone])
        dist = os.path.join(work, "dist")
        wheel_cmd = [sys.executable, "-m", "pip", "wheel", clone, "--no-deps", "-w", dist, "--quiet"] + ([] if n.isolated else ["--no-build-isolation"])
        run(wheel_cmd)
        wheel = [os.path.join(dist, f) for f in os.listdir(dist) if f.endswith(".whl")][0]
        venv = os.path.join(work, "venv")
        run([sys.executable, "-m", "venv", venv])
        py = os.path.join(venv, "Scripts" if os.name == "nt" else "bin", "python")
        run([py, "-m", "pip", "install", "--quiet", "--no-index", "--no-deps", wheel])
        probe = ("import imedrecon, imedrecon.ingest.druglex as d, importlib.resources as r;"
                 "lex = d.DrugLex.load();"
                 "assert lex.knows('metformin');"
                 "print('installed', imedrecon.__file__, 'schema', imedrecon.SCHEMA_VERSION)")
        run([py, "-c", probe], cwd=work)                 # run outside the clone so the installed copy is the one imported
        if not n.skip_tests:
            env = dict(os.environ)
            env.pop("PYTHONPATH", None)
            run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=clone, env=env)
        print("verify_build: OK")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()

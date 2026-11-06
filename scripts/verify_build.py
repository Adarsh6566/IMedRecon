"""Reproducible build check, standard library only. Exits non-zero on any failure.

    python scripts/verify_build.py [--isolated] [--skip-tests] [--wheelhouse DIR]

What it does, in a throw-away directory:
  1. `git clone` of HEAD (so uncommitted files cannot leak in);
  2. builds the wheel from the clone;
  3. creates a FRESH virtual environment (no system site-packages) and installs the declared test requirements, `requirements/ci.txt`, into it, then the wheel (`--no-deps`);
  4. checks the environment holds exactly what was declared: the pinned versions are the installed ones, `pip check` is clean, nothing else is installed;
  5. checks the wheel contains every tracked file of `src/imedrecon` (package data included, e.g. the lexicon and the app page);
  6. runs `scripts/installed_probe.py` with the venv interpreter in isolated mode from outside the clone (so the INSTALLED package is imported) and with the source tree, and requires identical
     behaviour (module import, lexicon, seeded pilot dataset hash, extraction hash);
  7. runs the committed test suite with the venv interpreter from the clone (the tests import the source tree; step 6 is what covers the installed wheel).

Downloads: step 3 installs the declared requirements from the configured package index (or from `--wheelhouse DIR` with --no-index for an offline run). By default the wheel is built with the
installed setuptools (`--no-build-isolation`); `--isolated` lets pip fetch the build backend, as CI does.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BASELINE_ENV = {"pip", "setuptools"}            # present in every fresh venv of Python 3.11; anything else must be declared


def run(cmd, capture=False, **kw):
    print("+", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, check=True, text=True, capture_output=capture, **kw)
    return r.stdout if capture else None


def pinned(requirements_file):
    pins = {}
    with open(requirements_file, encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            m = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)", line)
            if not m:
                raise SystemExit("requirements/ci.txt must pin exact versions: %r" % line)
            pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    return pins


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--isolated", action="store_true")
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--wheelhouse")
    n = ap.parse_args()
    work = tempfile.mkdtemp(prefix="imedrecon-verify-")
    try:
        clone = os.path.join(work, "clone")
        run(["git", "clone", "--quiet", ROOT, clone])
        dist = os.path.join(work, "dist")
        run([sys.executable, "-m", "pip", "wheel", clone, "--no-deps", "-w", dist, "--quiet"] + ([] if n.isolated else ["--no-build-isolation"]))
        wheel = [os.path.join(dist, f) for f in os.listdir(dist) if f.endswith(".whl")][0]

        venv = os.path.join(work, "venv")
        run([sys.executable, "-m", "venv", venv])
        py = os.path.join(venv, "Scripts" if os.name == "nt" else "bin", "python")
        index = ["--no-index", "--find-links", n.wheelhouse] if n.wheelhouse else []
        run([py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", os.path.join(clone, "requirements", "ci.txt")] + index)
        run([py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-index", "--no-deps", wheel])

        # 4. the environment is exactly what was declared
        listing = {d["name"].lower().replace("_", "-"): d["version"] for d in json.loads(run([py, "-m", "pip", "list", "--format=json", "--disable-pip-version-check"], capture=True))}
        pins = pinned(os.path.join(clone, "requirements", "ci.txt"))
        for name, version in pins.items():
            if listing.get(name) != version:
                raise SystemExit("environment check failed: %s is %s, declared %s" % (name, listing.get(name), version))
        extra = set(listing) - set(pins) - BASELINE_ENV - {"imedrecon"}
        if extra:
            raise SystemExit("environment check failed: undeclared packages installed: %s" % sorted(extra))
        if "imedrecon" not in listing:
            raise SystemExit("environment check failed: the wheel is not installed")
        run([py, "-m", "pip", "check", "--disable-pip-version-check"])
        print("environment: %s" % json.dumps({k: listing[k] for k in sorted(listing)}))

        # 5. the wheel carries every tracked file of the package
        tracked = run(["git", "-C", clone, "ls-files", "src/imedrecon"], capture=True).split()
        wanted = {t[len("src/"):] for t in tracked if not t.endswith(".md")}
        with zipfile.ZipFile(wheel) as z:
            have = set(z.namelist())
        missing = sorted(wanted - have)
        if missing:
            raise SystemExit("wheel is missing tracked package files: %s" % missing[:10])
        print("wheel: %d tracked package files present (including package data)" % len(wanted))

        # 6. installed package versus source tree: identical behaviour
        probe = os.path.join(clone, "scripts", "installed_probe.py")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        installed = json.loads(run([py, "-I", probe, "--show-location"], capture=True, cwd=work, env=env))
        if os.path.normcase(os.path.abspath(clone)) in os.path.normcase(installed["location"]) or "site-packages" not in installed["location"]:
            raise SystemExit("the probe did not import the installed package: %s" % installed["location"])
        source = json.loads(run([sys.executable, probe], capture=True, cwd=work, env=dict(env, PYTHONPATH=os.path.join(clone, "src"))))
        installed.pop("location")
        source.pop("location")
        if installed != source or not installed["lexicon_knows_metformin"]:
            raise SystemExit("installed package differs from the source tree:\n%s\n%s" % (installed, source))
        print("installed package behaves like the source tree: %s" % json.dumps(installed, sort_keys=True))

        # 7. tests, in the fresh environment
        if not n.skip_tests:
            run([py, "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=clone, env=env)
        print("verify_build: OK")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()

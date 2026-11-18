"""Check the hash-pinned lock files against the human-maintained requirement pins and against each other.

  python scripts/check_locks.py

Fails (exit 1) when
  * a package pinned in requirements/*.txt is missing from, or has another version in, the lock built from it;
  * a requirement in a lock has no --hash line (pip --require-hashes would refuse it, or worse, an unhashed line would slip in);
  * the speech lock (installed on top of the worker lock) pins a package at another version than the worker lock.
Standard library only; it never installs anything and needs no network.
"""
import re
import sys
from pathlib import Path

REQ = Path(__file__).resolve().parent.parent / "requirements"
LOCKS = {"web": ["web.txt", "prod.txt"], "worker": ["web.txt", "ci.txt"], "asr": ["asr.txt"]}
LINE = re.compile(r"^([A-Za-z0-9_.\-]+)==([^\s\\;]+)")


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(path):
    out = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        m = LINE.match(raw.strip())
        if m:
            out[norm(m.group(1))] = m.group(2)
    return out


def lock(path):
    """name -> (version, number of hashes)"""
    out, cur = {}, None
    for raw in path.read_text(encoding="utf-8").splitlines():
        m = LINE.match(raw)
        if m:
            cur = norm(m.group(1))
            out[cur] = [m.group(2), 0]
        elif cur and "--hash=sha256:" in raw:
            out[cur][1] += 1
    return out


def main():
    problems, locks = [], {}
    for name, sources in LOCKS.items():
        lk = lock(REQ / "lock" / ("%s.lock" % name))
        locks[name] = lk
        want = {}
        for s in sources:
            want.update(pins(REQ / s))
        for pkg, ver in want.items():
            if pkg not in lk:
                problems.append("%s.lock lacks %s==%s from %s" % (name, pkg, ver, "/".join(sources)))
            elif lk[pkg][0] != ver:
                problems.append("%s.lock has %s==%s but the requirement pin is %s" % (name, pkg, lk[pkg][0], ver))
        for pkg, (ver, n) in lk.items():
            if n == 0:
                problems.append("%s.lock: %s==%s has no hash" % (name, pkg, ver))
    for pkg, (ver, _) in locks["asr"].items():
        other = locks["worker"].get(pkg)
        if other and other[0] != ver:
            problems.append("asr.lock pins %s==%s but the worker lock (installed first) has %s" % (pkg, ver, other[0]))
    for p in problems:
        print("PROBLEM:", p)
    print("locks consistent" if not problems else "%d problem(s)" % len(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

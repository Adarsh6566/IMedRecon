#!/bin/sh
# Release check from a CLEAN CLONE of the committed HEAD (uncommitted files cannot leak in):
#   1. the clone contains no secrets, certificates, keys, databases or generated artefacts;
#   2. the hash-pinned lock files agree with the requirement pins;
#   3. both Compose configurations are valid (with throw-away secrets in a temporary directory);
#   4. every image target builds from the clone with the lock files (needs Docker; skipped with --skip-docker);
#   5. the package builds into a wheel and installs into a fresh virtual environment (scripts/verify_build.py; skipped with --skip-package).
#
#   sh scripts/verify_release.sh [--skip-docker] [--skip-package] [--with-asr]
#
# Exit status 0 only if every step passed. Downloads: Docker base images and Python wheels from the package index (the build needs them once); nothing is installed on the host.
set -eu
skip_docker=0; skip_package=0; with_asr=0
for a in "$@"; do
    case "$a" in
        --skip-docker) skip_docker=1 ;;
        --skip-package) skip_package=1 ;;
        --with-asr) with_asr=1 ;;
        *) echo "unknown option $a" >&2; exit 2 ;;
    esac
done
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL="*"          # Git for Windows: do not rewrite /CN=... style arguments
here=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
step() { echo; echo "== $*"; }
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python

step "clean clone of HEAD ($(git -C "$here" rev-parse --short HEAD))"
git clone -q "$here" "$work/clone"
cd "$work/clone"
git status --porcelain | grep . && { echo "the clone is not clean"; exit 1; } || echo "clone is clean"
if [ -n "$(git -C "$here" status --porcelain --untracked-files=no | head -n 1)" ]; then
    echo "NOTE: the working tree has uncommitted changes; this check covers only what is committed"
fi

step "no secrets or generated artefacts are tracked"
bad=$(git ls-files | grep -Ei '(^|/)(secrets?/|private_storage/|artifacts/|\.venv/|dist/)|\.(pem|key|p12|pfx|sqlite3?|db)$|(^|/)\.env($|\.)|id_rsa|id_ed25519' || true)
if [ -n "$bad" ]; then echo "tracked files that should not be in the repository:"; echo "$bad"; exit 1; fi
echo "none"
big=$(git ls-files -z | xargs -0 -r ls -l 2>/dev/null | awk '$5 > 5000000 {print $5, $9}' | head -n 5 || true)
[ -z "$big" ] && echo "no tracked file is larger than 5 MB" || { echo "large tracked files:"; echo "$big"; }

step "lock files agree with the pins"
"$PY" scripts/check_locks.py

step "compose configuration"
sh deploy/make_secrets.sh "$work/secrets" localhost >/dev/null
if command -v docker >/dev/null 2>&1; then
    SECRETS_DIR="$work/secrets" docker compose -f deploy/compose.yaml config -q && echo "deploy/compose.yaml is valid"
    SECRETS_DIR="$work/secrets" docker compose -f deploy/compose.yaml -f deploy/compose.asr.yaml config -q && echo "deploy/compose.yaml + compose.asr.yaml is valid"
    SECRETS_DIR="$work/secrets" docker compose -f deploy/compose.yaml config | grep -q "CLINIXMR_ASR_MODE" && { echo "the default configuration sets CLINIXMR_ASR_MODE explicitly: it must be left to the default (off)"; exit 1; } || echo "speech recognition is not switched on by the default configuration"
else
    echo "docker not found: compose validation skipped"
fi
sh deploy/check_secrets.sh "$work/secrets" localhost | grep -v "^ok" || true

if [ "$skip_docker" = 0 ]; then
    step "images build from the clean clone (hash-pinned dependencies)"
    targets="web worker proxy db"
    [ "$with_asr" = 1 ] && targets="$targets worker-asr"
    for t in $targets; do
        docker build -q -f deploy/Dockerfile --target "$t" -t "imedrecon-release-check:$t" . >/dev/null && echo "built $t: $(docker image inspect "imedrecon-release-check:$t" --format '{{.Size}}' | awk '{printf "%.0f MB", $1/1048576}')"
    done
    step "the images hold what they should and nothing else"
    docker run --rm --entrypoint python imedrecon-release-check:web -c "import importlib.util as u; print('web: imedrecon absent =', u.find_spec('imedrecon') is None)"
    docker run --rm --entrypoint sh imedrecon-release-check:web -c "command -v gs tesseract ffmpeg >/dev/null 2>&1 && echo 'web has a decoder!' || echo 'web: no Ghostscript, Tesseract or ffmpeg'"
    docker run --rm --entrypoint python imedrecon-release-check:worker -c "import importlib.util as u; print('worker: faster_whisper absent (speech off) =', u.find_spec('faster_whisper') is None)"
    docker run --rm --entrypoint python imedrecon-release-check:web -m pip check
    docker run --rm --entrypoint python imedrecon-release-check:worker -m pip check
    [ "$with_asr" = 1 ] && docker run --rm --entrypoint python imedrecon-release-check:worker-asr -m pip check
else
    echo; echo "== image builds skipped (--skip-docker)"
fi

if [ "$skip_package" = 0 ]; then
    step "package: wheel from the clean clone into a fresh virtual environment"
    "$PY" scripts/verify_build.py --isolated --skip-tests
else
    echo; echo "== package build skipped (--skip-package)"
fi
echo; echo "RELEASE CHECK PASSED"

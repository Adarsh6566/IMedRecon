#!/bin/sh
# Wait until the named compose services (default: db web worker proxy) report healthy. Run from the repository root.
set -eu
compose="docker compose -f deploy/compose.yaml${COMPOSE_OVERRIDE:+ -f $COMPOSE_OVERRIDE}"        # COMPOSE_OVERRIDE=deploy/compose.asr.yaml adds the experimental speech override
services="${*:-db web worker proxy}"
deadline=$(( $(date +%s) + ${WAIT_SECONDS:-300} ))
for s in $services; do
    while :; do
        cid=$($compose ps -q "$s" 2>/dev/null | head -n1)
        st=""
        if [ -n "$cid" ]; then
            st=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid")
        fi
        case "$st" in healthy|running) break ;; esac
        if [ "$(date +%s)" -gt "$deadline" ]; then
            echo "timed out waiting for $s (state: ${st:-none})" >&2
            $compose logs --no-color --tail 60 "$s" >&2 || true
            exit 1
        fi
        sleep 3
    done
done

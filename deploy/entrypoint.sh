#!/bin/sh
# Container entrypoint (web, worker, migrate). Copies the mounted secrets into a private tmpfs with mode 0400 owned by the application user, because the settings refuse a secret file
# that other users can read (compose mounts file secrets world-readable). The tmpfs is mounted by compose; nothing is written to the image or a volume.
set -eu
if [ -d /run/secrets ]; then
    for f in /run/secrets/*; do
        [ -f "$f" ] || continue
        install -m 0400 "$f" "/run/appsecrets/$(basename "$f")"
    done
fi
exec "$@"

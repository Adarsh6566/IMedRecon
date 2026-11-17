#!/bin/sh
# Back up a running stack: a consistent PostgreSQL dump (custom format), the uploaded-file store, and a manifest with checksums and the integrity report, all encrypted.
#
#   BACKUP_PASSPHRASE_FILE=deploy/secrets/backup_passphrase deploy/backup.sh /path/to/backups
#
# Output: <dir>/<UTC timestamp>/{db.dump.gpg, files.tar.gpg, manifest.json}. Without BACKUP_PASSPHRASE_FILE the script refuses to run unless BACKUP_ALLOW_PLAINTEXT=1 (tests only).
# The backup contains patient-related data: store it away from the host, with its own access control, and test a restore regularly (deploy/restore.sh, deploy/smoke_test.py does it).
set -eu
out="${1:?usage: backup.sh OUTPUT_DIR}"
compose="docker compose -f deploy/compose.yaml${COMPOSE_OVERRIDE:+ -f $COMPOSE_OVERRIDE}"        # COMPOSE_OVERRIDE=deploy/compose.asr.yaml adds the experimental speech override
pass="${BACKUP_PASSPHRASE_FILE:-}"
if [ -z "$pass" ] && [ "${BACKUP_ALLOW_PLAINTEXT:-0}" != "1" ]; then
    echo "set BACKUP_PASSPHRASE_FILE (backups must be encrypted)" >&2
    exit 2
fi
umask 077
ts=$(date -u +%Y%m%dT%H%M%SZ)
dest="$out/$ts"
mkdir -p "$dest"

protect() {                 # protect FILE: encrypt in place with AES-256 (gpg symmetric), or leave as is in plaintext test mode
    if [ -n "$pass" ]; then
        gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$pass" --symmetric --cipher-algo AES256 -o "$1.gpg" "$1"
        rm -f "$1"
    fi
}
suffix=""; [ -n "$pass" ] && suffix=".gpg"

# 1. integrity report of the live system (what a restore must reproduce)
$compose exec -T web python manage.py verify_integrity > "$dest/integrity.json"

# 2. database: consistent snapshot as the table-owner role, over the container's local socket
$compose exec -T db pg_dump -U clinixmr_owner -d imedrecon --format=custom --compress=6 > "$dest/db.dump"
# 3. uploaded files: read-only through the worker's read-only mount of the store
$compose exec -T worker tar -C /data -cf - objects > "$dest/files.tar"

db_sum=$(sha256sum "$dest/db.dump" | cut -d' ' -f1)
files_sum=$(sha256sum "$dest/files.tar" | cut -d' ' -f1)
protect "$dest/db.dump"
protect "$dest/files.tar"
python3 - "$dest" "$ts" "$db_sum" "$files_sum" "$suffix" <<'PY'
import json, sys
dest, ts, db_sum, files_sum, suffix = sys.argv[1:6]
report = json.load(open(dest + "/integrity.json"))
json.dump({"created_utc": ts, "db_dump": "db.dump" + suffix, "db_dump_sha256_plain": db_sum, "files": "files.tar" + suffix, "files_sha256_plain": files_sum,
           "integrity": report, "encrypted": bool(suffix)}, open(dest + "/manifest.json", "w"), indent=2, sort_keys=True)
PY
rm -f "$dest/integrity.json"
echo "$dest"

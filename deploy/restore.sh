#!/bin/sh
# Restore a backup made by backup.sh into an EMPTY database and an EMPTY file store, then verify it against the manifest.
#
#   docker compose -f deploy/compose.yaml down -v          # a restore target starts empty (this DESTROYS the current data)
#   BACKUP_PASSPHRASE_FILE=deploy/secrets/backup_passphrase deploy/restore.sh /path/to/backups/<timestamp>
#
# What it does: starts only the database (first start creates the roles), loads the dump as the table-owner role, unpacks the files into the storage volume, runs the migrate job (a
# no-op when the dump is current; it re-applies the role grants), starts everything, and compares `verify_integrity` with the integrity report stored in the manifest (audit chain
# valid, same audit head hash, same counts, every file hash matching). Exit status 0 only if they agree.
set -eu
src="${1:?usage: restore.sh BACKUP_DIR}"
compose="docker compose -f deploy/compose.yaml${COMPOSE_OVERRIDE:+ -f $COMPOSE_OVERRIDE}"        # COMPOSE_OVERRIDE=deploy/compose.asr.yaml adds the experimental speech override
pass="${BACKUP_PASSPHRASE_FILE:-}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
umask 077

plain() {                   # plain NAME: path of the readable version of a backup file
    if [ -n "$pass" ]; then
        gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$pass" --decrypt -o "$tmp/$1" "$src/$1.gpg"
        echo "$tmp/$1"
    else
        echo "$src/$1"
    fi
}

db_dump=$(plain db.dump)
files_tar=$(plain files.tar)
python3 - "$src/manifest.json" "$db_dump" "$files_tar" <<'PY'
import hashlib, json, sys
m = json.load(open(sys.argv[1]))
for key, path in (("db_dump_sha256_plain", sys.argv[2]), ("files_sha256_plain", sys.argv[3])):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != m[key]:
        sys.exit("backup file does not match its manifest checksum: " + key)
PY

$compose up -d db
sh deploy/wait_healthy.sh db
$compose exec -T db pg_restore -U clinixmr_owner -d imedrecon --exit-on-error --no-owner --role=clinixmr_owner < "$db_dump"
$compose run --rm --no-deps -T --entrypoint "" web sh -c 'tar -C /data -xf -' < "$files_tar"
$compose up -d --build
sh deploy/wait_healthy.sh db web worker proxy
$compose exec -T web python manage.py verify_integrity > "$tmp/after.json"
python3 - "$src/manifest.json" "$tmp/after.json" <<'PY'
import json, sys
before = json.load(open(sys.argv[1]))["integrity"]
after = json.load(open(sys.argv[2]))
if not after["ok"]:
    sys.exit("restored system fails its own integrity check: %r" % after["problems"])
for key in ("audit_events", "audit_head", "documents", "artifacts", "runs", "findings", "decisions"):
    if before.get(key) != after.get(key):                                  # "decisions" is absent from backups made before human review existed (None) and then 0 in the restore: both mean none
        if not (key == "decisions" and before.get(key) is None and after.get(key) == 0):
            sys.exit("restore mismatch on %s: %r != %r" % (key, before.get(key), after.get(key)))
print("restore verified: %d audit events, %d documents, %d runs, %d findings, %d decisions" % (after["audit_events"], after["documents"], after["runs"], after["findings"], after.get("decisions", 0)))
PY

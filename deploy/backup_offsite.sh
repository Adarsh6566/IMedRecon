#!/bin/sh
# Take an encrypted backup (deploy/backup.sh) and copy it OFF this host, then confirm that the copy is byte-identical.
#
#   BACKUP_PASSPHRASE_FILE=deploy/secrets/backup_passphrase \
#   OFFSITE_TARGET=backup@storage.example.org:/srv/imedrecon \
#   OFFSITE_SSH_KEY=/root/.ssh/imedrecon_backup \
#   deploy/backup_offsite.sh /srv/imedrecon-backups
#
# OFFSITE_TARGET is `user@host:/path` (rsync over ssh; the key in OFFSITE_SSH_KEY, host key checked against known_hosts) or a plain directory path (a mounted remote volume, or a
# directory used by the tests). Only the ENCRYPTED files (db.dump.gpg, files.tar.gpg, manifest.json) are ever copied: the script refuses to run without BACKUP_PASSPHRASE_FILE, and refuses to copy
# a backup directory that contains a plaintext dump. The passphrase itself is NOT copied: keep it in a password manager / a different system than the backups, or the copies cannot be restored.
# After the copy, SHA-256 of every copied file is compared with the local one; only then is the marker file (default <backup dir>/.offsite_ok) touched, which deploy/monitor.py reads.
# Local backups older than BACKUP_KEEP_DAYS (default 14) are pruned afterwards (deploy/backup_prune.sh); the off-host retention is the destination's own policy.
set -eu
out="${1:?usage: backup_offsite.sh BACKUP_DIR}"
: "${BACKUP_PASSPHRASE_FILE:?BACKUP_PASSPHRASE_FILE is required: off-host copies are always encrypted}"
: "${OFFSITE_TARGET:?OFFSITE_TARGET is required (user@host:/path or a directory)}"
marker="${OFFSITE_MARKER:-$out/.offsite_ok}"

# the backup's own exit status must not be lost in a pipe: a failed backup must never be mistaken for a finished one
log=$(mktemp)
if ! sh deploy/backup.sh "$out" > "$log"; then
    cat "$log" >&2; rm -f "$log"
    echo "the backup failed: nothing was copied off-host" >&2
    exit 5
fi
dest=$(tail -n 1 "$log"); rm -f "$log"
[ -d "$dest" ] || { echo "the backup did not report a backup directory" >&2; exit 5; }
ts=$(basename "$dest")
for f in "$dest"/*; do
    case "$f" in
        *.gpg|*/manifest.json) ;;
        *) echo "refusing to copy: $f is not an encrypted backup file" >&2; exit 3 ;;
    esac
done
[ -f "$dest/db.dump.gpg" ] && [ -f "$dest/files.tar.gpg" ] && [ -f "$dest/manifest.json" ] || { echo "the backup in $dest is incomplete" >&2; exit 3; }

case "$OFFSITE_TARGET" in
    *:*)        # remote: rsync over ssh
        ssh_cmd="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes${OFFSITE_SSH_KEY:+ -i $OFFSITE_SSH_KEY}"
        rsync -a --chmod=F600,D700 -e "$ssh_cmd" "$dest" "$OFFSITE_TARGET/"
        remote_sums=$($ssh_cmd "${OFFSITE_TARGET%%:*}" "cd '${OFFSITE_TARGET#*:}/$ts' && sha256sum db.dump.gpg files.tar.gpg manifest.json")
        ;;
    *)          # a directory
        mkdir -p "$OFFSITE_TARGET"
        cp -R "$dest" "$OFFSITE_TARGET/"
        chmod -R go-rwx "$OFFSITE_TARGET/$ts"
        remote_sums=$(cd "$OFFSITE_TARGET/$ts" && sha256sum db.dump.gpg files.tar.gpg manifest.json)
        ;;
esac
local_sums=$(cd "$dest" && sha256sum db.dump.gpg files.tar.gpg manifest.json)
if [ "$remote_sums" != "$local_sums" ]; then
    echo "the off-host copy differs from the local backup: NOT confirmed" >&2
    exit 4
fi
touch "$marker"
echo "off-host copy of $ts confirmed ($OFFSITE_TARGET)"
sh deploy/backup_prune.sh "$out" "${BACKUP_KEEP_DAYS:-14}"

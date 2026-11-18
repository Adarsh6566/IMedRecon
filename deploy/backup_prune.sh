#!/bin/sh
# Remove LOCAL backup directories older than N days (default 14), always keeping the newest two so a failed run can never delete the last good backup.
#   deploy/backup_prune.sh /srv/imedrecon-backups [DAYS]
set -eu
dir="${1:?usage: backup_prune.sh BACKUP_DIR [DAYS]}"
days="${2:-14}"
keep_newest=2
n=0
for d in $(ls -1d "$dir"/[0-9]*T*Z 2>/dev/null | sort -r); do
    n=$((n + 1))
    [ "$n" -le "$keep_newest" ] && continue
    if [ -n "$(find "$d" -maxdepth 0 -mtime +"$days" 2>/dev/null)" ]; then
        rm -rf "$d"
        echo "pruned $d"
    fi
done

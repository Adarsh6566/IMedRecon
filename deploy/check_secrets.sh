#!/bin/sh
# Check the secret files of a deployment before (and after) it starts. Exit status 0 only when nothing is wrong.
#
#   sh deploy/check_secrets.sh [SECRETS_DIR] [HOST_NAME]
#
# Checks: every required file exists and is not empty; the directory is closed to other host users (mode 0700; the files inside are readable by the container user through the bind mount,
# which is why the DIRECTORY is the protection); nothing in it is group- or world-writable; nothing in it is tracked or staged by git; the proxy certificate matches its key, is
# valid for HOST_NAME and has not expired (a warning under 21 days); the database server certificate verifies against the database CA. Nothing is printed that is a secret value.
set -u
dir="${1:-deploy/secrets}"
host="${2:-}"
bad=0
fail() { echo "FAIL  $1"; bad=1; }
ok() { echo "ok    $1"; }
warn() { echo "WARN  $1"; }

[ -d "$dir" ] || { fail "$dir does not exist (sh deploy/make_secrets.sh $dir <host>)"; exit 1; }
for f in django_secret_key field_keys db_admin_password db_owner_password db_web_password db_worker_password backup_passphrase db_ca.crt db_server.crt db_server.key proxy.crt proxy.key; do
    [ -s "$dir/$f" ] || fail "$f is missing or empty"
done

mode=$(stat -c %a "$dir" 2>/dev/null || stat -f %Lp "$dir" 2>/dev/null || echo unknown)
case "$mode" in
    700) ok "directory mode is 700 (closed to other users on this host)" ;;
    unknown) warn "could not read the directory mode (not a POSIX file system?)" ;;
    *) fail "directory mode is $mode: run chmod 700 $dir" ;;
esac
loose=$(find "$dir" -type f \( -perm -020 -o -perm -002 \) 2>/dev/null | head -n 3)
[ -z "$loose" ] && ok "no file is group- or world-writable" || fail "writable by group/world: $loose"

if command -v git >/dev/null 2>&1 && git rev-parse --git-dir >/dev/null 2>&1; then
    tracked=$(git ls-files -- "$dir" | head -n 3)
    [ -z "$tracked" ] && ok "git tracks nothing in $dir" || fail "git tracks secret files: $tracked"
    git check-ignore -q "$dir/django_secret_key" 2>/dev/null && ok "$dir is git-ignored" || warn "$dir is not git-ignored in this checkout"
fi

if command -v openssl >/dev/null 2>&1; then
    a=$(openssl x509 -in "$dir/proxy.crt" -noout -pubkey 2>/dev/null | openssl sha256 2>/dev/null)
    b=$(openssl pkey -in "$dir/proxy.key" -pubout 2>/dev/null | openssl sha256 2>/dev/null)
    [ -n "$a" ] && [ "$a" = "$b" ] && ok "proxy certificate matches its private key" || fail "proxy certificate and key do not match"
    if openssl x509 -in "$dir/proxy.crt" -noout -checkend 0 >/dev/null 2>&1; then
        if openssl x509 -in "$dir/proxy.crt" -noout -checkend 1814400 >/dev/null 2>&1; then ok "proxy certificate valid for more than 21 days"; else warn "proxy certificate expires within 21 days"; fi
    else
        fail "proxy certificate has expired"
    fi
    if [ -n "$host" ]; then
        openssl x509 -in "$dir/proxy.crt" -noout -checkhost "$host" 2>/dev/null | grep -q "does match" && ok "proxy certificate is valid for $host" || fail "proxy certificate is not valid for $host"
    fi
    openssl verify -CAfile "$dir/db_ca.crt" -verify_hostname db "$dir/db_server.crt" >/dev/null 2>&1 && ok "database certificate verifies against the database CA for the name db" || fail "database certificate does not verify"
else
    warn "openssl not found: certificate checks skipped"
fi
exit "$bad"

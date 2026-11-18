#!/bin/sh
# Create the secret files the compose stack reads (deploy/secrets by default). Needs openssl.
#
#   deploy/make_secrets.sh [DIR] [HOSTNAME]
#
# For a REAL deployment replace proxy.crt / proxy.key with a certificate issued for your host name (the generated one is self-signed and meant for tests), and consider
# producing the other files from your secret manager instead of this script. The files are made world-READABLE on purpose so that the container user (uid 10001) can read
# them through the bind mount; the directory itself is created mode 0700 and owned by the deploying user (docker bind-mounts the single files, so the container user needs no access to the directory) and never commit it (it is git-ignored).
set -eu
dir="${1:-deploy/secrets}"
host="${2:-localhost}"
if [ -e "$dir/django_secret_key" ]; then
    echo "refusing to overwrite existing secrets in $dir" >&2
    exit 1
fi
mkdir -p "$dir"
chmod 0700 "$dir"          # the directory is the protection: closed to other users of this host (deploy/check_secrets.sh verifies it)
rand() { openssl rand -base64 96 | tr -dc 'A-Za-z0-9' | cut -c1-"$1"; }
put() { printf '%s' "$2" > "$dir/$1"; chmod 0444 "$dir/$1"; }

put django_secret_key "$(rand 64)"
put field_keys "$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n')"
put db_admin_password "$(rand 40)"
put db_owner_password "$(rand 40)"
put db_web_password "$(rand 40)"
put db_worker_password "$(rand 40)"
put backup_passphrase "$(rand 48)"

# database TLS: a private CA and a server certificate for the host name "db" (clients verify the name: sslmode=verify-full)
openssl ecparam -name prime256v1 -genkey -noout -out "$dir/db_ca.key" 2>/dev/null
openssl req -x509 -new -key "$dir/db_ca.key" -sha256 -days 3650 -subj "/CN=imedrecon-db-ca" -out "$dir/db_ca.crt"
openssl ecparam -name prime256v1 -genkey -noout -out "$dir/db_server.key" 2>/dev/null
openssl req -new -key "$dir/db_server.key" -subj "/CN=db" -out "$dir/db_server.csr"
printf 'subjectAltName=DNS:db\nbasicConstraints=CA:FALSE\nkeyUsage=digitalSignature\nextendedKeyUsage=serverAuth\n' > "$dir/db_server.ext"
openssl x509 -req -in "$dir/db_server.csr" -CA "$dir/db_ca.crt" -CAkey "$dir/db_ca.key" -CAcreateserial -days 825 -sha256 -extfile "$dir/db_server.ext" -out "$dir/db_server.crt" 2>/dev/null
rm -f "$dir/db_server.csr" "$dir/db_server.ext" "$dir/db_ca.srl" "$dir/db_ca.key"          # the CA key is not kept: rotate by running this script again

# proxy TLS: self-signed, valid 30 days (test use)
openssl ecparam -name prime256v1 -genkey -noout -out "$dir/proxy.key" 2>/dev/null
openssl req -x509 -new -key "$dir/proxy.key" -sha256 -days 30 -subj "/CN=$host" -addext "subjectAltName=DNS:$host,DNS:localhost" -out "$dir/proxy.crt"
chmod 0444 "$dir"/*.crt "$dir"/*.key
echo "secrets written to $dir (host $host)"

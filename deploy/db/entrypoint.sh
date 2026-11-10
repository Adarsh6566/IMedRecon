#!/bin/sh
# Database container entrypoint: put the TLS key where PostgreSQL accepts it (owned by postgres, mode 0600), then start the official entrypoint with TLS required.
set -eu
mkdir -p /var/lib/postgresql/tls
install -m 0600 -o postgres -g postgres /run/secrets/db_tls_key /var/lib/postgresql/tls/server.key
install -m 0644 -o postgres -g postgres /run/secrets/db_tls_crt /var/lib/postgresql/tls/server.crt
exec docker-entrypoint.sh postgres \
    -c ssl=on -c ssl_cert_file=/var/lib/postgresql/tls/server.crt -c ssl_key_file=/var/lib/postgresql/tls/server.key -c ssl_min_protocol_version=TLSv1.2 \
    -c password_encryption=scram-sha-256 -c hba_file=/etc/postgresql/pg_hba.conf -c listen_addresses='*' \
    -c log_connections=on -c log_disconnections=on

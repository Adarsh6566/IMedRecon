#!/bin/sh
# Runs once, when the database cluster is first created (the official image executes /docker-entrypoint-initdb.d on an empty data directory), as the bootstrap superuser.
# Three application roles, none of them a superuser:
#   clinixmr_owner   owns the database and every table; used ONLY by the one-shot migrate job (and backups); never by web or worker
#   clinixmr_web     the web server (privileges are granted by `manage.py apply_db_grants` after each migration)
#   clinixmr_worker  the worker (same)
set -eu
owner_pw=$(cat /run/secrets/db_owner_password)
web_pw=$(cat /run/secrets/db_web_password)
worker_pw=$(cat /run/secrets/db_worker_password)
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v owner_pw="$owner_pw" -v web_pw="$web_pw" -v worker_pw="$worker_pw" -v db="$POSTGRES_DB" <<'SQL'
CREATE ROLE clinixmr_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'owner_pw';
CREATE ROLE clinixmr_web LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD :'web_pw';
CREATE ROLE clinixmr_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD :'worker_pw';
ALTER DATABASE :"db" OWNER TO clinixmr_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO clinixmr_owner, clinixmr_web, clinixmr_worker;
ALTER SCHEMA public OWNER TO clinixmr_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO clinixmr_web, clinixmr_worker;
SQL

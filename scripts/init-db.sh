#!/bin/sh
set -eu
export BACKEND_PASSWORD="$(cat /run/secrets/backend)"
export MONITORING_PASSWORD="$(cat /run/secrets/monitoring)"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv backend_password BACKEND_PASSWORD
\getenv monitoring_password MONITORING_PASSWORD
CREATE EXTENSION IF NOT EXISTS timescaledb;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE ROLE backend LOGIN PASSWORD :'backend_password';
CREATE ROLE monitoring LOGIN PASSWORD :'monitoring_password';
CREATE SCHEMA backend AUTHORIZATION backend;
CREATE SCHEMA monitoring AUTHORIZATION monitoring;
ALTER ROLE backend SET search_path TO backend;
ALTER ROLE monitoring SET search_path TO monitoring,public;
SQL

#!/usr/bin/env bash
# Only runs against the project-local database. An interrupted load requires reset.
set -euo pipefail
psql -X -v ON_ERROR_STOP=1 <<'SQL'
CREATE SCHEMA IF NOT EXISTS _honey_federation_runtime;
REVOKE ALL ON SCHEMA _honey_federation_runtime FROM PUBLIC;
CREATE TABLE IF NOT EXISTS _honey_federation_runtime.source (
  singleton boolean PRIMARY KEY CHECK(singleton), fingerprint text NOT NULL, status text NOT NULL
);
SQL
current=$(psql -X -At -c 'SELECT fingerprint || '\'' '\'' || status FROM _honey_federation_runtime.source')
if [[ "$current" == "$SOURCE_FINGERPRINT ready" ]]; then
    echo 'Source already initialized; preserving existing database.'
    exit 0
fi
if [[ -n "$current" ]]; then
    echo 'Source initialization is incomplete or mismatched. Inspect logs; explicit reset is required.' >&2
    exit 2
fi
[[ "$SOURCE_FINGERPRINT" =~ ^[0-9a-f]{64}$ ]] || exit 2
psql -X -v ON_ERROR_STOP=1 -c "INSERT INTO _honey_federation_runtime.source VALUES (true, '$SOURCE_FINGERPRINT', 'loading')"
if [[ "$SOURCE_MODE" == snapshot ]]; then
    actual=$(sha256sum /source/cowrie.dump)
    [[ "${actual%% *}" == "$ARCHIVE_SHA256" ]] || { echo 'Snapshot archive checksum mismatch' >&2; exit 2; }
    pg_restore --single-transaction --exit-on-error --no-owner --no-acl --dbname="$PGDATABASE" /source/cowrie.dump
elif [[ "$SOURCE_MODE" == fixture ]]; then
    psql -X -v ON_ERROR_STOP=1 --single-transaction -f /source/schema.sql -f /source/fixture.sql
else
    echo 'Unknown source mode' >&2
    exit 2
fi
psql -X -v ON_ERROR_STOP=1 -c "UPDATE _honey_federation_runtime.source SET status='ready' WHERE singleton"
echo 'Source initialization completed.'

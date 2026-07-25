#!/bin/sh
# SLATE container entrypoint for Cloudflare Containers.
# Container disk is EPHEMERAL: every wake starts from the image. So:
#   1. restore each SQLite DB from the R2 Litestream replica (if one exists)
#   2. else fall back to the repo-committed seed DB (if any)
#   3. else let SLATE create the DB fresh (CREATE TABLE IF NOT EXISTS paths)
#   4. run the server under `litestream replicate -exec` so every write is
#      streamed back to R2 (sync-interval 60s; SIGTERM gets a final sync and
#      Cloudflare gives 15 min of grace before SIGKILL).
set -u
cd /app/SLATE

# R2 credentials/endpoint come in as env vars from the Worker (never baked
# into the image): LITESTREAM_ACCESS_KEY_ID, LITESTREAM_SECRET_ACCESS_KEY,
# R2_ENDPOINT, R2_BUCKET. litestream.yml expands ${VARS}.
if [ -z "${R2_ENDPOINT:-}" ] || [ -z "${R2_BUCKET:-}" ]; then
  echo "WARNING: R2_ENDPOINT/R2_BUCKET not set — running WITHOUT persistence." >&2
  NO_REPLICATION=1
fi

DBS="slate_core/slate_realistic_discoveries.db \
     slate_core/strategy_results.db \
     slate_core/slate_evolution.db \
     slate_core/dex_evolution.db \
     slate_core/amm_evolution.db"

if [ -z "${NO_REPLICATION:-}" ]; then
  for db in $DBS; do
    litestream restore -if-replica-exists -if-db-not-exists \
      -config /etc/litestream.yml "/app/SLATE/$db" \
      || echo "restore: no replica yet for $db (fine on first boot)" >&2
  done
fi

# Seed fallback for DBs that neither replica nor restore produced
for db in $DBS; do
  base=$(basename "$db")
  if [ ! -f "/app/SLATE/$db" ] && [ -f "/app/seed-dbs/$base" ]; then
    echo "seeding $db from image seed" >&2
    cp "/app/seed-dbs/$base" "/app/SLATE/$db"
  fi
done

if [ -n "${NO_REPLICATION:-}" ]; then
  exec python -m slate_core.server
else
  exec litestream replicate -config /etc/litestream.yml \
    -exec "python -m slate_core.server"
fi

#!/usr/bin/env bash
# A private Postgres for local development, kept in ./.pgdata on its own port,
# so it never touches any other database on this machine.
#
#   scripts/dev-db.sh start   create it if needed, start it, run migrations
#   scripts/dev-db.sh stop
#   scripts/dev-db.sh reset   delete all local data and start fresh
#
# It trusts every local connection, so it is for development only.
set -euo pipefail
cd "$(dirname "$0")/.."

DATA_DIR=".pgdata"
PORT="${KINSHIFT_PG_PORT:-54329}"
# Postgres refuses to start if the shell's locale is unset or invalid.
export LC_ALL=C

case "${1:-start}" in
  start)
    fresh=0
    if [ ! -d "$DATA_DIR" ]; then
      initdb -D "$DATA_DIR" -U postgres --auth=trust -E UTF8 --no-locale >/dev/null
      fresh=1
    fi
    if ! pg_ctl -D "$DATA_DIR" status >/dev/null 2>&1; then
      pg_ctl -D "$DATA_DIR" -l "$DATA_DIR/server.log" -w \
        -o "-p $PORT -c listen_addresses=localhost -c unix_socket_directories=''" start >/dev/null
    fi
    if [ "$fresh" = 1 ]; then
      psql -h localhost -p "$PORT" -U postgres -d postgres -q -v ON_ERROR_STOP=1 \
        -c "CREATE ROLE kinshift_owner LOGIN" \
        -c "CREATE ROLE kinshift_app LOGIN" \
        -c "CREATE DATABASE kinshift OWNER kinshift_owner"
    fi
    uv run alembic upgrade head
    echo "Postgres is running on localhost:$PORT (database: kinshift)"
    ;;
  stop)
    pg_ctl -D "$DATA_DIR" -m fast stop
    ;;
  reset)
    "$0" stop || true
    rm -rf "$DATA_DIR"
    "$0" start
    ;;
  *)
    echo "usage: $0 [start|stop|reset]" >&2
    exit 2
    ;;
esac

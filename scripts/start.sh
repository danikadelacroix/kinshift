#!/bin/sh
# What the container runs. Migrations go first, as the owner role
# (KINSHIFT_MIGRATIONS_URL); the app then runs as the app role
# (KINSHIFT_DATABASE_URL), so row-level security applies to everything it does.
# If a migration fails the app does not start, and the host keeps the old version.
set -eu
alembic upgrade head
exec uvicorn kinshift.api.main:app --host 0.0.0.0 --port "${PORT:-8080}"

#!/usr/bin/env bash
# Runs once on the machine, started by scripts/azure-create.sh. Reads three
# passwords from standard input (admin, owner, app), makes the two roles and
# the database, and writes /opt/kinshift/.env. Nothing is printed or kept
# anywhere else. Two roles, as in development:
#   kinshift_owner  runs the migrations and owns the tables
#   kinshift_app    what the app connects as: it owns nothing, so row-level
#                   security applies to everything it does
set -euo pipefail
db_host="$1"; site_host="$2"
IFS= read -r admin_pw; IFS= read -r owner_pw; IFS= read -r app_pw

docker run --rm -i -e PGPASSWORD="$admin_pw" postgres:16 \
  psql "host=$db_host user=kinadmin dbname=postgres sslmode=require" \
  -q -v ON_ERROR_STOP=1 -v owner_pw="$owner_pw" -v app_pw="$app_pw" <<'SQL'
CREATE ROLE kinshift_owner LOGIN PASSWORD :'owner_pw';
CREATE ROLE kinshift_app LOGIN PASSWORD :'app_pw';
GRANT kinshift_owner TO CURRENT_USER;
CREATE DATABASE kinshift OWNER kinshift_owner;
SQL

# On Azure a new database's public schema belongs to azure_pg_admin, not to the
# database's owner, so the owner role could not create a table in it ("permission
# denied for schema public" on the first deploy). Hand the schema over.
docker run --rm -i -e PGPASSWORD="$admin_pw" postgres:16 \
  psql "host=$db_host user=kinadmin dbname=kinshift sslmode=require" \
  -q -v ON_ERROR_STOP=1 -c "ALTER SCHEMA public OWNER TO kinshift_owner"

umask 077
cat > /opt/kinshift/.env <<ENV
KINSHIFT_HOST=$site_host
KINSHIFT_MIGRATIONS_URL=postgresql+asyncpg://kinshift_owner:$owner_pw@$db_host:5432/kinshift?ssl=require
KINSHIFT_DATABASE_URL=postgresql+asyncpg://kinshift_app:$app_pw@$db_host:5432/kinshift?ssl=require
ENV
echo "database ready"

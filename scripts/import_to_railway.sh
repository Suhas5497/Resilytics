#!/bin/bash

# Railway DATABASE_URL format:
# postgresql://USER:PASSWORD@HOST:PORT/DBNAME
RAILWAY_DB_URL="$1"

if [ -z "$RAILWAY_DB_URL" ]; then
  echo "Usage: bash import_to_railway.sh <RAILWAY_DATABASE_URL>"
  exit 1
fi

DUMP_FILE="./scripts/resilytics_backup.sql"

if [ ! -f "$DUMP_FILE" ]; then
  echo "Dump file not found: $DUMP_FILE"
  echo "Run scripts/export_db.sh first."
  exit 1
fi

echo "Importing to Railway PostgreSQL..."
psql "$RAILWAY_DB_URL" < "$DUMP_FILE"

echo "Import complete!"

# Verify row counts
echo "Verifying data..."
psql "$RAILWAY_DB_URL" -c "
SELECT
  schemaname,
  tablename,
  n_live_tup AS row_count
FROM pg_stat_user_tables
ORDER BY n_live_tup DESC;
"

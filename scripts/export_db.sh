#!/bin/bash
echo "Exporting local Docker PostgreSQL..."

CONTAINER_NAME="resilytics_postgres"
DB_USER="resilytics_user"
DB_NAME="resilytics_db"

# Dump from Docker container
docker exec -t "$CONTAINER_NAME" pg_dump \
  -U "$DB_USER" \
  -d "$DB_NAME" \
  --no-owner \
  --no-acl \
  --format=plain \
  --file=/tmp/resilytics_backup.sql

# Copy dump file out of container
docker cp "${CONTAINER_NAME}:/tmp/resilytics_backup.sql" \
  ./scripts/resilytics_backup.sql

echo "Export complete → scripts/resilytics_backup.sql"
echo "File size:"
ls -lh ./scripts/resilytics_backup.sql

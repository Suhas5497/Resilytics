param([string]$RailwayUrl)

if (-not $RailwayUrl) {
  Write-Host "Usage: .\import_to_railway.ps1 -RailwayUrl <RAILWAY_DATABASE_URL>"
  exit 1
}

$dumpFile = "$PSScriptRoot\resilytics_backup.sql"

if (-not (Test-Path $dumpFile)) {
  Write-Host "Dump file not found: $dumpFile"
  Write-Host "Run .\scripts\export_db.ps1 first."
  exit 1
}

Write-Host "Importing to Railway PostgreSQL..."
psql $RailwayUrl -f $dumpFile

Write-Host "Import complete!"

Write-Host "Verifying data..."
psql $RailwayUrl -c @"
SELECT
  schemaname,
  tablename,
  n_live_tup AS row_count
FROM pg_stat_user_tables
ORDER BY n_live_tup DESC;
"@

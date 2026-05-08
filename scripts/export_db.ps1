$container = "resilytics_postgres"
$dbUser    = "resilytics_user"
$dbName    = "resilytics_db"

Write-Host "Exporting local Docker PostgreSQL..."

docker exec -t $container pg_dump `
  -U $dbUser `
  -d $dbName `
  --no-owner `
  --no-acl `
  --format=plain `
  -f /tmp/resilytics_backup.sql

docker cp "${container}:/tmp/resilytics_backup.sql" `
  "$PSScriptRoot\resilytics_backup.sql"

Write-Host "Export complete → scripts\resilytics_backup.sql"
Get-Item "$PSScriptRoot\resilytics_backup.sql" | Select-Object Name, Length

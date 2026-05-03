param(
  [switch]$StopInfra
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-common.ps1')

Write-Step 'Stopping managed local processes'
$processes = @('frontend', 'stream-worker', 'worker', 'backend')
foreach ($name in $processes) {
  if (Stop-ManagedProcess -Name $name) {
    Write-Ok "$name stopped."
  } else {
    Write-Warn "$name was not running under managed startup."
  }
}

if ($StopInfra) {
  Write-Step 'Stopping infrastructure containers'
  docker compose stop db redis redpanda | Out-Null
  Write-Ok 'Infrastructure stop requested.'
}

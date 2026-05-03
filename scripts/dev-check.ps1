param(
  [switch]$SkipServiceChecks
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-common.ps1')

Load-ProjectEnvironment
Write-Step 'Running local development sanity checks'
Test-LocalDevEnvironment -SkipServiceChecks:$SkipServiceChecks

Write-Ok 'Local development environment looks sane.'

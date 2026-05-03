param(
  [switch]$CheckOnly,
  [switch]$NoFrontend,
  [switch]$NoWorker,
  [switch]$NoStreamWorker,
  [switch]$SkipMigration
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-common.ps1')

Load-ProjectEnvironment
Write-Step 'Validating local development environment'
Test-LocalDevEnvironment

if ($CheckOnly) {
  Write-Ok 'Check-only mode completed. No services were started.'
  exit 0
}

$repoRoot = Get-RepoRoot
$backendDir = Join-Path $repoRoot 'backend'
$frontendDir = Join-Path $repoRoot 'frontend'
$python = Get-BackendPython
$eventStreamingEnabled = Get-EnvFlag -Name 'EVENT_STREAM_ENABLED'
$dbPort = Get-EnvInt -Name 'DB_PORT' -Default 5433
$redisPort = Get-EnvInt -Name 'REDIS_HOST_PORT' -Default 6380
$appPort = Get-EnvInt -Name 'APP_PORT' -Default 8001
$frontendPort = Get-EnvInt -Name 'FRONTEND_PORT' -Default 5174

$infraServices = @('db', 'redis')
if ($eventStreamingEnabled -and -not $NoStreamWorker) {
  $infraServices += 'redpanda'
}

Write-Step "Starting infrastructure: $($infraServices -join ', ')"
docker compose up -d $infraServices | Out-Null

if (-not (Wait-TcpPort -HostName '127.0.0.1' -Port $dbPort -TimeoutSeconds 90)) {
  Fail "Postgres did not become ready on port $dbPort."
}
Write-Ok 'Database is reachable.'

if (-not (Wait-TcpPort -HostName '127.0.0.1' -Port $redisPort -TimeoutSeconds 90)) {
  Fail "Redis did not become ready on port $redisPort."
}
Write-Ok 'Redis is reachable.'

if ($eventStreamingEnabled -and -not $NoStreamWorker) {
  if (-not (Wait-TcpPort -HostName '127.0.0.1' -Port 9092 -TimeoutSeconds 120)) {
    Fail 'Redpanda did not become ready on port 9092.'
  }
  Write-Ok 'Event streaming broker is reachable.'
}

if (-not $SkipMigration) {
  Write-Step 'Applying database migrations'
  Push-Location $backendDir
  try {
    & $python -m app.migrations.cli migrate
    if ($LASTEXITCODE -ne 0) {
      Fail "Database migrations failed with exit code $LASTEXITCODE."
    }
  } finally {
    Pop-Location
  }
  Write-Ok 'Migrations are up to date.'
} else {
  Write-Warn 'Skipping migration step.'
}

if (Test-TcpPort -HostName '127.0.0.1' -Port $appPort -TimeoutSeconds 1) {
  if (Wait-HttpOk -Url "http://127.0.0.1:$appPort/health/live" -TimeoutSeconds 5) {
    Write-Warn "Backend is already running on port $appPort. Leaving it untouched."
  } else {
    Fail "Port $appPort is already in use by an unhealthy process. Stop it before running dev-start."
  }
} else {
  Write-Step 'Starting backend API'
  $backendCommand = "& '$python' -m uvicorn app.main:app --host 0.0.0.0 --port $appPort --reload"
  Start-ManagedProcess -Name 'backend' -WorkingDirectory $backendDir -Command $backendCommand | Out-Null
  if (-not (Wait-HttpOk -Url "http://127.0.0.1:$appPort/health/live" -TimeoutSeconds 90)) {
    Fail "Backend did not become healthy on http://127.0.0.1:$appPort/health/live."
  }
  Write-Ok 'Backend is running.'
}

if (-not $NoWorker) {
  Write-Step 'Starting queue worker'
  $workerCommand = "& '$python' -m app.workers.run_worker"
  Start-ManagedProcess -Name 'worker' -WorkingDirectory $backendDir -Command $workerCommand | Out-Null
  Write-Ok 'Queue worker started.'
} else {
  Write-Warn 'Queue worker start skipped.'
}

if ($eventStreamingEnabled -and -not $NoStreamWorker) {
  Write-Step 'Starting stream worker'
  $streamCommand = "& '$python' '.\\scripts\\run_event_worker.py'"
  Start-ManagedProcess -Name 'stream-worker' -WorkingDirectory $backendDir -Command $streamCommand | Out-Null
  Write-Ok 'Stream worker started.'
} elseif ($eventStreamingEnabled) {
  Write-Warn 'Stream worker start skipped.'
}

if (-not $NoFrontend) {
  if (Test-TcpPort -HostName '127.0.0.1' -Port $frontendPort -TimeoutSeconds 1) {
    Write-Warn "Frontend dev server is already running on port $frontendPort. Leaving it untouched."
  } else {
    Write-Step 'Starting frontend dev server'
    Start-ManagedProcess -Name 'frontend' -WorkingDirectory $frontendDir -Command "npm run dev -- --host 0.0.0.0 --port $frontendPort" | Out-Null
    Write-Ok 'Frontend dev server started.'
  }
} else {
  Write-Warn 'Frontend dev server start skipped.'
}

Write-Host ''
Write-Ok 'Local development environment is ready.'
Write-Host "  Backend : http://127.0.0.1:$appPort"
Write-Host "  Frontend: http://127.0.0.1:$frontendPort"
Write-Host ''
Write-Host 'Next commands:'
Write-Host '  powershell -ExecutionPolicy Bypass -File .\scripts\dev-stop.ps1'
Write-Host '  powershell -ExecutionPolicy Bypass -File .\scripts\dev-check.ps1'

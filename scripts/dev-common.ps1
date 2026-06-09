Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$script:RuntimeDir = Join-Path $script:RepoRoot '.dev'
$script:PidDir = Join-Path $script:RuntimeDir 'pids'

function Get-RepoRoot {
  return $script:RepoRoot
}

function Get-RuntimeDir {
  return $script:RuntimeDir
}

function Ensure-Directory {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Path
  )

  if (-not (Test-Path -LiteralPath $Path)) {
    New-Item -ItemType Directory -Path $Path | Out-Null
  }
}

function Write-Step {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Message
  )

  Write-Host "[INFO] $Message"
}

function Write-Ok {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Message
  )

  Write-Host "[OK]   $Message" -ForegroundColor Green
}

function Write-Warn {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Message
  )

  Write-Host "[WARN] $Message" -ForegroundColor Yellow
}

function Fail {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Message
  )

  throw $Message
}

function Load-DotEnvFile {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Path
  )

  if (-not (Test-Path -LiteralPath $Path)) {
    return
  }

  foreach ($rawLine in Get-Content -Path $Path) {
    $line = $rawLine.Trim()
    if (-not $line -or $line.StartsWith('#')) {
      continue
    }

    $parts = $line.Split('=', 2)
    if ($parts.Count -lt 2) {
      continue
    }

    $name = $parts[0].Trim()
    $value = $parts[1].Trim()
    if ($value.Length -ge 2) {
      $first = $value[0]
      $last = $value[$value.Length - 1]
      if (($first -eq '"' -and $last -eq '"') -or ($first -eq "'" -and $last -eq "'")) {
        $value = $value.Substring(1, $value.Length - 2)
      }
    }
    [Environment]::SetEnvironmentVariable($name, $value)
  }
}

function Load-ProjectEnvironment {
  $rootEnv = Join-Path (Get-RepoRoot) '.env'
  $frontendEnv = Join-Path (Get-RepoRoot) 'frontend\.env'
  Load-DotEnvFile -Path $rootEnv
  Load-DotEnvFile -Path $frontendEnv
}

function Assert-Command {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name,
    [Parameter(Mandatory = $true)]
    [string]$Hint
  )

  if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
    Fail "$Name is required. $Hint"
  }
}

function Test-DockerDaemonAvailable {
  # Run `docker version` in a background job so we can enforce a hard timeout.
  # Without this, the call hangs indefinitely when Docker Desktop is starting up.
  try {
    $job = Start-Job -ScriptBlock { docker version --format '{{.Server.Version}}' 2>$null }
    $finished = Wait-Job -Job $job -Timeout 8
    if (-not $finished) {
      Stop-Job  -Job $job
      Remove-Job -Job $job -Force
      return $false
    }
    $output = Receive-Job -Job $job 2>$null
    Remove-Job -Job $job -Force
    return ($null -ne $output -and $output.ToString().Trim() -ne '')
  } catch {
    return $false
  }
}

function Get-BackendPython {
  $candidates = @(
    (Join-Path (Get-RepoRoot) '.venv\Scripts\python.exe'),
    (Join-Path (Get-RepoRoot) 'backend\.venv\Scripts\python.exe')
  )

  foreach ($candidate in $candidates) {
    if (Test-Path -LiteralPath $candidate) {
      return $candidate
    }
  }

  Fail "Python virtual environment not found. Create the project venv first."
}

function Test-TcpPort {
  param(
    [Parameter(Mandatory = $true)]
    [string]$HostName,
    [Parameter(Mandatory = $true)]
    [int]$Port,
    [int]$TimeoutSeconds = 2
  )

  try {
    $client = [System.Net.Sockets.TcpClient]::new()
    $iar = $client.BeginConnect($HostName, $Port, $null, $null)
    $connected = $iar.AsyncWaitHandle.WaitOne([TimeSpan]::FromSeconds($TimeoutSeconds))
    if (-not $connected) {
      $client.Close()
      return $false
    }
    $client.EndConnect($iar)
    $client.Close()
    return $true
  } catch {
    return $false
  }
}

function Wait-TcpPort {
  param(
    [Parameter(Mandatory = $true)]
    [string]$HostName,
    [Parameter(Mandatory = $true)]
    [int]$Port,
    [int]$TimeoutSeconds = 60
  )

  $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-TcpPort -HostName $HostName -Port $Port -TimeoutSeconds 2) {
      return $true
    }
    Start-Sleep -Seconds 2
  }

  return $false
}

function Wait-HttpOk {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Url,
    [int]$TimeoutSeconds = 60
  )

  $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  while ((Get-Date) -lt $deadline) {
    try {
      $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
      if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 300) {
        return $true
      }
    } catch {
    }
    Start-Sleep -Seconds 2
  }

  return $false
}

function Get-PidFilePath {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name
  )

  Ensure-Directory -Path (Get-RuntimeDir)
  Ensure-Directory -Path $script:PidDir
  return (Join-Path $script:PidDir "$Name.pid")
}

function Get-StoredProcess {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name
  )

  $pidFile = Get-PidFilePath -Name $Name
  if (-not (Test-Path -LiteralPath $pidFile)) {
    return $null
  }

  $pidText = (Get-Content -Path $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
  if (-not $pidText) {
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    return $null
  }

  $storedPid = 0
  if (-not [int]::TryParse($pidText, [ref]$storedPid)) {
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    return $null
  }

  $process = Get-Process -Id $storedPid -ErrorAction SilentlyContinue
  if (-not $process) {
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    return $null
  }

  return $process
}

function Start-ManagedProcess {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name,
    [Parameter(Mandatory = $true)]
    [string]$WorkingDirectory,
    [Parameter(Mandatory = $true)]
    [string]$Command
  )

  $existing = Get-StoredProcess -Name $Name
  if ($existing) {
    Write-Warn "$Name is already running with PID $($existing.Id)."
    return $existing
  }

  $title = "Resilytics $Name"
  $launcher = @"
`$Host.UI.RawUI.WindowTitle = '$title'
Set-Location '$WorkingDirectory'
$Command
"@

  $process = Start-Process -FilePath 'powershell.exe' `
    -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $launcher) `
    -WorkingDirectory $WorkingDirectory `
    -PassThru

  $pidFile = Get-PidFilePath -Name $Name
  Set-Content -Path $pidFile -Value $process.Id
  return $process
}

function Stop-ManagedProcess {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name
  )

  $process = Get-StoredProcess -Name $Name
  if (-not $process) {
    return $false
  }

  Stop-Process -Id $process.Id -Force
  Remove-Item -LiteralPath (Get-PidFilePath -Name $Name) -Force -ErrorAction SilentlyContinue
  return $true
}

function Get-EnvFlag {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name,
    [bool]$Default = $false
  )

  $value = [Environment]::GetEnvironmentVariable($Name)
  if ([string]::IsNullOrWhiteSpace($value)) {
    return $Default
  }

  switch ($value.Trim().ToLowerInvariant()) {
    '1' { return $true }
    'true' { return $true }
    'yes' { return $true }
    'on' { return $true }
    default { return $false }
  }
}

function Get-EnvInt {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name,
    [int]$Default
  )

  $value = [Environment]::GetEnvironmentVariable($Name)
  if ([string]::IsNullOrWhiteSpace($value)) {
    return $Default
  }

  $parsed = 0
  if ([int]::TryParse($value, [ref]$parsed)) {
    return $parsed
  }

  return $Default
}

function Get-RequiredEnvValue {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name
  )

  $value = [Environment]::GetEnvironmentVariable($Name)
  if ([string]::IsNullOrWhiteSpace($value)) {
    Fail "Required environment variable $Name is missing. Update .env before starting local development."
  }
  return $value
}

function Test-LocalDevEnvironment {
  param(
    [switch]$SkipServiceChecks
  )

  $repoRoot = Get-RepoRoot
  $rootEnv = Join-Path $repoRoot '.env'
  $frontendEnv = Join-Path $repoRoot 'frontend\.env'

  if (-not (Test-Path -LiteralPath $rootEnv)) {
    Fail ".env is missing at repo root. Copy .env.example to .env first."
  }
  if (-not (Test-Path -LiteralPath $frontendEnv)) {
    Fail "frontend/.env is missing. Copy frontend/.env.example to frontend/.env first."
  }

  Assert-Command -Name 'docker' -Hint 'Install Docker Desktop and ensure docker is on PATH.'
  Assert-Command -Name 'npm' -Hint 'Install Node.js and npm.'
  if (-not (Test-DockerDaemonAvailable)) {
    Fail 'Docker is installed but the Docker daemon is not running. Start Docker Desktop first, then rerun the dev command.'
  }
  $python = Get-BackendPython
  if (-not (Test-Path -LiteralPath $python)) {
    Fail "Backend Python runtime was not found."
  }

  Get-RequiredEnvValue -Name 'POSTGRES_PASSWORD' | Out-Null
  Get-RequiredEnvValue -Name 'JWT_SECRET_KEY' | Out-Null
  Get-RequiredEnvValue -Name 'INTERNAL_API_KEY' | Out-Null
  Get-RequiredEnvValue -Name 'SECRET_ENCRYPTION_KEY' | Out-Null
  Get-RequiredEnvValue -Name 'VITE_API_BASE_URL' | Out-Null

  if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable('APP_ENCRYPTION_KEY'))) {
    Write-Warn 'APP_ENCRYPTION_KEY is empty. Legacy encrypted values will not be readable.'
  }

  if ((Get-EnvFlag -Name 'LLM_ENABLED') -and [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable('GEMINI_API_KEY'))) {
    Write-Warn 'LLM_ENABLED=true but GEMINI_API_KEY is empty. Assistant will fall back where possible.'
  }

  $nodeVersion = (& node --version)
  $npmVersion = (& npm --version)
  $pythonVersion = (& $python --version)

  Write-Ok "Python runtime: $pythonVersion"
  Write-Ok "Node runtime: $nodeVersion"
  Write-Ok "npm runtime: $npmVersion"

  if (-not $SkipServiceChecks) {
    $dbPort = Get-EnvInt -Name 'DB_PORT' -Default 5433
    $redisPort = Get-EnvInt -Name 'REDIS_HOST_PORT' -Default 6380

    if (Test-TcpPort -HostName '127.0.0.1' -Port $dbPort -TimeoutSeconds 1) {
      Write-Ok "Postgres port $dbPort is reachable."
    } else {
      Write-Warn "Postgres is not yet reachable on $dbPort."
    }

    if (Test-TcpPort -HostName '127.0.0.1' -Port $redisPort -TimeoutSeconds 1) {
      Write-Ok "Redis port $redisPort is reachable."
    } else {
      Write-Warn "Redis is not yet reachable on $redisPort."
    }

    if ((Get-EnvFlag -Name 'EVENT_STREAM_ENABLED') -and (Test-TcpPort -HostName '127.0.0.1' -Port 9092 -TimeoutSeconds 1)) {
      Write-Ok 'Redpanda port 9092 is reachable.'
    }
  }
}

# Resilytics Step-By-Step Runbook

## Fast local development

If you are running the stack locally from PowerShell instead of using fully containerized app services, use:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\dev-start.ps1
```

Sanity check only:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\dev-check.ps1
```

Stop managed local processes:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\dev-stop.ps1
```

## 1) Start Infrastructure

```powershell
docker compose up --build -d db redis redpanda
```

## 2) Run Database Migrations

```powershell
docker compose run --rm migrate
```

## 3) Start API and Workers

```powershell
docker compose up --build -d backend worker stream_worker
```

### Production-like real-time mode

Use the streaming override when you want event-driven recalculation enabled:

```powershell
docker compose -f docker-compose.yml -f docker-compose.streaming.yml up --build -d redpanda backend worker stream_worker
```

## 4) Bootstrap Admin (first run only)

```powershell
docker compose exec backend python /code/scripts/bootstrap_admin.py --company "Resilytics Demo" --email "admin@resilytics.local" --password "Admin@123456"
```

## 5) Login (get bearer token)

```powershell
$loginBody = @{ username='admin@resilytics.local'; password='Admin@123456' }
$login = Invoke-RestMethod -Method Post -Uri 'http://localhost:8001/api/v1/auth/login' -Body $loginBody -ContentType 'application/x-www-form-urlencoded'
$token = $login.access_token
```

## 6) Fast Shopify Marketplace Ingestion (no reviews)

Use this for quick testing and UI responsiveness.

```powershell
$headers = @{ Authorization = "Bearer $token"; 'x-internal-api-key' = $env:INTERNAL_API_KEY }
Invoke-RestMethod -Method Post -Uri 'http://localhost:8001/api/v1/shopify/apps/jobs/ingest-marketplace?dataset=shopify_apps&include_reviews=false' -Headers $headers
```

## 7) Poll Job Status

```powershell
$jobId = '<paste_job_id>'
$authHeaders = @{ Authorization = "Bearer $token" }
Invoke-RestMethod -Method Get -Uri "http://localhost:8001/api/v1/shopify/apps/jobs/$jobId" -Headers $authHeaders
```

## 8) Controlled Reviews Ingestion (recommended for testing)

This ingests review rows in chunks and caps total rows.

```powershell
$headers = @{ Authorization = "Bearer $token"; 'x-internal-api-key' = $env:INTERNAL_API_KEY }
Invoke-RestMethod -Method Post -Uri 'http://localhost:8001/api/v1/shopify/apps/jobs/ingest-marketplace?dataset=shopify_apps&include_reviews=true&reviews_chunk_size=50000&max_review_rows=100000' -Headers $headers
```

## 9) Full Reviews Ingestion (long-running)

```powershell
$headers = @{ Authorization = "Bearer $token"; 'x-internal-api-key' = $env:INTERNAL_API_KEY }
Invoke-RestMethod -Method Post -Uri 'http://localhost:8001/api/v1/shopify/apps/jobs/ingest-marketplace?dataset=shopify_apps&include_reviews=true&reviews_chunk_size=50000' -Headers $headers
```

## 10) Check Marketplace Overview

```powershell
$authHeaders = @{ Authorization = "Bearer $token" }
Invoke-RestMethod -Method Get -Uri 'http://localhost:8001/api/v1/shopify/apps/overview' -Headers $authHeaders
```

## 11) Run Core Intelligence Endpoints

```powershell
$authHeaders = @{ Authorization = "Bearer $token" }
Invoke-RestMethod -Method Get -Uri 'http://localhost:8001/api/v1/intelligence/risk/hierarchical' -Headers $authHeaders
Invoke-RestMethod -Method Get -Uri 'http://localhost:8001/api/v1/intelligence/rdi/explain' -Headers $authHeaders
Invoke-RestMethod -Method Get -Uri 'http://localhost:8001/api/v1/intelligence/controller/preview' -Headers $authHeaders
```

## 12) Admin-Only Intelligence Execution

```powershell
$adminHeaders = @{ Authorization = "Bearer $token"; 'x-internal-api-key' = $env:INTERNAL_API_KEY }
Invoke-RestMethod -Method Post -Uri 'http://localhost:8001/api/v1/intelligence/controller/run' -Headers $adminHeaders -ContentType 'application/json' -Body '{"persist_drift":true}'
```

## 13) Assistant (NLP + Tool Agent)

```powershell
$authHeaders = @{ Authorization = "Bearer $token" }
Invoke-RestMethod -Method Get -Uri 'http://localhost:8001/api/v1/assistant/capabilities' -Headers $authHeaders
Invoke-RestMethod -Method Post -Uri 'http://localhost:8001/api/v1/assistant/chat' -Headers $authHeaders -ContentType 'application/json' -Body '{"message":"Why is my risk high and what should I do next?","response_style":"balanced"}'
```

### Assistant Memory APIs

```powershell
Invoke-RestMethod -Method Get -Uri 'http://localhost:8001/api/v1/assistant/conversations' -Headers $authHeaders
Invoke-RestMethod -Method Get -Uri 'http://localhost:8001/api/v1/assistant/conversations/<conversation_id>/messages' -Headers $authHeaders
```

### Assistant Controlled Write Actions (Admin + Confirmation + Internal Key)

```powershell
# Step A: Ask for action (returns pending action unless confirm_actions=true)
$payload = '{"message":"run full pipeline now","response_style":"brief","confirm_actions":false}'
Invoke-RestMethod -Method Post -Uri 'http://localhost:8001/api/v1/assistant/chat' -Headers $authHeaders -ContentType 'application/json' -Body $payload

# Step B: Confirm action with internal API key
$adminHeaders = @{ Authorization = "Bearer $token"; 'x-internal-api-key' = $env:INTERNAL_API_KEY }
$confirmPayload = '{"message":"run full pipeline now","confirm_actions":true}'
Invoke-RestMethod -Method Post -Uri 'http://localhost:8001/api/v1/assistant/chat' -Headers $adminHeaders -ContentType 'application/json' -Body $confirmPayload
```

## Notes

- Queue processing now runs in dedicated `worker` container (`resilytics_worker`).
- API container keeps `ENABLE_EMBEDDED_QUEUE_WORKER=false` by default.
- Database migrations are explicit. API startup no longer mutates schema and will fail fast if the database is behind.
- Shopify tokens are encrypted at rest using `APP_ENCRYPTION_KEY` (required).
- Marketplace ingestion is idempotent by natural keys/hashes.
- Async jobs are single-active-per-company per job type.
- Expired running async jobs are auto-marked failed after API restart.
- Health endpoints:
  - `GET /health/live`
  - `GET /health/ready`
  - `GET /metrics` (requires `x-internal-api-key`)
- Compliance endpoints:
  - `GET /api/v1/privacy/me/export`
  - `GET /api/v1/privacy/me/requests`
  - `POST /api/v1/privacy/me/delete?confirm=true`
  - `POST /api/v1/privacy/ccpa/do-not-sell?enabled=true` (admin)
- Quality gate command (local/CI): `python backend/scripts/quality_gate.py`

# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Resilytics is a sales decision-intelligence SaaS for founders and CFOs. It ingests CSV/connector data, runs a multi-layer intelligence pipeline (KPIs → scoring → RDI → shock/scenario simulation), and surfaces the results through an executive Decision OS UI with an AI copilot.

---

## Commands

### Local Development (Recommended)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\dev-start.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\dev-check.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\dev-stop.ps1 -StopInfra
```

### Manual Startup

```powershell
# 1. Infrastructure
docker compose up -d db redis

# 2. Migrations
cd backend
..\.venv\Scripts\python.exe -m app.migrations.cli migrate
..\.venv\Scripts\python.exe -m app.migrations.cli status

# 3. Backend API
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# 4. RQ Worker
..\.venv\Scripts\python.exe -m app.workers.run_worker

# 5. Frontend
cd ..\frontend && npm run dev
```

### Testing

```powershell
# Backend tests
cd backend
..\.venv\Scripts\python.exe -m pytest tests -q

# Single test file
..\.venv\Scripts\python.exe -m pytest tests/test_assistant_service.py -q

# Frontend lint + build
cd frontend
npm run lint
npm run build
```

### Bootstrap & Demo

```powershell
# First-run admin bootstrap
docker compose exec backend python /code/scripts/bootstrap_admin.py --company "Demo" --email "admin@resilytics.local" --password "Admin@123456"

# Demo state management
cd backend
..\.venv\Scripts\python.exe .\scripts\demo_state.py prepare-demo-state --company-id 1 --preset sample-data
..\.venv\Scripts\python.exe .\scripts\release_check.py
```

### Event Streaming (optional)

```powershell
docker compose -f docker-compose.yml -f docker-compose.streaming.yml up -d db redis redpanda
```

---

## Architecture

### Data Flow: CSV Upload → Executive Dashboard

1. **Upload** — User uploads a CSV via `/api/v2/ingestion/*`. File lands in the upload handler, raw bytes are stored.
2. **Schema mapping** — `feature_store/feature_builder.py` (`CanonicalFeatureBuilder`) maps raw columns to the canonical schema (`canonical_schema.py`). `auto_schema_detection_service.py` infers unmapped columns. Rejected rows are tracked by `IngestionTrackingService`.
3. **Warehouse write** — `warehouse/ingestion_service.py::ingest_sales_dataframe` normalizes the DataFrame into star-schema tables: `FactSales`, `DimProduct`, `DimCustomer`, `DimRegion`, `DimTime`. Row-level deduplication uses SHA-256 hashes. `aggregation_service.py::recompute_daily_revenue` populates `FactDailyRevenue`.
4. **KPI computation** — `KPIEngine` (`services/kpi_engine.py`) queries the warehouse with SQLAlchemy and computes revenue snapshot, growth metrics, product concentration, geographic distribution, and hourly distribution — all tenant-isolated by `company_id`.
5. **Scoring** — `ScoringEngine` (`services/scoring_engine.py`) converts KPI outputs into five dimensionless component scores (growth, stability, concentration, geo, ops), then produces the RDI score via `compute_rdi()`.
6. **Intelligence pipeline** — `IntelligenceController` (`services/intelligence/intelligence_controller.py`) orchestrates all intelligence services: `RdiExplainService` (sensitivity + contributions), `HierarchicalRiskService`, `DriftService`, `ForecastService`, `EconomicContextService`, `NarrativeService`, and `Phase11PolicyEngine` (ranked action recommendations).
7. **Dashboard API** — `/api/v1/dashboard/*` and `/api/v2/executive/*` serve the composed intelligence payload. The frontend React app fetches this and renders the Decision OS pages (Business Health, Risk Drivers, Shock Simulator, Decision Scenarios).

### Backend Structure

```
backend/app/
├── main.py                     # FastAPI app, middleware, router registration, lifespan
├── auth.py                     # JWT (HS256), PBKDF2-SHA256 passwords, role guards
├── database.py                 # SQLAlchemy engine, SessionLocal, auto env resolution
├── security.py / security_controls.py  # WAF middleware, rate limiting, IP trust
├── migrations/                 # Explicit migration runner (cli.py, runner.py) — no Alembic
├── models/                     # SQLAlchemy ORM: star schema (Dim* + Fact*) + operational tables
├── api/
│   ├── v1/                     # Original endpoints: dashboard, intelligence, assistant, auth, onboarding
│   └── v2/                     # Decision Intelligence rollout: executive, ingestion, shock, strategy, connectors, jobs
├── services/
│   ├── kpi_engine.py           # All SQL-backed KPI queries, tenant-scoped by company_id
│   ├── scoring_engine.py       # Scoring formulas → RDI; normalize_weights, compute_rdi
│   ├── intelligence/           # Pipeline services: controller, RDI explain, drift, forecast, narrative, policy
│   ├── assistant/              # AI copilot: hybrid_agent_service, ask_resilytics_service, intent/plan/tool pipeline
│   ├── simulation/             # Monte Carlo + shock simulation engines
│   ├── ingestion/              # Connector ingestion, error contracts, secret management
│   ├── feature_store/          # Canonical schema, column mapping registry, schema auto-detection
│   ├── warehouse/              # Star-schema writes, daily revenue aggregation, KPI snapshots
│   ├── engines/                # forward_decision_engine (ScoreComponents, RevenueResilienceModel)
│   ├── streaming/              # Redpanda event stream, SSE recalculation triggers
│   └── queue/                  # RQ queue wrappers, job enqueue helpers
└── workers/                    # RQ workers: ingestion, simulations, analytics
```

### Key Service Contracts

**IntelligenceController** (`services/intelligence/intelligence_controller.py`):
- Single entry point for the full intelligence pipeline
- Computes `stage_profile` (high_growth / mature / balanced) to set regime-adjusted weights
- Returns a unified dict: `stage_profile`, `regime_weights`, `regime_adjusted_rdi`, `risk_indices`, `rdi_explain`, `drift`, `forecast`, `economic_context`, `policy_preview`, `narrative`

**RdiExplainService** (`services/intelligence/rdi_explain_service.py`):
- Computes weighted RDI contributions and finite-difference sensitivities per component
- Uses `AdaptiveWeightService` for per-company weight persistence

**HybridAgentService** (`services/assistant/hybrid_agent_service.py`):
- Full intent → plan → tool → result pipeline for the AI copilot
- Composed from: `IntentClassifier`, `PlannerService`, `ToolRouter`, `LLMAdapter`, `ResultValidator`, `PolicyEngine`
- Async scenario/shock jobs are enqueued via `AsyncJobService` and polled; results are merged back via the async response contract

**AskResilyticsService** (`services/assistant/ask_resilytics_service.py`):
- Thin facade over `HybridAgentService`
- Checks `TenantDataStateService` first; routes to guided no-data response if insufficient data
- Returns the executive response contract: `key_finding`, `main_drivers`, `potential_impact`, `strategic_insight`, `decision_priority`, `confidence`, `recommended_next_step`, `narrative`

**StrategicShockSimulationService** (`services/simulation/strategic_shock_simulation_service.py`):
- Monte Carlo shock engine; runs as an RQ job (`worker_simulations.py`)
- Persists results to `FactShockSimulationRun` and `FactShockStrategyOption`

### Async Job Architecture

Long-running work (scenario simulation, shock simulation, connector ingestion) is enqueued via `AsyncJobService` → RQ queues → workers. Job types and queue routing are declared in `JOB_DEFINITIONS` in `async_job_service.py`. Workers are in `backend/app/workers/`. The API polls job status via `/api/v2/jobs/*`.

### Frontend Structure

```
frontend/src/
├── app/AppRouter.tsx            # All routes; role guards (RequireAnalystTools, RequireAdminConsole)
├── auth/                        # AuthContext, access policy (buildAccessPolicy)
├── features/
│   ├── decisionos/              # Decision OS types, copilotDecisionAdapter.ts (async merge logic), copilotFormatting.ts
│   ├── assistantGuide/format.ts # Executive message rendering, answer_contract branching (risk_diagnosis, forecast_outlook, etc.)
│   ├── onboarding/              # Workspace status hooks, route resolution
│   └── decision/                # Decision scenarios feature
└── pages/dashboard/decisionos/  # Business Health, Risk Drivers, Shock Simulator, Decision Scenarios, Ask Resilytics
```

### Authentication & Multi-tenancy

- JWT Bearer tokens (HS256), 60-minute TTL by default
- Every user belongs to a `company_id`; all KPI and warehouse queries filter by `company_id` — there is no cross-tenant query path
- Role hierarchy: `owner` / `admin` → `analyst` → default user. `require_admin` guards mutating intelligence endpoints. `buildAccessPolicy` in the frontend enforces `canAccessAnalystTools` and `canAccessAdministration`.
- Internal endpoints also require `x-internal-api-key` header (`require_internal_api_key`)

### Answer Contract System

The copilot response is typed by `answer_contract` (set by the LLM planner). Frontend rendering in `assistantGuide/format.ts` branches per contract:
- `risk_diagnosis`, `forecast_outlook`, `named_strategy_execution`, `single_decision`, `forecast_trust`, `forecast_risk_diagnosis`, `weekly_monitoring`, `strategy_comparison`, `executive_ceo_brief`, `executive_board_brief`, `async_scenario`

Async scenario/shock results must be merged back into the Ask Resilytics executive contract (never replacing it with raw payload). The merge logic lives in `copilotDecisionAdapter.ts::mergeAssistantDecision`.

### Migrations

Resilytics uses a custom migration runner, not Alembic. Migrations live under `backend/app/migrations/`. The API checks schema compatibility at startup via `require_schema_compatible`. Never auto-migrate in production — always run `python -m app.migrations.cli migrate` explicitly.

### Environment

Copy `.env.example` → `.env` and `frontend/.env.example` → `frontend/.env`. Key variables: `JWT_SECRET_KEY`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `INTERNAL_API_KEY`, `LLM_ENABLED`, `GEMINI_API_KEY`. Set `LLM_ENABLED=false` for deterministic-only mode (no LLM dependency).

# Resilytics Frontend

Frontend for the Resilytics sales decision-intelligence product.

## Run

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

App URL: `http://localhost:5174`

## Backend

Default backend URL is configured through `VITE_API_BASE_URL`.

Example:

```env
VITE_API_BASE_URL=http://localhost:8001
```

## Included Modules

- Login (`/login`)
- Onboarding (`/dashboard/onboarding`)
- Activation (`/dashboard/activation`)
- Business Health (`/dashboard/business-health`)
- Risk Drivers (`/dashboard/risk-drivers`)
- Shock Simulator (`/dashboard/shock-simulator`)
- Decision Scenarios (`/dashboard/decision-scenarios`)
- Ask Resilytics (`/dashboard/ask-resilytics`)
- Executive Reports (`/dashboard/reports`)
- Decisions (`/dashboard/decisions`)
- Dataset Versions (`/dashboard/dataset-versions`)
- Model Governance (`/dashboard/model-governance`)
- Client Satisfaction (`/dashboard/client-satisfaction`)
- Subscription (`/dashboard/subscription`)
- Operations Control Panel (`/dashboard/operations`)

Legacy aliases such as `/dashboard/executive-overview`, `/dashboard/executive-reports`, and `/dashboard/structural-risk` redirect into the current Decision OS routes.

## Operations Actions Implemented

- Run Tests
- Ingest Shopify 7 CSV
- Recompute Daily
- Generate Snapshot
- Get KPI Snapshot
- Monthly Trend
- Top Products
- Hourly Distribution
- Growth Metrics
- Intelligence Controller
- Policy Preview
- Run Full Pipeline

Admin actions require `x-internal-api-key`, provided via the Operations page input.

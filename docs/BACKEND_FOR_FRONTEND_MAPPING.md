# Backend Mapping for Frontend Architecture

This project now has a backend structure aligned to your frontend sections.

## API Routes

```text
backend/app/api/v1/
  auth_routes.py
  onboarding_routes.py
  dashboard_routes.py
  kpi_routes.py
  intelligence_routes.py
  shopify_routes.py
  decision_routes.py
```

## Module Layer (Frontend-aligned domains)

```text
backend/app/modules/
  intelligence/service.py
  decisions/service.py
  forecasting/service.py
  drift/service.py
  subscription/service.py
```

## Screen to Endpoint Mapping

```text
frontend/app/login                      -> /api/v1/auth/login
frontend/app/onboarding                 -> /api/v1/onboarding/status, /api/v1/onboarding/complete
frontend/app/dashboard/overview         -> /api/v1/dashboard/overview
frontend/app/dashboard/structural-risk  -> /api/v1/dashboard/structural-risk
frontend/app/dashboard/growth-engine    -> /api/v1/dashboard/growth-engine
frontend/app/dashboard/concentration-exposure -> /api/v1/dashboard/concentration-exposure
frontend/app/dashboard/operational-stability  -> /api/v1/dashboard/operational-stability
frontend/app/dashboard/strategic-decisions    -> /api/v1/dashboard/strategic-decisions
frontend/app/dashboard/drift-monitor          -> /api/v1/dashboard/drift-monitor
frontend/app/dashboard/forecasting            -> /api/v1/dashboard/forecasting
frontend/app/dashboard/executive-reports      -> /api/v1/dashboard/executive-reports
frontend/app/dashboard/subscription           -> /api/v1/dashboard/subscription
```

## Protected Mutations

These require admin JWT + `x-internal-api-key`:

- `POST /api/v1/dashboard/subscription`
- `POST /api/v1/dashboard/strategic-decisions/policy-run`

# Resilytics Release Readiness Checklist

This checklist is the final manual gate after automated validation passes.

## Automated release check

Run from the repo root:

```powershell
cd "E:\Academic Year\resilytics\backend"
..\.venv\Scripts\python.exe .\scripts\release_check.py
```

This verifies:

- schema compatibility
- backend test suite
- frontend lint
- frontend production build

## Core workflow QA

Validate these paths manually:

1. First login with no data
- lands in onboarding or the correct persona entry path
- no live-looking intelligence appears before data exists

2. File upload onboarding
- preview
- mapping
- validation
- analysis
- activation milestone
- Business Health entry

3. Sample dataset onboarding
- sample workspace is clearly labeled
- provenance is visible
- upgrade CTA routes back to onboarding

4. Connector onboarding
- connector setup guidance appears
- validation errors are actionable
- sync progress survives refresh
- activation milestone appears after successful modeling

5. Decision OS progression
- Business Health -> Risk Drivers
- Risk Drivers -> Shock Simulator
- Shock Simulator -> Decision Scenarios
- Decision Scenarios -> Ask Resilytics
- Reports

6. Persona routing
- executive lands in decision workflow
- analyst lands in data tooling
- admin lands in operations
- direct URL access respects role gating

7. Export and print
- reports export to PDF
- activation summary exports cleanly
- shell chrome is hidden in export/print mode

8. Async job flows
- scenario simulation returns job handoff correctly
- shock simulation returns job handoff correctly
- job status/result endpoints resolve correctly

## Production-like configuration checks

Validate at least once with:

- `DEMO_MODE=false`
- `LLM_ENABLED=false`
- explicit migration run before API startup
- Redis enabled
- worker running

If event streaming is part of the release path, also validate:

- `docker compose -f docker-compose.yml -f docker-compose.streaming.yml up -d redpanda backend worker stream_worker`

## Browser matrix

Manually verify core flows in:

- Chrome
- Edge
- Firefox
- Safari

Focus on:

- upload flow
- charts
- sidebar/topbar behavior
- export/download behavior
- layout stability

## Monitoring and diagnostics

Confirm these are working in the target environment:

- `/health/live`
- `/health/ready`
- `/metrics`
- backend logs for request, lifecycle, and async job failures

## Residual risk areas

Pay extra attention to:

- large real-world uploads
- connector credential validation errors
- async job polling after refresh
- sample/live workspace switching
- demo-mode visibility rules

## Pre-demo checklist

Before showing the product:

- clear uploaded demo data if needed
- verify the intended demo tenant state
- restart backend/worker if env flags changed
- run release check
- verify demo mode flags match the intended flow
- rehearse upload/sample/demo path once end-to-end

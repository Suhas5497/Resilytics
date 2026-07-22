# Resilytics — End-to-End Test Runbook (Microsoft Edge)

This runs the full stack and drives the real UI through Microsoft Edge.
Claude cannot do this remotely — the stack (Docker, Postgres, Redis, backend,
worker) and Edge live on your machine, and the sandbox can't reach either.
Everything below runs on your Windows machine in PowerShell.

---

## Part 1 — Automated E2E through Edge (Playwright)

Playwright can drive your installed Edge directly via the `msedge` channel —
no Chromium download needed.

### 1. Start the full stack

```powershell
cd E:\Academic Year\resilytics
powershell -ExecutionPolicy Bypass -File .\scripts\dev-start.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\dev-check.ps1   # confirm all green
```

### 2. Run the mocked-API E2E specs in Edge

The 5 specs in `frontend/e2e/` mock the backend, so they only need the
frontend. They already pass in Chromium; this runs the same suite in Edge.

```powershell
cd frontend
npx playwright test --project=chromium --headed --browser=chromium
# To force Microsoft Edge specifically:
npx playwright test --headed -- --channel=msedge
```

If the second form errors on your Playwright version, add an Edge project to
`playwright.config.ts` instead:

```ts
projects: [
  { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
  { name: 'edge', use: { ...devices['Desktop Edge'], channel: 'msedge' } },
],
```

then:

```powershell
npx playwright test --project=edge --headed
```

Specs covered:
- login-routing        — empty tenant routes to onboarding
- business-health      — verdict page renders from data
- connector-lifecycle  — connect / sync / disconnect flow
- connector-oauth-entrypoints — OAuth entry points
- decisions-governance — decision approval gating

### 3. Live smoke test (real backend, not mocked)

```powershell
npx playwright test --config=playwright.live.config.ts --headed
```

This hits the real running backend — the true end-to-end path.

---

## Part 2 — Manual click-through in Edge (10 min)

Open Edge at the frontend URL (dev-check prints it, usually
http://localhost:5174) and walk the golden path:

1. Landing page — logo + wordmark crisp, header goes frosted on scroll,
   no content bleeds under the nav (both fixed this session).
2. Sign In — `admin@resilytics.local` / `Admin@123456` (or your bootstrap).
3. Empty tenant → lands on onboarding.
4. Upload a sales CSV (use `scripts/test_data/pratap/pratap_all_years.csv`).
5. Watch ingestion → wait for the RQ worker to finish.
6. Business Health — RDI verdict renders; concentration reflects the
   CURRENT window (this session's fix — a departed top customer should
   NOT inflate concentration).
7. Risk Drivers — contributions + sensitivities populate.
8. Shock Simulator — run a scenario; async job completes and merges back.
9. Ask Resilytics — ask "where is my biggest risk?"; confirm it's a real
   answer, not the deterministic fallback (needs Gemini quota — your open blocker).
10. Session expiry — leave it 60 min or clear the token; confirm the new
    401 handler bounces you to login cleanly (this session's fix).

---

## Part 3 — What Claude already verified automatically

- Backend: 386 / 386 pytest passing (business logic, scoring, ingestion,
  assistant contracts, simulation, security controls).
- Frontend: `tsc -b` clean, `eslint .` clean, `vite build` succeeds.
- New concentration-window regression tests: 9 / 9 passing.

The gap Claude cannot close remotely is real-browser rendering + the live
backend path — Part 1 and Part 2 above cover exactly that.

---

## Known blocker (unchanged)

Ask Resilytics quality can't be fully validated until the Gemini API quota
tier is resolved. Until then step 9 falls back to deterministic templates.
```

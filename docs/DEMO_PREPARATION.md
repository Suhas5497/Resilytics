## Demo Preparation

Use the tenant-scoped demo-state helper to reset or seed a repeatable demo workspace without deleting users or login credentials.

From the `backend` directory:

```powershell
..\.venv\Scripts\python.exe .\scripts\demo_state.py list-companies
```

Reset one tenant back to a zero-data onboarding state:

```powershell
..\.venv\Scripts\python.exe .\scripts\demo_state.py reset-demo-tenant --company-id 1
```

Prepare a sample-data demo state:

```powershell
..\.venv\Scripts\python.exe .\scripts\demo_state.py prepare-demo-state --company-id 1 --preset sample-data
```

Prepare a live-data demo state from a local file:

```powershell
..\.venv\Scripts\python.exe .\scripts\demo_state.py prepare-demo-state --company-id 1 --preset live-data --file "E:\data\demo.csv"
```

To skip the interactive confirmation prompt, add:

```powershell
--yes
```

Optional environment variable:

```text
DEMO_LIVE_DATASET_PATH=E:\data\demo.csv
```

If `DEMO_LIVE_DATASET_PATH` is set, the live-data preset can be run without `--file`.

What the reset clears for the selected tenant:
- uploaded dataset versions
- warehouse fact/dimension data tied to the company
- cached intelligence snapshots
- scenario and shock runs
- decision memory / reports
- assistant traces and async jobs
- connector registrations and health state

What the reset preserves:
- company record
- users and login credentials
- general app configuration

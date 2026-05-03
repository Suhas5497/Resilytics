# Resilytics Decision-Grade Demo Dataset

- CSV: `E:\Academic Year\resilytics\backend\app\data\resilytics_decision_grade_sales_demo.csv`
- Ground truth: `E:\Academic Year\resilytics\backend\app\data\resilytics_decision_grade_ground_truth.json`
- Resilytics cross-check: `E:\Academic Year\resilytics\backend\app\data\resilytics_decision_grade_resilytics_crosscheck.json`

## Core totals

- Rows: 1188
- Date range: 2025-07-01 to 2026-03-31
- Total revenue: 13350527.14
- Total profit: 8155116.13
- Profit margin: 61.08%

## Main business signals

- SKU dependency: Resilytics Enterprise Suite generates 78.07% of revenue.
- Regional gap: South leads revenue while East trails at 4.4% share.
- Customer concentration: top 10% customers contribute 71.14% of revenue.
- Growth opportunity: Scenario Planning and West show the strongest late-period growth.

## Resilytics cross-check

- Top city: Chennai
- Composite intelligence dominant risk: sku_dependency_risk
- Recommended decision: Reduce hero-SKU dependency via cross-sell bundles and portfolio mix expansion.
- Forecast expected 3M revenue: 7594257.35
- Forecast confidence label: calibrated

## Upload command

```powershell
..\.venv\Scripts\python.exe .\scripts\demo_state.py prepare-demo-state --company-id 1 --preset live-data --file "E:\Academic Year\resilytics\backend\app\data\resilytics_decision_grade_sales_demo.csv" --yes
```

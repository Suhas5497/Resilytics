# Resilytics End-to-End Guide

This guide explains how to use Resilytics from start to finish.

It is written in simple language and organized around the 3 main user roles:

- `Admin`
- `Analyst`
- `Executive`

It also explains the full feature flow:

- onboarding
- data upload
- activation
- business health
- risk drivers
- shock simulation
- decision scenarios
- ask Resilytics
- reports
- decision ledger
- dataset versions
- snapshot history
- drift monitoring
- model governance
- alerts
- operations
- subscription

## 1. What Resilytics does

Resilytics turns raw company data into decision-ready business intelligence.

In simple words:

1. You upload or connect company sales data.
2. The platform cleans and models the data.
3. It calculates business health, risk, and trend signals.
4. It tests downside events with shock simulation.
5. It compares strategy options.
6. It gives executive reports and decision support.

Resilytics is not only a dashboard. It is a decision workflow.

## 2. The full journey from 0 to 100

This is the normal product journey:

1. Admin enters the workspace.
2. Admin starts with `Get Started`.
3. Admin uploads a file or connects a source.
4. Resilytics previews the file and maps fields.
5. Admin validates the dataset.
6. Resilytics builds the company model.
7. Admin checks trust, quality, and rejected rows.
8. Admin activates the dataset.
9. Analyst reviews versions, snapshots, drift, and reports.
10. Executive uses Business Health, Risk Drivers, Shock Simulator, Decision Scenarios, and Ask Resilytics.
11. Reports are exported and decisions are logged.
12. Admin keeps the system healthy with governance, alerts, operations, and subscription controls.

## 3. Role overview

### Admin

Main goal:

- set up the workspace
- load or replace data
- manage system controls
- keep the platform reliable

Main pages:

- `Get Started`
- `Activation Complete`
- `Data Upload`
- `Dataset Versions`
- `Snapshot History`
- `Drift Monitoring`
- `Model Governance`
- `Alerts`
- `Operations`
- `Subscription`

### Analyst

Main goal:

- review data quality
- inspect evidence
- compare versions and trends
- prepare structured decision support

Main pages:

- `Data Upload`
- `Snapshot History`
- `Dataset Versions`
- `Drift Monitoring`
- `Reports`
- `Decision Ledger`

### Executive

Main goal:

- understand current business condition
- see what is creating risk
- test downside scenarios
- compare possible actions
- export decision-ready summaries

Main pages:

- `Business Health`
- `Risk Drivers`
- `Shock Simulator`
- `Decision Scenarios`
- `Ask Resilytics`
- `Reports`

## 4. Recommended end-to-end working order

If you want to use the whole product correctly, follow this order:

1. `Get Started`
2. `Data Upload` or connector setup
3. `Activation Complete`
4. `Dataset Versions`
5. `Snapshot History`
6. `Business Health`
7. `Risk Drivers`
8. `Shock Simulator`
9. `Decision Scenarios`
10. `Ask Resilytics`
11. `Reports`
12. `Decision Ledger`
13. `Drift Monitoring`
14. `Model Governance`
15. `Alerts`
16. `Operations`
17. `Subscription`

## 5. Admin guide

### Step 1. Open Get Started

Use this page when the tenant is new or when you want to replace sample data with real company data.

Admin can:

- load a sample dataset for demo
- upload a CSV, XLSX, or XLS file
- connect a supported source

Use sample mode when:

- you want to show the product flow
- you are giving a demo
- live company data is not ready

Use live company data when:

- you want real business results
- you want real RDI, risk, and reports

### Step 2. Upload or connect data

Best file type:

- sales transaction data with date, product, quantity, price, revenue, and city or region

What Admin should do:

1. choose file upload or connector
2. preview the data
3. check field mapping
4. validate the dataset
5. run the upload analysis

Admin should watch for:

- missing required columns
- wrong date formats
- empty product names
- duplicate rows
- invalid numeric values

### Step 3. Review Activation Complete

This page confirms that the company model is ready.

It explains:

- what dataset was activated
- how many rows were modeled
- what date range is covered
- what capabilities are now unlocked

At this point the workspace is ready for:

- Business Health
- Risk Drivers
- Shock Simulator
- Decision Scenarios
- Reports

### Step 4. Manage Data Upload

`Data Upload` is useful when Admin wants to rerun or manage ingestion directly.

Use it for:

- replacing the active dataset
- appending data when needed
- checking immediate trust and ingestion output

Important:

- `replace` means the live dataset is replaced
- old version history can still remain in `Dataset Versions`

### Step 5. Review Dataset Versions

This page is one of the most important admin and analyst pages.

It shows:

- version history
- source file name
- modeling coverage
- rejected rows
- trust status
- active or archived state

Admin can:

- compare versions
- inspect quality
- download rejected row report
- activate an older version
- delete archived versions
- clear old archived versions

How to use it:

1. keep the best version as `Active`
2. inspect any `Warning` or `Critical` version
3. download the rejected row report if needed
4. remove old archived versions if they are no longer needed

### Step 6. Use Snapshot History

This page shows history over time.

It helps Admin and Analyst see:

- historical RDI trend
- model lineage
- dataset version timeline

Use it when you want to answer:

- is the business improving or weakening?
- when did the score change?
- did a dataset change affect the model output?

### Step 7. Use Drift Monitoring

This page checks whether model behavior or score behavior is drifting over time.

Use it to detect:

- changing patterns
- unusual shifts
- confidence decline
- data behavior changes

Admin should use this page after new uploads, major business changes, or repeated recalculations.

### Step 8. Use Model Governance

This page is for model review and control.

It helps Admin explain:

- how the executive frame is built
- how RDI is moving across time
- whether current outputs still look stable and defensible

Use this when preparing:

- governance review
- audit-style discussion
- model confidence review

### Step 9. Use Alerts

This page lets Admin manage alert rules and alert events.

Use it to:

- create threshold rules
- evaluate rules
- watch for critical conditions
- acknowledge or review alert events

Good examples:

- RDI drops too low
- drift becomes too high
- risk exceeds threshold

### Step 10. Use Operations

This is the admin control panel.

It is used for:

- backend operations
- recompute actions
- pipeline actions
- ingestion-related operations
- snapshot generation

Important:

- some actions require both admin access and `x-internal-api-key`
- use this page carefully because it can trigger real system actions

### Step 11. Use Subscription

This page is for plan and status administration.

Admin can:

- review current company plan
- update plan
- update subscription status

This also requires the internal API key for admin updates.

## 6. Analyst guide

The analyst role focuses on data quality, evidence, and review.

### Analyst daily workflow

1. open `Dataset Versions`
2. review trust, rejected rows, and quality
3. open `Snapshot History`
4. review trend direction and important changes
5. open `Drift Monitoring`
6. confirm the model still looks stable
7. open `Reports`
8. prepare evidence for executive discussion
9. open `Decision Ledger`
10. review what strategy or simulation decisions already happened

### How Analyst should use each page

#### Dataset Versions

Focus on:

- coverage
- rejection rate
- top rejection reason
- active version

#### Snapshot History

Focus on:

- whether RDI is rising or falling
- whether changes match business events
- whether score jumps happened after a version change

#### Drift Monitoring

Focus on:

- whether outputs are still consistent
- whether there is unusual movement
- whether trust or stability is weakening

#### Reports

Focus on:

- executive story
- evidence consistency
- whether charts and narrative support the same conclusion

#### Decision Ledger

Focus on:

- what decisions were simulated
- what options were ranked
- what outcomes were expected

## 7. Executive guide

The executive flow is the core product story.

### Executive daily workflow

1. open `Business Health`
2. understand current business condition
3. open `Risk Drivers`
4. identify what is causing weakness or pressure
5. open `Shock Simulator`
6. test a downside event
7. open `Decision Scenarios`
8. compare response options
9. open `Ask Resilytics`
10. ask for explanation or next action
11. open `Reports`
12. export the summary for board or leadership review

### Business Health

This is the main executive verdict page.

It answers:

- how healthy is the business now?
- is the company stable or fragile?
- what is the current overall posture?

Use this page first.

### Risk Drivers

This page explains what is creating risk.

It answers:

- what is pulling the score down?
- where is concentration, operational, or growth risk coming from?
- what changed underneath the main score?

Use this page after Business Health.

### Shock Simulator

This page answers:

- what happens if something bad occurs?

Example shock types:

- revenue decline
- customer churn
- top product demand collapse
- price change
- cost increase
- marketing budget reduction

How to use it:

1. write the executive question
2. choose the shock type
3. set percentage change
4. set horizon days
5. set iterations
6. run the simulation
7. review probability distribution
8. review ranked mitigation options
9. move into Decision Scenarios

### Decision Scenarios

This page compares strategic options.

It answers:

- what should we do next?
- which strategy looks strongest?
- which option reduces downside risk best?

Use it after a shock run or after reviewing risk drivers.

### Ask Resilytics

This is the decision copilot.

Use it when the executive wants:

- a plain-language explanation
- a next-step recommendation
- a routing suggestion to the right module
- a quick question answered from the current workspace context

Best example questions:

- What is the biggest risk right now?
- Why is the score falling?
- What happens if revenue drops 20%?
- Which strategy should leadership consider first?

### Reports

This page packages the story for leadership.

Use it when you need:

- executive decision briefing
- export-ready summary
- charts and evidence for meetings
- PDF output

## 8. Feature-by-feature quick guide

### Get Started

- use first for onboarding
- good for sample or live data start

### Activation Complete

- confirms the workspace is ready
- good first stop after successful upload

### Business Health

- best first executive page
- gives overall verdict

### Risk Drivers

- explains why the verdict looks the way it does

### Shock Simulator

- tests downside events

### Decision Scenarios

- ranks possible responses

### Ask Resilytics

- explains and routes

### Reports

- exports the final story

### Decision Ledger

- stores decisions and scenario history

### Data Upload

- direct ingestion management

### Snapshot History

- historical trend and lineage

### Dataset Versions

- quality, trust, version history, and rollback

### Drift Monitoring

- model stability and movement

### Model Governance

- governance and executive framing review

### Alerts

- threshold monitoring and notifications

### Operations

- system control actions

### Subscription

- plan and status management

## 9. The 4 interface layers

Many executive pages follow a 4-layer structure.

### Layer 1 - Executive Verdict

This is the top conclusion.

It tells the user:

- what the business condition is
- what the current decision posture is

### Layer 2 - Structural Driver Overview

This shows what is driving the result.

It tells the user:

- what components are pushing the score up or down
- which structural drivers matter most

### Layer 3 - Interpretation Rail

This helps explain the result in business language.

It tells the user:

- how to interpret the evidence
- how to connect evidence to decision meaning

### Layer 4 - Strategic Simulation and Forward Intelligence

This is the forward-looking layer.

It tells the user:

- what could happen next
- what downside scenarios look like
- what strategic options should be considered

## 10. Important meanings in simple language

### RDI

`RDI` means `Revenue Durability Index`.

Simple meaning:

- how durable, stable, and survivable the revenue base looks

Higher RDI usually means:

- better balance
- lower fragility
- better resilience

Lower RDI usually means:

- more fragility
- more dependency risk
- more downside exposure

### Trust status

#### Healthy

- the dataset looks good
- the model can rely on it better

#### Warning

- the dataset is usable but has issues
- review rejected rows, coverage, or mapping

#### Critical

- the dataset has serious quality or modeling issues
- do not trust major decision outputs until fixed

### Drift

Drift means the pattern is changing over time.

Simple meaning:

- what used to be stable may now be moving in a new direction

### Confidence

Confidence tells you how strongly the system trusts the output.

### Stale

Stale means the data or result is too old and should be refreshed.

## 11. Good role handoff

### Admin to Analyst

Admin should hand over:

- active dataset confirmed
- trust checked
- version selected
- activation completed

### Analyst to Executive

Analyst should hand over:

- clean evidence
- important changes
- main risk drivers
- scenario-ready context

### Executive to Admin

Executive may request:

- refresh data
- rerun simulation
- compare a different version
- export a new report

## 12. Best practice demo flow

If you want to demo the whole product end to end:

1. Admin opens `Get Started`
2. load sample data or upload sales CSV
3. show preview and validation
4. activate the dataset
5. open `Dataset Versions`
6. explain trust and quality
7. open `Snapshot History`
8. explain historical RDI
9. open `Business Health`
10. explain current verdict
11. open `Risk Drivers`
12. explain what is causing risk
13. open `Shock Simulator`
14. run a revenue decline example
15. show distribution and mitigation ranking
16. open `Decision Scenarios`
17. compare options
18. open `Ask Resilytics`
19. ask for next action
20. open `Reports`
21. export the executive summary
22. open `Alerts`, `Model Governance`, and `Operations` as the admin closeout

## 13. Simple troubleshooting

### If upload fails

- check file columns
- check date format
- check missing values
- check rejected row report

### If trust is warning or critical

- review `Dataset Versions`
- review quality
- inspect rejected rows
- upload a cleaner file

### If simulation keeps running

- refresh the page
- retry the run
- make sure the queue worker is running

### If reports look weak

- check whether the tenant is still in sample mode
- check data coverage
- check trust status
- check drift and snapshots

## 14. Where to read the full manual

The repo already contains the longer manual here:

- `docs/Resilytics_User_Manual.html`
- `docs/Resilytics_User_Manual.pdf`

This Markdown guide is the fast working version for day-to-day use inside the repo.

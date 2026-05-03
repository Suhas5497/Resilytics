# Resilytics Engineering Book (55-Page Technical Edition)

Author: Resilytics Engineering Collaboration  
Version: 1.0  
Scope: End-to-end architecture, code logic, tradeoffs, and improvement roadmap.

How to use this document:
- This manuscript is structured as a 55-page book in Markdown.
- Each page contains: what the code does, advantages, disadvantages, and practical improvements.
- To export as PDF with page breaks, use any Markdown-to-PDF tool that supports `\newpage`.

\newpage

## Page 01 - Product Mission and System Intent

Resilytics is built as an intelligent business backend that converts raw commerce activity into decision-grade intelligence. The central idea is to ingest data from multiple sources, normalize it into a canonical business model, compute KPI and resilience indicators, and expose intelligence modules that generate explainable recommendations. The current repository already combines data warehousing, risk scoring, forecasting, drift detection, scenario simulation, and policy orchestration inside one cohesive service.

Advantages:
- Strong single-platform vision from ingestion to executive narrative.
- Clear focus on measurable outputs such as RDI, risk classes, and policy recommendations.
- Built-in multi-company tenancy model through `company_id` across fact tables.

Disadvantages:
- Intelligence depth is uneven across modules; some parts are mature, others are still thin.
- A single backend service owns many concerns, which increases coupling.
- Documentation historically lagged behind implementation changes.

How to improve:
- Separate platform layers formally: ingestion, analytics core, intelligence, control plane.
- Define product-level SLAs: ingestion latency, snapshot freshness, API reliability.
- Add architecture decision records (ADR) for every major model and security decision.

\newpage

## Page 02 - Repository and Folder Topology

The backend follows a service-centric layout under `backend/app`. The most important roots are `api/v1` for HTTP surfaces, `models` for SQLAlchemy entities, `services` for computation and orchestration, `migrations` for schema evolution, and `scripts` for operational entrypoints. This structure is practical for a fast-moving monolith and gives good discoverability for a small team.

Key paths:
- `backend/app/main.py`
- `backend/app/api/v1`
- `backend/app/models`
- `backend/app/services`
- `backend/app/migrations/runner.py`
- `backend/scripts`

Advantages:
- Predictable route-to-service flow.
- Models and business logic are not mixed in route handlers.
- Migration runner gives deterministic schema evolution.

Disadvantages:
- A few service modules are very large and carry too many responsibilities.
- `services/intelligence` can become a dumping zone without strict boundaries.
- API versioning exists, but compatibility policy is not documented in detail.

How to improve:
- Split large service files by domain and capability.
- Add module ownership map (team or maintainer per directory).
- Add `docs/ARCHITECTURE_MAP.md` generated from file metadata.

\newpage

## Page 03 - Runtime Architecture in Docker

The runtime model uses three primary containers: PostgreSQL (`db`), API backend (`backend`), and async worker (`worker`). API handles synchronous requests, while `worker` drains DB-backed jobs. This is a good baseline for production-style processing where expensive operations are decoupled from request lifecycle.

Key file:
- `docker-compose.yml`

Advantages:
- Clear separation between request handling and background execution.
- Healthchecks and dependency ordering reduce startup race conditions.
- Worker can scale independently for ingestion-heavy workloads.

Disadvantages:
- Current queue backend is DB-only; high throughput will stress transactional workload.
- Single database serves OLTP + analytics + queue metadata.
- Local compose defaults may mask production bottlenecks.

How to improve:
- Move queue lease/rate counters to Redis for predictable performance.
- Add read replicas and optionally warehouse separation for heavy analytics.
- Define resource requests/limits and autoscaling policy for API and worker.

\newpage

## Page 04 - Request Lifecycle and Control Plane

The API request path is centralized in `backend/app/main.py` using middleware for request ID, security decisioning, response hardening, and audit events. This improves consistency because every endpoint gets common controls. Standard headers like `x-content-type-options` and `x-frame-options` are set globally.

Advantages:
- Strong centralization of cross-cutting concerns.
- Security controls are applied before route logic.
- Request-level observability through logs and `x-request-id`.

Disadvantages:
- Middleware stack can become heavyweight if too many checks are added.
- In-memory counters are process-local and reset on restart.
- Some control-plane policies are env-driven but not formally validated at boot.

How to improve:
- Add startup config validation with fail-fast for invalid security envs.
- Introduce structured logging JSON format for SIEM compatibility.
- Separate lightweight L7 controls from expensive checks using staged middleware.

\newpage

## Page 05 - Authentication and Token Strategy

Authentication is implemented in `backend/app/auth.py` and `backend/app/api/v1/auth_routes.py`. Password hashing uses PBKDF2 with configurable iterations, with legacy plaintext upgrade path guarded and converted on successful login. JWT tokens include `sub`, `role`, and `company_id` claims.

Advantages:
- No plaintext password storage in normal flow.
- Controlled migration path for legacy hashes.
- Lockout integration and audit logging in login route.

Disadvantages:
- Stateless JWT means no server-side revocation list by default.
- Token claims are minimal and do not include session ID or token version.
- No refresh-token rotation model yet.

How to improve:
- Add token version column on user and include it in JWT to support instant revocation.
- Introduce refresh token family with rotation and replay detection.
- Add anomaly detection: impossible travel, unusual lockout bursts.

\newpage

## Page 06 - Authorization and Role Enforcement

Role checks are handled by `require_admin` and route-level dependency injection. Sensitive operations further require internal API key (`require_internal_api_key`) where appropriate. This dual-gate pattern is strong for high-risk routes such as ingestion writes, policy execution, and operational control endpoints.

Advantages:
- Explicit security posture per endpoint.
- Separation between user-level auth and internal operational permissions.
- FastAPI dependency model keeps handlers clean.

Disadvantages:
- Internal API key is static shared secret unless rotated externally.
- Fine-grained permission model (RBAC/ABAC) is not yet implemented.
- Tenant admin and platform admin boundaries can be sharper.

How to improve:
- Replace static internal key with mTLS or signed service tokens.
- Add scoped permissions (`kpi.write`, `policy.run`, `shopify.sync`) in user claims.
- Add authorization audit matrix that maps each route to required roles/scopes.

\newpage

## Page 07 - Security Middleware and Header Hardening

`main.py` middleware currently applies request decisioning and response hardening headers globally. This architecture is correct because security posture should default to secure and then carve out exceptions, not the opposite.

Advantages:
- Global protections avoid per-route omissions.
- Uniform request IDs improve debugging and incident triage.
- Security audit events can be emitted from one place.

Disadvantages:
- Missing CSP and strict transport policy headers for complete browser hardening.
- Header policy is static and not profile-aware by environment.
- No explicit host header validation at app level.

How to improve:
- Add `Content-Security-Policy`, `Strict-Transport-Security`, and `Permissions-Policy`.
- Enforce allowed hosts via reverse proxy and app-level validation.
- Publish a hardened baseline profile: dev, staging, production variants.

\newpage

## Page 08 - WAF Signature Layer

`backend/app/security_controls.py` includes WAF checks for suspicious payloads, malicious user agents, path/query signatures, and content-length limits. URL-decoded checks are now included, improving detection of encoded attack strings.

Advantages:
- Fast inline protection against common automated attacks.
- Works before endpoint execution.
- Low operational overhead for small teams.

Disadvantages:
- Signature-based WAF has false positives/false negatives by nature.
- Regex updates need disciplined testing to avoid production breakage.
- Not a full replacement for edge WAF.

How to improve:
- Add rule versioning and allow-list exceptions per route.
- Ship blocked-sample telemetry to improve signatures safely.
- Deploy managed edge WAF and keep app WAF as defense-in-depth.

\newpage

## Page 09 - Rate Limiting and Lockout Strategy

Rate limiting operates with global and auth-specific windows in `SecurityControlCenter`, and user lockout logic exists in auth routes. Trusted proxy CIDR handling was introduced so `X-Forwarded-For` is only trusted when source is known proxy.

Advantages:
- Multi-layer anti-abuse: request rate + account lockout.
- Auth-specific thresholds protect login surface.
- Bucket cleanup and max key controls reduce memory abuse risk.

Disadvantages:
- Still process-local in-memory counters.
- No distributed consensus for multi-instance deployments.
- No user-agent/device fingerprint dimension for nuanced throttling.

How to improve:
- Move counters to Redis with sliding-window or token-bucket algorithm.
- Add global abuse scoring across IP, account, tenant, and endpoint.
- Emit `Retry-After` consistently and document client backoff behavior.

\newpage

## Page 10 - Audit Event Architecture

Audit writes are handled by `write_audit_event` and `safe_write_audit_event`, with persistence in `fact_audit_event`. Login failures/successes, WAF blocks, and privacy actions can be tracked for compliance and incident response.

Advantages:
- Dedicated audit fact table with indexed dimensions.
- Centralized service-level helper functions.
- Reduced silent failure risk with logger exception handling.

Disadvantages:
- Event taxonomy is still evolving and not yet strictly standardized.
- No append-only cryptographic integrity chain for tamper evidence.
- Retention and archival policy is not codified.

How to improve:
- Define audit schema contract (`actor`, `action`, `resource`, `outcome`, `context`).
- Add immutable external sink (SIEM or object storage with checksum chain).
- Implement retention policy and legal hold support.

\newpage

## Page 11 - Compliance Domain and Legal Controls

GDPR/CCPA controls are represented through company-level flags and privacy request ledger. Core tables include `fact_privacy_request` and compliance columns in `companies` and `users`. This provides a practical baseline for privacy operation tracking.

Advantages:
- Request history is queryable and linked to user/company.
- Do-not-sell state is explicit.
- Export/delete operations are implemented in service layer.

Disadvantages:
- Legal workflow orchestration (approval, SLA timers, case states) is minimal.
- Data classification and purpose limitation are not formalized.
- Cross-system propagation is outside current scope.

How to improve:
- Add DSAR case management state machine with deadlines and assignees.
- Build data map inventory by table/column sensitivity class.
- Add privacy impact assessment template for each new data source.

\newpage

## Page 12 - Privacy Service Flow

`backend/app/services/compliance/privacy_service.py` handles export, request history, do-not-sell, and account anonymization. Export packages user and company profile with core counts, then persists request record. Delete anonymizes account identity and revokes practical access path.

Advantages:
- Simple implementation with immediate operational utility.
- Request bookkeeping is automatic.
- Easy to extend with additional request types.

Disadvantages:
- Export payload currently focuses on selected datasets, not full legal corpus.
- Deletion is anonymization-centric, not guaranteed hard erase across all facts.
- No asynchronous DSAR pipeline for large tenants.

How to improve:
- Add asynchronous export bundle generation for heavy accounts.
- Create policy-driven erase/anonymize matrix per table.
- Add signed export artifacts and secure download expiry.

\newpage

## Page 13 - Company and User Data Models

`models/company.py` and `models/user.py` are tenant identity anchors. Company stores integration and subscription attributes; user stores credential hash, role, lockout metadata, and timestamps. These models are the trust root for tenancy and authorization.

Advantages:
- Compact schema with practical fields for SaaS management.
- Login telemetry fields improve security monitoring.
- Company model supports integration credentials and compliance flags.

Disadvantages:
- No explicit soft-delete lifecycle for users beyond role mutation.
- No membership table for multi-user organizations with granular roles.
- No MFA secret storage and status fields.

How to improve:
- Add `company_membership` with role scopes and invitation lifecycle.
- Add MFA fields and mandatory policy for admin roles.
- Add account lifecycle states: active, suspended, disabled, deleted.

\newpage

## Page 14 - Warehouse Dimensions: Product

`models/dim_product.py` stores product identity per company and powers product-level concentration analytics. Ingestion maps canonical `sku_id` into product dimension and resolves IDs for fact insertion.

Advantages:
- Tenant-scoped product identity.
- Efficient joins for product concentration metrics.
- Compatible with canonical feature mapping.

Disadvantages:
- Product attributes are minimal (category, lifecycle, brand not present).
- No SCD strategy for changing product metadata.
- No surrogate-natural key bridging table for multi-source product IDs.

How to improve:
- Add optional product attributes and source lineage.
- Implement SCD Type 2 for key descriptive fields.
- Add product identity resolution module for cross-source unification.

\newpage

## Page 15 - Warehouse Dimensions: Region

`models/dim_region.py` supports geography analytics and concentration risk by city/region. Ingestion creates missing regions lazily during load and attaches region IDs to fact rows.

Advantages:
- Straightforward model for city-level KPI analysis.
- Enables HHI-style geographic concentration measurement.
- Low ingestion friction.

Disadvantages:
- Region normalization is weak (city spelling variants, locale mismatch).
- No hierarchy (city-state-country-zone) out of the box.
- No geocoding validation pipeline.

How to improve:
- Add normalization dictionary and fuzzy matching.
- Store hierarchical geographic keys and ISO standards.
- Add optional geospatial coordinates for map analytics.

\newpage

## Page 16 - Warehouse Dimensions: Time

`models/dim_time.py` captures date decomposition used by trend and seasonal analytics. Current pattern stores date-grain rows and fact-level `hour_of_day` for precise intraday segmentation.

Advantages:
- Good balance between day-grain dimension and fact intraday field.
- Supports monthly trend and weekly/weekday seasonality.
- Avoids tenant contamination risk by storing hour in fact.

Disadvantages:
- Timezone normalization rules are not explicit in all ingestion sources.
- Fiscal calendar support is absent.
- Holiday/event calendar not integrated.

How to improve:
- Add tenant timezone policy and conversion hooks.
- Add fiscal period columns and configurable fiscal year start.
- Integrate calendar overlays for promo/holiday analysis.

\newpage

## Page 17 - Fact Sales Contract

`models/fact_sales.py` is the core transaction fact with quantity, price, revenue, margin, hour-of-day, and row hash for dedup. Constraints and indexes support quality and performance, while ingestion enforces contract filtering.

Advantages:
- Commercially meaningful data contract (`quantity > 0`, etc.).
- Dedup key support with `row_hash`.
- Indexes for company/time/hour analytics.

Disadvantages:
- Revenue is row-level only; order/session context is limited.
- Customer dimension is optional and often null.
- High write volume may need partitioning over time.

How to improve:
- Add partitioning by company/date for scale.
- Add order-level surrogate keys where source supports it.
- Track source file and ingestion metadata for lineage diagnostics.

\newpage

## Page 18 - Fact Daily Revenue

`fact_daily_revenue` provides pre-aggregated daily metrics used by forecast and drift services. This reduces repeated heavy scans on raw fact tables and stabilizes intelligence runtime cost.

Advantages:
- Efficient daily trend retrieval.
- Better performance for forecast and drift windows.
- Simplifies rolling analytics.

Disadvantages:
- Recompute semantics need strict idempotency and watermarking.
- Late-arriving data can require backfill policy.
- No explicit freshness SLA checks in API response.

How to improve:
- Add incremental recompute with date watermark.
- Add freshness metadata endpoint per tenant.
- Persist recompute checksum to detect unexpected drift in aggregates.

\newpage

## Page 19 - Fact KPI Snapshot

`fact_kpi_snapshot` stores daily model outputs with model versioning. Snapshot generation updates or inserts rows by `(company, date, model_version)` enabling historical model comparison.

Advantages:
- Versioned KPI history.
- Supports daily risk trend and executive reporting.
- Concurrency-safe fallback exists in snapshot service.

Disadvantages:
- Snapshot payload is scalar-heavy; explanation metadata is not fully persisted.
- No compact model artifact reference.
- Model governance fields (owner, approval state) are not present.

How to improve:
- Add explanation JSON and top drivers per snapshot.
- Add model registry reference fields.
- Add governance metadata for audit and reproducibility.

\newpage

## Page 20 - Fact Decision Log

`fact_decision_log` captures simulation intent and outcomes over time, including prediction and evaluation fields. This table enables feedback learning loops and model calibration based on real-world outcomes.

Advantages:
- Foundation for self-improving decision intelligence.
- Supports error metrics and directional accuracy.
- Enables adaptive weight tuning from empirical performance.

Disadvantages:
- Decision taxonomy is still loosely structured.
- Some fields may remain sparsely populated without disciplined pipelines.
- Evaluation window assumptions may vary by business type.

How to improve:
- Define strict decision schema and validation.
- Add scheduled completeness checks on evaluation fields.
- Support decision cohorts (campaign, pricing, inventory, channel).

\newpage

## Page 21 - Fact Model Weight

`fact_model_weight` stores adaptive component weights over time. This allows the platform to move from fixed scoring rules toward data-informed weight regimes, and gives visibility into how model behavior evolves.

Advantages:
- Historical trace of weighting policy.
- Supports explainability and governance.
- Enables rollback or comparison between weight regimes.

Disadvantages:
- Weight reliability metric is still basic.
- No confidence interval stored per weight.
- No explicit regime-switch marker.

How to improve:
- Store posterior intervals for each weight.
- Add regime tags (growth-heavy, stability-heavy, crisis mode).
- Add drift-triggered automatic regime transition logs.

\newpage

## Page 22 - Fact Model Drift

`fact_model_drift` records distribution and behavior drift indicators such as KL divergence and variance shifts. It is essential to prevent intelligence decay in long-running systems.

Advantages:
- Formal drift record with alert flags.
- Persisted evidence for operational review.
- Integrates with controller and monitoring layers.

Disadvantages:
- Drift score formula is heuristic and currently static.
- Thresholds are global and may not fit each tenant stage.
- External context (market seasonality) is not yet included.

How to improve:
- Calibrate drift models by industry cohort.
- Add adaptive thresholding based on historical false alert rates.
- Include external covariates to reduce false positives.

\newpage

## Page 23 - Async Job Ledger

`fact_async_job` is the durable queue state table. Jobs are created by API and consumed by worker using leasing semantics (`lock_owner`, `lease_until`, `attempts`), enabling resilient long-running tasks.

Advantages:
- Durable queue visibility directly in SQL.
- Retry and lease metadata available for control.
- Easy to expose status endpoints to frontend.

Disadvantages:
- DB queue can become contention hotspot at large scale.
- Priority scheduling and backoff strategy are minimal.
- Dead-letter queue concept is implicit, not formalized.

How to improve:
- Add priority column and fair scheduling policy.
- Add explicit dead-letter status and requeue workflow.
- Move execution orchestration to dedicated queue broker when scale demands.

\newpage

## Page 24 - Ingestion Run and Issue Tracking

`fact_ingestion_run` and `fact_ingestion_issue` provide structured observability for data quality and pipeline outcomes. Every load can be measured by input/output/skipped counts and categorized warnings/errors.

Advantages:
- Strong operational transparency for ingestion quality.
- Enables root-cause analysis by run ID.
- Good fit for dashboarding and support workflows.

Disadvantages:
- Issue taxonomy can become inconsistent without governance.
- No automated severity escalation policy yet.
- Cross-run anomaly detection is not yet implemented.

How to improve:
- Standardize issue type enum with ownership.
- Add automated incident triggers for repeated high-severity issues.
- Build run-quality trend dashboard per tenant and source type.

\newpage

## Page 25 - Shopify Marketplace Domain Models

Models under `shopify_app*` capture external marketplace entities: apps, categories, benefits, pricing plans, features, and reviews. This domain is isolated from transactional warehouse facts, which is a correct architectural decision.

Advantages:
- Domain separation avoids contaminating core sales warehouse.
- Rich external intelligence source for product strategy.
- Idempotent ingestion by external IDs and hashes.

Disadvantages:
- Large review volume can stress storage and query patterns.
- Text fields are not yet semantically indexed for NLP pipelines.
- Relation freshness depends on ingestion schedule.

How to improve:
- Add text search index and sentiment pipeline.
- Build compaction/archival policy for old review snapshots.
- Add source freshness indicators per table.

\newpage

## Page 26 - Migration Governance Strategy

`migrations/runner.py` provides versioned schema changes with idempotent operations. Advisory lock and conflict-safe insertion strengthen multi-instance safety during deployments.

Advantages:
- Versioned migration history in `schema_migrations`.
- Postgres advisory lock prevents parallel migration races.
- `ON CONFLICT DO NOTHING` supports idempotent apply behavior.

Disadvantages:
- SQL-in-code runner can become hard to maintain at larger scale.
- No migration dry-run report artifact.
- Rollback policy is implicit.

How to improve:
- Add migration linter and drift checker in CI.
- Consider Alembic for structured revision management if team grows.
- Add runbook section for rollback and hotfix migrations.

\newpage

## Page 27 - Database Initialization Pattern

Startup executes migrations with retries and then recovers orphan jobs. This avoids service crash loops during cold starts and handles stale running jobs after restarts.

Advantages:
- Practical resilience in containerized startup environments.
- Automated orphan cleanup reduces manual recovery burden.
- Retry logic handles transient DB readiness issues.

Disadvantages:
- Retry loop can hide persistent misconfiguration if logs are ignored.
- Startup workload can increase application boot time.
- No explicit startup metric for migration duration.

How to improve:
- Emit startup phase metrics and alerts.
- Add clear fail-fast mode for production if migration cannot complete.
- Separate migration job as pre-deploy step for stricter change control.

\newpage

## Page 28 - Ingestion Service: End-to-End Flow

`services/warehouse/ingestion_service.py` accepts DataFrame inputs, builds canonical features, applies validation and contract filters, resolves dimension IDs, deduplicates by hash, and bulk inserts new fact rows.

Advantages:
- Robust pipeline from raw input to governed facts.
- Contract filtering and issue tracking improve data quality.
- Batch inserts and hash dedup improve scalability and idempotency.

Disadvantages:
- Heavy DataFrame operations may require memory tuning on large batches.
- Some source-specific assumptions can still leak into general flow.
- Error categorization can be expanded for better operator guidance.

How to improve:
- Add stream-based chunk ingestion for very large files.
- Add source adapters with strict schema contracts and type hints.
- Add benchmarking harness with target SLAs by row count.

\newpage

## Page 29 - Canonical Schema Contract

The canonical schema under `services/feature_store/canonical_schema.py` defines internal normalized features such as revenue, quantity, SKU, timestamp, margin, and channel fields. This is a foundational architectural move for source-independent intelligence.

Advantages:
- Decouples intelligence modules from raw source formats.
- Enables consistent scoring and forecasting logic.
- Supports incremental onboarding of new data sources.

Disadvantages:
- Canonical field semantics require strong governance.
- Mapping ambiguity can introduce silent semantic errors.
- Schema evolution policy needs versioning discipline.

How to improve:
- Add canonical schema version column in ingestion runs.
- Add mapping confidence score and validation tests per source adapter.
- Maintain schema registry docs with business definitions and examples.

\newpage

## Page 30 - Feature Builder and Mapping Registry

`feature_builder.py` handles raw-to-canonical transformation, column mapping registry, company-specific adapters, type normalization, and derived field generation. It is the translation engine between external data variability and internal deterministic logic.

Advantages:
- Flexible mapping strategy with company overrides.
- Derivation logic (revenue, margin defaults, source fallbacks) reduces friction.
- Validation object provides structured quality feedback.

Disadvantages:
- Derivation defaults can hide missing source truth if overused.
- Mapper complexity can grow quickly with new source types.
- No visual mapping diff tool for operators yet.

How to improve:
- Add mapping simulation endpoint with before/after preview.
- Add strict mode gates for production data contracts.
- Add automated mapping regression tests per tenant/source.

\newpage

## Page 31 - Deduplication and Data Integrity Strategy

Deduplication is implemented through deterministic row hashing over business-critical fields and enforced via uniqueness on `(company_id, row_hash)` in `fact_sales`. This gives idempotent ingestion behavior for retries and repeated uploads.

Advantages:
- Reliable retry safety for ingestion jobs.
- Prevents accidental double counting in KPIs.
- Lightweight implementation without external state.

Disadvantages:
- Hash signature design must be stable and carefully versioned.
- Legitimate near-duplicate business events can be collapsed if signature is too strict.
- Backfills that change transformation logic can alter hash outcomes.

How to improve:
- Introduce hash version field for migration-safe evolution.
- Add dedup diagnostics endpoint with sampled collisions.
- Provide tenant-level duplicate policy tuning for special cases.

\newpage

## Page 32 - Folder Ingestion and Multi-File Pipelines

The folder ingestion function processes CSV batches and aggregates per-file status into one summary payload. This is useful for high-volume test sets and scheduled batch data landings.

Advantages:
- Operationally simple batch mode.
- Per-file success/failure transparency.
- Reuses core ingestion engine for consistency.

Disadvantages:
- Sequential file processing can be slower for large directories.
- Error isolation is good, but recovery orchestration is manual.
- No built-in checkpointing for mid-run resume.

How to improve:
- Add configurable parallel file workers with bounded concurrency.
- Add checkpoint ledger for resumable folder ingestion.
- Add automatic quarantine folder for failed files with reason metadata.

\newpage

## Page 33 - Daily Aggregation Service

`services/warehouse/aggregation_service.py` recomputes daily revenue aggregates from fact sales. This service is central for forecast and drift modules and acts as a data mart refresh step.

Advantages:
- Keeps intelligence modules lightweight by using pre-aggregates.
- Improves query performance for repetitive daily analytics.
- Clear operational trigger points (`recompute-daily` and pipeline job).

Disadvantages:
- Full recompute can be expensive as data grows.
- Late-arriving corrections need targeted re-aggregation windows.
- Aggregate correctness depends on upstream contract enforcement.

How to improve:
- Move to incremental aggregation using watermarks.
- Add per-day checksum and count parity validation.
- Add alerting for unusual recompute delta shifts.

\newpage

## Page 34 - KPI Engine: Revenue Snapshot

`kpi_engine.py` computes revenue snapshot metrics such as total revenue, orders, quantity, average order value, average unit revenue, top product, and top city while applying valid-sales filters.

Advantages:
- Business-facing metrics are immediately usable by dashboards.
- Invalid sales row exclusion is explicit and measurable.
- Efficient summary for executive overview.

Disadvantages:
- Snapshot covers transactional lens but not customer lifecycle lens.
- No segmentation by channel out of the box.
- Heavily dependent on product/region dimensional quality.

How to improve:
- Add channel/customer segment breakdown.
- Add margin snapshot and contribution analysis.
- Add confidence indicator tied to data completeness and freshness.

\newpage

## Page 35 - KPI Engine: Monthly Trend

Monthly trend logic computes monthly revenue/orders, growth rates, and moving averages. This is the base for growth metrics and trend-driven intelligence modules.

Advantages:
- Simple and interpretable trend model.
- Includes moving average for noise reduction.
- Works as input for drift and forecast layers.

Disadvantages:
- Monthly granularity can hide short-lived shocks.
- Growth uses prior month baseline and can be unstable at low volumes.
- Seasonality decomposition is handled elsewhere, not directly in KPI trend.

How to improve:
- Add weekly trend endpoint for high-frequency monitoring.
- Add robust growth metric variants with outlier handling.
- Include confidence intervals on trend slope.

\newpage

## Page 36 - KPI Engine: Concentration and Geography

Top products and revenue-by-city calculations provide concentration metrics, including top-share and HHI indicators. These are critical for structural risk analysis.

Advantages:
- Strong risk signal from concentration measures.
- Easy to explain to operators and decision makers.
- Supports direct integration with scoring and narrative layers.

Disadvantages:
- HHI interpretation may vary by industry context.
- Product and geographic granularity can overstate concentration for sparse data.
- No benchmark context built into KPI endpoint itself.

How to improve:
- Add industry-normalized concentration benchmark ranges.
- Add confidence scaling for small sample sizes.
- Add decomposition by product family and region cluster.

\newpage

## Page 37 - KPI Engine: Hourly and Growth Metrics

Hourly distribution computes peak/off-peak, volatility, and standard deviation. Growth metrics derive average monthly growth, growth variance, and positive-growth ratio.

Advantages:
- Operational stability signals are measurable and reusable.
- Volatility insight feeds both scoring and narrative layers.
- Growth stability relationship is captured clearly.

Disadvantages:
- Hourly logic depends on reliable `hour_of_day` ingestion.
- Sparse intraday datasets can produce unstable volatility estimates.
- Growth metrics currently assume fixed observation behavior.

How to improve:
- Add minimum-data guards and quality flags in response.
- Add robust volatility estimators for sparse time bins.
- Add seasonality-adjusted growth indicators.

\newpage

## Page 38 - Scoring Engine Design

`scoring_engine.py` computes component scores (growth, stability, diversification, geographic, operational), normalizes weights, computes RDI, and outputs risk labels. It is the mathematical center of the intelligence stack.

Advantages:
- Transparent formula-based scoring.
- Modular component functions.
- Backward-compatible aliases reduce integration breakage.

Disadvantages:
- Static formulas may underfit complex business regimes.
- Some coefficients are heuristic and need calibration governance.
- Label boundaries are fixed and may not fit all industries.

How to improve:
- Introduce calibration suite against historical outcomes.
- Add model cards documenting assumptions and limitations.
- Add tenant-stage-specific label thresholds.

\newpage

## Page 39 - Adaptive Weight Service

`adaptive_weight_service.py` blends historical directional accuracy and current context confidence to produce per-company weights. This transforms RDI from fixed-weight scoring into adaptive scoring.

Advantages:
- Practical self-improvement mechanism.
- Preserves interpretability while adding adaptivity.
- Weight history persistence supports governance.

Disadvantages:
- Keyword-based component attribution is coarse.
- Accuracy metrics can be noisy for low decision volume.
- Bayesian rigor is limited in current implementation.

How to improve:
- Replace keyword attribution with structured decision taxonomy.
- Add Bayesian posterior updates with uncertainty bounds.
- Add minimum evidence thresholds before allowing weight drift.

\newpage

## Page 40 - KPI Snapshot Generation Pipeline

`kpi_snapshot_service.py` orchestrates KPI extraction, scoring, adaptive weights, risk labeling, and daily upsert. It also handles concurrency with integrity fallback on unique index collisions.

Advantages:
- One deterministic pipeline for daily model outputs.
- Model version tagging allows historical reproducibility.
- Concurrency-safe insert/update fallback improves reliability.

Disadvantages:
- Snapshot pipeline could become a long critical path as modules grow.
- Single function currently owns many concerns.
- Error semantics and retry orchestration are limited.

How to improve:
- Split into pipeline stages with explicit contracts.
- Add per-stage timing and failure metrics.
- Add replay mode for backtesting model versions.

\newpage

## Page 41 - Forward Decision Engine

`services/engines/forward_decision_engine.py` simulates scenario impacts against baseline score components and computes projected RRS deltas. It supports single-decision and portfolio-level simulation views.

Advantages:
- Clear structure for what-if analysis.
- Easy to integrate with ranking and optimization modules.
- Deterministic outputs aid explainability.

Disadvantages:
- Linear additive deltas may miss nonlinear interactions.
- Confidence and revenue adjustment factors are simplified.
- Scenario realism depends entirely on input assumptions.

How to improve:
- Add constraints and nonlinear interaction terms.
- Calibrate impact confidence using historical decision outcomes.
- Add uncertainty propagation output (range, not only point estimate).

\newpage

## Page 42 - Optimizers and Decision Orchestration

Optimizers such as `capital_optimizer`, `elite_optimizer`, and orchestration services explore strategy parameter spaces and select best objective outcomes. This converts simulation from sandbox to actionable strategy ranking.

Advantages:
- Objective-driven decision selection.
- Reusable optimization logic across strategy types.
- Supports experimentation with multiple strategy classes.

Disadvantages:
- Search strategies are mostly heuristic/grid-based.
- Objective function governance and business alignment can drift.
- Large search spaces can be computationally expensive.

How to improve:
- Add Bayesian optimization for sample-efficient exploration.
- Version objective functions and track decision policy changes.
- Add budget/risk constraints as first-class optimizer inputs.

\newpage

## Page 43 - Scenario Ranking Service

Scenario ranking (`scenario_ranking_service.py`) scores candidate decisions by expected gain adjusted by risk and downside probability. This is a strong bridge from raw simulation to policy recommendation.

Advantages:
- Risk-adjusted view matches strategic decision-making.
- Produces ranked, consumable candidate list.
- Integrates naturally with Monte Carlo simulation.

Disadvantages:
- Risk aversion parameter needs calibration per business profile.
- Downside probability is sensitive to simulation assumptions.
- Ranking can be unstable with sparse baseline data.

How to improve:
- Learn risk aversion parameter from historical executive choices.
- Add sensitivity report showing rank stability under parameter changes.
- Add guardrail that rejects strategies with low data confidence.

\newpage

## Page 44 - Decision Evaluation Feedback Loop

`decision_evaluation_service.py` compares predicted and actual outcomes for older decisions. It computes error metrics and direction accuracy to close the loop between simulation and reality.

Advantages:
- Core mechanism for self-correction.
- Enables evidence-based model tuning.
- Creates measurable feedback for trust building.

Disadvantages:
- Attribution complexity when multiple decisions overlap in time.
- Evaluation windows may not match causal lag per decision type.
- Missing baseline normalization can bias error interpretation.

How to improve:
- Add causal attribution strategy (difference-in-differences or synthetic controls).
- Decision-type-specific evaluation windows.
- Store confidence-adjusted error metrics.

\newpage

## Page 45 - Drift Detection Intelligence

`drift_service.py` computes distribution and structure shifts between windows. It combines KL divergence, HHI shifts, growth variance shift, and RDI variance shift into a drift score with alert flags.

Advantages:
- Multi-signal drift view is richer than single metric.
- Persisted drift records enable governance over time.
- Integrates with controller and dashboard surfaces.

Disadvantages:
- Composite score weights are currently heuristic.
- Drift signal can be confounded by planned seasonal changes.
- Alert thresholds are global and static by default.

How to improve:
- Per-tenant adaptive thresholds using historical baseline.
- Split structural drift vs cyclical drift classification.
- Add false-positive tracking and threshold auto-tuning.

\newpage

## Page 46 - Forecasting Intelligence

`forecast_service.py` implements trend estimation, seasonal profile, Bayesian slope shrinkage, and Monte Carlo simulation to estimate 3-month outcomes with downside probability.

Advantages:
- Balanced model complexity and interpretability.
- Includes uncertainty outputs, not only point estimate.
- Uses pre-aggregated daily revenue for efficiency.

Disadvantages:
- Random seed policy tied to date can reduce scenario diversity for repeated runs.
- External macro signals are not included.
- Regime shifts may reduce regression reliability.

How to improve:
- Add model ensembles and compare forecast skill over time.
- Integrate macro and market indicators where available.
- Add backtesting scoreboard with rolling error metrics.

\newpage

## Page 47 - Narrative and Explainability Layer

Narrative generation and explain services convert quantitative outputs into actionable executive summaries. This is necessary because intelligence adoption depends on interpretability, not just model accuracy.

Advantages:
- Human-readable decision support.
- Deterministic rule-based narrative avoids unpredictable LLM output.
- Helps leadership quickly identify risk drivers and actions.

Disadvantages:
- Rule set can become stale without periodic governance.
- Language richness and nuance are limited in deterministic templates.
- No multilingual support yet.

How to improve:
- Add narrative quality review loop with user feedback.
- Add localized output and role-specific narrative modes.
- Link each narrative statement to source metric trace IDs.

\newpage

## Page 48 - Intelligence Controller and Policy Engine

Controller and Phase-11 policy engine orchestrate multiple intelligence signals into policy previews and run actions. This is the start of an adaptive AI brain layer that changes behavior by context.

Advantages:
- Unified orchestration of risk, forecast, drift, and strategy ranking.
- Supports preview mode before persistence.
- Good foundation for profile-aware policy regimes.

Disadvantages:
- Policy governance and approval workflow are not yet formal.
- Business-stage detection is still heuristic.
- Controller output contract can expand faster than client compatibility.

How to improve:
- Add policy registry with versioning and approval lifecycle.
- Introduce explicit policy simulation tests before deploy.
- Add explainability section in policy output detailing each trigger.

\newpage

## Page 49 - API Surface: Auth and Onboarding

Auth and onboarding routes establish account context and tenant metadata required by downstream intelligence modules. OAuth password flow and JSON login support both Swagger and programmatic clients.

Advantages:
- Practical login ergonomics for UI and API clients.
- Onboarding completion endpoints simplify tenant setup.
- Security telemetry on login path improves monitoring.

Disadvantages:
- Onboarding data model is still minimal.
- Auth route does not yet expose session management endpoints.
- No API key lifecycle for tenant-generated integrations.

How to improve:
- Expand onboarding schema with stage, size, channels, and goals.
- Add session list/revoke endpoints.
- Add tenant-managed API keys with scoped permissions and rotation.

\newpage

## Page 50 - API Surface: KPI and Warehouse Operations

KPI routes expose snapshot, trends, concentration, distribution, and growth. Warehouse routes support test ingestion, folder ingestion, recompute, snapshot generation, drift view, and async pipeline jobs.

Advantages:
- Strong operational API for data-to-insight lifecycle.
- Admin + internal key protections on write-heavy endpoints.
- Async alternatives prevent long synchronous calls.

Disadvantages:
- Route namespace can feel crowded as features expand.
- Some debug/test routes may need stricter production gating.
- Versioning strategy for warehouse APIs is not yet formalized.

How to improve:
- Split operational APIs under dedicated `/ops` namespace.
- Add endpoint deprecation policy with sunset metadata.
- Add richer run diagnostics endpoints with pagination and filters.

\newpage

## Page 51 - API Surface: Shopify Integration

Shopify routes cover credential connection, live sync, marketplace ingestion (sync + async), job status, and overview analytics. Credentials are encrypted at rest with dedicated app encryption key.

Advantages:
- Covers both merchant API sync and external marketplace datasets.
- Async ingestion is suitable for large dataset handling.
- Clear domain isolation from core warehouse tables.

Disadvantages:
- Shopify API rate-limit handling can be further strengthened.
- Credential rotation workflow is basic.
- Dataset source validation can be stricter by manifest checksum.

How to improve:
- Add retry-with-backoff and rate-limit aware scheduler.
- Add credential rotation endpoint with verification handshake.
- Add dataset manifest hash validation for ingestion integrity.

\newpage

## Page 52 - API Surface: Intelligence and Dashboard

Intelligence routes provide feature mapping, feedback evaluation, weights, explainability, drift, forecast, controller, and policy actions. Dashboard routes aggregate these into frontend-focused modules.

Advantages:
- Rich intelligence API with clear operational and preview modes.
- Good alignment with dashboard module architecture.
- Strong reuse of service layer functions.

Disadvantages:
- Large route count increases discoverability burden.
- Payload contracts may evolve quickly without generated SDKs.
- Some endpoint latency can increase under heavy datasets.

How to improve:
- Publish OpenAPI-based typed client SDKs.
- Add per-endpoint latency SLO and p95/p99 reporting.
- Add composite endpoint for dashboard bootstrapping to reduce round trips.

\newpage

## Page 53 - API Surface: Privacy and Decision

Privacy routes handle export, request listing, self-delete (with confirmation), and do-not-sell. Decision routes provide simple and elite optimization entrypoints based on current baseline scores.

Advantages:
- Privacy controls are now user-operable and auditable.
- Decision routes are clean and easy to consume.
- Clear separation between simulation and policy orchestration layers.

Disadvantages:
- Privacy endpoints still need broader DSAR workflow integration.
- Decision output schema can include richer confidence diagnostics.
- No rate tiering by subscription plan in route layer yet.

How to improve:
- Add DSAR status transitions and SLA clocks.
- Add scenario sensitivity and confidence interval fields in decision response.
- Add subscription-aware quotas and feature gating middleware.

\newpage

## Page 54 - Scheduler, Worker, and Operational Resilience

Scheduler runs daily snapshot and intelligence maintenance jobs with Postgres advisory lock to avoid duplicate runs across replicas. Worker processes async queue ticks with lease heartbeat extension.

Advantages:
- Leadership lock design prevents duplicate cron execution.
- Durable queue state survives restarts.
- Orphan recovery on startup improves reliability.

Disadvantages:
- APScheduler in API process can mix responsibilities.
- Worker and scheduler telemetry is limited.
- Retry/backoff policy is basic for repeated job failures.

How to improve:
- Externalize scheduler to dedicated control worker.
- Add Prometheus-style metrics for queue depth, lease renewals, failures.
- Add adaptive retry policy and circuit breaking by job type.

\newpage

## Page 55 - Final Architecture Assessment and Next-Stage Roadmap

Current Resilytics architecture is now materially stronger: canonical ingestion, governed warehouse facts, adaptive scoring, feedback loops, drift detection, forecast uncertainty, policy orchestration, compliance primitives, and hardened security controls. This is not a toy backend; it is a serious foundation for an intelligent business operating system.

Top strengths:
- End-to-end intelligence pipeline from raw data to policy recommendation.
- Practical explainability and auditability.
- Strong momentum toward production-grade security and operations.

Top remaining drawbacks:
- Distributed scaling controls (rate limit, queue performance) still need dedicated infra upgrades.
- Governance maturity (policy registry, model cards, DSAR orchestration) needs next phase.
- Enterprise-grade observability and incident automation should be expanded.

Next high-impact improvements:
- Move rate limits and queue lease metadata to Redis where scale demands.
- Introduce model governance package: registry, model cards, approval workflow.
- Implement comprehensive SLO framework with alerting and error-budget policy.
- Add benchmark intelligence and external context integration for more robust strategic guidance.
- Add full CI policy gates: security scans, dependency audit, migration checks, load tests.

Closing note:
Resilytics now has the architecture of an evolving intelligence platform, not just a KPI dashboard backend. With the next upgrades focused on distributed controls, governance rigor, and reliability automation, it can move confidently toward global production deployment.

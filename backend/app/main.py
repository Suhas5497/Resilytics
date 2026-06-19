import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import models  # VERY IMPORTANT: registers ALL models
from app.api.v1.assistant_routes import router as assistant_router
from app.api.v1.auth_routes import router as auth_router
from app.api.v1.billing_routes import router as billing_router
from app.api.v1.usage_routes import router as usage_router
from app.api.v1.dashboard_routes import router as dashboard_router
from app.api.v1.decision_routes import router as decision_router
from app.api.v1.intelligence_routes import router as intelligence_router
from app.api.v1.kpi_routes import router as kpi_router
from app.api.v1.onboarding_routes import router as onboarding_router
from app.api.v1.privacy_routes import router as privacy_router
from app.api.v1.shopify_routes import router as shopify_router
from app.api.v2.assistant_routes import router as assistant_v2_router
from app.api.v2.canonical_routes import router as canonical_v2_router
from app.api.v2.connector_routes import router as connector_v2_router
from app.api.v2.data_routes import router as data_v2_router
from app.api.v2.executive_routes import router as executive_v2_router
from app.api.v2.ingestion_routes import router as ingestion_v2_router
from app.api.v2.job_routes import router as job_v2_router
from app.api.v2.learning_routes import router as learning_v2_router
from app.api.v2.pilot_routes import router as pilot_v2_router
from app.api.v2.platform_routes import router as platform_v2_router
from app.api.v2.report_routes import router as report_v2_router
from app.api.v2.shock_routes import router as shock_v2_router
from app.api.v2.strategy_routes import router as strategy_v2_router
from app.database import engine
from app.migrations.runner import SchemaCompatibilityError, require_schema_compatible
from app.security import require_internal_api_key
from app.security_controls import get_client_ip, security_controls
from app.services.audit_service import safe_write_audit_event
from app.services.monitoring_service import MonitoringService
from app.services.streaming.event_stream_service import EventStreamService


request_logger = logging.getLogger("resilytics.request")
lifecycle_logger = logging.getLogger("resilytics.lifecycle")
if not logging.getLogger().handlers:
    _log_level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
    logging.basicConfig(level=_log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")

_sentry_dsn = os.getenv("SENTRY_DSN", "").strip()
if _sentry_dsn:
    import sentry_sdk

    sentry_sdk.init(
        dsn=_sentry_dsn,
        environment=os.getenv("ENVIRONMENT", "development"),
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1")),
        send_default_pii=False,
    )
    lifecycle_logger.info("sentry_initialized environment=%s", os.getenv("ENVIRONMENT", "development"))


def recover_orphan_jobs() -> None:
    """
    No-op for the API process.
    Async jobs and ingestion runs are executed by external workers, so API restarts
    must not mutate worker-owned lifecycle state.
    """
    return


def _verify_database_schema(app: FastAPI) -> None:
    status = require_schema_compatible(engine)
    app.state.schema_status = status
    lifecycle_logger.info(
        "database_schema_verified latest_code_version=%s latest_applied_version=%s",
        status.latest_code_version,
        status.latest_applied_version,
    )


def _start_embedded_scheduler(app: FastAPI) -> None:
    app.state.scheduler_started = False
    try:
        from app.services.scheduler import start_scheduler

        start_scheduler()
        app.state.scheduler_started = True
        lifecycle_logger.info("embedded_scheduler_start_complete")
    except ModuleNotFoundError as exc:
        lifecycle_logger.warning("embedded_scheduler_start_skipped reason=dependency_missing error=%s", exc)
    except Exception as exc:  # noqa: BLE001
        lifecycle_logger.exception("embedded_scheduler_start_failed error=%s", exc)


def _shutdown_embedded_services(app: FastAPI) -> None:
    if getattr(app.state, "scheduler_started", False):
        try:
            from app.services.scheduler import stop_scheduler

            stop_scheduler()
        except Exception as exc:  # noqa: BLE001
            lifecycle_logger.exception("embedded_scheduler_shutdown_failed error=%s", exc)
    else:
        lifecycle_logger.info("embedded_scheduler_shutdown_skipped reason=not_started")

    try:
        EventStreamService.close()
        lifecycle_logger.info("event_stream_cleanup_complete")
    except Exception as exc:  # noqa: BLE001
        lifecycle_logger.exception("event_stream_cleanup_failed error=%s", exc)

    try:
        engine.dispose()
        lifecycle_logger.info("database_engine_disposed")
    except Exception as exc:  # noqa: BLE001
        lifecycle_logger.exception("database_engine_dispose_failed error=%s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.startup_complete = False
    app.state.schema_compatible = False
    app.state.scheduler_started = False

    lifecycle_logger.info("api_startup_initiated")
    try:
        _verify_database_schema(app)
        app.state.schema_compatible = True

        recover_orphan_jobs()
        lifecycle_logger.info("orphan_job_recovery_complete mode=noop")

        _start_embedded_scheduler(app)

        app.state.startup_complete = True
        lifecycle_logger.info(
            "api_startup_complete schema_compatible=%s scheduler_started=%s",
            app.state.schema_compatible,
            app.state.scheduler_started,
        )
        yield
    except SchemaCompatibilityError as exc:
        lifecycle_logger.error("database_schema_incompatible error=%s", exc)
        raise RuntimeError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        lifecycle_logger.exception("api_lifecycle_initialization_failed error=%s", exc)
        raise
    finally:
        lifecycle_logger.info("api_shutdown_initiated")
        _shutdown_embedded_services(app)
        lifecycle_logger.info("api_shutdown_complete")


# -------------------------------------------------
# FastAPI App Initialization
# -------------------------------------------------
app = FastAPI(
    title="Resilytics - Sales Decision Intelligence API",
    version="1.0.0",
    lifespan=lifespan,
)

cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOW_ORIGINS",
        "http://localhost:3000,http://localhost:5173,http://localhost:5174,"
        "http://127.0.0.1:3000,http://127.0.0.1:5173,http://127.0.0.1:5174,"
        "https://resilytics.in,https://www.resilytics.in,https://resilytics.vercel.app",
    ).split(",")
    if origin.strip()
]
if not cors_origins:
    cors_origins = ["http://localhost:3000", "http://localhost:5174"]
    lifecycle_logger.warning("CORS_ALLOW_ORIGINS was empty; using localhost defaults.")

# allow_origin_regex covers:
#   - all Vercel preview deployments (*.vercel.app)
#   - LAN / loopback addresses for local dev
_CORS_ORIGIN_REGEX = os.getenv(
    "CORS_ALLOW_ORIGIN_REGEX",
    r"^https://[a-z0-9-]+\.vercel\.app$"
    r"|^https?://(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})(:\d+)?$",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_origin_regex=_CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_observability_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id", uuid.uuid4().hex[:16])
    start = time.perf_counter()
    client_ip = get_client_ip(request, trusted_proxy_cidrs=security_controls.trusted_proxy_cidrs)
    request.state.request_id = request_id

    decision = await security_controls.evaluate_request(request)
    if not decision.allowed:
        content = {
            "detail": decision.reason or "Request blocked by security policy.",
            "error": decision.error_code or "request_blocked",
        }
        if decision.retry_after is not None:
            content["retry_after"] = decision.retry_after
        response = JSONResponse(
            status_code=decision.status_code,
            content=content,
        )
        if decision.retry_after is not None:
            response.headers["retry-after"] = str(decision.retry_after)
        security_controls.record_response(decision.status_code)
        identity = getattr(request.state, "security_identity", None)
        safe_write_audit_event(
            event_type=decision.event_type or "security_blocked",
            severity="warning",
            source="waf",
            ip_address=client_ip,
            request_id=request_id,
            metadata={
                "method": request.method,
                "path": request.url.path,
                "user_id": getattr(identity, "user_id", None),
                "company_id": getattr(identity, "company_id", None),
                "matched_rule": decision.matched_rule,
            },
        )
    else:
        response = await call_next(request)
        security_controls.record_response(response.status_code)

    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["x-request-id"] = request_id
    response.headers["x-content-type-options"] = "nosniff"
    response.headers["x-frame-options"] = "DENY"
    response.headers["referrer-policy"] = "same-origin"
    response.headers["x-robots-tag"] = "noindex, nofollow"
    if os.getenv("HSTS_ENABLED", "false").lower() == "true":
        response.headers["strict-transport-security"] = "max-age=31536000; includeSubDomains"

    request_logger.info(
        "request_id=%s ip=%s method=%s path=%s status=%s duration_ms=%s",
        request_id,
        client_ip,
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex[:16]
    request_logger.exception(
        "unhandled_exception request_id=%s method=%s path=%s",
        request_id,
        request.method,
        request.url.path,
    )
    if _sentry_dsn:
        import sentry_sdk

        sentry_sdk.capture_exception(exc)
    response = JSONResponse(
        status_code=500,
        content={"detail": "Internal server error.", "error": "internal_server_error"},
    )
    response.headers["x-request-id"] = request_id
    response.headers["x-content-type-options"] = "nosniff"
    response.headers["x-frame-options"] = "DENY"
    response.headers["referrer-policy"] = "same-origin"
    return response


# -------------------------------------------------
# Health Check Endpoint
# -------------------------------------------------
@app.get("/")
def root():
    return {
        "message": "Resilytics backend running - warehouse mode enabled"
    }


@app.get("/health/live")
def health_live():
    return MonitoringService.live()


@app.get("/health/ready")
def health_ready():
    payload = MonitoringService.ready(include_error_detail=False)
    if not payload.get("ready"):
        return JSONResponse(status_code=503, content=payload)
    return payload


@app.get("/metrics")
def metrics(_auth: None = Depends(require_internal_api_key)):
    return MonitoringService.metrics()


# -------------------------------------------------
# Register Routers
# -------------------------------------------------
# Canonical API paths
app.include_router(auth_router, prefix="/api/v1")
app.include_router(onboarding_router, prefix="/api/v1")
app.include_router(kpi_router, prefix="/api/v1")
app.include_router(shopify_router, prefix="/api/v1")
app.include_router(decision_router, prefix="/api/v1")
app.include_router(intelligence_router, prefix="/api/v1")
app.include_router(dashboard_router, prefix="/api/v1")
app.include_router(privacy_router, prefix="/api/v1")
app.include_router(assistant_router, prefix="/api/v1")
app.include_router(billing_router, prefix="/api/v1")
app.include_router(usage_router, prefix="/api/v1")

# v2 API paths (Decision Intelligence rollout)
app.include_router(executive_v2_router, prefix="/api/v2")
app.include_router(assistant_v2_router, prefix="/api/v2")
app.include_router(learning_v2_router, prefix="/api/v2")
app.include_router(pilot_v2_router, prefix="/api/v2")
app.include_router(report_v2_router, prefix="/api/v2")
app.include_router(platform_v2_router, prefix="/api/v2")
app.include_router(data_v2_router, prefix="/api/v2")
app.include_router(ingestion_v2_router, prefix="/api/v2")
app.include_router(canonical_v2_router, prefix="/api/v2")
app.include_router(strategy_v2_router, prefix="/api/v2")
app.include_router(connector_v2_router, prefix="/api/v2")
app.include_router(job_v2_router, prefix="/api/v2")
app.include_router(shock_v2_router, prefix="/api/v2")

# Backward-compatible legacy aliases (hidden from OpenAPI)
app.include_router(kpi_router, prefix="/api/v1/kpi", include_in_schema=False)
app.include_router(shopify_router, prefix="/api/v1/shopify", include_in_schema=False)
app.include_router(decision_router, prefix="/api/v1/decision", include_in_schema=False)

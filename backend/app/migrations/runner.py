from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Callable, Sequence

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection


def _table_exists(conn: Connection, table_name: str) -> bool:
    if conn.dialect.name == "sqlite":
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = :table_name
                LIMIT 1
                """
            ),
            {"table_name": table_name},
        ).first()
        return row is not None

    row = conn.execute(
        text(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name = :table_name
            LIMIT 1
            """
        ),
        {"table_name": table_name},
    ).first()
    return row is not None


def _column_exists(conn: Connection, table_name: str, column_name: str) -> bool:
    if conn.dialect.name == "sqlite":
        rows = conn.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
        return any(str(row.get("name") or "") == column_name for row in rows)

    row = conn.execute(
        text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = :table_name
              AND column_name = :column_name
            LIMIT 1
            """
        ),
        {"table_name": table_name, "column_name": column_name},
    ).first()
    return row is not None


def _safe_json_loads(payload: str | None, default: dict) -> dict:
    if not payload:
        return dict(default)
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError:
        return dict(default)
    return decoded if isinstance(decoded, dict) else dict(default)


def _run_secret_storage_migration(conn: Connection) -> None:
    from app.services.ingestion.connector_secrets import partition_connector_config
    from app.services.platform.secret_manager import SecretManager

    manager: SecretManager | None = None

    def require_manager() -> SecretManager:
        nonlocal manager
        if manager is None:
            manager = SecretManager.from_env()
        return manager

    if _table_exists(conn, "fact_connector_registry") and _column_exists(conn, "fact_connector_registry", "config_json"):
        rows = conn.execute(
            text(
                """
                SELECT id, config_json, encrypted_credentials
                FROM fact_connector_registry
                """
            )
        ).mappings().all()

        for row in rows:
            sanitized_config = _safe_json_loads(row.get("config_json"), {})
            extracted_config, extracted_secrets = partition_connector_config(sanitized_config)
            updates: dict[str, str | None] = {}

            if extracted_config != sanitized_config:
                updates["config_json"] = json.dumps(extracted_config or {}, sort_keys=True)

            if extracted_secrets not in (None, {}, []):
                decrypted_existing = {}
                if row.get("encrypted_credentials"):
                    decrypted_existing = require_manager().decrypt_json(
                        row["encrypted_credentials"],
                        default={},
                        allow_legacy=True,
                    )
                merged = dict(decrypted_existing or {})
                if isinstance(extracted_secrets, dict):
                    merged.update(extracted_secrets)
                updates["encrypted_credentials"] = require_manager().encrypt_json(merged)
            elif row.get("encrypted_credentials") is None:
                updates.setdefault("encrypted_credentials", None)

            if updates:
                conn.execute(
                    text(
                        """
                        UPDATE fact_connector_registry
                        SET config_json = COALESCE(:config_json, config_json),
                            encrypted_credentials = COALESCE(:encrypted_credentials, encrypted_credentials)
                        WHERE id = :id
                        """
                    ),
                    {
                        "id": int(row["id"]),
                        "config_json": updates.get("config_json"),
                        "encrypted_credentials": updates.get("encrypted_credentials"),
                    },
                )

    if _table_exists(conn, "companies") and _column_exists(conn, "companies", "shopify_credentials_encrypted"):
        legacy_column_exists = _column_exists(conn, "companies", "shopify_access_token")
        if legacy_column_exists:
            company_rows = conn.execute(
                text(
                    """
                    SELECT id, shopify_access_token, shopify_credentials_encrypted
                    FROM companies
                    WHERE shopify_access_token IS NOT NULL OR shopify_credentials_encrypted IS NOT NULL
                    """
                )
            ).mappings().all()

            for row in company_rows:
                encrypted_credentials = row.get("shopify_credentials_encrypted")
                legacy_value = row.get("shopify_access_token")
                if encrypted_credentials is None and legacy_value:
                    plaintext = require_manager().decrypt_text(str(legacy_value), allow_legacy=True)
                    encrypted_credentials = require_manager().encrypt_json({"access_token": plaintext})
                    conn.execute(
                        text(
                            """
                            UPDATE companies
                            SET shopify_credentials_encrypted = :encrypted_credentials
                            WHERE id = :id
                            """
                        ),
                        {
                            "id": int(row["id"]),
                            "encrypted_credentials": encrypted_credentials,
                        },
                    )

            conn.execute(text("UPDATE companies SET shopify_access_token = NULL WHERE shopify_access_token IS NOT NULL"))
            if conn.dialect.name == "postgresql":
                conn.execute(text("ALTER TABLE IF EXISTS companies DROP COLUMN IF EXISTS shopify_access_token"))


def _postgres_column_udt_name(conn: Connection, table_name: str, column_name: str) -> str | None:
    if conn.dialect.name != "postgresql":
        return None
    row = conn.execute(
        text(
            """
            SELECT udt_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = :table_name
              AND column_name = :column_name
            LIMIT 1
            """
        ),
        {"table_name": table_name, "column_name": column_name},
    ).mappings().first()
    if row is None:
        return None
    value = row.get("udt_name")
    return str(value) if value else None


def _run_jsonb_optimization_migration(conn: Connection) -> None:
    if conn.dialect.name != "postgresql":
        return

    structured_columns: dict[str, dict[str, str | None]] = {
        "fact_intelligence_snapshot": {
            "impact_json": None,
            "recommended_decision_json": None,
            "expected_outcome_json": None,
        },
        "fact_decision_memory": {
            "context_json": None,
            "predicted_risk_delta_json": None,
            "actual_risk_delta_json": None,
        },
        "fact_scenario_run": {
            "assumptions_json": None,
        },
        "fact_scenario_option": {
            "risk_delta_json": None,
            "recommended_mitigation_json": None,
        },
        "fact_shock_simulation_run": {
            "shock_parameters_json": "{}",
            "assumptions_json": None,
            "impact_json": None,
            "recommended_decision_json": None,
            "expected_outcome_json": None,
            "revenue_distribution_json": None,
            "risk_impact_json": None,
        },
        "fact_shock_strategy_option": {
            "details_json": None,
        },
    }
    gin_indexes = (
        ("ix_decision_memory_context_json_gin", "fact_decision_memory", "context_json"),
        ("ix_decision_memory_predicted_risk_delta_json_gin", "fact_decision_memory", "predicted_risk_delta_json"),
        ("ix_decision_memory_actual_risk_delta_json_gin", "fact_decision_memory", "actual_risk_delta_json"),
        ("ix_scenario_run_assumptions_json_gin", "fact_scenario_run", "assumptions_json"),
        ("ix_scenario_option_risk_delta_json_gin", "fact_scenario_option", "risk_delta_json"),
        ("ix_shock_run_shock_parameters_json_gin", "fact_shock_simulation_run", "shock_parameters_json"),
        ("ix_shock_run_assumptions_json_gin", "fact_shock_simulation_run", "assumptions_json"),
        ("ix_shock_run_risk_impact_json_gin", "fact_shock_simulation_run", "risk_impact_json"),
    )

    conn.execute(
        text(
            """
            CREATE OR REPLACE FUNCTION public.app_try_parse_jsonb(payload TEXT)
            RETURNS JSONB
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF payload IS NULL OR BTRIM(payload) = '' THEN
                    RETURN NULL;
                END IF;
                RETURN payload::jsonb;
            EXCEPTION
                WHEN OTHERS THEN
                    RETURN NULL;
            END;
            $$;
            """
        )
    )

    conn.execute(text("DROP MATERIALIZED VIEW IF EXISTS mv_command_center_latest"))

    for table_name, columns in structured_columns.items():
        if not _table_exists(conn, table_name):
            continue
        for column_name, fallback_json in columns.items():
            if not _column_exists(conn, table_name, column_name):
                continue

            udt_name = _postgres_column_udt_name(conn, table_name, column_name)
            if udt_name == "jsonb":
                continue

            if udt_name == "json":
                using_expression = f"{column_name}::jsonb"
            else:
                parsed_expression = f"public.app_try_parse_jsonb({column_name})"
                if fallback_json is not None:
                    using_expression = f"COALESCE({parsed_expression}, '{fallback_json}'::jsonb)"
                else:
                    using_expression = parsed_expression

            conn.execute(
                text(
                    f"""
                    ALTER TABLE {table_name}
                    ALTER COLUMN {column_name}
                    TYPE JSONB
                    USING {using_expression}
                    """
                )
            )

    for index_name, table_name, column_name in gin_indexes:
        if not _table_exists(conn, table_name) or not _column_exists(conn, table_name, column_name):
            continue
        if _postgres_column_udt_name(conn, table_name, column_name) != "jsonb":
            continue
        conn.execute(
            text(
                f"""
                CREATE INDEX IF NOT EXISTS {index_name}
                ON {table_name} USING GIN ({column_name})
                """
            )
        )

    if _table_exists(conn, "fact_intelligence_snapshot"):
        conn.execute(
            text(
                """
                CREATE MATERIALIZED VIEW IF NOT EXISTS mv_command_center_latest AS
                SELECT DISTINCT ON (company_id)
                    company_id,
                    snapshot_date,
                    composite_intelligence_score,
                    confidence_score,
                    problem,
                    cause,
                    impact_json,
                    recommended_decision_json,
                    expected_outcome_json,
                    model_version,
                    created_at
                FROM fact_intelligence_snapshot
                ORDER BY company_id, snapshot_date DESC, id DESC
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_mv_command_center_latest_company
                ON mv_command_center_latest (company_id)
                """
            )
        )


def _run_simulation_calibration_migration(conn: Connection) -> None:
    if conn.dialect.name == "postgresql":
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS fact_simulation_calibration (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id),
                    model_scope VARCHAR(20) NOT NULL,
                    model_version VARCHAR(60) NOT NULL,
                    distribution_family VARCHAR(20) NOT NULL,
                    train_start_date DATE,
                    train_end_date DATE,
                    sample_size INTEGER NOT NULL DEFAULT 0,
                    parameter_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    backtest_metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    reliability_score FLOAT NOT NULL DEFAULT 0,
                    status VARCHAR(20) NOT NULL DEFAULT 'fallback',
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_simulation_calibration_company_scope_created
                ON fact_simulation_calibration (company_id, model_scope, created_at)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_simulation_calibration_company_scope_train_end
                ON fact_simulation_calibration (company_id, model_scope, train_end_date)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_simulation_calibration_company_scope_status
                ON fact_simulation_calibration (company_id, model_scope, status)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_simulation_calibration_parameter_json_gin
                ON fact_simulation_calibration USING GIN (parameter_json)
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_simulation_calibration_backtest_json_gin
                ON fact_simulation_calibration USING GIN (backtest_metrics_json)
                """
            )
        )


def _run_assistant_phase2_migration(conn: Connection) -> None:
    from app.models.fact_assistant_trace import FactAssistantTrace

    FactAssistantTrace.__table__.create(bind=conn, checkfirst=True)


def _run_dataset_transparency_migration(conn: Connection) -> None:
    if not _table_exists(conn, "fact_dataset_version"):
        return

    statements = [
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS rows_parsed INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS rows_canonical INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS rows_modeled INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS rows_rejected INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS rejection_rate FLOAT",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS source_quality_score FLOAT",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS modeling_coverage_score FLOAT",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS trust_status VARCHAR(20)",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS decision_ready BOOLEAN NOT NULL DEFAULT TRUE",
        "ALTER TABLE fact_dataset_version ADD COLUMN IF NOT EXISTS top_rejection_reason VARCHAR(80)",
    ]
    for statement in statements:
        conn.execute(text(statement))

    conn.execute(
        text(
            """
            UPDATE fact_dataset_version
            SET rows_parsed = CASE WHEN COALESCE(rows_parsed, 0) = 0 THEN COALESCE(rows_received, 0) ELSE rows_parsed END,
                rows_canonical = CASE WHEN COALESCE(rows_canonical, 0) = 0 THEN COALESCE(rows_inserted, 0) ELSE rows_canonical END,
                rows_modeled = CASE WHEN COALESCE(rows_modeled, 0) = 0 THEN COALESCE(rows_inserted, 0) ELSE rows_modeled END,
                rows_rejected = COALESCE(rows_received, 0) - COALESCE(rows_inserted, 0),
                rejection_rate = CASE
                    WHEN COALESCE(rows_received, 0) > 0
                    THEN ROUND(((COALESCE(rows_received, 0) - COALESCE(rows_inserted, 0)) * 100.0) / COALESCE(rows_received, 1), 2)
                    ELSE 0
                END,
                source_quality_score = COALESCE(source_quality_score, quality_score),
                modeling_coverage_score = CASE
                    WHEN COALESCE(rows_received, 0) > 0
                    THEN ROUND((COALESCE(rows_inserted, 0) * 100.0) / COALESCE(rows_received, 1), 2)
                    ELSE 0
                END,
                trust_status = COALESCE(
                    trust_status,
                    CASE
                        WHEN COALESCE(rows_inserted, 0) <= 0 THEN 'critical'
                        WHEN COALESCE(rows_received, 0) > 0
                             AND (((COALESCE(rows_received, 0) - COALESCE(rows_inserted, 0)) * 100.0) / COALESCE(rows_received, 1)) > 20
                            THEN 'critical'
                        WHEN COALESCE(rows_received, 0) > 0
                             AND (((COALESCE(rows_received, 0) - COALESCE(rows_inserted, 0)) * 100.0) / COALESCE(rows_received, 1)) > 5
                            THEN 'warning'
                        ELSE 'healthy'
                    END
                ),
                decision_ready = CASE
                    WHEN COALESCE(rows_inserted, 0) <= 0 THEN FALSE
                    WHEN COALESCE(rows_received, 0) > 0
                         AND (((COALESCE(rows_received, 0) - COALESCE(rows_inserted, 0)) * 100.0) / COALESCE(rows_received, 1)) > 20
                        THEN FALSE
                    ELSE COALESCE(decision_ready, TRUE)
                END,
                top_rejection_reason = COALESCE(top_rejection_reason, CASE
                    WHEN COALESCE(rows_received, 0) > COALESCE(rows_inserted, 0) THEN 'coverage_loss'
                    ELSE NULL
                END)
            """
        )
    )


@dataclass(frozen=True)
class Migration:
    version: str
    description: str
    statements: Sequence[str]
    python: Callable[[Connection], None] | None = None


MIGRATIONS: Sequence[Migration] = [
    Migration(
        version="20260222_001_schema_baseline",
        description="Baseline compatibility schema migration (versioned).",
        statements=[
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS shopify_store_url VARCHAR",
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS shopify_access_token VARCHAR",
            "ALTER TABLE IF EXISTS sales ADD COLUMN IF NOT EXISTS company_id INTEGER",
            """
            DO $$
            BEGIN
                IF to_regclass('public.sales') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_sales_company_id ON sales (company_id);
                END IF;
            END $$;
            """,
            "ALTER TABLE IF EXISTS fact_sales ADD COLUMN IF NOT EXISTS margin_amount FLOAT",
            "ALTER TABLE IF EXISTS fact_sales ADD COLUMN IF NOT EXISTS row_hash VARCHAR(64)",
            "ALTER TABLE IF EXISTS fact_sales ADD COLUMN IF NOT EXISTS ingestion_run_id INTEGER",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS decision_type VARCHAR",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS parameters TEXT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS predicted_delta_rrs FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS predicted_revenue_delta FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS predicted_margin_delta FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS predicted_volatility_delta FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS simulation_confidence FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS actual_revenue_delta FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS actual_margin_delta FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS actual_volatility_delta FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS prediction_error FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS error_magnitude FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS direction_accuracy FLOAT",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS evaluation_date TIMESTAMP",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS model_version VARCHAR",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS decision_status VARCHAR",
            "ALTER TABLE IF EXISTS fact_decision_log ADD COLUMN IF NOT EXISTS created_at TIMESTAMP",
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_decision_log') IS NOT NULL
                   AND EXISTS (
                       SELECT 1
                       FROM information_schema.columns
                       WHERE table_schema = 'public'
                         AND table_name = 'fact_decision_log'
                         AND column_name = 'decision_name'
                   )
                THEN
                    UPDATE fact_decision_log
                    SET decision_type = decision_name
                    WHERE decision_type IS NULL;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_decision_log') IS NOT NULL
                   AND EXISTS (
                       SELECT 1
                       FROM information_schema.columns
                       WHERE table_schema = 'public'
                         AND table_name = 'fact_decision_log'
                         AND column_name = 'projected_rrs'
                   )
                   AND EXISTS (
                       SELECT 1
                       FROM information_schema.columns
                       WHERE table_schema = 'public'
                         AND table_name = 'fact_decision_log'
                         AND column_name = 'current_rrs'
                   )
                THEN
                    UPDATE fact_decision_log
                    SET predicted_delta_rrs = projected_rrs - current_rrs
                    WHERE predicted_delta_rrs IS NULL;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_decision_log') IS NOT NULL
                   AND EXISTS (
                       SELECT 1
                       FROM information_schema.columns
                       WHERE table_schema = 'public'
                         AND table_name = 'fact_decision_log'
                         AND column_name = 'revenue_delta_percent'
                   )
                THEN
                    UPDATE fact_decision_log
                    SET predicted_revenue_delta = revenue_delta_percent
                    WHERE predicted_revenue_delta IS NULL;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_decision_log') IS NOT NULL
                   AND EXISTS (
                       SELECT 1
                       FROM information_schema.columns
                       WHERE table_schema = 'public'
                         AND table_name = 'fact_decision_log'
                         AND column_name = 'confidence'
                   )
                THEN
                    UPDATE fact_decision_log
                    SET simulation_confidence = confidence
                    WHERE simulation_confidence IS NULL;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_decision_log') IS NOT NULL THEN
                    UPDATE fact_decision_log
                    SET model_version = COALESCE(model_version, 'LEGACY_v1'),
                        decision_status = COALESCE(decision_status, 'pending');
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_sales_company_row_hash
                    ON fact_sales (company_id, row_hash);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_decision_log') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_decision_log_company_created
                    ON fact_decision_log (company_id, created_at);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_kpi_snapshot') IS NOT NULL THEN
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_fact_kpi_snapshot_company_date_model
                    ON fact_kpi_snapshot (company_id, snapshot_date, model_version);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_daily_revenue') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_daily_revenue_company_date
                    ON fact_daily_revenue (company_id, date);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_model_weight') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_model_weight_company_date
                    ON fact_model_weight (company_id, snapshot_date);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_model_drift') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_model_drift_company_date
                    ON fact_model_drift (company_id, drift_date);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_ingestion_run') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_ingestion_run_company_started
                    ON fact_ingestion_run (company_id, started_at);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_ingestion_issue') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_ingestion_issue_run
                    ON fact_ingestion_issue (ingestion_run_id);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_async_job') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_async_job_company_status
                    ON fact_async_job (company_id, status);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260222_002_async_queue_durability",
        description="Add durable queue metadata for async job leasing and retries.",
        statements=[
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS lock_owner VARCHAR(128)",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS lease_until TIMESTAMP WITH TIME ZONE",
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_async_job') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_async_job_lease
                    ON fact_async_job (status, lease_until, created_at);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260222_003_fact_sales_contract",
        description=(
            "Enforce fact_sales commercial data contract (quantity > 0, "
            "price_per_unit >= 0, sales_amount > 0) with safe NOT VALID constraints."
        ),
        statements=[
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL
                   AND NOT EXISTS (
                       SELECT 1
                       FROM pg_constraint
                       WHERE conname = 'chk_fact_sales_positive_quantity'
                         AND conrelid = 'public.fact_sales'::regclass
                   )
                THEN
                    ALTER TABLE fact_sales
                    ADD CONSTRAINT chk_fact_sales_positive_quantity
                    CHECK (quantity > 0) NOT VALID;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL
                   AND NOT EXISTS (
                       SELECT 1
                       FROM pg_constraint
                       WHERE conname = 'chk_fact_sales_non_negative_price_per_unit'
                         AND conrelid = 'public.fact_sales'::regclass
                   )
                THEN
                    ALTER TABLE fact_sales
                    ADD CONSTRAINT chk_fact_sales_non_negative_price_per_unit
                    CHECK (price_per_unit >= 0) NOT VALID;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL
                   AND NOT EXISTS (
                       SELECT 1
                       FROM pg_constraint
                       WHERE conname = 'chk_fact_sales_positive_sales_amount'
                         AND conrelid = 'public.fact_sales'::regclass
                   )
                THEN
                    ALTER TABLE fact_sales
                    ADD CONSTRAINT chk_fact_sales_positive_sales_amount
                    CHECK (sales_amount > 0) NOT VALID;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_sales_company_time_valid
                    ON fact_sales (company_id, time_id)
                    WHERE sales_amount > 0 AND quantity > 0 AND price_per_unit >= 0;
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260222_004_fact_sales_hour_of_day",
        description=(
            "Add per-row fact_sales hour_of_day and constrain values to avoid "
            "cross-tenant hourly contamination in shared time dimension."
        ),
        statements=[
            "ALTER TABLE IF EXISTS fact_sales ADD COLUMN IF NOT EXISTS hour_of_day INTEGER",
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL
                   AND NOT EXISTS (
                       SELECT 1
                       FROM pg_constraint
                       WHERE conname = 'chk_fact_sales_hour_of_day'
                         AND conrelid = 'public.fact_sales'::regclass
                   )
                THEN
                    ALTER TABLE fact_sales
                    ADD CONSTRAINT chk_fact_sales_hour_of_day
                    CHECK (hour_of_day IS NULL OR (hour_of_day >= 0 AND hour_of_day <= 23)) NOT VALID;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_sales_company_hour
                    ON fact_sales (company_id, hour_of_day);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260222_005_feature_mapping_persistence",
        description="Persist feature-store company/source mappings in database.",
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_feature_mapping (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                source_type VARCHAR(40) NOT NULL,
                mapping_json TEXT NOT NULL,
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_feature_mapping') IS NOT NULL THEN
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_feature_mapping_company_source
                    ON fact_feature_mapping (company_id, source_type);
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_feature_mapping') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_feature_mapping_company_source
                    ON fact_feature_mapping (company_id, source_type);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260222_006_security_compliance_controls",
        description=(
            "Add login lockout fields, compliance flags, audit events, and privacy request ledger."
        ),
        statements=[
            "ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS failed_login_attempts INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMP WITH TIME ZONE",
            "ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP WITH TIME ZONE",
            "ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS last_failed_login_at TIMESTAMP WITH TIME ZONE",
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS ccpa_do_not_sell BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS privacy_contact_email VARCHAR",
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP WITH TIME ZONE",
            """
            CREATE TABLE IF NOT EXISTS fact_audit_event (
                id SERIAL PRIMARY KEY,
                company_id INTEGER REFERENCES companies(id),
                user_id INTEGER REFERENCES users(id),
                event_type VARCHAR(80) NOT NULL,
                severity VARCHAR(20) NOT NULL DEFAULT 'info',
                source VARCHAR(50) NOT NULL DEFAULT 'api',
                ip_address VARCHAR(64),
                request_id VARCHAR(64),
                metadata_json TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_audit_event') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_audit_event_company_created
                    ON fact_audit_event (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_audit_event_type_created
                    ON fact_audit_event (event_type, created_at);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_privacy_request (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                request_type VARCHAR(30) NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'completed',
                response_json TEXT,
                requested_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                completed_at TIMESTAMP WITH TIME ZONE
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_privacy_request') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_privacy_request_company_requested
                    ON fact_privacy_request (company_id, requested_at);
                    CREATE INDEX IF NOT EXISTS ix_privacy_request_user_requested
                    ON fact_privacy_request (user_id, requested_at);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260223_007_assistant_memory",
        description=(
            "Add assistant conversation memory table for persistent user/company chat history."
        ),
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_assistant_message (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                conversation_id VARCHAR(64) NOT NULL,
                role VARCHAR(20) NOT NULL,
                content TEXT NOT NULL,
                intent_name VARCHAR(60),
                metadata_json TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_assistant_message') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_assistant_msg_company_user_created
                    ON fact_assistant_message (company_id, user_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_assistant_msg_conversation_created
                    ON fact_assistant_message (conversation_id, created_at);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260227_008_phase1_dataset_alerts",
        description=(
            "Add dataset versioning, quality issue ledger, and alert rule/event tables."
        ),
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_dataset_version (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                created_by_user_id INTEGER REFERENCES users(id),
                version_label VARCHAR(80) NOT NULL,
                source_name VARCHAR(255),
                source_format VARCHAR(20) NOT NULL DEFAULT 'csv',
                dataset_mode VARCHAR(20) NOT NULL DEFAULT 'replace',
                status VARCHAR(20) NOT NULL DEFAULT 'completed',
                rows_received INTEGER NOT NULL DEFAULT 0,
                rows_inserted INTEGER NOT NULL DEFAULT 0,
                rows_skipped INTEGER NOT NULL DEFAULT 0,
                quality_score FLOAT,
                quality_report_json TEXT,
                comparison_package_json TEXT,
                file_sha256 VARCHAR(64),
                file_payload BYTEA,
                active BOOLEAN NOT NULL DEFAULT FALSE,
                activated_at TIMESTAMP WITH TIME ZONE,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_dataset_version') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_dataset_version_company_created
                    ON fact_dataset_version (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_dataset_version_company_active
                    ON fact_dataset_version (company_id, active);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_dataset_quality_issue (
                id SERIAL PRIMARY KEY,
                dataset_version_id INTEGER NOT NULL REFERENCES fact_dataset_version(id),
                company_id INTEGER NOT NULL REFERENCES companies(id),
                severity VARCHAR(20) NOT NULL DEFAULT 'warning',
                issue_type VARCHAR(60) NOT NULL,
                field_name VARCHAR(120),
                message TEXT NOT NULL,
                affected_rows INTEGER,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_dataset_quality_issue') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_dataset_quality_issue_version
                    ON fact_dataset_quality_issue (dataset_version_id);
                    CREATE INDEX IF NOT EXISTS ix_dataset_quality_issue_company_created
                    ON fact_dataset_quality_issue (company_id, created_at);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_alert_rule (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                created_by_user_id INTEGER REFERENCES users(id),
                name VARCHAR(120) NOT NULL,
                metric_key VARCHAR(80) NOT NULL,
                operator VARCHAR(12) NOT NULL,
                threshold_value FLOAT NOT NULL,
                severity VARCHAR(20) NOT NULL DEFAULT 'warning',
                enabled BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_alert_rule') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_alert_rule_company_enabled
                    ON fact_alert_rule (company_id, enabled);
                    CREATE INDEX IF NOT EXISTS ix_alert_rule_company_metric
                    ON fact_alert_rule (company_id, metric_key);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_alert_event (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                rule_id INTEGER REFERENCES fact_alert_rule(id),
                status VARCHAR(20) NOT NULL DEFAULT 'open',
                severity VARCHAR(20) NOT NULL DEFAULT 'warning',
                metric_key VARCHAR(80) NOT NULL,
                metric_value FLOAT,
                threshold_value FLOAT,
                message TEXT NOT NULL,
                context_json TEXT,
                acknowledged_by_user_id INTEGER REFERENCES users(id),
                acknowledged_at TIMESTAMP WITH TIME ZONE,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_alert_event') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_alert_event_company_status_created
                    ON fact_alert_event (company_id, status, created_at);
                    CREATE INDEX IF NOT EXISTS ix_alert_event_company_metric_created
                    ON fact_alert_event (company_id, metric_key, created_at);
                END IF;
            END $$;
            """,
            "ALTER TABLE IF EXISTS fact_sales ADD COLUMN IF NOT EXISTS dataset_version_id INTEGER",
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_sales_dataset_version
                    ON fact_sales (company_id, dataset_version_id);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260304_009_decision_intelligence_v2",
        description=(
            "Add decision intelligence snapshot, risk attribution, and scenario run ledger tables."
        ),
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_intelligence_snapshot (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                snapshot_date DATE NOT NULL,
                business_health_score FLOAT NOT NULL,
                revenue_fragility_index FLOAT NOT NULL,
                sku_dependency_risk FLOAT NOT NULL,
                growth_momentum_signal FLOAT NOT NULL,
                geographic_exposure_risk FLOAT NOT NULL,
                operational_volatility_score FLOAT NOT NULL,
                composite_intelligence_score FLOAT NOT NULL,
                confidence_score FLOAT NOT NULL DEFAULT 0,
                problem TEXT,
                cause TEXT,
                impact_json TEXT,
                recommended_decision_json TEXT,
                expected_outcome_json TEXT,
                model_version VARCHAR(60) NOT NULL DEFAULT 'INTELLIGENCE_v2',
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_intelligence_snapshot') IS NOT NULL THEN
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_intelligence_snapshot_company_date_model
                    ON fact_intelligence_snapshot (company_id, snapshot_date, model_version);
                    CREATE INDEX IF NOT EXISTS ix_intelligence_snapshot_company_date
                    ON fact_intelligence_snapshot (company_id, snapshot_date);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_risk_driver_contribution (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                intelligence_snapshot_id INTEGER NOT NULL REFERENCES fact_intelligence_snapshot(id),
                driver_key VARCHAR(80) NOT NULL,
                driver_label VARCHAR(180) NOT NULL,
                contribution_score FLOAT NOT NULL DEFAULT 0,
                severity VARCHAR(20) NOT NULL DEFAULT 'info',
                evidence_json TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_risk_driver_contribution') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_risk_driver_snapshot
                    ON fact_risk_driver_contribution (intelligence_snapshot_id);
                    CREATE INDEX IF NOT EXISTS ix_risk_driver_company_created
                    ON fact_risk_driver_contribution (company_id, created_at);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_root_cause_graph (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                intelligence_snapshot_id INTEGER NOT NULL REFERENCES fact_intelligence_snapshot(id),
                source_driver VARCHAR(80) NOT NULL,
                target_driver VARCHAR(80) NOT NULL,
                effect_size FLOAT NOT NULL DEFAULT 0,
                confidence FLOAT NOT NULL DEFAULT 0,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_root_cause_graph') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_root_cause_snapshot
                    ON fact_root_cause_graph (intelligence_snapshot_id);
                    CREATE INDEX IF NOT EXISTS ix_root_cause_company_created
                    ON fact_root_cause_graph (company_id, created_at);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_scenario_run (
                id SERIAL PRIMARY KEY,
                scenario_run_id VARCHAR(64) NOT NULL UNIQUE,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                requested_by_user_id INTEGER REFERENCES users(id),
                question_text TEXT NOT NULL,
                assumptions_json TEXT,
                status VARCHAR(20) NOT NULL DEFAULT 'completed',
                error_message TEXT,
                model_version VARCHAR(60) NOT NULL DEFAULT 'SCENARIO_RUN_v1',
                started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                completed_at TIMESTAMP WITH TIME ZONE,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_scenario_run') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_scenario_run_company_created
                    ON fact_scenario_run (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_scenario_run_company_status
                    ON fact_scenario_run (company_id, status);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_scenario_option (
                id SERIAL PRIMARY KEY,
                scenario_run_fk INTEGER NOT NULL REFERENCES fact_scenario_run(id),
                company_id INTEGER NOT NULL REFERENCES companies(id),
                option_name VARCHAR(180) NOT NULL,
                rank INTEGER NOT NULL,
                strategy_score FLOAT NOT NULL DEFAULT 0,
                projected_revenue_delta_pct FLOAT NOT NULL DEFAULT 0,
                projected_margin_delta_bps FLOAT NOT NULL DEFAULT 0,
                risk_delta_json TEXT,
                recommended_mitigation_json TEXT,
                confidence FLOAT NOT NULL DEFAULT 0,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_scenario_option') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_scenario_option_run
                    ON fact_scenario_option (scenario_run_fk);
                    CREATE INDEX IF NOT EXISTS ix_scenario_option_company_created
                    ON fact_scenario_option (company_id, created_at);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260304_010_reporting_platform_v2",
        description=(
            "Add executive report and ingestion event ledgers plus materialized analytics marts."
        ),
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_executive_report (
                id SERIAL PRIMARY KEY,
                report_id VARCHAR(64) NOT NULL UNIQUE,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                generated_by_user_id INTEGER REFERENCES users(id),
                report_type VARCHAR(40) NOT NULL DEFAULT 'board_pack',
                period_start DATE,
                period_end DATE,
                status VARCHAR(20) NOT NULL DEFAULT 'completed',
                summary_json TEXT NOT NULL,
                artifact_markdown TEXT,
                model_version VARCHAR(60) NOT NULL DEFAULT 'EXEC_REPORT_v1',
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_executive_report') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_executive_report_company_created
                    ON fact_executive_report (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_executive_report_company_type
                    ON fact_executive_report (company_id, report_type);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_ingestion_event (
                id SERIAL PRIMARY KEY,
                event_id VARCHAR(64) NOT NULL UNIQUE,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                source_name VARCHAR(120) NOT NULL DEFAULT 'unknown',
                event_type VARCHAR(80) NOT NULL DEFAULT 'ingestion.received',
                status VARCHAR(20) NOT NULL DEFAULT 'received',
                payload_json TEXT,
                error_message TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                processed_at TIMESTAMP WITH TIME ZONE
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_ingestion_event') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_ingestion_event_company_created
                    ON fact_ingestion_event (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_ingestion_event_company_status
                    ON fact_ingestion_event (company_id, status);
                END IF;
            END $$;
            """,
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS mv_command_center_latest AS
            SELECT DISTINCT ON (company_id)
                company_id,
                snapshot_date,
                composite_intelligence_score,
                confidence_score,
                problem,
                cause,
                impact_json,
                recommended_decision_json,
                expected_outcome_json,
                model_version,
                created_at
            FROM fact_intelligence_snapshot
            ORDER BY company_id, snapshot_date DESC, id DESC
            """,
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS mv_structural_risk_drivers_latest AS
            SELECT DISTINCT ON (rd.company_id, rd.driver_key)
                rd.company_id,
                rd.driver_key,
                rd.driver_label,
                rd.contribution_score,
                rd.severity,
                rd.evidence_json,
                rd.created_at
            FROM fact_risk_driver_contribution rd
            ORDER BY rd.company_id, rd.driver_key, rd.created_at DESC, rd.id DESC
            """,
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS mv_scenario_performance_90d AS
            SELECT
                sr.company_id,
                COUNT(so.id) AS option_count,
                AVG(so.strategy_score) AS avg_strategy_score,
                AVG(so.projected_revenue_delta_pct) AS avg_projected_revenue_delta_pct,
                AVG(so.projected_margin_delta_bps) AS avg_projected_margin_delta_bps,
                AVG(so.confidence) AS avg_confidence,
                MAX(sr.created_at) AS latest_scenario_at
            FROM fact_scenario_run sr
            JOIN fact_scenario_option so ON so.scenario_run_fk = sr.id
            WHERE sr.created_at >= NOW() - INTERVAL '90 days'
            GROUP BY sr.company_id
            """,
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS mv_learning_calibration_rolling AS
            SELECT
                company_id,
                COUNT(id) AS evaluated_count,
                AVG(error_magnitude) AS mean_abs_error,
                AVG(direction_accuracy) AS direction_accuracy,
                AVG(simulation_confidence) AS mean_confidence,
                MAX(evaluation_date) AS latest_evaluation_date
            FROM fact_decision_log
            WHERE evaluation_date IS NOT NULL
            GROUP BY company_id
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_mv_command_center_latest_company
            ON mv_command_center_latest (company_id)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_mv_structural_risk_drivers_latest_company
            ON mv_structural_risk_drivers_latest (company_id)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_mv_scenario_performance_90d_company
            ON mv_scenario_performance_90d (company_id)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_mv_learning_calibration_rolling_company
            ON mv_learning_calibration_rolling (company_id)
            """,
        ],
    ),
    Migration(
        version="20260304_011_streaming_warehouse_learning",
        description=(
            "Add decision memory ledger and strategy leaderboard mart for self-learning decision intelligence."
        ),
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_decision_memory (
                id SERIAL PRIMARY KEY,
                memory_id VARCHAR(64) NOT NULL UNIQUE,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                scenario_run_id VARCHAR(64),
                strategy_name VARCHAR(180) NOT NULL,
                context_json TEXT,
                predicted_revenue_delta_pct FLOAT,
                predicted_margin_delta_bps FLOAT,
                predicted_risk_delta_json TEXT,
                predicted_confidence FLOAT,
                predicted_strategy_score FLOAT,
                outcome_status VARCHAR(20) NOT NULL DEFAULT 'pending',
                actual_revenue_delta_pct FLOAT,
                actual_margin_delta_bps FLOAT,
                actual_risk_delta_json TEXT,
                success_score FLOAT,
                calibration_error FLOAT,
                realized_at TIMESTAMP WITH TIME ZONE,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_decision_memory') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_decision_memory_company_created
                    ON fact_decision_memory (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_decision_memory_company_strategy
                    ON fact_decision_memory (company_id, strategy_name);
                    CREATE INDEX IF NOT EXISTS ix_decision_memory_company_status
                    ON fact_decision_memory (company_id, outcome_status);
                END IF;
            END $$;
            """,
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS mv_strategy_memory_leaderboard AS
            SELECT
                company_id,
                strategy_name,
                COUNT(id) AS sample_size,
                AVG(success_score) AS success_rate,
                AVG(calibration_error) AS calibration_error,
                AVG(predicted_revenue_delta_pct) AS avg_predicted_revenue_delta_pct,
                AVG(actual_revenue_delta_pct) AS avg_actual_revenue_delta_pct,
                MAX(updated_at) AS last_updated_at
            FROM fact_decision_memory
            WHERE success_score IS NOT NULL
            GROUP BY company_id, strategy_name
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_mv_strategy_memory_leaderboard_company
            ON mv_strategy_memory_leaderboard (company_id)
            """,
        ],
    ),
    Migration(
        version="20260304_012_streaming_dlq",
        description=(
            "Add stream dead-letter queue table for retry-exhausted event processing."
        ),
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_stream_dlq (
                id SERIAL PRIMARY KEY,
                company_id INTEGER REFERENCES companies(id),
                topic VARCHAR(120) NOT NULL,
                event_id VARCHAR(64) NOT NULL,
                event_type VARCHAR(120) NOT NULL,
                payload_json TEXT,
                error_message TEXT,
                retry_count INTEGER NOT NULL DEFAULT 0,
                source_service VARCHAR(80),
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_stream_dlq') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_stream_dlq_topic_created
                    ON fact_stream_dlq (topic, created_at);
                    CREATE INDEX IF NOT EXISTS ix_stream_dlq_company_created
                    ON fact_stream_dlq (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_stream_dlq_event_id
                    ON fact_stream_dlq (event_id);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260304_013_connector_intelligence",
        description=(
            "Add connector registry and connector health telemetry for frictionless onboarding."
        ),
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_connector_registry (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                connector_type VARCHAR(40) NOT NULL,
                display_name VARCHAR(120) NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'active',
                config_json TEXT,
                metadata_json TEXT,
                last_tested_at TIMESTAMP WITH TIME ZONE,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_connector_registry') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_connector_registry_company_type
                    ON fact_connector_registry (company_id, connector_type);
                    CREATE INDEX IF NOT EXISTS ix_connector_registry_company_status
                    ON fact_connector_registry (company_id, status);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_connector_health (
                id SERIAL PRIMARY KEY,
                connector_registry_id INTEGER NOT NULL REFERENCES fact_connector_registry(id),
                company_id INTEGER NOT NULL REFERENCES companies(id),
                connector_type VARCHAR(40) NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'healthy',
                sync_lag_minutes FLOAT,
                error_rate_24h FLOAT,
                rows_processed_24h INTEGER,
                last_success_at TIMESTAMP WITH TIME ZONE,
                last_error_at TIMESTAMP WITH TIME ZONE,
                last_error_message TEXT,
                details_json TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_connector_health') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_connector_health_company_type
                    ON fact_connector_health (company_id, connector_type);
                    CREATE INDEX IF NOT EXISTS ix_connector_health_company_status
                    ON fact_connector_health (company_id, status);
                    CREATE INDEX IF NOT EXISTS ix_connector_health_registry
                    ON fact_connector_health (connector_registry_id);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260304_014_strategic_shock_simulation",
        description=(
            "Add strategic shock simulation run and strategy option ledgers for probabilistic mitigation planning."
        ),
        statements=[
            """
            CREATE TABLE IF NOT EXISTS fact_shock_simulation_run (
                id SERIAL PRIMARY KEY,
                shock_run_id VARCHAR(64) NOT NULL UNIQUE,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                requested_by_user_id INTEGER REFERENCES users(id),
                question_text TEXT,
                shock_type VARCHAR(40) NOT NULL,
                shock_parameters_json TEXT NOT NULL,
                assumptions_json TEXT,
                status VARCHAR(20) NOT NULL DEFAULT 'completed',
                error_message TEXT,
                iterations INTEGER NOT NULL DEFAULT 10000,
                model_version VARCHAR(60) NOT NULL DEFAULT 'SHOCK_SIM_v1',
                problem TEXT,
                cause TEXT,
                impact_json TEXT,
                recommended_decision_json TEXT,
                expected_outcome_json TEXT,
                revenue_distribution_json TEXT,
                risk_impact_json TEXT,
                started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                completed_at TIMESTAMP WITH TIME ZONE,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_shock_simulation_run') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_shock_run_company_created
                    ON fact_shock_simulation_run (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_shock_run_company_status
                    ON fact_shock_simulation_run (company_id, status);
                    CREATE INDEX IF NOT EXISTS ix_shock_run_company_type
                    ON fact_shock_simulation_run (company_id, shock_type);
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_shock_strategy_option (
                id SERIAL PRIMARY KEY,
                shock_run_fk INTEGER NOT NULL REFERENCES fact_shock_simulation_run(id),
                company_id INTEGER NOT NULL REFERENCES companies(id),
                strategy_name VARCHAR(180) NOT NULL,
                rank INTEGER NOT NULL,
                strategy_score FLOAT NOT NULL DEFAULT 0,
                expected_revenue_recovery_pct FLOAT NOT NULL DEFAULT 0,
                expected_margin_recovery_bps FLOAT NOT NULL DEFAULT 0,
                risk_reduction_score FLOAT NOT NULL DEFAULT 0,
                probability_of_success FLOAT NOT NULL DEFAULT 0,
                confidence_score FLOAT NOT NULL DEFAULT 0,
                operational_feasibility FLOAT NOT NULL DEFAULT 0,
                details_json TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_shock_strategy_option') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_shock_strategy_run
                    ON fact_shock_strategy_option (shock_run_fk);
                    CREATE INDEX IF NOT EXISTS ix_shock_strategy_company_created
                    ON fact_shock_strategy_option (company_id, created_at);
                    CREATE INDEX IF NOT EXISTS ix_shock_strategy_company_rank
                    ON fact_shock_strategy_option (company_id, rank);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260311_015_secret_storage_hardening",
        description=(
            "Split connector secrets from config_json, encrypt persisted credentials, and migrate Shopify tokens."
        ),
        statements=[
            "ALTER TABLE IF EXISTS fact_connector_registry ADD COLUMN IF NOT EXISTS encrypted_credentials TEXT",
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS shopify_credentials_encrypted TEXT",
        ],
        python=_run_secret_storage_migration,
    ),
    Migration(
        version="20260311_016_rq_async_jobs",
        description=(
            "Extend durable async jobs for Redis/RQ execution with idempotency, result references, and encrypted payload support."
        ),
        statements=[
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS queue_name VARCHAR(32)",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS payload_hash VARCHAR(64)",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS submitted_by VARCHAR(120)",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS rq_job_id VARCHAR(64)",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS encrypted_request_json TEXT",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS result_ref TEXT",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS dead_lettered_at TIMESTAMP WITH TIME ZONE",
            "ALTER TABLE IF EXISTS fact_async_job ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMP WITH TIME ZONE",
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_async_job') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_async_job_company_type_payload
                    ON fact_async_job (company_id, job_type, payload_hash);
                    CREATE INDEX IF NOT EXISTS ix_async_job_queue_status_created
                    ON fact_async_job (queue_name, status, created_at);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260311_017_postgres_jsonb_optimization",
        description=(
            "Convert query-relevant structured JSON text columns to PostgreSQL JSONB and add GIN indexes."
        ),
        statements=[],
        python=_run_jsonb_optimization_migration,
    ),
    Migration(
        version="20260311_018_simulation_calibration",
        description=(
            "Add durable calibration artifacts for historically calibrated Monte Carlo and forecast outputs."
        ),
        statements=[],
        python=_run_simulation_calibration_migration,
    ),
    Migration(
        version="20260312_019_assistant_phase2_tracing",
        description=(
            "Add assistant trace persistence for context resolution, auditing, and response signature metadata."
        ),
        statements=[],
        python=_run_assistant_phase2_migration,
    ),
    Migration(
        version="20260313_020_dataset_ingestion_transparency",
        description=(
            "Expose ingestion stage counts, rejection transparency, and dataset trust metrics for dataset versions."
        ),
        statements=[],
        python=_run_dataset_transparency_migration,
    ),
    Migration(
        version="20260314_021_billing_monetization",
        description=(
            "Add Stripe billing columns to companies and create usage event ledger for plan enforcement."
        ),
        statements=[
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS stripe_customer_id VARCHAR",
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS stripe_subscription_id VARCHAR",
            # Normalise legacy plan names to canonical values
            "UPDATE companies SET subscription_plan = 'free' WHERE subscription_plan IN ('starter') AND subscription_plan IS NOT NULL",
            """
            DO $$
            BEGIN
                IF to_regclass('public.companies') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_companies_stripe_customer
                    ON companies (stripe_customer_id)
                    WHERE stripe_customer_id IS NOT NULL;
                END IF;
            END $$;
            """,
            """
            CREATE TABLE IF NOT EXISTS fact_usage_event (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id),
                event_type VARCHAR(50) NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 1,
                period_month VARCHAR(7) NOT NULL,
                metadata_json TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )
            """,
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_usage_event') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_usage_event_company_period_type
                    ON fact_usage_event (company_id, period_month, event_type);
                    CREATE INDEX IF NOT EXISTS ix_usage_event_company_type
                    ON fact_usage_event (company_id, event_type);
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260314_022_razorpay_billing",
        description=(
            "Replace Stripe billing columns with Razorpay equivalents on the companies table."
        ),
        statements=[
            # Add Razorpay columns
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS razorpay_customer_id VARCHAR",
            "ALTER TABLE IF EXISTS companies ADD COLUMN IF NOT EXISTS razorpay_subscription_id VARCHAR",
            # Migrate any data from Stripe columns (handles case where 021 ran but 022 has not)
            """
            DO $$
            BEGIN
                IF to_regclass('public.companies') IS NOT NULL
                   AND EXISTS (
                       SELECT 1 FROM information_schema.columns
                       WHERE table_schema = 'public'
                         AND table_name = 'companies'
                         AND column_name = 'stripe_customer_id'
                   )
                THEN
                    UPDATE companies
                    SET razorpay_customer_id = stripe_customer_id
                    WHERE stripe_customer_id IS NOT NULL
                      AND razorpay_customer_id IS NULL;

                    UPDATE companies
                    SET razorpay_subscription_id = stripe_subscription_id
                    WHERE stripe_subscription_id IS NOT NULL
                      AND razorpay_subscription_id IS NULL;
                END IF;
            END $$;
            """,
            # Drop old Stripe columns + their index
            """
            DO $$
            BEGIN
                IF to_regclass('public.companies') IS NOT NULL THEN
                    DROP INDEX IF EXISTS ix_companies_stripe_customer;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'companies'
                      AND column_name = 'stripe_customer_id'
                ) THEN
                    ALTER TABLE companies DROP COLUMN stripe_customer_id;
                END IF;
            END $$;
            """,
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'companies'
                      AND column_name = 'stripe_subscription_id'
                ) THEN
                    ALTER TABLE companies DROP COLUMN stripe_subscription_id;
                END IF;
            END $$;
            """,
            # Index on new column
            """
            DO $$
            BEGIN
                IF to_regclass('public.companies') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_companies_razorpay_customer
                    ON companies (razorpay_customer_id)
                    WHERE razorpay_customer_id IS NOT NULL;
                END IF;
            END $$;
            """,
        ],
    ),
    Migration(
        version="20260512_023_user_registration",
        description="Add full_name column to users table to support self-service registration.",
        statements=[
            "ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS full_name VARCHAR",
        ],
    ),
    Migration(
        version="20260605_024_fact_sales_returns_support",
        description=(
            "Support negative sales_amount (product returns) in fact_sales. "
            "Drops the overly strict chk_fact_sales_positive_sales_amount and "
            "chk_fact_sales_positive_quantity constraints, adds is_return and "
            "gross_sales_amount columns, backfills existing rows, and replaces "
            "the partial index so KPI queries include return transactions."
        ),
        statements=[
            # 1. Drop the constraint that blocks negative sales amounts (returns).
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    ALTER TABLE fact_sales
                    DROP CONSTRAINT IF EXISTS chk_fact_sales_positive_sales_amount;
                END IF;
            END $$;
            """,
            # 2. Drop the constraint that blocks zero/negative quantity (return items).
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    ALTER TABLE fact_sales
                    DROP CONSTRAINT IF EXISTS chk_fact_sales_positive_quantity;
                END IF;
            END $$;
            """,
            # 3. Drop the partial index that filters sales_amount > 0 (now invalid
            #    because returns have negative amounts and must be included in KPI sums).
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    DROP INDEX IF EXISTS ix_fact_sales_company_time_valid;
                END IF;
            END $$;
            """,
            # 4. Add is_return flag: TRUE for product returns (negative revenue rows).
            "ALTER TABLE IF EXISTS fact_sales ADD COLUMN IF NOT EXISTS is_return BOOLEAN NOT NULL DEFAULT FALSE",
            # 5. Add gross_sales_amount: ABS(sales_amount) for easy gross-vs-net queries.
            "ALTER TABLE IF EXISTS fact_sales ADD COLUMN IF NOT EXISTS gross_sales_amount FLOAT",
            # 6. Backfill: mark existing negative-revenue rows as returns and compute
            #    gross_sales_amount for all rows that haven't been filled yet.
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    UPDATE fact_sales
                    SET
                        is_return = CASE WHEN sales_amount < 0 THEN TRUE ELSE FALSE END,
                        gross_sales_amount = ABS(sales_amount)
                    WHERE gross_sales_amount IS NULL;
                END IF;
            END $$;
            """,
            # 7. Softer constraint: allow any sales_amount as long as is_return matches sign.
            #    NOT VALID — skips rescanning existing rows (backfill above handles correctness).
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL
                   AND NOT EXISTS (
                       SELECT 1 FROM pg_constraint
                       WHERE conname = 'chk_fact_sales_valid_amount'
                         AND conrelid = 'public.fact_sales'::regclass
                   )
                THEN
                    ALTER TABLE fact_sales
                    ADD CONSTRAINT chk_fact_sales_valid_amount
                    CHECK (
                        (is_return = FALSE AND sales_amount >= 0)
                        OR
                        (is_return = TRUE  AND sales_amount <= 0)
                    ) NOT VALID;
                END IF;
            END $$;
            """,
            # 8. Replace the dropped partial index with a full composite index so
            #    KPI time-series queries (which now include returns) stay fast.
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_sales_company_time_all
                    ON fact_sales (company_id, time_id);
                END IF;
            END $$;
            """,
            # 9. Index on is_return for quick gross/return split aggregations.
            """
            DO $$
            BEGIN
                IF to_regclass('public.fact_sales') IS NOT NULL THEN
                    CREATE INDEX IF NOT EXISTS ix_fact_sales_company_is_return
                    ON fact_sales (company_id, is_return);
                END IF;
            END $$;
            """,
        ],
    ),
]

MIGRATION_LOCK_KEY = 2026022201


@dataclass(frozen=True)
class SchemaStatus:
    latest_code_version: str | None
    latest_applied_version: str | None
    pending_versions: tuple[str, ...]
    unexpected_versions: tuple[str, ...]
    schema_history_present: bool

    @property
    def compatible(self) -> bool:
        return self.schema_history_present and not self.pending_versions and not self.unexpected_versions


class SchemaCompatibilityError(RuntimeError):
    pass


def _fetch_applied_versions(conn: Connection) -> tuple[str, ...]:
    if not _table_exists(conn, "schema_migrations"):
        return ()
    return tuple(
        str(row.version)
        for row in conn.execute(text("SELECT version FROM schema_migrations")).all()
    )


def get_schema_status(engine: Engine) -> SchemaStatus:
    code_versions = tuple(migration.version for migration in MIGRATIONS)

    with engine.begin() as conn:
        schema_history_present = _table_exists(conn, "schema_migrations")
        raw_applied_versions = _fetch_applied_versions(conn)

    applied_set = set(raw_applied_versions)
    code_version_set = set(code_versions)
    pending_versions = tuple(version for version in code_versions if version not in applied_set)
    unexpected_versions = tuple(version for version in raw_applied_versions if version not in code_version_set)
    applied_in_code_order = tuple(version for version in code_versions if version in applied_set)

    latest_code_version = code_versions[-1] if code_versions else None
    latest_applied_version = None
    if applied_in_code_order:
        latest_applied_version = applied_in_code_order[-1]
    elif raw_applied_versions:
        latest_applied_version = raw_applied_versions[-1]

    return SchemaStatus(
        latest_code_version=latest_code_version,
        latest_applied_version=latest_applied_version,
        pending_versions=pending_versions,
        unexpected_versions=unexpected_versions,
        schema_history_present=schema_history_present,
    )


def require_schema_compatible(engine: Engine) -> SchemaStatus:
    try:
        status = get_schema_status(engine)
    except Exception as exc:  # noqa: BLE001
        raise SchemaCompatibilityError(f"Failed to inspect database schema state: {exc}") from exc

    if status.compatible:
        return status

    reasons: list[str] = []
    if not status.schema_history_present:
        reasons.append("schema_migrations table is missing")
    if status.pending_versions:
        reasons.append(f"pending migrations: {', '.join(status.pending_versions)}")
    if status.unexpected_versions:
        reasons.append(f"database has unknown migration versions: {', '.join(status.unexpected_versions)}")

    message = (
        "Database schema is incompatible with this API build. "
        f"latest_code_version={status.latest_code_version!r} "
        f"latest_applied_version={status.latest_applied_version!r}. "
        + "; ".join(reasons)
        + ". Run the explicit migration step before starting the API."
    )
    raise SchemaCompatibilityError(message)


def run_migrations(engine: Engine) -> None:
    with engine.begin() as conn:
        lock_acquired = False
        try:
            if engine.dialect.name == "postgresql":
                conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": MIGRATION_LOCK_KEY})
                lock_acquired = True

            # Bootstrap base schema first, then apply versioned deltas.
            from app.database import Base

            Base.metadata.create_all(bind=conn)
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version VARCHAR(128) PRIMARY KEY,
                        description TEXT NOT NULL,
                        applied_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                    )
                    """
                )
            )

            applied = {
                row.version
                for row in conn.execute(text("SELECT version FROM schema_migrations")).all()
            }

            for migration in MIGRATIONS:
                if migration.version in applied:
                    continue

                for statement in migration.statements:
                    conn.execute(text(statement))
                if migration.python is not None:
                    migration.python(conn)
                conn.execute(
                    text(
                        """
                        INSERT INTO schema_migrations (version, description)
                        VALUES (:version, :description)
                        ON CONFLICT (version) DO NOTHING
                        """
                    ),
                    {
                        "version": migration.version,
                        "description": migration.description,
                    },
                )
                applied.add(migration.version)
        finally:
            if lock_acquired:
                conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": MIGRATION_LOCK_KEY})

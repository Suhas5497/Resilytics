from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.warehouse.tenant_query_guard import validate_and_scope_sql

try:
    import duckdb
except ModuleNotFoundError:  # pragma: no cover - optional dependency in some envs
    duckdb = None  # type: ignore[assignment]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class DuckDBWarehouseService:
    """
    Embedded analytics warehouse.
    Postgres stays the source of truth for operational writes.
    DuckDB holds denormalized analytical tables for fast ad hoc reads.
    """

    TABLE_FACT_SALES = "wh_fact_sales"
    TABLE_FACT_DAILY_REVENUE = "wh_fact_daily_revenue"
    TABLE_FACT_INTELLIGENCE = "wh_fact_intelligence_snapshot"
    TABLE_FACT_SCENARIO_RUNS = "wh_fact_scenario_runs"
    TABLE_FACT_DECISION_MEMORY = "wh_fact_decision_memory"
    TABLE_DIM_COMPANY = "wh_dim_company"
    TABLE_DIM_PRODUCT = "wh_dim_product"
    TABLE_DIM_CUSTOMER = "wh_dim_customer"
    TABLE_DIM_TIME = "wh_dim_time"

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def enabled() -> bool:
        return _env_bool("WAREHOUSE_DUCKDB_ENABLED", default=True) and duckdb is not None

    @staticmethod
    def database_path() -> str:
        return os.getenv("WAREHOUSE_DUCKDB_PATH", "/tmp/resilytics_analytics.duckdb")

    @classmethod
    def status(cls) -> Dict[str, Any]:
        path = Path(cls.database_path())
        return {
            "warehouse_enabled": cls.enabled(),
            "backend": "duckdb",
            "duckdb_installed": duckdb is not None,
            "path": str(path),
            "file_exists": path.exists(),
            "size_bytes": int(path.stat().st_size) if path.exists() else 0,
            "last_modified_at": (
                datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
                if path.exists()
                else None
            ),
            "tables": [
                cls.TABLE_FACT_SALES,
                cls.TABLE_FACT_DAILY_REVENUE,
                cls.TABLE_FACT_INTELLIGENCE,
                cls.TABLE_FACT_SCENARIO_RUNS,
                cls.TABLE_FACT_DECISION_MEMORY,
                cls.TABLE_DIM_COMPANY,
                cls.TABLE_DIM_PRODUCT,
                cls.TABLE_DIM_CUSTOMER,
                cls.TABLE_DIM_TIME,
            ],
        }

    @classmethod
    def _ensure_parent_dir(cls) -> None:
        path = Path(cls.database_path())
        if not path.parent.exists():
            path.parent.mkdir(parents=True, exist_ok=True)

    @classmethod
    def _connect(cls) -> duckdb.DuckDBPyConnection:
        if duckdb is None:
            raise ValueError("duckdb package is not installed.")
        cls._ensure_parent_dir()
        conn = duckdb.connect(cls.database_path())
        conn.execute("PRAGMA threads=4")
        return conn

    @staticmethod
    def _table_exists(conn: duckdb.DuckDBPyConnection, table_name: str) -> bool:
        row = conn.execute(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = 'main'
              AND table_name = ?
            LIMIT 1
            """,
            [table_name],
        ).fetchone()
        return row is not None

    @classmethod
    def _ensure_tables(cls, conn: duckdb.DuckDBPyConnection) -> None:
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_DIM_COMPANY} (
                company_id INTEGER,
                company_name VARCHAR,
                industry VARCHAR,
                country VARCHAR,
                subscription_plan VARCHAR,
                subscription_status VARCHAR,
                created_at TIMESTAMP
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_DIM_PRODUCT} (
                company_id INTEGER,
                product_id INTEGER,
                product_name VARCHAR,
                category VARCHAR,
                sku VARCHAR,
                created_at TIMESTAMP
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_DIM_CUSTOMER} (
                company_id INTEGER,
                customer_id INTEGER,
                external_customer_id VARCHAR,
                gender VARCHAR,
                age_group VARCHAR,
                created_at TIMESTAMP
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_DIM_TIME} (
                company_id INTEGER,
                time_id INTEGER,
                date DATE,
                year INTEGER,
                month INTEGER,
                week INTEGER,
                day INTEGER,
                day_of_week INTEGER,
                hour INTEGER
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_FACT_SALES} (
                company_id INTEGER,
                sale_id INTEGER,
                product_id INTEGER,
                customer_id INTEGER,
                region_id INTEGER,
                time_id INTEGER,
                date DATE,
                revenue DOUBLE,
                quantity DOUBLE,
                price_per_unit DOUBLE,
                margin_amount DOUBLE,
                channel VARCHAR,
                location VARCHAR,
                currency VARCHAR,
                created_at TIMESTAMP
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_FACT_DAILY_REVENUE} (
                company_id INTEGER,
                date DATE,
                total_revenue DOUBLE,
                total_orders BIGINT,
                avg_order_value DOUBLE,
                volatility_index DOUBLE,
                created_at TIMESTAMP
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_FACT_INTELLIGENCE} (
                company_id INTEGER,
                snapshot_date DATE,
                composite_intelligence_score DOUBLE,
                business_health_score DOUBLE,
                revenue_fragility_index DOUBLE,
                sku_dependency_risk DOUBLE,
                growth_momentum_signal DOUBLE,
                geographic_exposure_risk DOUBLE,
                operational_volatility_score DOUBLE,
                confidence_score DOUBLE,
                model_version VARCHAR,
                created_at TIMESTAMP
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_FACT_SCENARIO_RUNS} (
                company_id INTEGER,
                scenario_run_id VARCHAR,
                question_text VARCHAR,
                option_name VARCHAR,
                rank INTEGER,
                strategy_score DOUBLE,
                projected_revenue_delta_pct DOUBLE,
                projected_margin_delta_bps DOUBLE,
                confidence DOUBLE,
                run_created_at TIMESTAMP,
                option_created_at TIMESTAMP
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {cls.TABLE_FACT_DECISION_MEMORY} (
                company_id INTEGER,
                memory_id VARCHAR,
                scenario_run_id VARCHAR,
                strategy_name VARCHAR,
                predicted_revenue_delta_pct DOUBLE,
                predicted_margin_delta_bps DOUBLE,
                predicted_confidence DOUBLE,
                success_score DOUBLE,
                outcome_status VARCHAR,
                actual_revenue_delta_pct DOUBLE,
                actual_margin_delta_bps DOUBLE,
                created_at TIMESTAMP,
                updated_at TIMESTAMP
            )
            """
        )
        conn.execute(
            f"""
            CREATE OR REPLACE VIEW wh_mv_intelligence_latest AS
            SELECT i.*
            FROM {cls.TABLE_FACT_INTELLIGENCE} i
            JOIN (
                SELECT company_id, MAX(snapshot_date) AS snapshot_date
                FROM {cls.TABLE_FACT_INTELLIGENCE}
                GROUP BY company_id
            ) latest
              ON latest.company_id = i.company_id
             AND latest.snapshot_date = i.snapshot_date
            """
        )
        conn.execute(
            f"""
            CREATE OR REPLACE VIEW wh_mv_strategy_success_90d AS
            SELECT
                company_id,
                strategy_name,
                COUNT(*) AS sample_size,
                AVG(success_score) AS success_rate,
                AVG(predicted_revenue_delta_pct) AS avg_predicted_revenue_delta_pct,
                AVG(actual_revenue_delta_pct) AS avg_actual_revenue_delta_pct
            FROM {cls.TABLE_FACT_DECISION_MEMORY}
            WHERE success_score IS NOT NULL
              AND created_at >= NOW() - INTERVAL 90 DAY
            GROUP BY company_id, strategy_name
            """
        )

    @staticmethod
    def _rows_to_df(rows: Iterable[Dict[str, Any]], columns: List[str]) -> pd.DataFrame:
        frame = pd.DataFrame(list(rows))
        if frame.empty:
            frame = pd.DataFrame(columns=columns)
        return frame[columns]

    def _pg_table_exists(self, table_name: str) -> bool:
        try:
            row = self.db.execute(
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
        except Exception:  # noqa: BLE001
            # information_schema lookup is Postgres-specific.
            return False

    @classmethod
    def _replace_company_slice(
        cls,
        conn: duckdb.DuckDBPyConnection,
        *,
        table_name: str,
        company_id: int,
        frame: pd.DataFrame,
    ) -> int:
        conn.execute(f"DELETE FROM {table_name} WHERE company_id = ?", [int(company_id)])
        if frame.empty:
            return 0
        conn.register("tmp_company_slice", frame)
        conn.execute(f"INSERT INTO {table_name} SELECT * FROM tmp_company_slice")
        conn.unregister("tmp_company_slice")
        return int(len(frame))

    def sync_company(self, *, company_id: int) -> Dict[str, Any]:
        if not self.enabled():
            return {
                "ok": False,
                "message": "DuckDB warehouse is disabled.",
                "company_id": company_id,
                "rows_synced": {},
            }

        dim_company_rows = []
        if self._pg_table_exists("companies"):
            dim_company_rows = self.db.execute(
                text(
                    """
                    SELECT
                        id AS company_id,
                        name AS company_name,
                        industry,
                        country,
                        subscription_plan,
                        subscription_status,
                        created_at
                    FROM companies
                    WHERE id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        dim_company_df = self._rows_to_df(
            dim_company_rows,
            [
                "company_id",
                "company_name",
                "industry",
                "country",
                "subscription_plan",
                "subscription_status",
                "created_at",
            ],
        )

        dim_product_rows = []
        if self._pg_table_exists("dim_product"):
            dim_product_rows = self.db.execute(
                text(
                    """
                    SELECT
                        company_id,
                        id AS product_id,
                        product_name,
                        category,
                        sku,
                        created_at
                    FROM dim_product
                    WHERE company_id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        dim_product_df = self._rows_to_df(
            dim_product_rows,
            [
                "company_id",
                "product_id",
                "product_name",
                "category",
                "sku",
                "created_at",
            ],
        )

        dim_customer_rows = []
        if self._pg_table_exists("dim_customer"):
            dim_customer_rows = self.db.execute(
                text(
                    """
                    SELECT
                        company_id,
                        id AS customer_id,
                        external_customer_id,
                        gender,
                        age_group,
                        created_at
                    FROM dim_customer
                    WHERE company_id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        dim_customer_df = self._rows_to_df(
            dim_customer_rows,
            [
                "company_id",
                "customer_id",
                "external_customer_id",
                "gender",
                "age_group",
                "created_at",
            ],
        )

        dim_time_rows = []
        if self._pg_table_exists("dim_time") and self._pg_table_exists("fact_sales"):
            dim_time_rows = self.db.execute(
                text(
                    """
                    SELECT DISTINCT
                        fs.company_id,
                        dt.id AS time_id,
                        dt.date,
                        dt.year,
                        dt.month,
                        dt.week,
                        dt.day,
                        dt.day_of_week,
                        dt.hour
                    FROM fact_sales fs
                    JOIN dim_time dt ON dt.id = fs.time_id
                    WHERE fs.company_id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        dim_time_df = self._rows_to_df(
            dim_time_rows,
            [
                "company_id",
                "time_id",
                "date",
                "year",
                "month",
                "week",
                "day",
                "day_of_week",
                "hour",
            ],
        )

        fact_sales_rows = []
        if self._pg_table_exists("fact_sales") and self._pg_table_exists("dim_time"):
            fact_sales_rows = self.db.execute(
                text(
                    """
                    SELECT
                        fs.company_id,
                        fs.id AS sale_id,
                        fs.product_id,
                        fs.customer_id,
                        fs.region_id,
                        fs.time_id,
                        dt.date,
                        fs.sales_amount AS revenue,
                        fs.quantity,
                        fs.price_per_unit,
                        fs.margin_amount,
                        'unknown' AS channel,
                        COALESCE(dr.region_name, 'unknown') AS location,
                        'USD' AS currency,
                        NULL::timestamp AS created_at
                    FROM fact_sales fs
                    JOIN dim_time dt ON dt.id = fs.time_id
                    LEFT JOIN dim_region dr ON dr.id = fs.region_id
                    WHERE fs.company_id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        fact_sales_df = self._rows_to_df(
            fact_sales_rows,
            [
                "company_id",
                "sale_id",
                "product_id",
                "customer_id",
                "region_id",
                "time_id",
                "date",
                "revenue",
                "quantity",
                "price_per_unit",
                "margin_amount",
                "channel",
                "location",
                "currency",
                "created_at",
            ],
        )

        daily_rows = []
        if self._pg_table_exists("fact_daily_revenue"):
            daily_rows = self.db.execute(
                text(
                    """
                    SELECT
                        company_id,
                        date,
                        total_revenue,
                        total_orders,
                        avg_order_value,
                        volatility_index,
                        created_at
                    FROM fact_daily_revenue
                    WHERE company_id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        daily_df = self._rows_to_df(
            daily_rows,
            [
                "company_id",
                "date",
                "total_revenue",
                "total_orders",
                "avg_order_value",
                "volatility_index",
                "created_at",
            ],
        )

        intelligence_rows = []
        if self._pg_table_exists("fact_intelligence_snapshot"):
            intelligence_rows = self.db.execute(
                text(
                    """
                    SELECT
                        company_id,
                        snapshot_date,
                        composite_intelligence_score,
                        business_health_score,
                        revenue_fragility_index,
                        sku_dependency_risk,
                        growth_momentum_signal,
                        geographic_exposure_risk,
                        operational_volatility_score,
                        confidence_score,
                        model_version,
                        created_at
                    FROM fact_intelligence_snapshot
                    WHERE company_id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        intelligence_df = self._rows_to_df(
            intelligence_rows,
            [
                "company_id",
                "snapshot_date",
                "composite_intelligence_score",
                "business_health_score",
                "revenue_fragility_index",
                "sku_dependency_risk",
                "growth_momentum_signal",
                "geographic_exposure_risk",
                "operational_volatility_score",
                "confidence_score",
                "model_version",
                "created_at",
            ],
        )

        scenario_rows = []
        if self._pg_table_exists("fact_scenario_option") and self._pg_table_exists("fact_scenario_run"):
            scenario_rows = self.db.execute(
                text(
                    """
                    SELECT
                        so.company_id,
                        sr.scenario_run_id,
                        sr.question_text,
                        so.option_name,
                        so.rank,
                        so.strategy_score,
                        so.projected_revenue_delta_pct,
                        so.projected_margin_delta_bps,
                        so.confidence,
                        sr.created_at AS run_created_at,
                        so.created_at AS option_created_at
                    FROM fact_scenario_option so
                    JOIN fact_scenario_run sr ON sr.id = so.scenario_run_fk
                    WHERE so.company_id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        scenario_df = self._rows_to_df(
            scenario_rows,
            [
                "company_id",
                "scenario_run_id",
                "question_text",
                "option_name",
                "rank",
                "strategy_score",
                "projected_revenue_delta_pct",
                "projected_margin_delta_bps",
                "confidence",
                "run_created_at",
                "option_created_at",
            ],
        )

        decision_memory_rows = []
        if self._pg_table_exists("fact_decision_memory"):
            decision_memory_rows = self.db.execute(
                text(
                    """
                    SELECT
                        company_id,
                        memory_id,
                        scenario_run_id,
                        strategy_name,
                        predicted_revenue_delta_pct,
                        predicted_margin_delta_bps,
                        predicted_confidence,
                        success_score,
                        outcome_status,
                        actual_revenue_delta_pct,
                        actual_margin_delta_bps,
                        created_at,
                        updated_at
                    FROM fact_decision_memory
                    WHERE company_id = :company_id
                    """
                ),
                {"company_id": company_id},
            ).mappings().all()
        decision_memory_df = self._rows_to_df(
            decision_memory_rows,
            [
                "company_id",
                "memory_id",
                "scenario_run_id",
                "strategy_name",
                "predicted_revenue_delta_pct",
                "predicted_margin_delta_bps",
                "predicted_confidence",
                "success_score",
                "outcome_status",
                "actual_revenue_delta_pct",
                "actual_margin_delta_bps",
                "created_at",
                "updated_at",
            ],
        )

        conn = self._connect()
        try:
            self._ensure_tables(conn)
            rows_synced = {
                self.TABLE_DIM_COMPANY: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_DIM_COMPANY,
                    company_id=company_id,
                    frame=dim_company_df,
                ),
                self.TABLE_DIM_PRODUCT: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_DIM_PRODUCT,
                    company_id=company_id,
                    frame=dim_product_df,
                ),
                self.TABLE_DIM_CUSTOMER: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_DIM_CUSTOMER,
                    company_id=company_id,
                    frame=dim_customer_df,
                ),
                self.TABLE_DIM_TIME: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_DIM_TIME,
                    company_id=company_id,
                    frame=dim_time_df,
                ),
                self.TABLE_FACT_SALES: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_FACT_SALES,
                    company_id=company_id,
                    frame=fact_sales_df,
                ),
                self.TABLE_FACT_DAILY_REVENUE: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_FACT_DAILY_REVENUE,
                    company_id=company_id,
                    frame=daily_df,
                ),
                self.TABLE_FACT_INTELLIGENCE: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_FACT_INTELLIGENCE,
                    company_id=company_id,
                    frame=intelligence_df,
                ),
                self.TABLE_FACT_SCENARIO_RUNS: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_FACT_SCENARIO_RUNS,
                    company_id=company_id,
                    frame=scenario_df,
                ),
                self.TABLE_FACT_DECISION_MEMORY: self._replace_company_slice(
                    conn,
                    table_name=self.TABLE_FACT_DECISION_MEMORY,
                    company_id=company_id,
                    frame=decision_memory_df,
                ),
            }
            return {
                "ok": True,
                "company_id": company_id,
                "backend": "duckdb",
                "warehouse_path": self.database_path(),
                "rows_synced": rows_synced,
            }
        finally:
            conn.close()

    def query(self, *, sql: str, max_rows: int = 500, company_id: int | None = None) -> Dict[str, Any]:
        if company_id is None:
            raise ValueError("company_id is required for warehouse queries.")
        limit = max(1, min(2000, int(max_rows)))
        guarded = validate_and_scope_sql(query=sql, tenant_id=int(company_id), max_rows=limit)

        conn = self._connect()
        try:
            self._ensure_tables(conn)
            frame = conn.execute(guarded.sql, list(guarded.params)).df()
            return {
                "backend": "duckdb",
                "row_count": int(len(frame)),
                "columns": [str(col) for col in frame.columns.tolist()],
                "rows": frame.where(pd.notnull(frame), None).to_dict(orient="records"),
            }
        finally:
            conn.close()

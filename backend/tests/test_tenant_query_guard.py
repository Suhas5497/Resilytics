from __future__ import annotations

from app.services.warehouse.duckdb_warehouse_service import DuckDBWarehouseService
from app.services.warehouse.tenant_query_guard import validate_and_scope_sql


def _seed_warehouse() -> None:
    conn = DuckDBWarehouseService._connect()
    try:
        DuckDBWarehouseService._ensure_tables(conn)
        conn.execute(f"DELETE FROM {DuckDBWarehouseService.TABLE_FACT_SALES}")
        conn.execute(f"DELETE FROM {DuckDBWarehouseService.TABLE_DIM_PRODUCT}")

        conn.execute(
            f"""
            INSERT INTO {DuckDBWarehouseService.TABLE_FACT_SALES} (
                company_id, sale_id, product_id, customer_id, region_id, time_id, date,
                revenue, quantity, price_per_unit, margin_amount, channel, location, currency, created_at
            ) VALUES
                (1, 101, 10, 1, 1, 1, DATE '2026-03-01', 100.0, 1, 100.0, 40.0, 'online', 'IN', 'USD', NOW()),
                (1, 102, 20, 2, 1, 1, DATE '2026-03-02', 200.0, 1, 200.0, 70.0, 'online', 'IN', 'USD', NOW()),
                (2, 201, 10, 3, 1, 1, DATE '2026-03-01', 999.0, 1, 999.0, 300.0, 'offline', 'US', 'USD', NOW())
            """
        )
        conn.execute(
            f"""
            INSERT INTO {DuckDBWarehouseService.TABLE_DIM_PRODUCT} (
                company_id, product_id, product_name, category, sku, created_at
            ) VALUES
                (1, 10, 'Alpha', 'A', 'SKU-A', NOW()),
                (1, 20, 'Beta', 'B', 'SKU-B', NOW()),
                (2, 10, 'LeakCandidate', 'A', 'SKU-X', NOW())
            """
        )
    finally:
        conn.close()


def test_validate_and_scope_sql_injects_tenant_filters_and_limit():
    guarded = validate_and_scope_sql(
        query="SELECT revenue FROM wh_fact_sales s ORDER BY revenue DESC",
        tenant_id=7,
        max_rows=25,
    )

    assert "s.company_id = ?" in guarded.sql
    assert guarded.sql.endswith("LIMIT ?")
    assert guarded.params == (7, 25)


def test_validate_and_scope_sql_rejects_semicolons():
    try:
        validate_and_scope_sql(
            query="SELECT * FROM wh_fact_sales; SELECT * FROM wh_dim_product",
            tenant_id=1,
            max_rows=10,
        )
    except ValueError as exc:
        assert "single SELECT statement" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("Expected semicolon-separated query to be rejected.")


def test_validate_and_scope_sql_rejects_subqueries():
    try:
        validate_and_scope_sql(
            query="SELECT * FROM (SELECT * FROM wh_fact_sales) x",
            tenant_id=1,
            max_rows=10,
        )
    except ValueError as exc:
        assert "Subqueries are not supported" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("Expected subquery to be rejected.")


def test_validate_and_scope_sql_rejects_non_allowlisted_sources():
    try:
        validate_and_scope_sql(
            query="SELECT * FROM information_schema.tables",
            tenant_id=1,
            max_rows=10,
        )
    except ValueError as exc:
        assert "not allowed" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("Expected forbidden source to be rejected.")


def test_validate_and_scope_sql_rejects_left_join():
    try:
        validate_and_scope_sql(
            query=(
                "SELECT s.revenue, p.product_name "
                "FROM wh_fact_sales s LEFT JOIN wh_dim_product p ON p.product_id = s.product_id"
            ),
            tenant_id=1,
            max_rows=10,
        )
    except ValueError as exc:
        assert "Only INNER JOIN" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("Expected LEFT JOIN to be rejected.")


def test_duckdb_query_service_scopes_single_table_query(monkeypatch, tmp_path):
    db_path = tmp_path / "warehouse.duckdb"
    monkeypatch.setenv("WAREHOUSE_DUCKDB_PATH", str(db_path))
    _seed_warehouse()

    service = DuckDBWarehouseService(db=None)  # type: ignore[arg-type]
    result = service.query(
        sql="SELECT company_id, revenue FROM wh_fact_sales ORDER BY revenue DESC",
        max_rows=10,
        company_id=1,
    )

    assert result["row_count"] == 2
    assert [row["revenue"] for row in result["rows"]] == [200.0, 100.0]
    assert all(row["company_id"] == 1 for row in result["rows"])


def test_duckdb_query_service_scopes_join_query(monkeypatch, tmp_path):
    db_path = tmp_path / "warehouse.duckdb"
    monkeypatch.setenv("WAREHOUSE_DUCKDB_PATH", str(db_path))
    _seed_warehouse()

    service = DuckDBWarehouseService(db=None)  # type: ignore[arg-type]
    result = service.query(
        sql=(
            "SELECT s.company_id, s.revenue, p.product_name "
            "FROM wh_fact_sales s "
            "JOIN wh_dim_product p ON p.product_id = s.product_id "
            "ORDER BY s.revenue"
        ),
        max_rows=10,
        company_id=1,
    )

    assert result["row_count"] == 2
    assert [row["product_name"] for row in result["rows"]] == ["Alpha", "Beta"]
    assert all(row["company_id"] == 1 for row in result["rows"])


def test_duckdb_query_service_allows_aggregates_without_company_id_in_projection(monkeypatch, tmp_path):
    db_path = tmp_path / "warehouse.duckdb"
    monkeypatch.setenv("WAREHOUSE_DUCKDB_PATH", str(db_path))
    _seed_warehouse()

    service = DuckDBWarehouseService(db=None)  # type: ignore[arg-type]
    result = service.query(
        sql="SELECT SUM(revenue) AS total_revenue FROM wh_fact_sales",
        max_rows=10,
        company_id=1,
    )

    assert result["row_count"] == 1
    assert result["rows"][0]["total_revenue"] == 300.0


def test_duckdb_query_service_enforces_max_rows(monkeypatch, tmp_path):
    db_path = tmp_path / "warehouse.duckdb"
    monkeypatch.setenv("WAREHOUSE_DUCKDB_PATH", str(db_path))
    _seed_warehouse()

    service = DuckDBWarehouseService(db=None)  # type: ignore[arg-type]
    result = service.query(
        sql="SELECT company_id, revenue FROM wh_fact_sales ORDER BY revenue DESC",
        max_rows=1,
        company_id=1,
    )

    assert result["row_count"] == 1
    assert result["rows"][0]["revenue"] == 200.0

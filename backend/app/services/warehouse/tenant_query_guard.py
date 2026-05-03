from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from sqlglot import exp, parse_one
from sqlglot.errors import ParseError


@dataclass(frozen=True)
class WarehouseSourceMeta:
    name: str
    tenant_column: str = "company_id"
    tenant_scoped: bool = True


@dataclass(frozen=True)
class WarehouseSourceRef:
    name: str
    alias: str
    meta: WarehouseSourceMeta


@dataclass(frozen=True)
class GuardedWarehouseQuery:
    sql: str
    params: tuple[int, ...]
    sources: tuple[str, ...]


ALLOWED_WAREHOUSE_SOURCES: dict[str, WarehouseSourceMeta] = {
    "wh_fact_sales": WarehouseSourceMeta(name="wh_fact_sales"),
    "wh_fact_daily_revenue": WarehouseSourceMeta(name="wh_fact_daily_revenue"),
    "wh_fact_intelligence_snapshot": WarehouseSourceMeta(name="wh_fact_intelligence_snapshot"),
    "wh_fact_scenario_runs": WarehouseSourceMeta(name="wh_fact_scenario_runs"),
    "wh_fact_decision_memory": WarehouseSourceMeta(name="wh_fact_decision_memory"),
    "wh_dim_company": WarehouseSourceMeta(name="wh_dim_company"),
    "wh_dim_product": WarehouseSourceMeta(name="wh_dim_product"),
    "wh_dim_customer": WarehouseSourceMeta(name="wh_dim_customer"),
    "wh_dim_time": WarehouseSourceMeta(name="wh_dim_time"),
    "wh_mv_intelligence_latest": WarehouseSourceMeta(name="wh_mv_intelligence_latest"),
    "wh_mv_strategy_success_90d": WarehouseSourceMeta(name="wh_mv_strategy_success_90d"),
}


def _validate_sql_text(statement: str) -> str:
    normalized = (statement or "").strip()
    if not normalized:
        raise ValueError("sql is required.")
    if ";" in normalized:
        raise ValueError("Warehouse query must contain a single SELECT statement without semicolons.")
    return normalized


def _parse_select(statement: str) -> exp.Select:
    try:
        parsed = parse_one(statement, read="duckdb")
    except ParseError as exc:
        raise ValueError("Warehouse query could not be parsed safely.") from exc

    if not isinstance(parsed, exp.Select):
        raise ValueError("Warehouse query supports single SELECT statements only.")
    return parsed


def _reject_unsupported_shapes(parsed: exp.Select) -> None:
    if parsed.args.get("with") is not None:
        raise ValueError("Common table expressions are not supported for warehouse queries.")
    if list(parsed.find_all(exp.Subquery)):
        raise ValueError("Subqueries are not supported for warehouse queries.")
    if list(parsed.find_all(exp.Union)) or list(parsed.find_all(exp.Intersect)) or list(parsed.find_all(exp.Except)):
        raise ValueError("Set operations are not supported for warehouse queries.")
    if list(parsed.find_all(exp.Window)):
        raise ValueError("Window functions are not supported for warehouse queries.")
    if list(parsed.find_all(exp.Placeholder)):
        raise ValueError("Parameterized SQL placeholders are not allowed in warehouse queries.")


def _source_from_table(table: exp.Table) -> WarehouseSourceRef:
    if table.catalog or table.db:
        raise ValueError("Schema-qualified or catalog-qualified sources are not allowed in warehouse queries.")

    table_name = (table.name or "").lower()
    if table_name not in ALLOWED_WAREHOUSE_SOURCES:
        raise ValueError(f"Warehouse source '{table_name}' is not approved.")

    alias = str(table.alias_or_name or table_name)
    meta = ALLOWED_WAREHOUSE_SOURCES[table_name]
    return WarehouseSourceRef(name=table_name, alias=alias, meta=meta)


def _collect_sources(parsed: exp.Select) -> list[WarehouseSourceRef]:
    from_clause = parsed.args.get("from")
    if from_clause is None or not isinstance(from_clause.this, exp.Table):
        raise ValueError("Warehouse query must select directly from approved warehouse tables or views.")

    sources = [_source_from_table(from_clause.this)]
    for join in parsed.args.get("joins") or []:
        side = str(join.args.get("side") or "").lower()
        kind = str(join.args.get("kind") or "").lower()
        if side and side != "inner":
            raise ValueError("Only INNER JOIN is supported for warehouse queries.")
        if kind and kind != "inner":
            raise ValueError("Only INNER JOIN is supported for warehouse queries.")
        if join.args.get("on") is None:
            raise ValueError("JOIN clauses must include an ON predicate.")
        if not isinstance(join.this, exp.Table):
            raise ValueError("Joined warehouse sources must be direct approved tables or views.")
        sources.append(_source_from_table(join.this))
    return sources


def _inject_tenant_filters(parsed: exp.Select, *, tenant_id: int, sources: Sequence[WarehouseSourceRef]) -> tuple[exp.Select, list[int]]:
    scoped = parsed.copy()
    filters = [
        exp.EQ(
            this=exp.column(source.meta.tenant_column, table=source.alias),
            expression=exp.Placeholder(),
        )
        for source in sources
        if source.meta.tenant_scoped
    ]
    if not filters:
        raise ValueError("Warehouse query does not reference any tenant-scoped warehouse sources.")

    scoped_predicate = filters[0]
    for extra in filters[1:]:
        scoped_predicate = exp.and_(scoped_predicate, extra)

    existing_where = scoped.args.get("where")
    if existing_where is not None:
        scoped.set("where", exp.Where(this=exp.and_(existing_where.this, scoped_predicate)))
    else:
        scoped.set("where", exp.Where(this=scoped_predicate))

    params = [int(tenant_id)] * len(filters)
    return scoped, params


def validate_and_scope_sql(*, query: str, tenant_id: int, max_rows: int) -> GuardedWarehouseQuery:
    statement = _validate_sql_text(query)
    parsed = _parse_select(statement)
    _reject_unsupported_shapes(parsed)

    sources = _collect_sources(parsed)
    scoped, params = _inject_tenant_filters(parsed, tenant_id=int(tenant_id), sources=sources)

    wrapped = exp.select("*").from_(
        exp.Subquery(
            this=scoped,
            alias=exp.TableAlias(this=exp.to_identifier("tenant_guard")),
        )
    ).limit(exp.Placeholder())
    params.append(max(1, int(max_rows)))

    return GuardedWarehouseQuery(
        sql=wrapped.sql(dialect="duckdb"),
        params=tuple(params),
        sources=tuple(source.name for source in sources),
    )

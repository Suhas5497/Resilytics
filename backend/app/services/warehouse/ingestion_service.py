from pathlib import Path
import hashlib
import re as _re
from datetime import date as _date
from typing import Any, Dict
import json

import pandas as pd
from sqlalchemy.orm import Session

from app.models.dim_customer import DimCustomer
from app.models.dim_product import DimProduct
from app.models.dim_region import DimRegion
from app.models.dim_time import DimTime
from app.models.fact_sales import FactSales
from app.services.feature_store.canonical_schema import ensure_canonical_columns
from app.services.feature_store.feature_builder import CanonicalFeatureBuilder
from app.services.ingestion_tracking_service import (
    IngestionIssueInput,
    IngestionTrackingService,
)


def _chunked(values: list, chunk_size: int = 4000):
    for idx in range(0, len(values), chunk_size):
        yield values[idx : idx + chunk_size]


def _canonical_to_warehouse(canonical_df: pd.DataFrame) -> pd.DataFrame:
    normalized = pd.DataFrame(
        {
            "product": canonical_df["sku_id"],
            "customer": canonical_df["customer_id"],
            "quantity": canonical_df["quantity"],
            "price_per_unit": canonical_df["price_per_unit"],
            "date": canonical_df["timestamp"],
            "sales_amount": canonical_df["revenue_amount"],
            "margin_amount": canonical_df["margin"],
            "region": canonical_df["region"],
        }
    )
    timestamp_series = pd.to_datetime(normalized["date"], errors="coerce")
    normalized["date_key"] = timestamp_series.dt.date
    normalized["hour_key"] = timestamp_series.dt.hour
    return normalized


def _sales_row_hash(record: Dict) -> str:
    signature = "|".join(
        [
            str(record.get("company_id")),
            str(record.get("product_id")),
            str(record.get("customer_id")),
            str(record.get("region_id")),
            str(record.get("time_id")),
            str(record.get("hour_of_day")),
            f"{float(record.get('quantity', 0.0)):.6f}",
            f"{float(record.get('price_per_unit', 0.0)):.6f}",
            f"{float(record.get('sales_amount', 0.0)):.6f}",
        ]
    )
    return hashlib.sha256(signature.encode("utf-8")).hexdigest()


def _validation_issues(validation: Dict) -> list[IngestionIssueInput]:
    issues: list[IngestionIssueInput] = []
    for message in validation.get("errors", []):
        issues.append(
            IngestionIssueInput(
                issue_type="validation_error",
                severity="error",
                message=message,
            )
        )
    for message in validation.get("warnings", []):
        issues.append(
            IngestionIssueInput(
                issue_type="validation_warning",
                severity="warning",
                message=message,
            )
        )
    return issues


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except Exception:  # noqa: BLE001
            pass
    try:
        if pd.isna(value):
            return None
    except Exception:  # noqa: BLE001
        pass
    return str(value)


def _raw_row_payload(row: pd.Series, max_fields: int = 12) -> Dict[str, Any]:
    payload: Dict[str, Any] = {}
    for column in list(row.index)[:max_fields]:
        payload[str(column)] = _json_safe(row[column])
    return payload


def _source_row_ref(index_value: Any) -> int | None:
    try:
        return int(index_value) + 2
    except Exception:  # noqa: BLE001
        return None


def _build_dq_warnings(
    *,
    return_count: int,
    zero_day_count: int,
    future_date_count: int,
    normalized_region_count: int,
    normalized_cid_count: int,
) -> list:
    warnings: list = []
    if return_count > 0:
        warnings.append(
            f"{return_count:,} return transaction(s) detected — included as negative revenue (reduces net revenue)."
        )
    if zero_day_count > 0:
        warnings.append(
            f"{zero_day_count:,} zero-revenue row(s) kept — count toward operational volatility."
        )
    if future_date_count > 0:
        warnings.append(
            f"{future_date_count:,} future-dated row(s) excluded from analysis."
        )
    if normalized_region_count > 0:
        warnings.append(
            f"{normalized_region_count:,} region name(s) normalized to title case (e.g. 'pune' → 'Pune')."
        )
    if normalized_cid_count > 0:
        warnings.append(
            f"{normalized_cid_count:,} customer ID(s) normalized (special chars removed, uppercased)."
        )
    return warnings


def ingest_sales_dataframe(
    db: Session,
    company_id: int,
    df: pd.DataFrame,
    batch_size: int = 10000,
    source_type: str = "csv",
    source_name: str | None = None,
    dataset_version_id: int | None = None,
    mapping_override: Dict[str, Any] | None = None,
) -> Dict:
    tracking = IngestionTrackingService(db)
    run = tracking.start_run(
        company_id=company_id,
        run_kind="sales",
        source_type=source_type,
        source_name=source_name,
    )

    try:
        if df.empty:
            tracking.finalize_run(
                run,
                status="completed",
                rows_input=0,
                rows_output=0,
                rows_inserted=0,
                rows_skipped=0,
                summary={"message": "empty_dataframe"},
            )
            return {
                "rows_received": 0,
                "rows_parsed": 0,
                "rows_canonical": 0,
                "rows_modeled": 0,
                "rows_rejected": 0,
                "rejection_rate": 0.0,
                "rows_inserted": 0,
                "rows_skipped": 0,
                "rejection_summary": {
                    "sampled": True,
                    "categories": [],
                    "sampled_rows": [],
                },
                "ingestion_run_id": run.id,
            }

        builder = CanonicalFeatureBuilder(db=db)
        builder_source_type = (
            "csv"
            if str(source_type or "").strip().lower() in {"csv", "excel", "upload_csv", "upload_excel"}
            else source_type
        )
        build_result = builder.build(
            company_id=company_id,
            raw_df=df,
            source_type=builder_source_type,
            mapping_override=mapping_override,
            strict=False,
        )
        validation = build_result.validation.as_dict()
        issues = _validation_issues(validation)
        if issues:
            tracking.add_issues(run, issues)

        rows_received = int(len(df))
        rows_parsed = int(len(df))
        applied_mapping = build_result.applied_mapping or builder._resolve_mapping(
            company_id=company_id,
            source_type=builder_source_type,
            mapping_override=mapping_override,
        )
        canonical_df = pd.DataFrame(index=df.index)
        for canonical_col, spec in applied_mapping.items():
            if canonical_col not in canonical_df.columns:
                candidates = builder._mapping_spec_candidates(spec)
                resolved_col = builder._resolve_column(df, candidates)
                if resolved_col is not None:
                    canonical_df[canonical_col] = df[resolved_col]
                    continue
                expression = builder._mapping_spec_expression(spec)
                if expression:
                    try:
                        canonical_df[canonical_col] = builder._evaluate_expression(df, expression)
                    except ValueError:
                        continue
        canonical_df = ensure_canonical_columns(canonical_df)
        canonical_df = builder._coerce_types(canonical_df)
        canonical_df = builder._derive_fields(canonical_df, source_type=builder_source_type)
        rejection_counts: Dict[tuple[str, str], int] = {}
        rejection_samples: list[Dict[str, Any]] = []
        rejection_sample_limit = 40

        def record_rejection(
            *,
            row_index: Any,
            stage: str,
            reason: str,
            message: str,
            raw_values: Dict[str, Any] | None = None,
        ) -> None:
            key = (stage, reason)
            rejection_counts[key] = rejection_counts.get(key, 0) + 1
            if len(rejection_samples) >= rejection_sample_limit:
                return
            if raw_values is None:
                if row_index in df.index:
                    raw_values = _raw_row_payload(df.loc[row_index])
                else:
                    raw_values = {}
            rejection_samples.append(
                {
                    "source_row_ref": _source_row_ref(row_index),
                    "rejection_stage": stage,
                    "rejection_reason": reason,
                    "message": message,
                    "raw_values": _json_safe(raw_values),
                }
            )

        schema_mapping_failure_mask = canonical_df[
            ["timestamp", "sku_id", "quantity", "price_per_unit", "revenue_amount", "region"]
        ].isna().all(axis=1)
        invalid_date_mask = canonical_df["timestamp"].isna() & ~schema_mapping_failure_mask
        invalid_numeric_mask = (
            canonical_df[["quantity", "price_per_unit", "revenue_amount"]].isna().any(axis=1)
            & ~schema_mapping_failure_mask
            & ~invalid_date_mask
        )
        missing_product_region_mask = (
            (
                canonical_df[["sku_id", "region"]].isna().any(axis=1)
                | canonical_df["sku_id"].astype("string").fillna("").str.strip().eq("")
                | canonical_df["region"].astype("string").fillna("").str.strip().eq("")
            )
            & ~schema_mapping_failure_mask
            & ~invalid_date_mask
            & ~invalid_numeric_mask
        )
        rows_canonical = int((~(schema_mapping_failure_mask | invalid_date_mask | invalid_numeric_mask)).sum())
        rejected_mask = pd.Series(False, index=canonical_df.index)

        for row_index in canonical_df.index.tolist():
            if bool(schema_mapping_failure_mask.loc[row_index]):
                record_rejection(
                    row_index=row_index,
                    stage="canonical_mapping",
                    reason="schema_mapping_failure",
                    message="Row could not be mapped into the canonical schema.",
                )
                rejected_mask.loc[row_index] = True
            elif bool(invalid_date_mask.loc[row_index]):
                record_rejection(
                    row_index=row_index,
                    stage="canonical_mapping",
                    reason="date_parse_failure",
                    message="Timestamp could not be converted into a usable date.",
                )
                rejected_mask.loc[row_index] = True
            elif bool(invalid_numeric_mask.loc[row_index]):
                record_rejection(
                    row_index=row_index,
                    stage="canonical_mapping",
                    reason="invalid_numeric_value",
                    message="Row contains invalid numeric values required for modeling.",
                )
                rejected_mask.loc[row_index] = True
            elif bool(missing_product_region_mask.loc[row_index]):
                record_rejection(
                    row_index=row_index,
                    stage="canonical_mapping",
                    reason="missing_required_fields",
                    message="Row is missing required product or region fields.",
                )
                rejected_mask.loc[row_index] = True

        canonical_df = canonical_df.loc[~rejected_mask].copy()
        normalized = _canonical_to_warehouse(canonical_df)

        # ── Quality counters (populated below) ───────────────────────────────
        future_date_count = 0
        normalized_region_count = 0
        normalized_cid_count = 0

        # ── ISSUE 8: exclude future-dated rows ────────────────────────────────
        today = _date.today()
        future_mask = normalized["date_key"].apply(
            lambda d: (d > today) if (d is not None and not (isinstance(d, float) and d != d)) else False
        )
        future_date_count = int(future_mask.sum())
        if future_date_count > 0:
            for row_index in normalized.index[future_mask].tolist():
                record_rejection(
                    row_index=row_index,
                    stage="pre_contract",
                    reason="future_date",
                    message=f"Row date is beyond today ({today}) and was excluded from analysis.",
                )
            normalized = normalized.loc[~future_mask].copy()

        # ── ISSUE 5 & 6: normalize region (title case) and customer IDs ───────
        if not normalized.empty:
            regions_before = normalized["region"].astype(str).str.strip()
            normalized["region"] = regions_before.str.title()
            normalized_region_count = int((normalized["region"] != regions_before).sum())

            def _norm_cid(val: Any) -> Any:
                if pd.isna(val) or str(val).strip() in ("", "nan", "None", "WALK_IN", "<NA>"):
                    return val
                cleaned = _re.sub(r"[^A-Z0-9]", "", str(val).upper())
                return cleaned if cleaned else val

            cids_before = normalized["customer"].copy()
            normalized["customer"] = normalized["customer"].apply(_norm_cid)
            normalized_cid_count = int(
                (normalized["customer"].fillna("") != cids_before.fillna("")).sum()
            )

        # ── Quality snapshot BEFORE contract filter ───────────────────────────
        # Capture return/zero counts from the full (pre-filter) normalized set.
        if not normalized.empty:
            _sa = pd.to_numeric(normalized["sales_amount"], errors="coerce").fillna(0.0)
            return_count = int((_sa < 0).sum())
            zero_day_count = int((_sa == 0).sum())
            gross_revenue = float(_sa.clip(lower=0).sum())
            total_returns_amount = float(_sa.clip(upper=0).abs().sum())
            net_revenue = float(_sa.sum())
            outlier_mean = float(_sa[_sa > 0].mean()) if (_sa > 0).any() else 0.0
            outlier_std = float(_sa[_sa > 0].std()) if (_sa > 0).any() else 0.0
            outlier_threshold = outlier_mean + 3 * outlier_std
            outlier_count = int((_sa > outlier_threshold).sum()) if outlier_std > 0 else 0
        else:
            return_count = zero_day_count = outlier_count = 0
            gross_revenue = total_returns_amount = net_revenue = 0.0

        pre_contract_rows = len(normalized)

        # ── ISSUE 1 & 2: contract filter — only truly invalid data blocked ─────
        # Negative revenue = product returns (valid business).
        # Zero revenue = zero-sales day (valid operational data).
        # Zero/negative quantity = return/void rows (valid).
        # Only negative price_per_unit is genuinely invalid.
        contract_invalid_mask = normalized["price_per_unit"] < 0
        contract_invalid_rows = int(contract_invalid_mask.sum())
        if contract_invalid_rows > 0:
            tracking.add_issues(
                run,
                [
                    IngestionIssueInput(
                        issue_type="contract_filter",
                        severity="warning",
                        message=(
                            f"Excluded {contract_invalid_rows} rows with negative unit price "
                            "(price_per_unit < 0 is not a valid value)."
                        ),
                        affected_rows=contract_invalid_rows,
                    )
                ],
            )
            for row_index in normalized.index[contract_invalid_mask].tolist():
                record_rejection(
                    row_index=row_index,
                    stage="contract_filter",
                    reason="contract_filter",
                    message="Row has a negative unit price, which is not a valid sale record.",
                )
            normalized = normalized.loc[~contract_invalid_mask].copy()

        if normalized.empty:
            rows_rejected = rows_received
            rejection_rate = 100.0 if rows_received > 0 else 0.0
            rejection_summary = {
                "sampled": True,
                "categories": [
                    {"stage": stage, "reason": reason, "count": count}
                    for (stage, reason), count in sorted(
                        rejection_counts.items(),
                        key=lambda item: (-item[1], item[0][0], item[0][1]),
                    )
                ],
                "sampled_rows": rejection_samples,
            }
            dq_warnings = _build_dq_warnings(
                return_count=return_count,
                zero_day_count=zero_day_count,
                future_date_count=future_date_count,
                normalized_region_count=normalized_region_count,
                normalized_cid_count=normalized_cid_count,
            )
            data_quality = {
                "total_rows": rows_received,
                "valid_transactions": 0,
                "return_transactions": return_count,
                "gross_revenue": gross_revenue,
                "total_returns": total_returns_amount,
                "net_revenue": net_revenue,
                "return_rate_pct": round(total_returns_amount / gross_revenue * 100, 2) if gross_revenue > 0 else 0.0,
                "zero_sales_days": zero_day_count,
                "future_date_rows": future_date_count,
                "duplicate_rows_merged": 0,
                "outlier_transactions": outlier_count,
                "normalized_regions": normalized_region_count,
                "normalized_customer_ids": normalized_cid_count,
                "analysis_ready": False,
                "blocking_errors": ["No valid rows remained after data quality processing."],
                "warnings": dq_warnings,
            }
            tracking.finalize_run(
                run,
                status="completed",
                rows_input=len(df),
                rows_output=0,
                rows_inserted=0,
                rows_skipped=len(df),
                validation=validation,
                summary={
                    "message": "no_rows_after_normalization",
                    "contract_invalid_rows": contract_invalid_rows,
                    "stage_counts": {
                        "rows_received": rows_received,
                        "rows_parsed": rows_parsed,
                        "rows_canonical": rows_canonical,
                        "rows_modeled": 0,
                        "rows_rejected": rows_rejected,
                    },
                    "rejection_summary": rejection_summary,
                },
            )
            return {
                "rows_received": rows_received,
                "rows_parsed": rows_parsed,
                "rows_canonical": rows_canonical,
                "rows_modeled": 0,
                "rows_rejected": rows_rejected,
                "rejection_rate": rejection_rate,
                "rows_inserted": 0,
                "rows_skipped": len(df),
                "rejection_summary": rejection_summary,
                "feature_store_validation": validation,
                "data_quality": data_quality,
                "ingestion_run_id": run.id,
            }

        normalized["product"] = normalized["product"].astype(str).str.strip()
        normalized["customer"] = normalized["customer"].astype("string").str.strip()
        normalized.loc[normalized["customer"].isin(["", "nan", "None", "<NA>"]), "customer"] = pd.NA
        normalized["region"] = normalized["region"].astype(str).str.strip()

        product_names = normalized["product"].unique().tolist()
        customer_names = [
            value
            for value in normalized["customer"].dropna().astype(str).str.strip().unique().tolist()
            if str(value).strip()
        ]
        region_names = normalized["region"].unique().tolist()
        date_values = normalized["date_key"].unique().tolist()

        product_map = {
            name: pid
            for name, pid in db.query(DimProduct.product_name, DimProduct.id)
            .filter(
                DimProduct.company_id == company_id,
                DimProduct.product_name.in_(product_names),
            )
            .all()
        }
        missing_products = [name for name in product_names if name not in product_map]
        if missing_products:
            db.bulk_insert_mappings(
                DimProduct,
                [{"company_id": company_id, "product_name": name} for name in missing_products],
            )
            db.commit()
            product_map = {
                name: pid
                for name, pid in db.query(DimProduct.product_name, DimProduct.id)
                .filter(
                    DimProduct.company_id == company_id,
                    DimProduct.product_name.in_(product_names),
                )
                .all()
            }

        customer_map = {
            name: cid
            for name, cid in db.query(DimCustomer.external_customer_id, DimCustomer.id)
            .filter(
                DimCustomer.company_id == company_id,
                DimCustomer.external_customer_id.in_(customer_names),
            )
            .all()
        }
        missing_customers = [name for name in customer_names if name not in customer_map]
        if missing_customers:
            db.bulk_insert_mappings(
                DimCustomer,
                [{"company_id": company_id, "external_customer_id": name} for name in missing_customers],
            )
            db.commit()
            customer_map = {
                name: cid
                for name, cid in db.query(DimCustomer.external_customer_id, DimCustomer.id)
                .filter(
                    DimCustomer.company_id == company_id,
                    DimCustomer.external_customer_id.in_(customer_names),
                )
                .all()
            }

        region_map = {
            name: rid
            for name, rid in db.query(DimRegion.region_name, DimRegion.id)
            .filter(
                DimRegion.company_id == company_id,
                DimRegion.region_name.in_(region_names),
            )
            .all()
        }
        missing_regions = [name for name in region_names if name not in region_map]
        if missing_regions:
            db.bulk_insert_mappings(
                DimRegion,
                [{"company_id": company_id, "region_name": name} for name in missing_regions],
            )
            db.commit()
            region_map = {
                name: rid
                for name, rid in db.query(DimRegion.region_name, DimRegion.id)
                .filter(
                    DimRegion.company_id == company_id,
                    DimRegion.region_name.in_(region_names),
                )
                .all()
            }

        existing_time_rows = (
            db.query(DimTime.date, DimTime.id)
            .filter(DimTime.date.in_(date_values))
            .all()
        )
        time_map = {row.date: row.id for row in existing_time_rows}
        missing_dates = [d for d in date_values if d not in time_map]
        if missing_dates:
            date_df = pd.DataFrame({"date_key": missing_dates})
            dt_series = pd.to_datetime(date_df["date_key"])
            iso = dt_series.dt.isocalendar()
            db.bulk_insert_mappings(
                DimTime,
                [
                    {
                        "date": row.date_key,
                        "year": int(row.year),
                        "month": int(row.month),
                        "week": int(row.week),
                        "day": int(row.day),
                        "day_of_week": int(row.day_of_week),
                        "hour": None,
                    }
                    for row in pd.DataFrame(
                        {
                            "date_key": date_df["date_key"],
                            "year": dt_series.dt.year,
                            "month": dt_series.dt.month,
                            "week": iso.week,
                            "day": dt_series.dt.day,
                            "day_of_week": dt_series.dt.weekday,
                        }
                    ).itertuples(index=False)
                ],
            )
            db.commit()
            existing_time_rows = (
                db.query(DimTime.date, DimTime.id)
                .filter(DimTime.date.in_(date_values))
                .all()
            )
            time_map = {row.date: row.id for row in existing_time_rows}

        normalized["product_id"] = normalized["product"].map(product_map)
        normalized["customer_id"] = normalized["customer"].map(customer_map)
        normalized["region_id"] = normalized["region"].map(region_map)
        normalized["time_id"] = normalized["date_key"].map(time_map)
        unmapped_entity_mask = normalized[["product_id", "region_id", "time_id"]].isna().any(axis=1)
        unmapped_customer_mask = normalized["customer"].notna() & normalized["customer_id"].isna()
        if int(unmapped_entity_mask.sum()) > 0:
            for row_index in normalized.index[unmapped_entity_mask].tolist():
                record_rejection(
                    row_index=row_index,
                    stage="entity_mapping",
                    reason="unmapped_entity",
                    message="Row could not be linked to product, region, or time dimensions.",
                )
            normalized = normalized.loc[~unmapped_entity_mask].copy()
        if int(unmapped_customer_mask.sum()) > 0:
            for row_index in normalized.index[unmapped_customer_mask].tolist():
                record_rejection(
                    row_index=row_index,
                    stage="entity_mapping",
                    reason="unmapped_customer",
                    message="Row could not be linked to the customer dimension.",
                )
            normalized = normalized.loc[~unmapped_customer_mask].copy()

        raw_records = []
        for row in normalized.itertuples():
            hour_of_day = int(row.hour_key) if pd.notna(row.hour_key) else None
            sales_amt = float(row.sales_amount)
            raw_records.append(
                {
                    "source_row_ref": _source_row_ref(row.Index) if hasattr(row, "Index") else None,
                    "company_id": company_id,
                    "product_id": int(row.product_id),
                    "customer_id": int(row.customer_id) if pd.notna(row.customer_id) else None,
                    "region_id": int(row.region_id),
                    "time_id": int(row.time_id),
                    "quantity": float(row.quantity),
                    "price_per_unit": float(row.price_per_unit),
                    "sales_amount": sales_amt,
                    "is_return": sales_amt < 0,
                    "gross_sales_amount": abs(sales_amt),
                    "margin_amount": float(row.margin_amount) if pd.notna(row.margin_amount) else None,
                    "hour_of_day": hour_of_day,
                    "ingestion_run_id": int(run.id),
                    "dataset_version_id": dataset_version_id,
                }
            )

        # Deduplicate inside this ingestion batch.
        deduped_map: Dict[str, Dict] = {}
        for record in raw_records:
            row_hash = _sales_row_hash(record)
            if row_hash in deduped_map:
                record_rejection(
                    row_index=(record.get("source_row_ref") - 2) if record.get("source_row_ref") else None,
                    stage="deduplication",
                    reason="duplicate_row",
                    message="Row duplicated another record within the uploaded dataset.",
                    raw_values={
                        "product_id": record.get("product_id"),
                        "region_id": record.get("region_id"),
                        "time_id": record.get("time_id"),
                        "sales_amount": record.get("sales_amount"),
                    },
                )
                continue
            record["row_hash"] = row_hash
            deduped_map[row_hash] = record
        records = list(deduped_map.values())

        # Skip rows already ingested previously.
        all_hashes = [r["row_hash"] for r in records]
        existing_hashes = set()
        for chunk in _chunked(all_hashes):
            rows = (
                db.query(FactSales.row_hash)
                .filter(
                    FactSales.company_id == company_id,
                    FactSales.row_hash.in_(chunk),
                )
                .all()
            )
            existing_hashes.update(row.row_hash for row in rows if row.row_hash)

        new_records = [r for r in records if r["row_hash"] not in existing_hashes]
        duplicate_skipped = len(records) - len(new_records)
        for record in [r for r in records if r["row_hash"] in existing_hashes]:
            record_rejection(
                row_index=(record.get("source_row_ref") - 2) if record.get("source_row_ref") else None,
                stage="warehouse_insert",
                reason="duplicate_row",
                message="Row duplicates an existing modeled record and was skipped.",
                raw_values={
                    "product_id": record.get("product_id"),
                    "region_id": record.get("region_id"),
                    "time_id": record.get("time_id"),
                    "sales_amount": record.get("sales_amount"),
                },
            )

        insert_records = [
            {key: value for key, value in record.items() if key != "source_row_ref"}
            for record in new_records
        ]
        for idx in range(0, len(insert_records), batch_size):
            db.bulk_insert_mappings(FactSales, insert_records[idx : idx + batch_size])
        db.commit()

        rows_modeled = len(new_records)
        rows_rejected = max(0, rows_received - rows_modeled)
        rows_skipped = rows_rejected
        rejection_rate = round((rows_rejected / rows_received) * 100.0, 2) if rows_received > 0 else 0.0
        rejection_summary = {
            "sampled": True,
            "categories": [
                {"stage": stage, "reason": reason, "count": count}
                for (stage, reason), count in sorted(
                    rejection_counts.items(),
                    key=lambda item: (-item[1], item[0][0], item[0][1]),
                )
            ],
            "sampled_rows": rejection_samples,
        }

        dq_warnings = _build_dq_warnings(
            return_count=return_count,
            zero_day_count=zero_day_count,
            future_date_count=future_date_count,
            normalized_region_count=normalized_region_count,
            normalized_cid_count=normalized_cid_count,
        )
        batch_dupes = len(raw_records) - len(deduped_map)
        blocking_errors: list = []
        if rows_modeled < 30:
            blocking_errors.append(
                f"Only {rows_modeled} valid rows were modeled. "
                "At least 30 rows are recommended for meaningful analysis."
            )
        data_quality = {
            "total_rows": rows_received,
            "valid_transactions": rows_modeled,
            "return_transactions": return_count,
            "gross_revenue": round(gross_revenue, 2),
            "total_returns": round(total_returns_amount, 2),
            "net_revenue": round(net_revenue, 2),
            "return_rate_pct": round(total_returns_amount / gross_revenue * 100, 2) if gross_revenue > 0 else 0.0,
            "zero_sales_days": zero_day_count,
            "future_date_rows": future_date_count,
            "duplicate_rows_merged": batch_dupes,
            "outlier_transactions": outlier_count,
            "normalized_regions": normalized_region_count,
            "normalized_customer_ids": normalized_cid_count,
            "analysis_ready": rows_modeled >= 30,
            "blocking_errors": blocking_errors,
            "warnings": dq_warnings,
        }

        if rejection_summary["categories"]:
            tracking.add_issues(
                run,
                [
                    IngestionIssueInput(
                        issue_type=str(item["reason"]),
                        severity="warning",
                        field_name=None,
                        affected_rows=int(item["count"]),
                        message=(
                            f"Rejected {int(item['count'])} rows during {item['stage']} "
                            f"because of {str(item['reason']).replace('_', ' ')}."
                        ),
                    )
                    for item in rejection_summary["categories"]
                ],
            )
        summary = {
            "raw_records_ready_for_insert": len(raw_records),
            "deduped_records": len(records),
            "duplicate_skipped": duplicate_skipped,
            "contract_invalid_rows": contract_invalid_rows,
            "rows_after_contract_filter": pre_contract_rows - contract_invalid_rows,
            "stage_counts": {
                "rows_received": rows_received,
                "rows_parsed": rows_parsed,
                "rows_canonical": rows_canonical,
                "rows_modeled": rows_modeled,
                "rows_rejected": rows_rejected,
            },
            "rejection_summary": rejection_summary,
        }
        tracking.finalize_run(
            run,
            status="completed",
            rows_input=len(df),
            rows_output=len(records),
            rows_inserted=len(new_records),
            rows_skipped=rows_skipped,
            validation=validation,
            summary=summary,
        )

        return {
            "rows_received": rows_received,
            "rows_parsed": rows_parsed,
            "rows_canonical": rows_canonical,
            "rows_modeled": rows_modeled,
            "rows_rejected": rows_rejected,
            "rejection_rate": rejection_rate,
            "rows_inserted": len(new_records),
            "rows_skipped": rows_skipped,
            "duplicate_rows_skipped": duplicate_skipped,
            "rejection_summary": rejection_summary,
            "feature_store_validation": validation,
            "feature_store_source_type": build_result.source_type,
            "data_quality": data_quality,
            "ingestion_run_id": run.id,
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        tracking.finalize_run(
            run,
            status="failed",
            rows_input=len(df) if df is not None else 0,
            error_message=str(exc),
        )
        raise


def ingest_sales_csv_folder(
    db: Session,
    company_id: int,
    folder_path: str,
    source_type: str = "csv",
    batch_size: int = 10000,
) -> Dict:
    folder = Path(folder_path)
    if not folder.exists() or not folder.is_dir():
        raise ValueError(f"CSV folder not found: {folder_path}")

    csv_files = sorted(folder.glob("*.csv"))
    if not csv_files:
        raise ValueError(f"No CSV files found in folder: {folder_path}")

    summary = {
        "source_type": source_type,
        "folder_path": str(folder),
        "files_found": len(csv_files),
        "files_processed": 0,
        "files_failed": 0,
        "total_rows_inserted": 0,
        "total_rows_skipped": 0,
        "results": [],
    }

    for csv_file in csv_files:
        try:
            df = pd.read_csv(csv_file, low_memory=False)
            result = ingest_sales_dataframe(
                db=db,
                company_id=company_id,
                df=df,
                batch_size=batch_size,
                source_type=source_type,
                source_name=csv_file.name,
            )
            summary["files_processed"] += 1
            summary["total_rows_inserted"] += int(result.get("rows_inserted", 0))
            summary["total_rows_skipped"] += int(result.get("rows_skipped", 0))
            summary["results"].append(
                {
                    "file": csv_file.name,
                    "status": "ok",
                    **result,
                }
            )
        except Exception as exc:  # noqa: BLE001
            summary["files_failed"] += 1
            summary["results"].append(
                {
                    "file": csv_file.name,
                    "status": "failed",
                    "error": str(exc),
                }
            )

    return summary

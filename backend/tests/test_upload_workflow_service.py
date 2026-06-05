from __future__ import annotations

from datetime import timedelta
from io import BytesIO

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.user import User
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.kpi_engine import KPIEngine
from app.services.onboarding.upload_workflow_service import UploadWorkflowError, UploadWorkflowService
from app.services.warehouse.ingestion_service import ingest_sales_dataframe


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    session.add(Company(id=1, name="Acme"))
    session.add(
        User(
            id=1,
            email="admin@acme.local",
            password_hash="pbkdf2_sha256$120000$salt$hash",
            company_id=1,
            role="admin",
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _csv_bytes(df: pd.DataFrame) -> bytes:
    buffer = BytesIO()
    df.to_csv(buffer, index=False)
    return buffer.getvalue()


def _raw_bytes(value: str, encoding: str = "utf-8") -> bytes:
    return value.encode(encoding)


def test_upload_preview_returns_schema_and_quality_metadata(db_session):
    df = pd.DataFrame(
        [
            {
                "OrderDate": "2026-01-01 10:30:00",
                "ProductName": "SKU-ALPHA",
                "Units": 3,
                "UnitPrice": 120.5,
                "Revenue_USD": 361.5,
                "City": "New York",
            },
            {
                "OrderDate": "2026-01-03 14:15:00",
                "ProductName": "SKU-BETA",
                "Units": 1,
                "UnitPrice": 450.0,
                "Revenue_USD": 450.0,
                "City": "San Francisco",
            },
        ]
    )

    payload = UploadWorkflowService(db_session).preview_upload(
        company_id=1,
        filename="sales.csv",
        raw_bytes=_csv_bytes(df),
    )

    assert payload["detected_format"] == "csv"
    assert payload["rows_received"] == 2
    assert payload["schema_preview"]["columns"]
    assert payload["quality_score"] > 0
    assert "timestamp" in payload["applied_mapping"]
    assert isinstance(payload["quality_issues"], list)


def test_upload_preview_keeps_critical_auto_mapping_unique_and_safe(db_session):
    df = pd.DataFrame(
        [
            {
                "OrderDate": "2026-01-01 10:30:00",
                "ProductName": "SKU-ALPHA",
                "Units": 3,
                "UnitPrice": 120.5,
                "Revenue_USD": 361.5,
                "City": "New York",
                "CustomerId": "C-1001",
            },
            {
                "OrderDate": "2026-01-03 14:15:00",
                "ProductName": "SKU-BETA",
                "Units": 1,
                "UnitPrice": 450.0,
                "Revenue_USD": 450.0,
                "City": "San Francisco",
                "CustomerId": "C-1002",
            },
        ]
    )

    payload = UploadWorkflowService(db_session).preview_upload(
        company_id=1,
        filename="sales.csv",
        raw_bytes=_csv_bytes(df),
    )

    assert payload["auto_mapping"]["quantity"]["candidates"] == ["Units"]
    assert payload["auto_mapping"]["price_per_unit"]["candidates"] == ["UnitPrice"]
    assert payload["auto_mapping"]["customer_id"]["candidates"] == ["CustomerId"]
    assert "currency" not in payload["auto_mapping"]


def test_validate_and_ingest_support_custom_mapping_override(db_session):
    df = pd.DataFrame(
        [
            {
                "TxnDate": "2026-01-01 10:30:00",
                "SKU": "SKU-ALPHA",
                "Units": 3,
                "UnitPrice": 120.5,
                "RevenueUSD": 361.5,
                "Market": "New York",
            },
            {
                "TxnDate": "2026-01-03 14:15:00",
                "SKU": "SKU-BETA",
                "Units": 1,
                "UnitPrice": 450.0,
                "RevenueUSD": 450.0,
                "Market": "San Francisco",
            },
        ]
    )
    mapping_override = {
        "timestamp": {"candidates": ["TxnDate"]},
        "sku_id": {"candidates": ["SKU"]},
        "quantity": {"candidates": ["Units"]},
        "price_per_unit": {"candidates": ["UnitPrice"]},
        "revenue_amount": {"candidates": ["RevenueUSD"]},
        "region": {"candidates": ["Market"]},
    }

    validation_payload = UploadWorkflowService(db_session).validate_upload(
        company_id=1,
        filename="sales.csv",
        raw_bytes=_csv_bytes(df),
        mapping_override=mapping_override,
    )

    assert validation_payload["validation_ready"] is True
    assert validation_payload["validation"]["is_valid"] is True

    ingestion_result = ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=df,
        source_type="upload_csv",
        source_name="sales.csv",
        mapping_override=mapping_override,
    )

    assert ingestion_result["rows_inserted"] == 2
    assert ingestion_result["feature_store_validation"]["is_valid"] is True


def test_ingestion_does_not_dedupe_distinct_customers(db_session):
    df = pd.DataFrame(
        [
            {
                "OrderDate": "2026-01-01 10:30:00",
                "ProductName": "SKU-ALPHA",
                "Units": 1,
                "UnitPrice": 120.5,
                "Revenue_USD": 120.5,
                "City": "New York",
                "CustomerId": "CUST-1001",
            },
            {
                "OrderDate": "2026-01-01 10:30:00",
                "ProductName": "SKU-ALPHA",
                "Units": 1,
                "UnitPrice": 120.5,
                "Revenue_USD": 120.5,
                "City": "New York",
                "CustomerId": "CUST-1002",
            },
        ]
    )

    ingestion_result = ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=df,
        source_type="upload_csv",
        source_name="sales.csv",
    )

    assert ingestion_result["rows_inserted"] == 2
    assert ingestion_result["rows_skipped"] == 0


def test_execute_upload_returns_compact_workspace_payload(db_session):
    df = pd.DataFrame(
        [
            {
                "OrderDate": f"2026-01-{day:02d} 10:30:00",
                "ProductName": f"SKU-{day:03d}",
                "Units": 1,
                "UnitPrice": 100.0 + day,
                "Revenue_USD": 100.0 + day,
                "City": "New York",
            }
            for day in range(1, 36)
        ]
    )

    payload = UploadWorkflowService(db_session).execute_upload(
        company_id=1,
        user_id=1,
        filename="sales.csv",
        raw_bytes=_csv_bytes(df),
    )

    assert payload["detected_format"] == "csv"
    assert payload["dataset_version_id"] is not None
    assert payload["dataset_version_label"]
    assert payload["dataset_summary"]["row_count"] == 35
    assert "mapped_fields" in payload["dataset_summary"]
    assert "entity_counts" in payload["dataset_summary"]
    assert isinstance(payload["dataset_summary"]["entity_counts"], dict)
    assert payload["source_quality_score"] > 0
    assert payload["modeling_coverage_score"] > 0
    assert payload["trust_status"] in {"healthy", "warning", "critical"}
    assert "rows_received" in payload["ingestion"]
    assert "rejection_summary" in payload["ingestion"]
    assert payload["analysis"]["snapshot"] is not None
    assert payload["comparison_package"]["metrics"]
    assert payload["previous_profile"]["metrics"]
    assert payload["workspace_status"]["has_data"] is True
    assert payload["workspace_status"]["recommended_route"] == "/dashboard/business-health"


def test_execute_upload_preserves_customer_lineage_and_customer_concentration(db_session):
    start_date = pd.Timestamp("2026-01-01 10:30:00")
    df = pd.DataFrame(
        [
            {
                "OrderDate": (start_date + timedelta(days=day - 1)).isoformat(sep=" "),
                "ProductName": "SKU-ALPHA",
                "Units": 1,
                "UnitPrice": 100.0 + day,
                "Revenue_USD": 100.0 + day,
                "City": "New York",
                "CustomerId": "CUST-ALPHA" if day <= 25 else "CUST-BETA",
            }
            for day in range(1, 36)
        ]
    )

    payload = UploadWorkflowService(db_session).execute_upload(
        company_id=1,
        user_id=1,
        filename="sales.csv",
        raw_bytes=_csv_bytes(df),
    )
    intelligence = CompositeIntelligenceService(db_session).compute(company_id=1)

    assert payload["ingestion"]["rows_inserted"] == 35
    assert payload["dataset_summary"]["entity_counts"]["customers"] == 2
    assert float(intelligence["impact"]["top_customer_share_percent"]) > 0.0
    assert intelligence["impact"]["downside_probability_3m"] is None


def test_upload_preview_detects_semicolon_delimited_csv(db_session):
    raw_bytes = _raw_bytes(
        "OrderDate;ProductName;Units;UnitPrice;Revenue_USD;City\n"
        "2026-01-01 10:30:00;SKU-ALPHA;3;120.5;361.5;Berlin\n"
        "2026-01-02 10:30:00;SKU-BETA;1;90.0;90.0;Paris\n"
    )

    payload = UploadWorkflowService(db_session).preview_upload(
        company_id=1,
        filename="sales.csv",
        raw_bytes=raw_bytes,
    )

    assert payload["file_diagnostics"]["delimiter"] == ";"
    assert payload["rows_received"] == 2
    assert payload["schema_preview"]["columns"]


def test_upload_preview_accepts_exported_index_column_and_drops_it(db_session):
    raw_bytes = _raw_bytes(
        ",OrderDate,ProductName,Units,UnitPrice,Revenue_USD,City\n"
        "0,2026-01-01 10:30:00,SKU-ALPHA,3,120.5,361.5,New York\n"
        "1,2026-01-02 10:30:00,SKU-BETA,1,90.0,90.0,Paris\n"
    )

    payload = UploadWorkflowService(db_session).preview_upload(
        company_id=1,
        filename="sales.csv",
        raw_bytes=raw_bytes,
    )

    column_names = [column["name"] for column in payload["schema_preview"]["columns"]]
    assert payload["rows_received"] == 2
    assert "Unnamed: 0" not in column_names
    assert column_names[:3] == ["OrderDate", "ProductName", "Units"]


def test_upload_preview_returns_structured_error_for_malformed_rows(db_session):
    raw_bytes = _raw_bytes(
        "OrderDate,ProductName,Units,UnitPrice,Revenue_USD,City\n"
        "2026-01-01 10:30:00,SKU-ALPHA,3,120.5,361.5,New York\n"
        "2026-01-02 10:30:00,SKU-BETA,1,90.0,90.0,Paris,unexpected\n"
    )

    with pytest.raises(UploadWorkflowError) as exc_info:
        UploadWorkflowService(db_session).preview_upload(
            company_id=1,
            filename="sales.csv",
            raw_bytes=raw_bytes,
        )

    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "UPLOAD_MALFORMED_ROWS"
    assert detail["row_samples"][0]["row_number"] == 3
    assert detail["file_diagnostics"]["delimiter"] == ","


def test_upload_preview_returns_structured_error_for_duplicate_headers(db_session):
    raw_bytes = _raw_bytes(
        "OrderDate,OrderDate,Units,UnitPrice,Revenue_USD,City\n"
        "2026-01-01 10:30:00,2026-01-01 10:30:00,3,120.5,361.5,New York\n"
    )

    with pytest.raises(UploadWorkflowError) as exc_info:
        UploadWorkflowService(db_session).preview_upload(
            company_id=1,
            filename="sales.csv",
            raw_bytes=raw_bytes,
        )

    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "UPLOAD_DUPLICATE_COLUMNS"
    assert "OrderDate" in detail["duplicate_columns"]


def test_upload_preview_rejects_implausible_future_dates(db_session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAX_FUTURE_DATA_DAYS", "90")
    df = pd.DataFrame(
        [
            {
                "OrderDate": "2217-08-27 10:30:00",
                "ProductName": "SKU-ALPHA",
                "Units": 3,
                "UnitPrice": 120.5,
                "Revenue_USD": 361.5,
                "City": "New York",
            }
        ]
    )

    # Future dates are now warnings (not blocking) — rows are excluded by the ingestion pipeline.
    result = UploadWorkflowService(db_session).preview_upload(
        company_id=1,
        filename="sales.csv",
        raw_bytes=_csv_bytes(df),
    )
    date_warnings = [
        item for item in result.get("quality_issues", [])
        if item.get("issue_type") == "future_dates_excluded"
    ]
    assert len(date_warnings) >= 1, "Future-date rows should appear as a warning, not a block"


def test_upload_preview_rejects_ambiguous_date_formats(db_session):
    df = pd.DataFrame(
        [
            {
                "OrderDate": "03/04/2026 10:30:00",
                "ProductName": "SKU-ALPHA",
                "Units": 3,
                "UnitPrice": 120.5,
                "Revenue_USD": 361.5,
                "City": "New York",
            }
        ]
    )

    # Ambiguous dates are now warnings (not blocking) — ambiguous rows are excluded by pipeline.
    result = UploadWorkflowService(db_session).preview_upload(
        company_id=1,
        filename="sales.csv",
        raw_bytes=_csv_bytes(df),
    )
    date_warnings = [
        item for item in result.get("quality_issues", [])
        if item.get("issue_type") == "date_format_ambiguous"
    ]
    assert len(date_warnings) >= 1, "Ambiguous date rows should appear as a warning, not a block"
    assert date_warnings[0]["affected_rows"] >= 1


def test_upload_preview_uses_general_content_limit_when_upload_limit_missing(
    db_session,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("MAX_UPLOAD_CONTENT_LENGTH_BYTES", raising=False)
    monkeypatch.setenv("MAX_CONTENT_LENGTH_BYTES", "32")
    raw_bytes = _raw_bytes("OrderDate,ProductName,Units,UnitPrice,Revenue_USD,City\n2026-01-01,SKU-1,1,10,10,NY\n")

    with pytest.raises(UploadWorkflowError) as exc_info:
        UploadWorkflowService(db_session).preview_upload(
            company_id=1,
            filename="sales.csv",
            raw_bytes=raw_bytes,
        )

    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "UPLOAD_FILE_TOO_LARGE"
    assert detail["file_diagnostics"]["max_size_bytes"] == 32


def test_upload_preview_flags_non_sales_dataset_semantics(db_session):
    df = pd.DataFrame(
        [
            {
                "Department": "Finance",
                "Account": "GL-1000",
                "Budget": 100000,
                "Expense": 84000,
                "Variance": 16000,
            },
            {
                "Department": "Operations",
                "Account": "GL-2000",
                "Budget": 70000,
                "Expense": 69000,
                "Variance": 1000,
            },
        ]
    )

    payload = UploadWorkflowService(db_session).preview_upload(
        company_id=1,
        filename="finance.csv",
        raw_bytes=_csv_bytes(df),
    )

    assert payload["dataset_semantics"]["detected_family"] == "finance"
    assert payload["dataset_semantics"]["supported_for_decisioning"] is False
    assert payload["validation_ready"] is False
    assert payload["validation"]["null_ratio_by_required_field"]["timestamp"] == 1.0
    assert payload["validation"]["null_ratio_by_required_field"]["revenue_amount"] == 1.0


def test_execute_upload_returns_structured_error_for_headers_only_csv(db_session):
    raw_bytes = _raw_bytes("OrderDate,ProductName,Units,UnitPrice,Revenue_USD,City\n")

    with pytest.raises(UploadWorkflowError) as exc_info:
        UploadWorkflowService(db_session).execute_upload(
            company_id=1,
            user_id=1,
            filename="sales.csv",
            raw_bytes=raw_bytes,
        )

    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "UPLOAD_NO_DATA_ROWS"
    assert detail["file_diagnostics"]["row_count"] == 0


def test_execute_upload_blocks_non_sales_dataset(db_session):
    df = pd.DataFrame(
        [
            {
                "Department": "Finance",
                "Account": "GL-1000",
                "Budget": 100000,
                "Expense": 84000,
                "Variance": 16000,
            }
        ]
    )

    with pytest.raises(UploadWorkflowError) as exc_info:
        UploadWorkflowService(db_session).execute_upload(
            company_id=1,
            user_id=1,
            filename="finance.csv",
            raw_bytes=_csv_bytes(df),
        )

    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "UPLOAD_UNSUPPORTED_DATASET_SEMANTICS"
    assert detail["semantic_guard"]["detected_family"] == "finance"


def test_growth_metrics_normalize_partial_latest_month(db_session):
    rows = []
    for day in range(1, 32):
        rows.append(
            {
                "OrderDate": f"2026-01-{day:02d} 09:00:00",
                "ProductName": "SKU-ALPHA",
                "Units": 1,
                "UnitPrice": 100.0,
                "Revenue_USD": 100.0,
                "City": "New York",
                "Channel": "Online",
            }
        )
    for day in range(1, 15):
        rows.append(
            {
                "OrderDate": f"2026-02-{day:02d} 09:00:00",
                "ProductName": "SKU-ALPHA",
                "Units": 1,
                "UnitPrice": 110.0,
                "Revenue_USD": 110.0,
                "City": "New York",
                "Channel": "Online",
            }
        )

    ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=pd.DataFrame(rows),
        source_type="upload_csv",
        source_name="partial_month_sales.csv",
    )

    engine = KPIEngine(db_session)
    trend = engine.monthly_trend(company_id=1)
    growth = engine.growth_metrics(company_id=1)

    assert trend[-1]["partial_period"] is True
    assert trend[-1]["growth_basis"] == "daily_run_rate"
    assert trend[-1]["growth_rate"] == 10.0
    assert growth["average_monthly_growth"] == 10.0
    assert growth["latest_period_partial"] is True
    assert growth["comparison_modes"] == ["daily_run_rate"]

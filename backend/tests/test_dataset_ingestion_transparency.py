from __future__ import annotations

from io import BytesIO

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.models.fact_dataset_quality_issue import FactDatasetQualityIssue
from app.models.fact_sales import FactSales
from app.services.warehouse.dataset_version_service import DatasetVersionService
from app.services.warehouse.dataset_version_service import DatasetQualityIssueInput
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


def _create_dataset_version(
    service: DatasetVersionService,
    *,
    source_name: str,
    rows_received: int = 10,
    rows_modeled: int = 10,
    active: bool = True,
):
    return service.create_version(
        company_id=1,
        user_id=None,
        source_name=source_name,
        source_format="csv",
        dataset_mode="replace",
        raw_bytes=_csv_bytes(
            pd.DataFrame(
                [
                    {
                        "OrderDate": "2026-01-01",
                        "ProductName": "SKU-ALPHA",
                        "Units": 1,
                        "UnitPrice": 100,
                        "Revenue_USD": 100,
                        "City": "New York",
                    }
                ]
            )
        ),
        rows_received=rows_received,
        rows_parsed=rows_received,
        rows_canonical=rows_modeled,
        rows_modeled=rows_modeled,
        rows_rejected=max(0, rows_received - rows_modeled),
        rows_inserted=rows_modeled,
        rows_skipped=max(0, rows_received - rows_modeled),
        quality_score=97.0,
        quality_report={"rows": rows_received, "columns": 6},
        comparison_package=None,
        rejection_summary=None,
        active=active,
        status="completed",
    )


def test_ingestion_tracks_rejection_categories_and_stage_counts(db_session):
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
                "OrderDate": "not-a-date",
                "ProductName": "SKU-BETA",
                "Units": 1,
                "UnitPrice": 200.0,
                "Revenue_USD": 200.0,
                "City": "Boston",
            },
            {
                "OrderDate": "2026-01-02 11:00:00",
                "ProductName": "SKU-GAMMA",
                "Units": 1,
                "UnitPrice": 50.0,
                "Revenue_USD": -50.0,
                "City": "Chicago",
            },
            {
                "OrderDate": "2026-01-03 09:10:00",
                "ProductName": "",
                "Units": 2,
                "UnitPrice": 80.0,
                "Revenue_USD": 160.0,
                "City": "Seattle",
            },
            {
                "OrderDate": "2026-01-01 10:30:00",
                "ProductName": "SKU-ALPHA",
                "Units": 3,
                "UnitPrice": 120.5,
                "Revenue_USD": 361.5,
                "City": "New York",
            },
        ]
    )

    result = ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=df,
        source_type="upload_csv",
        source_name="sales.csv",
    )

    assert result["rows_received"] == 5
    assert result["rows_parsed"] == 5
    assert result["rows_canonical"] >= 4
    # Negative revenue → treated as return (no longer rejected).
    # Empty ProductName → mapped to MISC (no longer rejected as missing_required_fields).
    # Duplicate SKU-ALPHA → still rejected via deduplication.
    # "not-a-date" → still rejected via date_parse_failure.
    assert result["rows_modeled"] >= 2
    categories = {
        (item["stage"], item["reason"]): item["count"]
        for item in result["rejection_summary"]["categories"]
    }
    assert categories[("canonical_mapping", "date_parse_failure")] == 1
    assert categories[("deduplication", "duplicate_row")] == 1
    # data_quality summary must reflect the return transaction
    dq = result["data_quality"]
    assert dq["return_transactions"] >= 1


def test_ingestion_treats_ambiguous_dates_as_parse_failures(db_session):
    df = pd.DataFrame(
        [
            {
                "OrderDate": "03/04/2026 10:30:00",
                "ProductName": "SKU-ALPHA",
                "Units": 3,
                "UnitPrice": 120.5,
                "Revenue_USD": 361.5,
                "City": "New York",
            },
            {
                "OrderDate": "2026-04-05 10:30:00",
                "ProductName": "SKU-BETA",
                "Units": 1,
                "UnitPrice": 90.0,
                "Revenue_USD": 90.0,
                "City": "Boston",
            },
        ]
    )

    result = ingest_sales_dataframe(
        db=db_session,
        company_id=1,
        df=df,
        source_type="upload_csv",
        source_name="sales.csv",
    )

    assert result["rows_received"] == 2
    assert result["rows_modeled"] == 1
    assert result["rows_rejected"] == 1
    categories = {
        (item["stage"], item["reason"]): item["count"]
        for item in result["rejection_summary"]["categories"]
    }
    assert categories[("canonical_mapping", "date_parse_failure")] == 1


def test_dataset_version_quality_report_exposes_trust_and_rejection_report(db_session):
    service = DatasetVersionService(db_session)
    version = service.create_version(
        company_id=1,
        user_id=None,
        source_name="sales.csv",
        source_format="csv",
        dataset_mode="replace",
        raw_bytes=_csv_bytes(
            pd.DataFrame(
                [
                    {
                        "OrderDate": "2026-01-01",
                        "ProductName": "SKU-ALPHA",
                        "Units": 1,
                        "UnitPrice": 100,
                        "Revenue_USD": 100,
                        "City": "New York",
                    }
                ]
            )
        ),
        rows_received=100,
        rows_parsed=100,
        rows_canonical=95,
        rows_modeled=70,
        rows_rejected=30,
        rows_inserted=70,
        rows_skipped=30,
        quality_score=97.0,
        quality_report={
            "rows": 100,
            "columns": 6,
            "semantic_guard": {
                "detected_family": "sales",
                "confidence": 0.91,
                "supported_for_decisioning": True,
                "validation_status": "supported",
            },
        },
        comparison_package=None,
        rejection_summary={
            "sampled": True,
            "categories": [
                {"stage": "warehouse_insert", "reason": "duplicate_row", "count": 12},
                {"stage": "contract_filter", "reason": "contract_filter", "count": 18},
            ],
            "sampled_rows": [
                {
                    "source_row_ref": 14,
                    "rejection_stage": "contract_filter",
                    "rejection_reason": "contract_filter",
                    "message": "Row failed the required sales contract checks.",
                    "raw_values": {"Revenue_USD": -5},
                }
            ],
        },
        active=True,
        status="completed",
    )

    report = service.get_quality_report(company_id=1, version_id=version.id)

    assert report is not None
    assert report["trust_status"] == "critical"
    assert report["decision_ready"] is False
    assert report["rejection_rate"] == 30.0
    assert report["modeling_coverage_score"] == 70.0
    assert report["quality_score"] < report["source_quality_score"]
    assert report["top_rejection_reason"] == "contract_filter"
    assert report["dataset_semantics"]["detected_family"] == "sales"
    assert report["rejection_report_download_url"].endswith(f"/{version.id}/rejection-report")

    filename, csv_bytes = service.build_rejection_report_csv(company_id=1, version_id=version.id) or (None, None)
    assert filename == f"{version.version_label}_rejection_report_sample.csv"
    decoded = csv_bytes.decode("utf-8")
    assert "source_row_ref" in decoded
    assert "contract_filter" in decoded


def test_dataset_version_blocks_semantically_invalid_dataset(db_session):
    service = DatasetVersionService(db_session)
    version = service.create_version(
        company_id=1,
        user_id=None,
        source_name="finance.csv",
        source_format="csv",
        dataset_mode="replace",
        raw_bytes=_csv_bytes(
            pd.DataFrame(
                [
                    {
                        "Department": "Finance",
                        "Account": "GL-1000",
                        "Budget": 100000,
                        "Expense": 84000,
                    }
                ]
            )
        ),
        rows_received=40,
        rows_parsed=40,
        rows_canonical=40,
        rows_modeled=38,
        rows_rejected=2,
        rows_inserted=38,
        rows_skipped=2,
        quality_score=96.0,
        quality_report={
            "rows": 40,
            "columns": 4,
            "semantic_guard": {
                "detected_family": "finance",
                "confidence": 0.9,
                "supported_for_decisioning": False,
                "validation_status": "blocked",
            },
        },
        comparison_package=None,
        rejection_summary=None,
        active=True,
        status="completed",
    )

    report = service.get_quality_report(company_id=1, version_id=version.id)

    assert report is not None
    assert report["trust_status"] == "critical"
    assert report["decision_ready"] is False
    assert report["dataset_semantics"]["detected_family"] == "finance"


def test_delete_dataset_version_removes_archived_version_and_quality_issues(db_session):
    service = DatasetVersionService(db_session)
    archived_version = _create_dataset_version(service, source_name="sales-archived.csv", rows_received=25, rows_modeled=24)
    service.add_quality_issues(
        dataset_version_id=archived_version.id,
        company_id=1,
        issues=[
            DatasetQualityIssueInput(
                severity="warning",
                issue_type="duplicate_rows",
                message="Detected duplicate rows in upload.",
                affected_rows=2,
            )
        ],
    )
    active_version = _create_dataset_version(service, source_name="sales-active.csv", rows_received=30, rows_modeled=30)

    result = service.delete_version(company_id=1, version_id=archived_version.id)

    assert result == {
        "deleted_version_id": archived_version.id,
        "deleted_version_label": archived_version.version_label,
    }
    assert service.get_version(company_id=1, version_id=archived_version.id) is None
    assert db_session.query(FactDatasetQualityIssue).filter(FactDatasetQualityIssue.dataset_version_id == archived_version.id).count() == 0
    assert service.get_version(company_id=1, version_id=active_version.id) is not None


def test_delete_dataset_version_blocks_active_version(db_session):
    service = DatasetVersionService(db_session)
    active_version = _create_dataset_version(service, source_name="sales-active.csv", rows_received=12, rows_modeled=12)

    with pytest.raises(ValueError, match="Active dataset version cannot be deleted"):
        service.delete_version(company_id=1, version_id=active_version.id)


def test_clear_archived_versions_skips_versions_referenced_by_live_sales_rows(db_session):
    service = DatasetVersionService(db_session)
    referenced_archived = _create_dataset_version(service, source_name="sales-old.csv", rows_received=18, rows_modeled=18)
    deletable_archived = _create_dataset_version(service, source_name="sales-older.csv", rows_received=22, rows_modeled=22)
    active_version = _create_dataset_version(service, source_name="sales-current.csv", rows_received=30, rows_modeled=30)

    db_session.add(
        FactSales(
            company_id=1,
            product_id=1,
            customer_id=None,
            region_id=None,
            time_id=1,
            quantity=1,
            price_per_unit=100,
            sales_amount=100,
            margin_amount=None,
            hour_of_day=10,
            row_hash="archived-version-row",
            ingestion_run_id=None,
            dataset_version_id=referenced_archived.id,
        )
    )
    db_session.commit()

    result = service.clear_archived_versions(company_id=1)

    assert result["deleted_count"] == 1
    assert result["deleted_version_ids"] == [deletable_archived.id]
    assert result["skipped_count"] == 1
    assert result["skipped"][0]["version_id"] == referenced_archived.id
    assert service.get_version(company_id=1, version_id=deletable_archived.id) is None
    assert service.get_version(company_id=1, version_id=referenced_archived.id) is not None
    assert service.get_version(company_id=1, version_id=active_version.id) is not None

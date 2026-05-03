from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from io import StringIO
from typing import Any, Dict, Iterable, List, Tuple
import csv

import pandas as pd
from sqlalchemy.orm import Session

from app.models.fact_dataset_quality_issue import FactDatasetQualityIssue
from app.models.fact_sales import FactSales
from app.models.fact_dataset_version import FactDatasetVersion


@dataclass
class DatasetQualityIssueInput:
    severity: str
    issue_type: str
    message: str
    field_name: str | None = None
    affected_rows: int | None = None


class DatasetVersionService:
    WARNING_REJECTION_RATE = 5.0
    CRITICAL_REJECTION_RATE = 20.0
    WARNING_MODELING_COVERAGE = 85.0
    CRITICAL_MODELING_COVERAGE = 60.0
    SUPPORTED_DATASET_FAMILY = "sales"
    DATASET_FAMILY_KEYWORDS: Dict[str, Dict[str, float]] = {
        "sales": {
            "order": 1.2,
            "date": 1.0,
            "time": 0.8,
            "sku": 1.0,
            "product": 1.0,
            "item": 0.6,
            "quantity": 1.0,
            "unit": 0.7,
            "price": 0.9,
            "sales": 1.2,
            "revenue": 1.1,
            "city": 0.7,
            "region": 0.7,
            "customer": 0.7,
            "channel": 0.5,
        },
        "finance": {
            "account": 1.2,
            "ledger": 1.3,
            "gl": 1.1,
            "expense": 1.2,
            "budget": 1.1,
            "variance": 0.9,
            "cost": 1.0,
            "profit": 0.9,
            "invoice": 0.8,
            "department": 0.7,
            "payable": 1.0,
            "receivable": 1.0,
        },
        "hr": {
            "employee": 1.4,
            "headcount": 1.4,
            "salary": 1.2,
            "compensation": 1.0,
            "hire": 1.0,
            "termination": 1.0,
            "manager": 0.9,
            "team": 0.7,
            "department": 0.7,
            "attrition": 1.1,
            "location": 0.5,
        },
        "operations": {
            "inventory": 1.2,
            "warehouse": 1.1,
            "shipment": 1.1,
            "delivery": 1.0,
            "ticket": 0.8,
            "latency": 0.8,
            "utilization": 0.8,
            "throughput": 0.9,
            "incident": 0.8,
            "fulfillment": 1.0,
        },
    }
    SALES_CANONICAL_FIELDS = {"timestamp", "sku_id", "quantity", "price_per_unit", "revenue_amount", "region"}

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def file_hash(raw_bytes: bytes) -> str:
        return hashlib.sha256(raw_bytes).hexdigest()

    @staticmethod
    def analyze_quality(df: pd.DataFrame) -> Tuple[float, Dict[str, Any], List[DatasetQualityIssueInput]]:
        rows = int(len(df))
        cols = int(len(df.columns))
        score = 100.0
        issues: List[DatasetQualityIssueInput] = []

        missing_by_column: Dict[str, float] = {}
        for column in df.columns:
            missing_ratio = float(df[column].isna().mean()) if rows else 0.0
            missing_by_column[str(column)] = round(missing_ratio, 4)
            if missing_ratio >= 0.35:
                issues.append(
                    DatasetQualityIssueInput(
                        severity="warning",
                        issue_type="missing_ratio_high",
                        field_name=str(column),
                        affected_rows=int(round(missing_ratio * rows)),
                        message=f"Column '{column}' has {missing_ratio * 100:.1f}% missing values.",
                    )
                )
                score -= min(20.0, missing_ratio * 35.0)

        duplicate_rows = int(df.duplicated().sum()) if rows else 0
        if duplicate_rows > 0:
            duplicate_ratio = duplicate_rows / max(1, rows)
            issues.append(
                DatasetQualityIssueInput(
                    severity="warning",
                    issue_type="duplicate_rows",
                    affected_rows=duplicate_rows,
                    message=f"Detected {duplicate_rows} duplicate rows in upload.",
                )
            )
            score -= min(18.0, duplicate_ratio * 40.0)

        negative_sales_rows = 0
        sales_candidates = [col for col in df.columns if str(col).strip().lower() in {"sales", "revenue", "sales_amount"}]
        for column in sales_candidates:
            numeric_series = pd.to_numeric(df[column], errors="coerce")
            negative_sales_rows = max(negative_sales_rows, int((numeric_series < 0).sum()))
        if negative_sales_rows > 0:
            issues.append(
                DatasetQualityIssueInput(
                    severity="critical",
                    issue_type="negative_sales",
                    field_name=sales_candidates[0] if sales_candidates else None,
                    affected_rows=negative_sales_rows,
                    message="Upload contains negative sales values.",
                )
            )
            score -= min(25.0, float(negative_sales_rows) / max(1, rows) * 80.0)

        if rows < 30:
            issues.append(
                DatasetQualityIssueInput(
                    severity="info",
                    issue_type="history_depth_low",
                    affected_rows=rows,
                    message="Dataset has fewer than 30 rows. Some forecasting modules may be limited.",
                )
            )
            score -= 8.0

        if cols < 6:
            issues.append(
                DatasetQualityIssueInput(
                    severity="warning",
                    issue_type="narrow_schema",
                    affected_rows=cols,
                    message="Dataset has very few columns; intelligence depth may be reduced.",
                )
            )
            score -= 6.0

        quality_report: Dict[str, Any] = {
            "rows": rows,
            "columns": cols,
            "duplicate_rows": duplicate_rows,
            "negative_sales_rows": negative_sales_rows,
            "missing_ratio_by_column": missing_by_column,
            "issue_count": len(issues),
        }
        return round(max(0.0, min(100.0, score)), 2), quality_report, issues

    def _next_version_label(self, company_id: int) -> str:
        count = (
            self.db.query(FactDatasetVersion)
            .filter(FactDatasetVersion.company_id == company_id)
            .count()
        )
        return f"v{count + 1:04d}"

    @staticmethod
    def _normalize_token(value: Any) -> str:
        return "".join(ch if str(ch).isalnum() else "_" for ch in str(value).strip().lower()).strip("_")

    @classmethod
    def classify_dataset(
        cls,
        *,
        df: pd.DataFrame,
        applied_mapping: Dict[str, Any] | None = None,
        mapping_confidence: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        normalized_columns = [cls._normalize_token(column) for column in df.columns.tolist()]
        family_scores: Dict[str, float] = {family: 0.0 for family in cls.DATASET_FAMILY_KEYWORDS}
        family_hits: Dict[str, List[str]] = {family: [] for family in cls.DATASET_FAMILY_KEYWORDS}

        for raw_column, normalized in zip(df.columns.tolist(), normalized_columns, strict=False):
            for family, keywords in cls.DATASET_FAMILY_KEYWORDS.items():
                column_score = 0.0
                for keyword, weight in keywords.items():
                    if keyword in normalized:
                        column_score += weight
                if column_score > 0.0:
                    family_scores[family] += column_score
                    family_hits[family].append(str(raw_column))

        mapped_fields = {str(key) for key in (applied_mapping or {}).keys()}
        mapped_sales_fields = sorted(mapped_fields & cls.SALES_CANONICAL_FIELDS)
        mapping_confidence_values = [
            float(value)
            for value in (mapping_confidence or {}).values()
            if isinstance(value, (int, float, str)) and str(value).strip() != ""
        ]
        mapping_confidence_avg = (
            round(sum(mapping_confidence_values) / len(mapping_confidence_values), 4)
            if mapping_confidence_values
            else 0.0
        )

        sales_boost = 0.0
        sales_keyword_hits = len(set(family_hits["sales"]))
        if sales_keyword_hits >= 3 or (
            sales_keyword_hits >= 2 and "timestamp" in mapped_fields and "revenue_amount" in mapped_fields
        ):
            if "timestamp" in mapped_fields:
                sales_boost += 1.0
            if "revenue_amount" in mapped_fields:
                sales_boost += 1.2
            if {"sku_id", "quantity"} & mapped_fields:
                sales_boost += 1.0
            if "price_per_unit" in mapped_fields:
                sales_boost += 0.8
            if "region" in mapped_fields:
                sales_boost += 0.4
            if mapping_confidence_avg > 0.0:
                sales_boost += min(1.1, mapping_confidence_avg * 1.1)
        family_scores["sales"] += sales_boost

        ordered_scores = sorted(family_scores.items(), key=lambda item: (item[1], item[0]), reverse=True)
        top_family, top_score = ordered_scores[0]
        second_score = ordered_scores[1][1] if len(ordered_scores) > 1 else 0.0

        if top_score < 2.5 or (top_score - second_score) < 0.85:
            detected_family = "unknown"
        else:
            detected_family = top_family

        confidence = round(
            min(0.99, max(0.2, (top_score - second_score + 1.0) / max(1.5, top_score + 1.0))),
            4,
        )
        supported = detected_family == cls.SUPPORTED_DATASET_FAMILY
        review_required = detected_family == "unknown" or (supported and confidence < 0.55)
        validation_status = "supported" if supported else "review" if detected_family == "unknown" else "blocked"

        if validation_status == "supported" and review_required:
            validation_status = "review"

        reason = (
            "Dataset shape matches the sales/order event pipeline."
            if validation_status == "supported"
            else "Dataset looks partially sales-shaped but needs human review before executive decisioning."
            if validation_status == "review"
            else f"Detected a {detected_family} dataset, which is not supported by the sales analytics pipeline."
        )

        return {
            "detected_family": detected_family,
            "confidence": confidence,
            "supported_for_decisioning": supported and not review_required,
            "validation_status": validation_status,
            "reason": reason,
            "family_scores": {family: round(score, 4) for family, score in family_scores.items()},
            "matched_columns": {family: sorted(set(columns)) for family, columns in family_hits.items() if columns},
            "mapped_sales_fields": mapped_sales_fields,
            "mapping_confidence_avg": mapping_confidence_avg,
        }

    @staticmethod
    def extract_semantic_guard(quality_report: Dict[str, Any] | None) -> Dict[str, Any] | None:
        if not isinstance(quality_report, dict):
            return None
        for key in ("semantic_guard", "dataset_semantics", "semantic_profile"):
            candidate = quality_report.get(key)
            if isinstance(candidate, dict):
                return candidate
        return None

    @classmethod
    def compute_trust_metrics(
        cls,
        *,
        rows_received: int,
        rows_modeled: int,
        source_quality_score: float,
        rejection_reason_counts: Dict[str, int] | None = None,
        semantic_guard: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        safe_received = max(0, int(rows_received))
        safe_modeled = max(0, int(rows_modeled))
        rows_rejected = max(0, safe_received - safe_modeled)
        rejection_rate = 0.0 if safe_received <= 0 else round((rows_rejected / safe_received) * 100.0, 2)
        modeling_coverage_score = 0.0 if safe_received <= 0 else round((safe_modeled / safe_received) * 100.0, 2)
        source_quality_score = round(max(0.0, min(100.0, float(source_quality_score or 0.0))), 2)
        rejection_health_score = round(max(0.0, 100.0 - rejection_rate), 2)
        quality_score = round(
            max(
                0.0,
                min(
                    100.0,
                    (0.20 * source_quality_score)
                    + (0.50 * modeling_coverage_score)
                    + (0.30 * rejection_health_score),
                ),
            ),
            2,
        )

        semantic_status = str((semantic_guard or {}).get("validation_status") or "").strip().lower()
        semantic_supported = bool((semantic_guard or {}).get("supported_for_decisioning")) if semantic_guard else True
        semantic_family = str((semantic_guard or {}).get("detected_family") or "unknown")
        if semantic_status == "blocked":
            quality_score = min(quality_score, 35.0)
        elif semantic_status == "review":
            quality_score = min(quality_score, 68.0)

        if (
            not semantic_supported
            or safe_modeled <= 0
            or rejection_rate > cls.CRITICAL_REJECTION_RATE
            or modeling_coverage_score < cls.CRITICAL_MODELING_COVERAGE
            or quality_score < 45.0
        ):
            trust_status = "critical"
        elif (
            semantic_status == "review"
            or rejection_rate > cls.WARNING_REJECTION_RATE
            or modeling_coverage_score < cls.WARNING_MODELING_COVERAGE
            or quality_score < 78.0
        ):
            trust_status = "warning"
        else:
            trust_status = "healthy"

        top_rejection_reason = None
        if rejection_reason_counts:
            top_rejection_reason = max(
                rejection_reason_counts.items(),
                key=lambda item: (int(item[1]), str(item[0])),
            )[0]

        minimum_modeled_rows = max(10, min(30, safe_received or 10))
        decision_ready = (
            semantic_supported
            and trust_status == "healthy"
            and safe_modeled >= minimum_modeled_rows
            and modeling_coverage_score >= 90.0
            and rejection_rate <= 10.0
            and quality_score >= 80.0
        )

        return {
            "rows_rejected": rows_rejected,
            "rejection_rate": rejection_rate,
            "quality_score": quality_score,
            "source_quality_score": source_quality_score,
            "modeling_coverage_score": modeling_coverage_score,
            "trust_status": trust_status,
            "decision_ready": decision_ready,
            "top_rejection_reason": top_rejection_reason,
            "semantic_validation_status": semantic_status or None,
            "semantic_family": semantic_family,
        }

    @staticmethod
    def _merge_quality_report(
        *,
        base_quality_report: Dict[str, Any],
        stage_counts: Dict[str, Any],
        trust_metrics: Dict[str, Any],
        rejection_summary: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        report = dict(base_quality_report or {})
        report["stage_counts"] = stage_counts
        report["trust_metrics"] = {
            "quality_score": trust_metrics["quality_score"],
            "source_quality_score": trust_metrics["source_quality_score"],
            "modeling_coverage_score": trust_metrics["modeling_coverage_score"],
            "trust_status": trust_metrics["trust_status"],
            "decision_ready": trust_metrics["decision_ready"],
            "top_rejection_reason": trust_metrics["top_rejection_reason"],
            "semantic_validation_status": trust_metrics.get("semantic_validation_status"),
            "semantic_family": trust_metrics.get("semantic_family"),
        }
        if rejection_summary is not None:
            report["rejection_summary"] = rejection_summary
        return report

    def create_version(
        self,
        *,
        company_id: int,
        user_id: int | None,
        source_name: str,
        source_format: str,
        dataset_mode: str,
        raw_bytes: bytes,
        rows_received: int,
        rows_parsed: int | None = None,
        rows_canonical: int | None = None,
        rows_modeled: int | None = None,
        rows_rejected: int | None = None,
        rows_inserted: int,
        rows_skipped: int,
        quality_score: float,
        quality_report: Dict[str, Any],
        comparison_package: Dict[str, Any] | None,
        rejection_summary: Dict[str, Any] | None = None,
        active: bool = True,
        status: str = "completed",
    ) -> FactDatasetVersion:
        safe_rows_received = max(0, int(rows_received))
        safe_rows_parsed = max(0, int(rows_parsed if rows_parsed is not None else rows_received))
        safe_rows_canonical = max(0, int(rows_canonical if rows_canonical is not None else rows_inserted))
        safe_rows_modeled = max(0, int(rows_modeled if rows_modeled is not None else rows_inserted))
        reason_counts = {}
        if isinstance(rejection_summary, dict):
            for item in rejection_summary.get("categories", []):
                if not isinstance(item, dict):
                    continue
                reason = str(item.get("reason") or "").strip()
                count = int(item.get("count") or 0)
                if reason and count > 0:
                    reason_counts[reason] = reason_counts.get(reason, 0) + count
        semantic_guard = self.extract_semantic_guard(quality_report)
        trust_metrics = self.compute_trust_metrics(
            rows_received=safe_rows_received,
            rows_modeled=safe_rows_modeled,
            source_quality_score=quality_score,
            rejection_reason_counts=reason_counts,
            semantic_guard=semantic_guard,
        )
        safe_rows_rejected = max(0, int(rows_rejected if rows_rejected is not None else trust_metrics["rows_rejected"]))
        merged_quality_report = self._merge_quality_report(
            base_quality_report=quality_report,
            stage_counts={
                "rows_received": safe_rows_received,
                "rows_parsed": safe_rows_parsed,
                "rows_canonical": safe_rows_canonical,
                "rows_modeled": safe_rows_modeled,
                "rows_rejected": safe_rows_rejected,
            },
            trust_metrics=trust_metrics,
            rejection_summary=rejection_summary,
        )

        if active:
            (
                self.db.query(FactDatasetVersion)
                .filter(
                    FactDatasetVersion.company_id == company_id,
                    FactDatasetVersion.active.is_(True),
                )
                .update({"active": False}, synchronize_session=False)
            )

        row = FactDatasetVersion(
            company_id=company_id,
            created_by_user_id=user_id,
            version_label=self._next_version_label(company_id),
            source_name=source_name,
            source_format=source_format,
            dataset_mode=dataset_mode,
            status=status,
            rows_received=safe_rows_received,
            rows_parsed=safe_rows_parsed,
            rows_canonical=safe_rows_canonical,
            rows_modeled=safe_rows_modeled,
            rows_rejected=safe_rows_rejected,
            rows_inserted=max(0, int(rows_inserted)),
            rows_skipped=max(0, int(rows_skipped)),
            rejection_rate=float(trust_metrics["rejection_rate"]),
            quality_score=float(trust_metrics["quality_score"]),
            source_quality_score=float(trust_metrics["source_quality_score"]),
            modeling_coverage_score=float(trust_metrics["modeling_coverage_score"]),
            trust_status=str(trust_metrics["trust_status"]),
            decision_ready=bool(trust_metrics["decision_ready"]),
            top_rejection_reason=trust_metrics["top_rejection_reason"],
            quality_report_json=json.dumps(merged_quality_report, sort_keys=True),
            comparison_package_json=(
                json.dumps(comparison_package, sort_keys=True) if comparison_package is not None else None
            ),
            file_sha256=self.file_hash(raw_bytes),
            file_payload=raw_bytes,
            active=bool(active),
            activated_at=(datetime.now(timezone.utc) if active else None),
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def add_quality_issues(
        self,
        *,
        dataset_version_id: int,
        company_id: int,
        issues: List[DatasetQualityIssueInput],
    ) -> None:
        if not issues:
            return
        rows = [
            FactDatasetQualityIssue(
                dataset_version_id=dataset_version_id,
                company_id=company_id,
                severity=item.severity,
                issue_type=item.issue_type,
                field_name=item.field_name,
                message=item.message,
                affected_rows=item.affected_rows,
            )
            for item in issues
        ]
        self.db.bulk_save_objects(rows)
        self.db.commit()

    def list_versions(self, *, company_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(FactDatasetVersion)
            .filter(FactDatasetVersion.company_id == company_id)
            .order_by(FactDatasetVersion.created_at.desc(), FactDatasetVersion.id.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )
        items: List[Dict[str, Any]] = []
        for row in rows:
            try:
                quality_report = json.loads(row.quality_report_json) if row.quality_report_json else {}
            except Exception:  # noqa: BLE001
                quality_report = {}
            semantic_guard = self.extract_semantic_guard(quality_report) or {}
            items.append(
                {
                    "id": row.id,
                    "version_label": row.version_label,
                    "source_name": row.source_name,
                    "source_format": row.source_format,
                    "dataset_mode": row.dataset_mode,
                    "status": row.status,
                    "rows_received": row.rows_received,
                    "rows_parsed": row.rows_parsed,
                    "rows_canonical": row.rows_canonical,
                    "rows_modeled": row.rows_modeled,
                    "rows_rejected": row.rows_rejected,
                    "rows_inserted": row.rows_inserted,
                    "rows_skipped": row.rows_skipped,
                    "rejection_rate": float(row.rejection_rate or 0.0),
                    "quality_score": float(row.quality_score or 0.0),
                    "source_quality_score": float(row.source_quality_score or row.quality_score or 0.0),
                    "modeling_coverage_score": float(row.modeling_coverage_score or 0.0),
                    "trust_status": row.trust_status or "healthy",
                    "decision_ready": bool(row.decision_ready),
                    "top_rejection_reason": row.top_rejection_reason,
                    "dataset_family": semantic_guard.get("detected_family"),
                    "active": bool(row.active),
                    "created_at": str(row.created_at) if row.created_at else None,
                    "activated_at": str(row.activated_at) if row.activated_at else None,
                }
            )
        return items

    def get_active_version(self, *, company_id: int) -> FactDatasetVersion | None:
        return (
            self.db.query(FactDatasetVersion)
            .filter(
                FactDatasetVersion.company_id == company_id,
                FactDatasetVersion.active.is_(True),
            )
            .order_by(FactDatasetVersion.activated_at.desc().nullslast(), FactDatasetVersion.id.desc())
            .first()
        )

    def _live_sales_reference_count(self, *, company_id: int, version_id: int) -> int:
        return int(
            self.db.query(FactSales)
            .filter(
                FactSales.company_id == company_id,
                FactSales.dataset_version_id == version_id,
            )
            .count()
        )

    def delete_version(self, *, company_id: int, version_id: int) -> Dict[str, Any] | None:
        version = self.get_version(company_id=company_id, version_id=version_id)
        if version is None:
            return None
        if version.active:
            raise ValueError("Active dataset version cannot be deleted. Activate another version first.")

        live_sales_rows = self._live_sales_reference_count(company_id=company_id, version_id=version_id)
        if live_sales_rows > 0:
            raise ValueError(
                f"Dataset version {version.version_label or version.id} is still referenced by {live_sales_rows} live sales row(s)."
            )

        self.db.query(FactDatasetQualityIssue).filter(
            FactDatasetQualityIssue.company_id == company_id,
            FactDatasetQualityIssue.dataset_version_id == version_id,
        ).delete(synchronize_session=False)
        deleted_payload = {
            "deleted_version_id": version.id,
            "deleted_version_label": version.version_label,
        }
        self.db.delete(version)
        self.db.commit()
        return deleted_payload

    def clear_archived_versions(self, *, company_id: int) -> Dict[str, Any]:
        archived_versions = (
            self.db.query(FactDatasetVersion)
            .filter(
                FactDatasetVersion.company_id == company_id,
                FactDatasetVersion.active.is_(False),
            )
            .order_by(FactDatasetVersion.created_at.desc(), FactDatasetVersion.id.desc())
            .all()
        )

        deleted_version_ids: List[int] = []
        deleted_version_labels: List[str] = []
        skipped: List[Dict[str, Any]] = []
        for version in archived_versions:
            live_sales_rows = self._live_sales_reference_count(company_id=company_id, version_id=version.id)
            if live_sales_rows > 0:
                skipped.append(
                    {
                        "version_id": version.id,
                        "version_label": version.version_label,
                        "reason": "referenced_by_sales_rows",
                        "live_sales_rows": live_sales_rows,
                    }
                )
                continue

            self.db.query(FactDatasetQualityIssue).filter(
                FactDatasetQualityIssue.company_id == company_id,
                FactDatasetQualityIssue.dataset_version_id == version.id,
            ).delete(synchronize_session=False)
            deleted_version_ids.append(int(version.id))
            deleted_version_labels.append(str(version.version_label or f"v-{version.id}"))
            self.db.delete(version)

        self.db.commit()
        return {
            "deleted_count": len(deleted_version_ids),
            "deleted_version_ids": deleted_version_ids,
            "deleted_version_labels": deleted_version_labels,
            "skipped_count": len(skipped),
            "skipped": skipped,
        }

    def set_active_version(self, *, company_id: int, version_id: int) -> FactDatasetVersion | None:
        row = self.get_version(company_id=company_id, version_id=version_id)
        if row is None:
            return None

        (
            self.db.query(FactDatasetVersion)
            .filter(FactDatasetVersion.company_id == company_id)
            .update({"active": False}, synchronize_session=False)
        )
        row.active = True
        row.activated_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(row)
        return row

    def get_version(self, *, company_id: int, version_id: int) -> FactDatasetVersion | None:
        return (
            self.db.query(FactDatasetVersion)
            .filter(
                FactDatasetVersion.company_id == company_id,
                FactDatasetVersion.id == version_id,
            )
            .first()
        )

    def get_quality_report(self, *, company_id: int, version_id: int) -> Dict[str, Any] | None:
        version = self.get_version(company_id=company_id, version_id=version_id)
        if version is None:
            return None
        try:
            report = json.loads(version.quality_report_json) if version.quality_report_json else {}
        except Exception:  # noqa: BLE001
            report = {}

        issues = (
            self.db.query(FactDatasetQualityIssue)
            .filter(
                FactDatasetQualityIssue.company_id == company_id,
                FactDatasetQualityIssue.dataset_version_id == version_id,
            )
            .order_by(FactDatasetQualityIssue.id.asc())
            .all()
        )
        return {
            "dataset_version_id": version.id,
            "version_label": version.version_label,
            "quality_score": float(version.quality_score or 0.0),
            "source_quality_score": float(version.source_quality_score or version.quality_score or 0.0),
            "modeling_coverage_score": float(version.modeling_coverage_score or 0.0),
            "trust_status": version.trust_status or "healthy",
            "decision_ready": bool(version.decision_ready),
            "rows_received": int(version.rows_received or 0),
            "rows_parsed": int(version.rows_parsed or 0),
            "rows_canonical": int(version.rows_canonical or 0),
            "rows_modeled": int(version.rows_modeled or 0),
            "rows_rejected": int(version.rows_rejected or 0),
            "rejection_rate": float(version.rejection_rate or 0.0),
            "top_rejection_reason": version.top_rejection_reason,
            "dataset_semantics": self.extract_semantic_guard(report),
            "quality_report": report,
            "rejection_report_download_url": f"/api/v1/kpi/warehouse/dataset-versions/{version.id}/rejection-report",
            "issues": [
                {
                    "id": item.id,
                    "severity": item.severity,
                    "issue_type": item.issue_type,
                    "field_name": item.field_name,
                    "message": item.message,
                    "affected_rows": item.affected_rows,
                    "created_at": str(item.created_at) if item.created_at else None,
                }
                for item in issues
            ],
        }

    def build_rejection_report_csv(self, *, company_id: int, version_id: int) -> tuple[str, bytes] | None:
        version = self.get_version(company_id=company_id, version_id=version_id)
        if version is None:
            return None
        try:
            report = json.loads(version.quality_report_json) if version.quality_report_json else {}
        except Exception:  # noqa: BLE001
            report = {}
        rejection_summary = report.get("rejection_summary") if isinstance(report, dict) else None
        sampled_rows = rejection_summary.get("sampled_rows", []) if isinstance(rejection_summary, dict) else []

        buffer = StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "version_label",
                "source_row_ref",
                "rejection_stage",
                "rejection_reason",
                "message",
                "raw_values_json",
            ]
        )
        for item in sampled_rows:
            if not isinstance(item, dict):
                continue
            writer.writerow(
                [
                    version.version_label,
                    item.get("source_row_ref"),
                    item.get("rejection_stage"),
                    item.get("rejection_reason"),
                    item.get("message"),
                    json.dumps(item.get("raw_values", {}), sort_keys=True),
                ]
            )

        payload = buffer.getvalue().encode("utf-8")
        filename = f"{version.version_label}_rejection_report_sample.csv"
        return filename, payload

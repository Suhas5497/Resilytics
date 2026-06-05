from __future__ import annotations

import csv
import json
import logging
import math
import os
import re
from datetime import datetime, timedelta, timezone
from dataclasses import asdict, is_dataclass
from io import BytesIO, StringIO
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

import pandas as pd
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.dim_customer import DimCustomer
from app.models.dim_product import DimProduct
from app.models.dim_region import DimRegion
from app.models.fact_sales import FactSales
from app.services.alerting.alert_service import AlertService
from app.services.onboarding.workspace_onboarding_service import WorkspaceOnboardingService
from app.services.warehouse.aggregation_service import recompute_daily_revenue
from app.services.feature_store.canonical_schema import REQUIRED_CANONICAL_COLUMNS
from app.services.feature_store.semantic_mapping_service import SemanticMappingService
from app.services.kpi_engine import KPIEngine
from app.services.warehouse.dataset_version_service import DatasetVersionService
from app.services.warehouse.ingestion_service import ingest_sales_dataframe
from app.services.warehouse.kpi_snapshot_service import generate_kpi_snapshot


ALLOWED_EXTENSIONS = (".csv", ".xlsx", ".xls")
DEFAULT_MAX_UPLOAD_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_FUTURE_DATA_DAYS = 90
AMBIGUOUS_DATE_PATTERN = re.compile(
    r"^\s*(\d{1,2})([/-])(\d{1,2})\2(\d{2,4})(?:[ T]\d{1,2}:\d{2}(?::\d{2})?(?:\s?[AaPp][Mm])?)?\s*$"
)


class UploadWorkflowError(ValueError):
    def __init__(self, *, code: str, title: str, message: str, detail: Dict[str, Any], status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.title = title
        self.message = message
        self.detail = detail
        self.status_code = status_code

    def to_detail(self) -> Dict[str, Any]:
        return {
            "error_code": self.code,
            "title": self.title,
            "message": self.message,
            **self.detail,
        }


class UploadWorkflowService:
    def __init__(self, db: Session):
        self.db = db
        self.mapping_service = SemanticMappingService(db)
        self.dataset_version_service = DatasetVersionService(db)
        self.max_upload_bytes = self._configured_upload_limit()
        self.max_future_data_days = self._configured_future_data_days()

    @staticmethod
    def _env_int(name: str) -> int | None:
        raw_value = os.getenv(name)
        if raw_value is None or str(raw_value).strip() == "":
            return None
        try:
            return int(str(raw_value).strip())
        except ValueError:
            return None

    @classmethod
    def _configured_upload_limit(cls) -> int:
        upload_limit = cls._env_int("MAX_UPLOAD_CONTENT_LENGTH_BYTES")
        if upload_limit is not None:
            return max(0, upload_limit)
        general_limit = cls._env_int("MAX_CONTENT_LENGTH_BYTES")
        if general_limit is not None:
            return max(0, general_limit)
        return DEFAULT_MAX_UPLOAD_BYTES

    @classmethod
    def _configured_future_data_days(cls) -> int:
        configured = cls._env_int("MAX_FUTURE_DATA_DAYS")
        if configured is None:
            return DEFAULT_MAX_FUTURE_DATA_DAYS
        return max(0, configured)

    @staticmethod
    def _recovery_actions(*, include_sample: bool = True) -> List[Dict[str, str]]:
        actions: List[Dict[str, str]] = [
            {"kind": "reupload_file", "label": "Choose another file"},
            {"kind": "download_template_csv", "label": "Download CSV template"},
            {"kind": "switch_to_connector_onboarding", "label": "Connect a data source"},
        ]
        if include_sample:
            actions.append({"kind": "load_sample_dataset", "label": "Explore sample dataset"})
        return actions

    def _raise_upload_error(
        self,
        *,
        code: str,
        title: str,
        message: str,
        diagnostics: Dict[str, Any] | None = None,
        status_code: int = 400,
    ) -> None:
        raise UploadWorkflowError(
            code=code,
            title=title,
            message=message,
            detail={
                "recovery_actions": self._recovery_actions(),
                **(diagnostics or {}),
            },
            status_code=status_code,
        )

    @staticmethod
    def parse_mapping_override(raw_value: str | None) -> Dict[str, Any] | None:
        if raw_value is None:
            return None
        raw_value = raw_value.strip()
        if not raw_value:
            return None
        try:
            payload = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid mapping_override_json payload: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError("mapping_override_json must decode to an object.")
        return payload

    @staticmethod
    def _normalize_header_row(header: list[str]) -> list[str]:
        cleaned = [str(item).strip() for item in header]
        if cleaned and cleaned[0] == "" and any(item for item in cleaned[1:]):
            cleaned[0] = "Unnamed: 0"
        return cleaned

    @classmethod
    def _looks_like_header(cls, header: list[str]) -> bool:
        cleaned = cls._normalize_header_row(header)
        if not cleaned or all(not item for item in cleaned):
            return False
        if any(item == "" for item in cleaned):
            return False
        numeric_like = 0
        for item in cleaned:
            try:
                float(item)
                numeric_like += 1
            except Exception:  # noqa: BLE001
                continue
        return numeric_like < max(1, len(cleaned) // 2)

    @staticmethod
    def _drop_exported_index_column(df: pd.DataFrame) -> pd.DataFrame:
        if df.empty or len(df.columns) <= 1:
            return df
        first_column = str(df.columns[0]).strip().lower()
        if first_column not in {"unnamed: 0", ""} and not first_column.startswith("unnamed:"):
            return df

        numeric_series = pd.to_numeric(df.iloc[:, 0], errors="coerce")
        if numeric_series.isna().any():
            return df

        if not ((numeric_series % 1) == 0).all():
            return df

        return df.iloc[:, 1:].copy()

    @staticmethod
    def _detect_csv_encoding(raw_bytes: bytes) -> str | None:
        candidates = ["utf-8-sig", "utf-8", "utf-16", "cp1252"]
        for encoding in candidates:
            try:
                raw_bytes.decode(encoding)
                return encoding
            except UnicodeDecodeError:
                continue
        return None

    @staticmethod
    def _detect_delimiter(text: str) -> str:
        sample = text[:8192]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            return dialect.delimiter
        except Exception:  # noqa: BLE001
            counts = {candidate: sample.count(candidate) for candidate in [",", ";", "\t", "|"]}
            best_delimiter = max(counts.items(), key=lambda item: item[1])[0]
            return best_delimiter if counts[best_delimiter] > 0 else ","

    def _prevalidate_csv_bytes(self, *, filename: str, raw_bytes: bytes) -> Dict[str, Any]:
        encoding = self._detect_csv_encoding(raw_bytes)
        if encoding is None:
            self._raise_upload_error(
                code="UPLOAD_UNSUPPORTED_ENCODING",
                title="Unsupported file encoding",
                message="This CSV could not be decoded safely. Use UTF-8, UTF-16, or Windows-1252 and retry.",
                diagnostics={
                    "file_diagnostics": {
                        "file_name": filename,
                        "detected_format": "csv",
                        "file_size_bytes": len(raw_bytes),
                    },
                    "remediation_hints": [
                        "Re-export the file as UTF-8 CSV from Excel or your source system.",
                        "If the source system supports connectors, use connector onboarding instead of a manual export.",
                    ],
                },
            )

        text = raw_bytes.decode(encoding)
        non_empty_lines = [line for line in text.splitlines() if line.strip()]
        if not non_empty_lines:
            self._raise_upload_error(
                code="UPLOAD_EMPTY_FILE",
                title="The uploaded file is empty",
                message="The file does not contain any usable rows.",
                diagnostics={
                    "file_diagnostics": {
                        "file_name": filename,
                        "detected_format": "csv",
                        "encoding": encoding,
                        "file_size_bytes": len(raw_bytes),
                    },
                    "remediation_hints": [
                        "Export a file with at least one header row and one data row.",
                    ],
                },
            )

        delimiter = self._detect_delimiter(text)
        try:
            rows = list(csv.reader(StringIO(text), delimiter=delimiter))
        except csv.Error as exc:
            self._raise_upload_error(
                code="UPLOAD_PARSE_FAILED",
                title="CSV structure could not be read",
                message="The CSV contains malformed quoting or delimiter structure, so it could not be parsed safely.",
                diagnostics={
                    "file_diagnostics": {
                        "file_name": filename,
                        "detected_format": "csv",
                        "encoding": encoding,
                        "delimiter": delimiter,
                        "file_size_bytes": len(raw_bytes),
                    },
                    "remediation_hints": [
                        "Open the file in a spreadsheet tool and re-export it as CSV.",
                        "Inspect the source export for unmatched quotes or embedded delimiters.",
                    ],
                    "parse_error": str(exc),
                },
            )
        if not rows:
            self._raise_upload_error(
                code="UPLOAD_EMPTY_FILE",
                title="The uploaded file is empty",
                message="The file does not contain any usable rows.",
            )

        header = self._normalize_header_row(rows[0])
        if not self._looks_like_header(header):
            self._raise_upload_error(
                code="UPLOAD_MISSING_HEADERS",
                title="Header row was not detected",
                message="The file appears to be missing a header row, so Resilytics cannot map it safely.",
                diagnostics={
                    "file_diagnostics": {
                        "file_name": filename,
                        "detected_format": "csv",
                        "encoding": encoding,
                        "delimiter": delimiter,
                        "header_detected": False,
                        "file_size_bytes": len(raw_bytes),
                    },
                    "row_samples": [
                        {
                            "row_number": 1,
                            "issue": "missing_header_row",
                            "values": header[:8],
                        }
                    ],
                    "remediation_hints": [
                        "Export the dataset with the first row containing column names.",
                        "Check whether the file uses semicolon separators from Excel regional settings.",
                    ],
                },
            )

        duplicate_columns = sorted({value for value in header if value and header.count(value) > 1})
        if duplicate_columns:
            self._raise_upload_error(
                code="UPLOAD_DUPLICATE_COLUMNS",
                title="Duplicate column names detected",
                message="The file contains duplicate column names, so field mapping would be ambiguous.",
                diagnostics={
                    "file_diagnostics": {
                        "file_name": filename,
                        "detected_format": "csv",
                        "encoding": encoding,
                        "delimiter": delimiter,
                        "header_detected": True,
                        "file_size_bytes": len(raw_bytes),
                    },
                    "duplicate_columns": duplicate_columns,
                    "remediation_hints": [
                        "Rename duplicate columns before uploading.",
                        "If the file came from Excel, check for repeated blank or copied header labels.",
                    ],
                },
            )

        malformed_rows: List[Dict[str, Any]] = []
        expected_width = len(header)
        for index, row in enumerate(rows[1:], start=2):
            if len(row) != expected_width:
                malformed_rows.append(
                    {
                        "row_number": index,
                        "issue": "malformed_csv_row",
                        "message": f"Expected {expected_width} columns but found {len(row)}.",
                        "values": row[: min(8, len(row))],
                    }
                )
            if len(malformed_rows) >= 8:
                break

        if malformed_rows:
            self._raise_upload_error(
                code="UPLOAD_MALFORMED_ROWS",
                title="Malformed CSV rows detected",
                message="Some rows do not match the detected header structure, so the file cannot be parsed safely.",
                diagnostics={
                    "file_diagnostics": {
                        "file_name": filename,
                        "detected_format": "csv",
                        "encoding": encoding,
                        "delimiter": delimiter,
                        "header_detected": True,
                        "file_size_bytes": len(raw_bytes),
                    },
                    "row_samples": malformed_rows,
                    "remediation_hints": [
                        "Open the file in a spreadsheet editor and inspect the sampled rows for extra delimiters or broken quotes.",
                        "Re-export the file as CSV after fixing inconsistent rows.",
                    ],
                },
            )

        return {
            "detected_format": "csv",
            "encoding": encoding,
            "delimiter": delimiter,
            "header_detected": True,
            "file_size_bytes": len(raw_bytes),
        }

    def _prevalidate_file(self, *, filename: str, raw_bytes: bytes) -> Dict[str, Any]:
        lower_name = filename.lower()
        if not any(lower_name.endswith(extension) for extension in ALLOWED_EXTENSIONS):
            self._raise_upload_error(
                code="UPLOAD_UNSUPPORTED_FILE_TYPE",
                title="Unsupported file type",
                message="Upload a CSV, XLSX, or XLS file.",
                diagnostics={
                    "file_diagnostics": {
                        "file_name": filename,
                        "file_size_bytes": len(raw_bytes),
                    },
                    "remediation_hints": [
                        "Export the dataset as CSV or Excel.",
                    ],
                },
            )

        if not raw_bytes:
            self._raise_upload_error(
                code="UPLOAD_EMPTY_FILE",
                title="The uploaded file is empty",
                message="The file did not contain any bytes.",
            )

        if self.max_upload_bytes > 0 and len(raw_bytes) > self.max_upload_bytes:
            self._raise_upload_error(
                code="UPLOAD_FILE_TOO_LARGE",
                title="File exceeds the supported upload size",
                message="This file is too large for browser upload. Split the file or use connector ingestion for large datasets.",
                diagnostics={
                    "file_diagnostics": {
                        "file_name": filename,
                        "file_size_bytes": len(raw_bytes),
                        "max_size_bytes": self.max_upload_bytes,
                    },
                    "remediation_hints": [
                        "Split the dataset into smaller files and upload sequentially.",
                        "Use a live connector if the source system is supported.",
                    ],
                },
                status_code=413,
            )

        if lower_name.endswith(".csv"):
            return self._prevalidate_csv_bytes(filename=filename, raw_bytes=raw_bytes)

        return {
            "detected_format": "excel",
            "file_size_bytes": len(raw_bytes),
        }

    def read_uploaded_dataframe(self, filename: str, raw_bytes: bytes) -> tuple[pd.DataFrame, str, Dict[str, Any]]:
        prevalidation = self._prevalidate_file(filename=filename, raw_bytes=raw_bytes)
        lower_name = filename.lower()
        if lower_name.endswith(".csv"):
            try:
                df = pd.read_csv(
                    BytesIO(raw_bytes),
                    encoding=str(prevalidation.get("encoding") or "utf-8"),
                    sep=str(prevalidation.get("delimiter") or ","),
                    low_memory=False,
                )
                df = self._drop_exported_index_column(df)
                self._ensure_dataframe_has_rows(filename=filename, df=df, file_diagnostics=prevalidation)
                return (df, "csv", prevalidation)
            except UploadWorkflowError:
                raise
            except Exception as exc:  # noqa: BLE001
                self._raise_upload_error(
                    code="UPLOAD_PARSE_FAILED",
                    title="CSV parsing failed",
                    message="The file could not be parsed after delimiter and encoding detection.",
                    diagnostics={
                        "file_diagnostics": prevalidation,
                        "remediation_hints": [
                            "Check whether the file contains broken quotes or inconsistent delimiters.",
                            "Try re-exporting the file from the source system as a clean CSV.",
                        ],
                        "parse_error": str(exc),
                    },
                )

        if lower_name.endswith(".xlsx") or lower_name.endswith(".xls"):
            try:
                df = pd.read_excel(BytesIO(raw_bytes), sheet_name=0)
                df = self._drop_exported_index_column(df)
                self._ensure_dataframe_has_rows(filename=filename, df=df, file_diagnostics=prevalidation)
                return df, "excel", prevalidation
            except UploadWorkflowError:
                raise
            except Exception as exc:  # noqa: BLE001
                self._raise_upload_error(
                    code="UPLOAD_EXCEL_PARSE_FAILED",
                    title="Excel parsing failed",
                    message="The workbook could not be opened safely. Re-export it as CSV or a clean Excel workbook and retry.",
                    diagnostics={
                        "file_diagnostics": prevalidation,
                        "remediation_hints": [
                            "Open the workbook in Excel and save it again as XLSX or CSV.",
                            "Remove unsupported formatting, merged cells, or protected sheets before uploading.",
                        ],
                        "parse_error": str(exc),
                    },
                )

        self._raise_upload_error(
            code="UPLOAD_UNSUPPORTED_FILE_TYPE",
            title="Unsupported file type",
            message="Upload a CSV, XLSX, or XLS file.",
        )

    def _ensure_dataframe_has_rows(
        self,
        *,
        filename: str,
        df: pd.DataFrame,
        file_diagnostics: Dict[str, Any],
    ) -> None:
        if list(df.columns) and not df.empty:
            return

        diagnostics = {
            "file_diagnostics": {
                **(file_diagnostics or {}),
                "file_name": filename,
                "detected_columns": [str(column) for column in df.columns.tolist()],
                "row_count": int(len(df.index)),
            },
            "remediation_hints": [
                "Add at least one business data row below the header row before uploading.",
                "If the export is intentionally large or recurring, switch to connector onboarding instead of a blank file export.",
            ],
        }
        if not list(df.columns):
            self._raise_upload_error(
                code="UPLOAD_MISSING_HEADERS",
                title="Header row was not detected",
                message="The file does not contain a usable header row, so Resilytics cannot map it safely.",
                diagnostics=diagnostics,
            )

        self._raise_upload_error(
            code="UPLOAD_NO_DATA_ROWS",
            title="No data rows found",
            message="The file contains headers but no data rows to ingest.",
            diagnostics=diagnostics,
        )

    @staticmethod
    def _date_candidate_columns(df: pd.DataFrame) -> List[str]:
        candidates: List[str] = []
        for column in df.columns.tolist():
            normalized = str(column).strip().lower()
            if any(
                token in normalized
                for token in ("date", "time", "timestamp", "created_at", "updated_at", "ordered_at")
            ):
                candidates.append(str(column))
        return candidates

    @staticmethod
    def _ambiguous_datetime_mask(series: pd.Series) -> pd.Series:
        normalized = series.astype("string").str.strip()
        parts = normalized.str.extract(AMBIGUOUS_DATE_PATTERN)
        if parts.empty:
            return pd.Series(False, index=series.index, dtype=bool)

        first = pd.to_numeric(parts[0], errors="coerce")
        second = pd.to_numeric(parts[2], errors="coerce")
        return parts[0].notna() & first.le(12) & second.le(12) & first.ne(second)

    @classmethod
    def _to_datetime(cls, series: pd.Series) -> pd.Series:
        normalized = series.astype("string").str.strip()
        try:
            parsed = pd.to_datetime(normalized, errors="coerce", format="mixed")
        except TypeError:
            parsed = pd.to_datetime(normalized, errors="coerce")

        ambiguous_mask = cls._ambiguous_datetime_mask(series)
        if bool(ambiguous_mask.any()):
            parsed = parsed.mask(ambiguous_mask, pd.NaT)
        return parsed

    def _validate_date_ambiguity(
        self,
        *,
        filename: str,
        df: pd.DataFrame,
        file_diagnostics: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Return warnings for ambiguous dates; never block the upload."""
        candidate_columns = self._date_candidate_columns(df)
        if not candidate_columns:
            return []

        sampled_columns: List[Dict[str, Any]] = []
        for column in candidate_columns:
            ambiguous_mask = self._ambiguous_datetime_mask(df[column])
            ambiguous_count = int(ambiguous_mask.sum())
            if ambiguous_count <= 0:
                continue

            original_rows = ambiguous_mask[ambiguous_mask].index.tolist()[:5]
            sampled_columns.append(
                {
                    "field_name": str(column),
                    "affected_rows": ambiguous_count,
                    "expected_format": "Use ISO 8601 such as 2026-03-30 or 2026-03-30 14:30:00.",
                    "sample_rows": [int(idx) + 2 for idx in original_rows],
                    "sample_values": [self._serialize(df.loc[idx, column]) for idx in original_rows if idx in df.index],
                }
            )

        if not sampled_columns:
            return []

        total_affected = sum(c["affected_rows"] for c in sampled_columns)
        return [
            {
                "severity": "warning",
                "issue_type": "date_format_ambiguous",
                "field_name": sampled_columns[0]["field_name"] if len(sampled_columns) == 1 else None,
                "affected_rows": total_affected,
                "sample_rows": sampled_columns[0].get("sample_rows", []) if len(sampled_columns) == 1 else [],
                "message": (
                    f"{total_affected} date(s) use ambiguous MM/DD or DD/MM ordering "
                    "(e.g. 03/04/2026). These rows were excluded from analysis. "
                    "Use YYYY-MM-DD format for unambiguous dates."
                ),
                "date_diagnostics": sampled_columns,
            }
        ]

    def _validate_date_plausibility(
        self,
        *,
        filename: str,
        df: pd.DataFrame,
        file_diagnostics: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Return warnings for future-dated rows; never block the upload.
        Future rows will be excluded by the ingestion pipeline automatically."""
        candidate_columns = self._date_candidate_columns(df)
        if not candidate_columns:
            return []

        max_allowed_date = datetime.now(timezone.utc).date() + timedelta(days=self.max_future_data_days)
        sampled_columns: List[Dict[str, Any]] = []

        for column in candidate_columns:
            parsed = self._to_datetime(df[column])
            valid_mask = parsed.notna()
            if float(valid_mask.mean()) < 0.6:
                continue

            valid_dates = parsed.loc[valid_mask].dt.date
            future_mask = valid_dates > max_allowed_date
            future_count = int(future_mask.sum())
            if future_count <= 0:
                continue

            original_rows = valid_dates.index[future_mask].tolist()[:5]
            sampled_columns.append(
                {
                    "field_name": str(column),
                    "affected_rows": future_count,
                    "max_allowed_date": max_allowed_date.isoformat(),
                    "latest_detected_date": max(valid_dates).isoformat(),
                    "sample_rows": [int(idx) + 2 for idx in original_rows],
                    "sample_values": [self._serialize(df.loc[idx, column]) for idx in original_rows if idx in df.index],
                }
            )

        if not sampled_columns:
            return []

        total_affected = sum(c["affected_rows"] for c in sampled_columns)
        return [
            {
                "severity": "warning",
                "issue_type": "future_dates_excluded",
                "field_name": sampled_columns[0]["field_name"] if len(sampled_columns) == 1 else None,
                "affected_rows": total_affected,
                "sample_rows": sampled_columns[0].get("sample_rows", []) if len(sampled_columns) == 1 else [],
                "message": (
                    f"{total_affected} future-dated row(s) detected and automatically excluded from analysis. "
                    "Historical rows proceeded normally."
                ),
                "date_diagnostics": sampled_columns,
            }
        ]

    @staticmethod
    def _serialize(value: Any) -> Any:
        if value is None or isinstance(value, (bool, int, str)):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else None
        if isinstance(value, dict):
            return {str(key): UploadWorkflowService._serialize(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [UploadWorkflowService._serialize(item) for item in value]
        if is_dataclass(value):
            return UploadWorkflowService._serialize(asdict(value))
        if isinstance(value, pd.Timestamp):
            return value.isoformat()
        if hasattr(value, "item"):
            try:
                return UploadWorkflowService._serialize(value.item())
            except (TypeError, ValueError) as exc:
                logger.debug("numpy .item() conversion failed in _serialize, falling through: %s", exc)
        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError) as exc:
            logger.debug("pd.isna check failed in _serialize, falling through: %s", exc)
        return str(value)

    @staticmethod
    def _column_preview(df: pd.DataFrame, sample_size: int = 3) -> List[Dict[str, Any]]:
        rows = []
        total_rows = max(1, len(df.index))
        for column in df.columns.tolist():
            series = df[column]
            sample_values = series.dropna().head(sample_size).tolist()
            rows.append(
                {
                    "name": str(column),
                    "detected_type": str(series.dtype),
                    "sample_values": [UploadWorkflowService._serialize(value) for value in sample_values],
                    "null_ratio": round(float(series.isna().mean()) if len(df.index) else 0.0, 4),
                    "non_null_count": int(series.notna().sum()),
                    "row_count": total_rows,
                }
            )
        return rows

    @staticmethod
    def _raw_preview_rows(df: pd.DataFrame, limit: int = 5) -> List[Dict[str, Any]]:
        if df.empty:
            return []
        frame = df.head(limit).copy()
        frame = frame.where(pd.notnull(frame), None)
        return UploadWorkflowService._serialize(frame.to_dict(orient="records"))

    @staticmethod
    def _merge_mapping(auto_mapping: Dict[str, Any], mapping_override: Dict[str, Any] | None) -> Dict[str, Any]:
        merged = dict(auto_mapping or {})
        if mapping_override:
            for key, value in mapping_override.items():
                if value in (None, "", [], {}):
                    merged.pop(str(key), None)
                else:
                    merged[str(key)] = value
        return merged

    @staticmethod
    def _ingestion_source_type(detected_format: str) -> str:
        return "upload_csv" if str(detected_format).lower() == "csv" else "upload_excel"

    def _resolve_ingestion_mapping(
        self,
        *,
        company_id: int,
        sample_rows: List[Dict[str, Any]],
        mapping_override: Dict[str, Any] | None,
    ) -> tuple[Dict[str, Any], Dict[str, Any], Any]:
        detection = self.mapping_service.auto_detect_mapping(
            company_id=company_id,
            source_type="csv",
            sample_rows=sample_rows,
            connector_type="csv",
            auto_register=False,
        )
        auto_mapping = detection.get("auto_mapping") or {}
        merged_mapping = self._merge_mapping(auto_mapping, mapping_override)
        preview = self.mapping_service.preview_mapping(
            company_id=company_id,
            source_type="csv",
            sample_rows=sample_rows,
            mapping_override=merged_mapping,
            strict=False,
        )
        return detection, merged_mapping, preview

    def _persist_upload_mapping(
        self,
        *,
        company_id: int,
        detected_format: str,
        applied_mapping: Dict[str, Any],
    ) -> None:
        if not applied_mapping:
            return
        source_keys = {"csv", self._ingestion_source_type(detected_format)}
        for source_key in source_keys:
            self.mapping_service.register_mapping(
                company_id=company_id,
                source_type=source_key,
                mapping=applied_mapping,
            )

    @staticmethod
    def _extract_version_mapping(dataset_version: Any) -> Dict[str, Any] | None:
        raw_payload = getattr(dataset_version, "quality_report_json", None)
        if not raw_payload:
            return None
        try:
            payload = json.loads(raw_payload) if isinstance(raw_payload, str) else raw_payload
        except Exception:  # noqa: BLE001
            return None
        if not isinstance(payload, dict):
            return None
        mapping = payload.get("applied_mapping")
        return mapping if isinstance(mapping, dict) else None

    @staticmethod
    def _build_quality_issues(issues: List[Any]) -> List[Dict[str, Any]]:
        return [
            {
                "severity": getattr(item, "severity", None),
                "issue_type": getattr(item, "issue_type", None),
                "field_name": getattr(item, "field_name", None),
                "message": getattr(item, "message", None),
                "affected_rows": getattr(item, "affected_rows", None),
            }
            for item in issues
        ]

    @staticmethod
    def _sample_row_indices(mask: pd.Series, limit: int = 5) -> List[int]:
        if mask.empty:
            return []
        return [int(idx) + 1 for idx in mask[mask].index[:limit].tolist()]

    def _build_diagnostics(
        self,
        *,
        raw_df: pd.DataFrame,
        quality_report: Dict[str, Any],
        quality_issues: List[Any],
        validation: Dict[str, Any],
        applied_mapping: Dict[str, Any],
        semantic_guard: Dict[str, Any] | None,
    ) -> List[Dict[str, Any]]:
        diagnostics: List[Dict[str, Any]] = []

        if int(quality_report.get("duplicate_rows", 0) or 0) > 0:
            duplicate_mask = raw_df.duplicated(keep=False)
            diagnostics.append(
                {
                    "severity": "warning",
                    "issue_type": "duplicate_rows",
                    "field_name": None,
                    "affected_rows": int(quality_report.get("duplicate_rows", 0) or 0),
                    "sample_rows": self._sample_row_indices(duplicate_mask),
                    "message": "Duplicate rows were detected in the upload.",
                }
            )

        sales_candidates = [
            column
            for column in raw_df.columns
            if str(column).strip().lower() in {"sales", "revenue", "sales_amount"}
        ]
        for column in sales_candidates[:1]:
            numeric = pd.to_numeric(raw_df[column], errors="coerce")
            negative_mask = numeric < 0
            negative_rows = int(negative_mask.sum())
            if negative_rows > 0:
                diagnostics.append(
                    {
                        "severity": "warning",
                        "issue_type": "negative_sales",
                        "field_name": str(column),
                        "affected_rows": negative_rows,
                        "sample_rows": self._sample_row_indices(negative_mask),
                        "message": (
                            f"{negative_rows} negative revenue value(s) detected — treated as product returns. "
                            "Net revenue = gross revenue − returns."
                        ),
                    }
                )

        for field in REQUIRED_CANONICAL_COLUMNS:
            if field not in applied_mapping and field not in {"revenue_amount"}:
                diagnostics.append(
                    {
                        "severity": "warning",
                        "issue_type": "mapping_missing",
                        "field_name": field,
                        "affected_rows": None,
                        "sample_rows": [],
                        "message": f"No source mapping is currently assigned for required field '{field}'.",
                    }
                )

        for error in validation.get("errors", []):
            diagnostics.append(
                {
                    "severity": "error",
                    "issue_type": "validation_error",
                    "field_name": None,
                    "affected_rows": None,
                    "sample_rows": [],
                    "message": str(error),
                }
            )
        for warning in validation.get("warnings", []):
            diagnostics.append(
                {
                    "severity": "warning",
                    "issue_type": "validation_warning",
                    "field_name": None,
                    "affected_rows": None,
                    "sample_rows": [],
                    "message": str(warning),
                }
            )
        for issue in self._build_quality_issues(quality_issues):
            if not any(
                existing["issue_type"] == issue["issue_type"]
                and existing.get("field_name") == issue.get("field_name")
                for existing in diagnostics
            ):
                diagnostics.append(issue)
        if semantic_guard:
            validation_status = str(semantic_guard.get("validation_status") or "").strip().lower()
            if validation_status in {"review", "blocked"}:
                diagnostics.append(
                    {
                        "severity": "critical" if validation_status == "blocked" else "warning",
                        "issue_type": "dataset_semantics",
                        "field_name": None,
                        "affected_rows": int(len(raw_df.index)),
                        "sample_rows": [],
                        "message": str(semantic_guard.get("reason") or "Dataset semantics need review."),
                    }
                )
        return diagnostics

    def _build_payload(
        self,
        *,
        company_id: int,
        filename: str,
        raw_bytes: bytes,
        mapping_override: Dict[str, Any] | None,
        strict: bool,
    ) -> Dict[str, Any]:
        if not raw_bytes:
            raise ValueError("Uploaded file is empty.")
        df, detected_format, file_diagnostics = self.read_uploaded_dataframe(filename, raw_bytes)
        date_warnings: List[Dict[str, Any]] = []
        date_warnings.extend(self._validate_date_ambiguity(filename=filename, df=df, file_diagnostics=file_diagnostics))
        date_warnings.extend(self._validate_date_plausibility(filename=filename, df=df, file_diagnostics=file_diagnostics))
        if list(df.columns) and len(set(map(str, df.columns.tolist()))) != len(df.columns.tolist()):
            duplicate_columns = sorted(
                {
                    str(column)
                    for column in df.columns.tolist()
                    if str(column) and list(map(str, df.columns.tolist())).count(str(column)) > 1
                }
            )
            self._raise_upload_error(
                code="UPLOAD_DUPLICATE_COLUMNS",
                title="Duplicate column names detected",
                message="The uploaded file contains duplicate column names, so field mapping would be ambiguous.",
                diagnostics={
                    "file_diagnostics": file_diagnostics,
                    "duplicate_columns": duplicate_columns,
                    "remediation_hints": [
                        "Rename duplicate columns before uploading.",
                        "If the workbook came from Excel, check for copied or blank header names.",
                    ],
                },
            )
        sample_rows = self._raw_preview_rows(df, limit=25)
        source_type = "csv"

        detection, auto_mapping, preview = self._resolve_ingestion_mapping(
            company_id=company_id,
            sample_rows=sample_rows,
            mapping_override=mapping_override,
        )
        quality_score, quality_report, quality_issues = self.dataset_version_service.analyze_quality(df)
        semantic_guard = self.dataset_version_service.classify_dataset(
            df=df,
            applied_mapping=preview.applied_mapping,
            mapping_confidence=detection.get("mapping_confidence"),
        )
        diagnostics = self._build_diagnostics(
            raw_df=df,
            quality_report=quality_report,
            quality_issues=quality_issues,
            validation=preview.validation,
            applied_mapping=preview.applied_mapping,
            semantic_guard=semantic_guard,
        )
        # Append date warnings (no longer blocking — informational only).
        diagnostics.extend(date_warnings)

        ready = (
            bool(preview.validation.get("is_valid"))
            and bool(semantic_guard.get("supported_for_decisioning"))
            and not any(item.get("severity") == "critical" for item in diagnostics)
        )
        status = "ready" if ready else "needs_attention"
        if strict and not ready:
            status = "validation_failed"

        return {
            "company_id": company_id,
            "file_name": filename,
            "detected_format": detected_format,
            "rows_received": int(len(df)),
            "supported_formats": ["csv", "xlsx", "xls"],
            "source_type": source_type,
            "file_diagnostics": self._serialize(file_diagnostics),
            "schema_preview": {
                "columns": self._column_preview(df),
                "sample_rows": sample_rows[:5],
            },
            "auto_mapping": UploadWorkflowService._serialize(auto_mapping),
            "mapping_confidence": UploadWorkflowService._serialize(detection.get("mapping_confidence", {})),
            "review_required": detection.get("review_required", []),
            "auto_accept_recommended": bool(detection.get("auto_accept_recommended", False)),
            "applied_mapping": UploadWorkflowService._serialize(preview.applied_mapping),
            "canonical_preview_rows": UploadWorkflowService._serialize(preview.preview_rows),
            "mapped_rows": int(preview.mapped_rows),
            "validation": UploadWorkflowService._serialize(preview.validation),
            "quality_score": float(quality_score),
            "quality_report": UploadWorkflowService._serialize(quality_report),
            "dataset_semantics": UploadWorkflowService._serialize(semantic_guard),
            "quality_issues": diagnostics,
            "validation_ready": ready,
            "status": status,
        }

    def preview_upload(
        self,
        *,
        company_id: int,
        filename: str,
        raw_bytes: bytes,
        mapping_override: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return self._build_payload(
            company_id=company_id,
            filename=filename,
            raw_bytes=raw_bytes,
            mapping_override=mapping_override,
            strict=False,
        )

    def validate_upload(
        self,
        *,
        company_id: int,
        filename: str,
        raw_bytes: bytes,
        mapping_override: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return self._build_payload(
            company_id=company_id,
            filename=filename,
            raw_bytes=raw_bytes,
            mapping_override=mapping_override,
            strict=True,
        )

    def execute_upload(
        self,
        *,
        company_id: int,
        user_id: int | None,
        filename: str,
        raw_bytes: bytes,
        mapping_override: Dict[str, Any] | None = None,
        dataset_mode: str = "replace",
        refresh_warehouse: bool = True,
        analyze: bool = True,
    ) -> Dict[str, Any]:
        normalized_mode = str(dataset_mode or "replace").strip().lower()
        if normalized_mode not in {"replace", "append"}:
            raise ValueError("dataset_mode must be replace or append.")
        if not raw_bytes:
            raise ValueError("Uploaded file is empty.")

        workspace_service = WorkspaceOnboardingService(self.db)
        workspace_status_before_upload = workspace_service.status(company_id=company_id)
        active_version_before_upload = self.dataset_version_service.get_active_version(company_id=company_id)
        previous_profile = workspace_service._build_company_comparison_profile(company_id=company_id)  # noqa: SLF001
        df, detected_format, file_diagnostics = self.read_uploaded_dataframe(filename, raw_bytes)
        # Date issues are warnings, not blockers — future rows are filtered by the ingestion pipeline.
        _date_warnings: List[Dict[str, Any]] = []
        _date_warnings.extend(self._validate_date_ambiguity(filename=filename, df=df, file_diagnostics=file_diagnostics))
        _date_warnings.extend(self._validate_date_plausibility(filename=filename, df=df, file_diagnostics=file_diagnostics))
        sample_rows = self._raw_preview_rows(df, limit=25)
        _detection, _merged_mapping, preview = self._resolve_ingestion_mapping(
            company_id=company_id,
            sample_rows=sample_rows,
            mapping_override=mapping_override,
        )
        quality_score, quality_report, quality_issues = self.dataset_version_service.analyze_quality(df)
        applied_mapping = preview.applied_mapping
        semantic_guard = self.dataset_version_service.classify_dataset(
            df=df,
            applied_mapping=applied_mapping,
            mapping_confidence=_detection.get("mapping_confidence"),
        )
        if not bool(semantic_guard.get("supported_for_decisioning")):
            self._raise_upload_error(
                code="UPLOAD_UNSUPPORTED_DATASET_SEMANTICS",
                title="Unsupported dataset type for this workspace",
                message=str(
                    semantic_guard.get("reason")
                    or "Resilytics currently supports sales/order datasets in this workspace."
                ),
                diagnostics={
                    "semantic_guard": self._serialize(semantic_guard),
                    "file_diagnostics": self._serialize(file_diagnostics),
                    "remediation_hints": [
                        "Upload an order-level sales dataset with transaction date, product, quantity, price, and revenue columns.",
                        "If you need finance or HR analytics, route the dataset into a matching domain workflow instead of the sales workspace.",
                    ],
                },
                status_code=422,
            )

        replace_summary = None
        ingestion_result = None
        try:
            if normalized_mode == "replace":
                replace_summary = workspace_service._reset_company_dataset(company_id=company_id)  # noqa: SLF001

            ingestion_result = ingest_sales_dataframe(
                db=self.db,
                company_id=company_id,
                df=df,
                source_type=self._ingestion_source_type(detected_format),
                source_name=filename,
                mapping_override=applied_mapping,
            )
        except Exception as exc:  # noqa: BLE001
            if normalized_mode == "replace" and active_version_before_upload is not None:
                self._restore_active_version(company_id=company_id, active_version=active_version_before_upload)
            raise ValueError(f"Ingestion failed: {exc}") from exc

        if refresh_warehouse:
            recompute_daily_revenue(self.db, company_id)
            generate_kpi_snapshot(self.db, company_id)

        comparison_package = workspace_service._build_company_comparison_profile(company_id=company_id)  # noqa: SLF001
        dataset_version = self.dataset_version_service.create_version(
            company_id=company_id,
            user_id=user_id,
            source_name=filename,
            source_format=detected_format,
            dataset_mode=normalized_mode,
            raw_bytes=raw_bytes,
            rows_received=len(df),
            rows_parsed=int((ingestion_result or {}).get("rows_parsed") or len(df)),
            rows_canonical=int((ingestion_result or {}).get("rows_canonical") or 0),
            rows_modeled=int((ingestion_result or {}).get("rows_modeled") or (ingestion_result or {}).get("rows_inserted") or 0),
            rows_rejected=int((ingestion_result or {}).get("rows_rejected") or (ingestion_result or {}).get("rows_skipped") or 0),
            rows_inserted=int((ingestion_result or {}).get("rows_inserted") or 0),
            rows_skipped=int((ingestion_result or {}).get("rows_skipped") or 0),
            quality_score=quality_score,
            quality_report={
                **quality_report,
                "applied_mapping": self._serialize(applied_mapping),
                "semantic_guard": self._serialize(semantic_guard),
            },
            comparison_package=comparison_package,
            rejection_summary=(ingestion_result or {}).get("rejection_summary"),
            active=True,
            status="completed",
        )
        self.dataset_version_service.add_quality_issues(
            dataset_version_id=dataset_version.id,
            company_id=company_id,
            issues=quality_issues,
        )
        self._persist_upload_mapping(
            company_id=company_id,
            detected_format=detected_format,
            applied_mapping=applied_mapping,
        )

        ingestion_run_id = int((ingestion_result or {}).get("ingestion_run_id") or 0)
        if ingestion_run_id > 0:
            (
                self.db.query(FactSales)
                .filter(
                    FactSales.company_id == company_id,
                    FactSales.ingestion_run_id == ingestion_run_id,
                )
                .update({"dataset_version_id": dataset_version.id}, synchronize_session=False)
            )
            self.db.commit()

        entity_counts = self._build_entity_counts(company_id=company_id)
        mapped_fields = sorted(str(field) for field in preview.applied_mapping.keys())
        workspace_status_after_upload = workspace_service.status(company_id=company_id)
        workspace_transition = self._build_workspace_transition(
            previous_status=workspace_status_before_upload,
            current_status=workspace_status_after_upload,
        )
        analysis_payload = self._build_analysis_payload(company_id=company_id) if analyze else None
        previous_total_orders = int(round(self._to_float(previous_profile.get("metrics", {}).get("total_orders", 0.0))))
        comparison_vs_previous_dataset = (
            self._compute_profile_comparison(previous_profile=previous_profile, current_profile=comparison_package)
            if previous_total_orders > 0
            else None
        )
        alerts = AlertService(self.db).evaluate_rules(company_id=company_id, user_id=user_id) if user_id is not None else None

        return {
            "message": "File uploaded, dataset processed, and analysis generated.",
            "company_id": company_id,
            "dataset_mode": normalized_mode,
            "file_name": filename,
            "detected_format": detected_format,
            "supported_formats": ["csv", "xlsx", "xls"],
            "rows_received": int(len(df)),
            "file_diagnostics": self._serialize(file_diagnostics),
            "dataset_version_id": dataset_version.id,
            "dataset_version_label": dataset_version.version_label,
            "rejection_report_download_url": f"/api/v1/kpi/warehouse/dataset-versions/{dataset_version.id}/rejection-report",
            "quality_score": float(quality_score),
            "source_quality_score": float(dataset_version.source_quality_score or quality_score),
            "modeling_coverage_score": float(dataset_version.modeling_coverage_score or 0.0),
            "trust_status": dataset_version.trust_status or "healthy",
            "decision_ready": bool(dataset_version.decision_ready),
            "rejection_rate": float(dataset_version.rejection_rate or 0.0),
            "top_rejection_reason": dataset_version.top_rejection_reason,
            "quality_issue_count": len(quality_issues),
            "mapping_applied": bool(preview.applied_mapping),
            "applied_mapping": self._serialize(preview.applied_mapping),
            "dataset_semantics": self._serialize(semantic_guard),
            "dataset_summary": {
                "row_count": int(len(df)),
                "column_count": int(len(df.columns)),
                "date_range": self._extract_date_range(df),
                "key_fields": [str(column) for column in df.columns[:8].tolist()],
                "mapped_fields": mapped_fields,
                "entity_counts": entity_counts,
            },
            "workspace_status": workspace_status_after_upload,
            "workspace_transition": workspace_transition,
            "replace_summary": self._serialize(replace_summary),
            "ingestion": self._serialize(ingestion_result),
            "refresh_warehouse": bool(refresh_warehouse),
            "analyze": bool(analyze),
            "alerts": self._serialize(alerts),
            "analysis": self._serialize(analysis_payload),
            "comparison_package": self._serialize(comparison_package),
            "previous_profile": self._serialize(previous_profile),
            "comparison_vs_previous_dataset": self._serialize(comparison_vs_previous_dataset),
            "quality_report": self._serialize(
                self.dataset_version_service.get_quality_report(company_id=company_id, version_id=dataset_version.id)
            ),
        }

    def _restore_active_version(self, *, company_id: int, active_version) -> None:
        if active_version is None or not active_version.file_payload:
            return

        source_name = active_version.source_name or f"dataset_version_{active_version.id}.{active_version.source_format or 'csv'}"
        df, _detected_format = self.read_uploaded_dataframe(source_name, bytes(active_version.file_payload))
        applied_mapping = self._extract_version_mapping(active_version)
        workspace_service = WorkspaceOnboardingService(self.db)
        workspace_service._reset_company_dataset(company_id=company_id)  # noqa: SLF001
        ingest_sales_dataframe(
            db=self.db,
            company_id=company_id,
            df=df,
            source_type=self._ingestion_source_type(str(active_version.source_format).lower()),
            source_name=source_name,
            dataset_version_id=active_version.id,
            mapping_override=applied_mapping,
        )
        recompute_daily_revenue(self.db, company_id)
        generate_kpi_snapshot(self.db, company_id)
        self.dataset_version_service.set_active_version(company_id=company_id, version_id=active_version.id)

    def _build_entity_counts(self, *, company_id: int) -> Dict[str, int]:
        return {
            "products": int(
                self.db.query(func.count(DimProduct.id))
                .filter(DimProduct.company_id == company_id)
                .scalar()
                or 0
            ),
            "customers": int(
                self.db.query(func.count(DimCustomer.id))
                .filter(DimCustomer.company_id == company_id)
                .scalar()
                or 0
            ),
            "regions": int(
                self.db.query(func.count(DimRegion.id))
                .filter(DimRegion.company_id == company_id)
                .scalar()
                or 0
            ),
        }

    @staticmethod
    def _build_workspace_transition(
        *,
        previous_status: Dict[str, Any] | None,
        current_status: Dict[str, Any] | None,
    ) -> Dict[str, Any] | None:
        if not current_status:
            return None

        previous_state = str((previous_status or {}).get("data_state") or "no_data")
        current_state = str(current_status.get("data_state") or "no_data")
        replaced_sample_workspace = previous_state == "sample_data" and current_state != "sample_data"
        activated_live_workspace = current_state in {"live_data", "insufficient_data", "stale_data"}

        if not replaced_sample_workspace and previous_state == current_state:
            return None

        current_dataset_label = current_status.get("active_dataset_version_label")
        current_source_name = current_status.get("active_dataset_source_name")
        decision_ready = bool(current_status.get("active_dataset_decision_ready"))
        trust_status = current_status.get("active_dataset_trust_status")

        if replaced_sample_workspace:
            if decision_ready and current_state == "live_data":
                message = "Your company model is now live. Future insights will be based on your uploaded dataset."
            else:
                message = (
                    "Sample intelligence has been replaced with your company data. "
                    "Initial live insights are available, but more history may be needed for full decision confidence."
                )
        elif activated_live_workspace:
            if decision_ready and current_state == "live_data":
                message = "Your company dataset is now powering live executive intelligence."
            else:
                message = (
                    "Your company dataset is now active. Some executive models are available, "
                    "but additional history may still be needed for full decision readiness."
                )
        else:
            message = "Workspace data state changed."

        return {
            "from_data_state": previous_state,
            "to_data_state": current_state,
            "replaced_sample_workspace": replaced_sample_workspace,
            "activated_live_workspace": activated_live_workspace,
            "previous_dataset_label": (previous_status or {}).get("active_dataset_version_label"),
            "previous_source_name": (previous_status or {}).get("active_dataset_source_name"),
            "current_dataset_label": current_dataset_label,
            "current_source_name": current_source_name,
            "message": message,
            "decision_ready": decision_ready,
            "trust_status": trust_status,
        }

    @staticmethod
    def _extract_date_range(df: pd.DataFrame) -> Dict[str, str] | None:
        candidate_columns = [
            column
            for column in df.columns
            if any(token in str(column).strip().lower() for token in ("date", "time", "timestamp"))
        ]
        for column in candidate_columns:
            try:
                parsed = pd.to_datetime(df[column], errors="coerce", format="mixed")
            except TypeError:
                parsed = pd.to_datetime(df[column], errors="coerce")
            valid = parsed.dropna()
            if valid.empty:
                continue
            return {
                "field": str(column),
                "start": valid.min().isoformat(),
                "end": valid.max().isoformat(),
            }
        return None

    def _build_analysis_payload(self, *, company_id: int) -> Dict[str, Any]:
        engine = KPIEngine(self.db)
        monthly = engine.monthly_trend(company_id=company_id)
        return {
            "snapshot": engine.revenue_snapshot(company_id=company_id),
            "growth_metrics": engine.growth_metrics(company_id=company_id),
            "monthly_trend": monthly[-12:],
            "top_products": engine.top_products(company_id=company_id, limit=5),
            "revenue_by_city": engine.revenue_by_city(company_id=company_id),
        }

    @staticmethod
    def _to_float(value: Any, fallback: float = 0.0) -> float:
        if isinstance(value, bool):
            return float(int(value))
        if isinstance(value, (int, float)):
            numeric = float(value)
            return numeric if numeric == numeric else fallback
        if isinstance(value, str):
            try:
                numeric = float(value.strip())
                return numeric if numeric == numeric else fallback
            except ValueError:
                return fallback
        return fallback

    @classmethod
    def _compute_profile_comparison(cls, *, previous_profile: Dict[str, Any], current_profile: Dict[str, Any]) -> Dict[str, Any]:
        previous_metrics = previous_profile.get("metrics", {}) if isinstance(previous_profile, dict) else {}
        current_metrics = current_profile.get("metrics", {}) if isinstance(current_profile, dict) else {}
        metric_keys = sorted(set(previous_metrics.keys()) | set(current_metrics.keys()))

        comparison_rows = []
        for key in metric_keys:
            previous_value = cls._to_float(previous_metrics.get(key, 0.0))
            current_value = cls._to_float(current_metrics.get(key, 0.0))
            delta = current_value - previous_value
            pct_delta = ((delta / previous_value) * 100.0) if previous_value != 0 else None
            comparison_rows.append(
                {
                    "metric": key,
                    "previous_value": round(previous_value, 4),
                    "current_value": round(current_value, 4),
                    "delta": round(delta, 4),
                    "delta_percent": round(pct_delta, 4) if pct_delta is not None else None,
                }
            )

        return {
            "baseline_generated_at": previous_profile.get("generated_at") if isinstance(previous_profile, dict) else None,
            "current_generated_at": current_profile.get("generated_at") if isinstance(current_profile, dict) else None,
            "metrics_compared": len(comparison_rows),
            "comparison": comparison_rows,
        }

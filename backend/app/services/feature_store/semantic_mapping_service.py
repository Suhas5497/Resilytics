from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

import pandas as pd
from sqlalchemy.orm import Session

from app.services.feature_store.feature_builder import (
    CanonicalFeatureBuilder,
    CompanySchemaAdapter,
)
from app.services.feature_store.auto_schema_detection_service import AutoSchemaDetectionService
from app.services.feature_store.universal_schema import universal_schema_payload


@dataclass
class MappingPreviewResult:
    source_type: str
    mapped_rows: int
    preview_rows: List[Dict[str, Any]]
    applied_mapping: Dict[str, Any]
    validation: Dict[str, Any]


class SemanticMappingService:
    def __init__(self, db: Session):
        self.db = db
        self.builder = CanonicalFeatureBuilder(db=db)
        self.detector = AutoSchemaDetectionService()

    @staticmethod
    def _to_dataframe(rows: List[Dict[str, Any]]) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame(rows)

    @staticmethod
    def _df_preview(df: pd.DataFrame, limit: int = 20) -> List[Dict[str, Any]]:
        if df.empty:
            return []
        frame = df.head(max(1, min(limit, 200))).copy()
        frame = frame.where(pd.notnull(frame), None)
        return frame.to_dict(orient="records")

    def schema_payload(self) -> Dict[str, Any]:
        return universal_schema_payload()

    def get_mapping(self, *, company_id: int, source_type: str) -> Dict[str, Any]:
        mapping = CompanySchemaAdapter.get(
            company_id=company_id,
            source_type=source_type,
            db=self.db,
        )
        return {
            "company_id": company_id,
            "source_type": source_type,
            "mapping": mapping or {},
        }

    def register_mapping(
        self,
        *,
        company_id: int,
        source_type: str,
        mapping: Dict[str, Any],
    ) -> Dict[str, Any]:
        CompanySchemaAdapter.register(
            company_id=company_id,
            source_type=source_type,
            canonical_to_raw_mapping=mapping,
            db=self.db,
        )
        return {
            "company_id": company_id,
            "source_type": source_type,
            "mapping": mapping,
            "message": "Semantic mapping registered successfully.",
        }

    def preview_mapping(
        self,
        *,
        company_id: int,
        source_type: str,
        sample_rows: List[Dict[str, Any]],
        mapping_override: Dict[str, Any] | None = None,
        strict: bool = False,
    ) -> MappingPreviewResult:
        raw_df = self._to_dataframe(sample_rows)
        result = self.builder.build(
            company_id=company_id,
            raw_df=raw_df,
            source_type=source_type,
            mapping_override=mapping_override,
            strict=strict,
        )
        return MappingPreviewResult(
            source_type=source_type,
            mapped_rows=int(len(result.canonical_df)),
            preview_rows=self._df_preview(result.canonical_df, limit=20),
            applied_mapping=result.applied_mapping,
            validation=result.validation.as_dict(),
        )

    def auto_detect_mapping(
        self,
        *,
        company_id: int,
        source_type: str,
        sample_rows: List[Dict[str, Any]],
        connector_type: str | None = None,
        auto_register: bool = False,
    ) -> Dict[str, Any]:
        detection = self.detector.detect(
            sample_rows=sample_rows,
            connector_type=connector_type or source_type,
        )
        mapping = detection.get("auto_mapping") or {}
        if auto_register and mapping:
            self.register_mapping(
                company_id=company_id,
                source_type=source_type,
                mapping=mapping,
            )
        return {
            "company_id": company_id,
            "source_type": source_type,
            "connector_type": connector_type or source_type,
            **detection,
        }

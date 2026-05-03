from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.security import require_internal_api_key
from app.services.feature_store.semantic_mapping_service import SemanticMappingService
from app.services.ingestion.connector_ingestion_service import ConnectorIngestionService

router = APIRouter(prefix="/canonical", tags=["Canonical v2"])


class MappingPreviewRequest(BaseModel):
    source_type: str = Field(default="csv", min_length=2, max_length=40)
    sample_rows: List[Dict[str, Any]] = Field(default_factory=list, max_length=5000)
    mapping: Dict[str, Any] = Field(default_factory=dict)
    strict: bool = False


class MappingRegisterRequest(BaseModel):
    source_type: str = Field(default="csv", min_length=2, max_length=40)
    mapping: Dict[str, Any] = Field(default_factory=dict)


class MappingAutoDetectRequest(BaseModel):
    source_type: str = Field(default="csv", min_length=2, max_length=40)
    connector_type: str | None = Field(default=None, max_length=40)
    sample_rows: List[Dict[str, Any]] = Field(default_factory=list, max_length=5000)
    auto_register: bool = False


@router.get("/schema")
def canonical_schema(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    payload = SemanticMappingService(db).schema_payload()
    return {
        "company_id": current_user.company_id,
        **payload,
    }


@router.get("/mappings/{source_type}")
def get_mapping(
    source_type: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return SemanticMappingService(db).get_mapping(
        company_id=current_user.company_id,
        source_type=source_type,
    )


@router.post("/mappings/preview")
def preview_mapping(
    payload: MappingPreviewRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        result = SemanticMappingService(db).preview_mapping(
            company_id=current_user.company_id,
            source_type=payload.source_type,
            sample_rows=payload.sample_rows,
            mapping_override=payload.mapping or None,
            strict=payload.strict,
        )
        return {
            "company_id": current_user.company_id,
            "source_type": result.source_type,
            "mapped_rows": result.mapped_rows,
            "preview_rows": result.preview_rows,
            "applied_mapping": result.applied_mapping,
            "validation": result.validation,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/mappings/register")
def register_mapping(
    payload: MappingRegisterRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    if not payload.mapping:
        raise HTTPException(status_code=400, detail="Mapping payload cannot be empty.")
    return SemanticMappingService(db).register_mapping(
        company_id=current_user.company_id,
        source_type=payload.source_type,
        mapping=payload.mapping,
    )


@router.post("/mappings/auto-detect")
def auto_detect_mapping(
    payload: MappingAutoDetectRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    if not payload.sample_rows:
        raise HTTPException(status_code=400, detail="sample_rows cannot be empty.")
    try:
        return SemanticMappingService(db).auto_detect_mapping(
            company_id=current_user.company_id,
            source_type=payload.source_type,
            connector_type=payload.connector_type,
            sample_rows=payload.sample_rows,
            auto_register=payload.auto_register,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/connectors")
def supported_connectors(
    _db: Session = Depends(get_db),
    _current_user=Depends(get_current_user),
):
    return {
        "items": ConnectorIngestionService.supported_connectors(),
    }

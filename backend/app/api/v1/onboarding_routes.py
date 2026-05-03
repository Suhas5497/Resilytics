from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi import File, Form, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.services.ingestion.connector_error_contract import ConnectorOperationError
from app.services.ingestion.connector_intelligence_service import ConnectorIntelligenceService
from app.services.onboarding.upload_workflow_service import UploadWorkflowError, UploadWorkflowService
from app.services.onboarding.workspace_onboarding_service import WorkspaceOnboardingService

router = APIRouter(prefix="/onboarding", tags=["Onboarding"])
_ALLOWED_SUBSCRIPTION_PLANS = {"starter", "professional", "advanced", "enterprise"}


class OnboardingUpdatePayload(BaseModel):
    industry: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)
    subscription_plan: str | None = Field(default=None, max_length=40)


class OnboardingConnectorPayload(BaseModel):
    connector_type: str = Field(min_length=2, max_length=40)
    display_name: str | None = Field(default=None, max_length=120)
    source_name: str | None = Field(default=None, max_length=120)
    config: dict[str, object] = Field(default_factory=dict)
    refresh_warehouse: bool = True


@router.get("/status")
def onboarding_status(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        return WorkspaceOnboardingService(db).status(company_id=current_user.company_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/complete")
def complete_onboarding(
    payload: OnboardingUpdatePayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    from app.models.company import Company

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    if payload.industry is not None:
        company.industry = payload.industry.strip() or None
    if payload.country is not None:
        company.country = payload.country.strip() or None
    if payload.subscription_plan is not None:
        normalized_plan = payload.subscription_plan.strip().lower() or "starter"
        if normalized_plan not in _ALLOWED_SUBSCRIPTION_PLANS:
            allowed = ", ".join(sorted(_ALLOWED_SUBSCRIPTION_PLANS))
            raise HTTPException(status_code=400, detail=f"subscription_plan must be one of: {allowed}.")
        company.subscription_plan = normalized_plan

    db.commit()

    return onboarding_status(db=db, current_user=current_user)


@router.post("/sample-dataset")
def load_sample_dataset(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        return WorkspaceOnboardingService(db).load_sample_dataset(
            company_id=current_user.company_id,
            user_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/connector-auto-onboard")
def connector_auto_onboard(
    payload: OnboardingConnectorPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        return ConnectorIntelligenceService(db).auto_onboard(
            company_id=current_user.company_id,
            connector_type=payload.connector_type,
            config=payload.config,
            display_name=payload.display_name,
            source_name=payload.source_name,
            refresh_warehouse=payload.refresh_warehouse,
        )
    except ConnectorOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/connector-status")
def connector_onboarding_status(
    connector_id: int | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        return ConnectorIntelligenceService(db).connector_onboarding_status(
            company_id=current_user.company_id,
            connector_id=connector_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/connector-retry/{connector_id}")
def connector_retry(
    connector_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        return ConnectorIntelligenceService(db).retry_onboard(
            company_id=current_user.company_id,
            connector_id=connector_id,
        )
    except ConnectorOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/upload-preview")
async def upload_preview(
    file: UploadFile = File(...),
    mapping_override_json: str | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    raw_bytes = await file.read()
    await file.close()
    service = UploadWorkflowService(db)
    try:
        mapping_override = service.parse_mapping_override(mapping_override_json)
        return service.preview_upload(
            company_id=current_user.company_id,
            filename=(file.filename or "upload.csv").strip(),
            raw_bytes=raw_bytes,
            mapping_override=mapping_override,
        )
    except UploadWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/upload-validate")
async def upload_validate(
    file: UploadFile = File(...),
    mapping_override_json: str | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    raw_bytes = await file.read()
    await file.close()
    service = UploadWorkflowService(db)
    try:
        mapping_override = service.parse_mapping_override(mapping_override_json)
        return service.validate_upload(
            company_id=current_user.company_id,
            filename=(file.filename or "upload.csv").strip(),
            raw_bytes=raw_bytes,
            mapping_override=mapping_override,
        )
    except UploadWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/upload-run")
async def upload_run(
    file: UploadFile = File(...),
    mapping_override_json: str | None = Form(default=None),
    dataset_mode: str = Form(default="replace"),
    refresh_warehouse: bool = Form(default=True),
    analyze: bool = Form(default=True),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    raw_bytes = await file.read()
    await file.close()
    service = UploadWorkflowService(db)
    try:
        mapping_override = service.parse_mapping_override(mapping_override_json)
        return service.execute_upload(
            company_id=current_user.company_id,
            user_id=current_user.id,
            filename=(file.filename or "upload.csv").strip(),
            raw_bytes=raw_bytes,
            mapping_override=mapping_override,
            dataset_mode=dataset_mode,
            refresh_warehouse=refresh_warehouse,
            analyze=analyze,
        )
    except UploadWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

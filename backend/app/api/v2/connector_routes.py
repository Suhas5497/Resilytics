from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.security import require_internal_api_key
from app.services.ingestion.connector_error_contract import ConnectorOperationError
from app.services.ingestion.connector_intelligence_service import ConnectorIntelligenceService

router = APIRouter(prefix="/connectors", tags=["Connector Intelligence v2"])


class ConnectorRegisterRequest(BaseModel):
    connector_type: str = Field(min_length=2, max_length=40)
    display_name: str = Field(min_length=2, max_length=120)
    config: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ConnectorAutoOnboardRequest(BaseModel):
    connector_type: str = Field(min_length=2, max_length=40)
    display_name: str | None = Field(default=None, max_length=120)
    source_name: str | None = Field(default=None, max_length=120)
    config: Dict[str, Any] = Field(default_factory=dict)
    refresh_warehouse: bool = True


class ConnectorOAuthCompleteRequest(BaseModel):
    config: Dict[str, Any] = Field(default_factory=dict)
    oauth_profile: Dict[str, Any] = Field(default_factory=dict)


class ConnectorOAuthStartRequest(BaseModel):
    connector_id: int | None = Field(default=None, ge=1)
    display_name: str | None = Field(default=None, max_length=120)
    source_name: str | None = Field(default=None, max_length=120)
    frontend_return_path: str = Field(default="/dashboard/onboarding", min_length=1, max_length=240)
    config: Dict[str, Any] = Field(default_factory=dict)


class SalesforceOAuthStartRequest(ConnectorOAuthStartRequest):
    login_base_url: str | None = Field(default=None, max_length=240)


@router.get("/catalog")
def connector_catalog(current_user=Depends(get_current_user)):
    return {
        "company_id": current_user.company_id,
        **ConnectorIntelligenceService.connector_catalog(),
    }


@router.get("")
def list_connectors(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return ConnectorIntelligenceService(db).connectors(company_id=current_user.company_id)


@router.get("/{connector_id}/status")
def connector_status(
    connector_id: int,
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


@router.get("/{connector_id}/sync-history")
def connector_sync_history(
    connector_id: int,
    limit: int = 8,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        return ConnectorIntelligenceService(db).connector_sync_history(
            company_id=current_user.company_id,
            connector_id=connector_id,
            limit=max(1, min(limit, 20)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/register")
def register_connector(
    payload: ConnectorRegisterRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    try:
        return ConnectorIntelligenceService(db).register_connector(
            company_id=current_user.company_id,
            connector_type=payload.connector_type,
            display_name=payload.display_name,
            config=payload.config,
            metadata=payload.metadata,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/auto-onboard")
def auto_onboard_connector(
    payload: ConnectorAutoOnboardRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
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


@router.post("/{connector_id}/test")
def test_connector(
    connector_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    try:
        return ConnectorIntelligenceService(db).test_connector(
            company_id=current_user.company_id,
            connector_id=connector_id,
        )
    except ConnectorOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{connector_id}/oauth-complete")
def complete_connector_oauth(
    connector_id: int,
    payload: ConnectorOAuthCompleteRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        return ConnectorIntelligenceService(db).complete_oauth_connection(
            company_id=current_user.company_id,
            connector_id=connector_id,
            config=payload.config,
            oauth_profile=payload.oauth_profile,
        )
    except ConnectorOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/oauth/salesforce/start")
def start_salesforce_oauth(
    payload: SalesforceOAuthStartRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        return ConnectorIntelligenceService(db).start_salesforce_oauth(
            company_id=current_user.company_id,
            connector_id=payload.connector_id,
            display_name=payload.display_name,
            source_name=payload.source_name,
            callback_url=str(request.url_for("salesforce_oauth_callback")),
            frontend_origin=request.headers.get("origin"),
            frontend_return_path=payload.frontend_return_path,
            login_base_url=payload.login_base_url,
            config=payload.config,
        )
    except ConnectorOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/oauth/hubspot/start")
def start_hubspot_oauth(
    payload: ConnectorOAuthStartRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        return ConnectorIntelligenceService(db).start_hubspot_oauth(
            company_id=current_user.company_id,
            connector_id=payload.connector_id,
            display_name=payload.display_name,
            source_name=payload.source_name,
            callback_url=str(request.url_for("hubspot_oauth_callback")),
            frontend_origin=request.headers.get("origin"),
            frontend_return_path=payload.frontend_return_path,
            config=payload.config,
        )
    except ConnectorOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/oauth/quickbooks/start")
def start_quickbooks_oauth(
    payload: ConnectorOAuthStartRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        return ConnectorIntelligenceService(db).start_quickbooks_oauth(
            company_id=current_user.company_id,
            connector_id=payload.connector_id,
            display_name=payload.display_name,
            source_name=payload.source_name,
            callback_url=str(request.url_for("quickbooks_oauth_callback")),
            frontend_origin=request.headers.get("origin"),
            frontend_return_path=payload.frontend_return_path,
            config=payload.config,
        )
    except ConnectorOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/oauth/salesforce/callback", include_in_schema=False)
def salesforce_oauth_callback(
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    redirect_url = ConnectorIntelligenceService(db).complete_salesforce_oauth_callback(
        state=state,
        code=code,
        error=error,
        error_description=error_description,
    )
    return RedirectResponse(url=redirect_url, status_code=303)


@router.get("/oauth/hubspot/callback", include_in_schema=False)
def hubspot_oauth_callback(
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    redirect_url = ConnectorIntelligenceService(db).complete_hubspot_oauth_callback(
        state=state,
        code=code,
        error=error,
        error_description=error_description,
    )
    return RedirectResponse(url=redirect_url, status_code=303)


@router.get("/oauth/quickbooks/callback", include_in_schema=False)
def quickbooks_oauth_callback(
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    realm_id: str | None = Query(default=None, alias="realmId"),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    redirect_url = ConnectorIntelligenceService(db).complete_quickbooks_oauth_callback(
        state=state,
        code=code,
        realm_id=realm_id,
        error=error,
        error_description=error_description,
    )
    return RedirectResponse(url=redirect_url, status_code=303)

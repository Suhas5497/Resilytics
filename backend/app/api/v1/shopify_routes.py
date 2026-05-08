from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from requests import RequestException
from sqlalchemy.orm import Session

from pathlib import Path

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.security import require_internal_api_key
from app.models.company import Company
from app.services.async_job_service import AsyncJobService
from app.services.platform.secret_manager import SecretManager
from app.services.shopify_data_loader import ShopifyDataLoader
from app.services.shopify_apps_marketplace_service import ShopifyAppsMarketplaceService
from app.services.shopify_intelligence_engine import ShopifyIntelligenceEngine

router = APIRouter(
    prefix="/shopify",
    tags=["Shopify"]
)


class ShopifyConnectionPayload(BaseModel):
    store_url: str
    access_token: str


@router.post("/connect")
def connect_shopify(
    payload: ShopifyConnectionPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    company.shopify_store_url = payload.store_url.strip()
    try:
        company.shopify_credentials_encrypted = SecretManager.from_env().encrypt_json(
            {"access_token": payload.access_token.strip()}
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    db.commit()

    return {
        "status": "Shopify credentials saved",
        "company_id": current_user.company_id,
        "store_url": company.shopify_store_url,
    }


@router.post("/sync")
def sync_shopify(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):

    company = db.query(Company).filter(Company.id == current_user.company_id).first()

    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    if not company.shopify_store_url or not company.shopify_credentials_encrypted:
        raise HTTPException(
            status_code=400,
            detail="Shopify credentials missing. First call POST /api/v1/shopify/connect.",
        )

    try:
        loader = ShopifyDataLoader.from_encrypted_credentials(
            store_url=company.shopify_store_url,
            encrypted_credentials=company.shopify_credentials_encrypted,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    try:
        loader.store_orders(current_user.company_id, db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Shopify API request failed: {exc}")

    return {"status": "Shopify data synced successfully"}


@router.get("/intelligence")
def shopify_intelligence(
    year: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    engine = ShopifyIntelligenceEngine(db)
    return engine.shopify_revenue_intelligence(company_id=current_user.company_id, year=year)


@router.post("/apps/ingest-marketplace")
def ingest_shopify_marketplace(
    dataset: str = "shopify_apps",
    include_reviews: bool = False,
    reviews_chunk_size: int = 50000,
    max_review_rows: int | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    candidate_dirs = [
        Path(f"/code/app/data/{dataset}"),
        Path(__file__).resolve().parents[2] / "data" / dataset,
    ]
    dataset_dir = next((p for p in candidate_dirs if p.exists() and p.is_dir()), None)
    if dataset_dir is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Dataset folder '{dataset}' not found. "
                f"Expected at /code/app/data/{dataset} or backend/app/data/{dataset}"
            ),
        )

    service = ShopifyAppsMarketplaceService(db)
    if reviews_chunk_size < 1000 or reviews_chunk_size > 200000:
        raise HTTPException(
            status_code=400,
            detail="reviews_chunk_size must be between 1000 and 200000.",
        )
    if max_review_rows is not None and (max_review_rows < 1 or max_review_rows > 5000000):
        raise HTTPException(
            status_code=400,
            detail="max_review_rows must be between 1 and 5000000 when provided.",
        )
    return service.ingest_dataset(
        company_id=current_user.company_id,
        dataset_dir=str(dataset_dir),
        include_reviews=include_reviews,
        reviews_chunk_size=reviews_chunk_size,
        max_review_rows=max_review_rows,
    )


@router.post("/apps/jobs/ingest-marketplace")
def ingest_shopify_marketplace_async(
    dataset: str = "shopify_apps",
    include_reviews: bool = False,
    reviews_chunk_size: int = 50000,
    max_review_rows: int | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
    _auth: None = Depends(require_internal_api_key),
):
    if reviews_chunk_size < 1000 or reviews_chunk_size > 200000:
        raise HTTPException(
            status_code=400,
            detail="reviews_chunk_size must be between 1000 and 200000.",
        )
    if max_review_rows is not None and (max_review_rows < 1 or max_review_rows > 5000000):
        raise HTTPException(
            status_code=400,
            detail="max_review_rows must be between 1 and 5000000 when provided.",
        )
    service = AsyncJobService(db)
    return service.submit_shopify_marketplace_ingestion(
        company_id=current_user.company_id,
        dataset=dataset,
        include_reviews=include_reviews,
        reviews_chunk_size=reviews_chunk_size,
        max_review_rows=max_review_rows,
    )


@router.get("/apps/jobs/{job_id}")
def get_shopify_job(
    job_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = AsyncJobService(db)
    result = service.get_job(company_id=current_user.company_id, job_id=job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return result


@router.get("/apps/overview")
def shopify_marketplace_overview(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = ShopifyAppsMarketplaceService(db)
    return service.marketplace_overview(company_id=current_user.company_id)

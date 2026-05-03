from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd
from sqlalchemy.orm import Session

from app.models.shopify_app import ShopifyApp
from app.models.shopify_app_category import ShopifyAppCategory
from app.models.shopify_app_key_benefit import ShopifyAppKeyBenefit
from app.models.shopify_app_pricing_feature import ShopifyAppPricingFeature
from app.models.shopify_app_pricing_plan import ShopifyAppPricingPlan
from app.models.shopify_app_review import ShopifyAppReview
from app.models.shopify_category import ShopifyCategory
from app.services.ingestion_tracking_service import (
    IngestionIssueInput,
    IngestionTrackingService,
)


EXPECTED_FILES: Dict[str, Sequence[str]] = {
    "apps.csv": [
        "id",
        "url",
        "title",
        "developer",
        "developer_link",
        "icon",
        "rating",
        "reviews_count",
        "description_raw",
        "description",
        "tagline",
        "pricing_hint",
        "lastmod",
    ],
    "categories.csv": ["id", "title"],
    "apps_categories.csv": ["app_id", "category_id"],
    "key_benefits.csv": ["app_id", "title", "description"],
    "pricing_plans.csv": ["id", "app_id", "title", "price"],
    "pricing_plan_features.csv": ["pricing_plan_id", "app_id", "feature"],
    "reviews.csv": [
        "app_id",
        "author",
        "rating",
        "posted_at",
        "body",
        "helpful_count",
        "developer_reply",
        "developer_reply_posted_at",
    ],
}


def _chunked(values: List[str], chunk_size: int = 4000) -> Iterable[List[str]]:
    for idx in range(0, len(values), chunk_size):
        yield values[idx : idx + chunk_size]


def _to_string(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "nan", "null"}:
        return None
    return text


def _to_float(value, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and math.isnan(value):
            return default
        return float(value)
    text = _to_string(value)
    if text is None:
        return default
    match = re.search(r"-?\d+(?:\.\d+)?", text.replace(",", ""))
    if not match:
        return default
    try:
        return float(match.group(0))
    except ValueError:
        return default


def _to_int(value, default: int = 0) -> int:
    return int(round(_to_float(value, float(default))))


def _to_datetime(value) -> Optional[datetime]:
    text = _to_string(value)
    if text is None:
        return None
    dt = pd.to_datetime(text, errors="coerce", utc=True)
    if pd.isna(dt):
        return None
    return dt.to_pydatetime()


def _hash_key(*parts: object) -> str:
    normalized = "|".join("" if p is None else str(p).strip() for p in parts)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass
class _UpsertResult:
    inserted: int = 0
    updated: int = 0
    skipped: int = 0

    def as_dict(self) -> Dict[str, int]:
        return {
            "inserted": self.inserted,
            "updated": self.updated,
            "skipped": self.skipped,
        }


class ShopifyAppsMarketplaceService:
    def __init__(self, db: Session):
        self.db = db
        self.tracking = IngestionTrackingService(db)

    def _load_dataset(
        self,
        dataset_dir: str,
    ) -> Tuple[Dict[str, pd.DataFrame], Dict[str, Path], List[IngestionIssueInput]]:
        base = Path(dataset_dir)
        if not base.exists() or not base.is_dir():
            raise ValueError(f"Dataset directory not found: {dataset_dir}")

        issues: List[IngestionIssueInput] = []
        frames: Dict[str, pd.DataFrame] = {}
        file_paths: Dict[str, Path] = {}

        for filename, required_columns in EXPECTED_FILES.items():
            path = base / filename
            if not path.exists():
                issues.append(
                    IngestionIssueInput(
                        issue_type="missing_file",
                        severity="error",
                        message=f"Required file missing: {filename}",
                        field_name=filename,
                    )
                )
                continue

            file_paths[filename] = path

            try:
                # reviews.csv can be millions of rows, so validate headers only and stream later.
                if filename == "reviews.csv":
                    header_df = pd.read_csv(path, nrows=0, low_memory=False)
                    missing = [col for col in required_columns if col not in header_df.columns]
                    for col in missing:
                        issues.append(
                            IngestionIssueInput(
                                issue_type="missing_column",
                                severity="error",
                                message=f"Missing required column '{col}' in {filename}",
                                field_name=col,
                            )
                        )
                    continue

                df = pd.read_csv(path, low_memory=False)
                frames[filename] = df

                missing = [col for col in required_columns if col not in df.columns]
                for col in missing:
                    issues.append(
                        IngestionIssueInput(
                            issue_type="missing_column",
                            severity="error",
                            message=f"Missing required column '{col}' in {filename}",
                            field_name=col,
                        )
                    )
                if not missing and df.empty:
                    issues.append(
                        IngestionIssueInput(
                            issue_type="empty_file",
                            severity="warning",
                            message=f"File contains no rows: {filename}",
                            field_name=filename,
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                issues.append(
                    IngestionIssueInput(
                        issue_type="file_parse_error",
                        severity="error",
                        message=f"Failed to read {filename}: {exc}",
                        field_name=filename,
                    )
                )

        return frames, file_paths, issues

    def _upsert_apps(self, company_id: int, apps_df: pd.DataFrame) -> _UpsertResult:
        result = _UpsertResult()
        if apps_df.empty:
            return result

        ids = [_to_string(v) for v in apps_df["id"].tolist()]
        ids = [v for v in ids if v is not None]
        unique_ids = sorted(set(ids))
        if not unique_ids:
            return result

        existing_map: Dict[str, int] = {}
        for chunk in _chunked(unique_ids):
            rows = (
                self.db.query(ShopifyApp.external_app_id, ShopifyApp.id)
                .filter(
                    ShopifyApp.company_id == company_id,
                    ShopifyApp.external_app_id.in_(chunk),
                )
                .all()
            )
            existing_map.update({r.external_app_id: int(r.id) for r in rows})

        latest_by_external: Dict[str, Dict] = {}
        valid_rows = 0
        for row in apps_df.itertuples(index=False):
            external_id = _to_string(getattr(row, "id", None))
            if external_id is None:
                result.skipped += 1
                continue
            valid_rows += 1

            payload = {
                "company_id": company_id,
                "external_app_id": external_id,
                "url": _to_string(getattr(row, "url", None)),
                "title": _to_string(getattr(row, "title", None)) or "Unknown App",
                "developer": _to_string(getattr(row, "developer", None)),
                "developer_link": _to_string(getattr(row, "developer_link", None)),
                "icon": _to_string(getattr(row, "icon", None)),
                "rating": _to_float(getattr(row, "rating", None), default=0.0),
                "reviews_count": _to_int(getattr(row, "reviews_count", None), default=0),
                "description_raw": _to_string(getattr(row, "description_raw", None)),
                "description": _to_string(getattr(row, "description", None)),
                "tagline": _to_string(getattr(row, "tagline", None)),
                "pricing_hint": _to_string(getattr(row, "pricing_hint", None)),
                "lastmod": _to_datetime(getattr(row, "lastmod", None)),
            }
            latest_by_external[external_id] = payload

        result.skipped += max(0, valid_rows - len(latest_by_external))

        inserts = []
        updates = []
        for external_id, payload in latest_by_external.items():
            existing_id = existing_map.get(external_id)
            if existing_id is None:
                inserts.append(payload)
            else:
                payload["id"] = existing_id
                updates.append(payload)

        if inserts:
            self.db.bulk_insert_mappings(ShopifyApp, inserts)
            result.inserted = len(inserts)
        if updates:
            self.db.bulk_update_mappings(ShopifyApp, updates)
            result.updated = len(updates)
        self.db.commit()
        return result

    def _upsert_categories(self, company_id: int, categories_df: pd.DataFrame) -> _UpsertResult:
        result = _UpsertResult()
        if categories_df.empty:
            return result

        ids = [_to_string(v) for v in categories_df["id"].tolist()]
        ids = [v for v in ids if v is not None]
        unique_ids = sorted(set(ids))
        if not unique_ids:
            return result

        existing_map: Dict[str, int] = {}
        for chunk in _chunked(unique_ids):
            rows = (
                self.db.query(ShopifyCategory.external_category_id, ShopifyCategory.id)
                .filter(
                    ShopifyCategory.company_id == company_id,
                    ShopifyCategory.external_category_id.in_(chunk),
                )
                .all()
            )
            existing_map.update({r.external_category_id: int(r.id) for r in rows})

        latest_by_external: Dict[str, Dict] = {}
        valid_rows = 0
        for row in categories_df.itertuples(index=False):
            external_id = _to_string(getattr(row, "id", None))
            title = _to_string(getattr(row, "title", None))
            if external_id is None or title is None:
                result.skipped += 1
                continue
            valid_rows += 1
            latest_by_external[external_id] = {
                "company_id": company_id,
                "external_category_id": external_id,
                "title": title,
            }

        result.skipped += max(0, valid_rows - len(latest_by_external))

        inserts = []
        updates = []
        for external_id, payload in latest_by_external.items():
            existing_id = existing_map.get(external_id)
            if existing_id is None:
                inserts.append(payload)
            else:
                payload["id"] = existing_id
                updates.append(payload)

        if inserts:
            self.db.bulk_insert_mappings(ShopifyCategory, inserts)
            result.inserted = len(inserts)
        if updates:
            self.db.bulk_update_mappings(ShopifyCategory, updates)
            result.updated = len(updates)
        self.db.commit()
        return result

    def _load_app_map(self, company_id: int) -> Dict[str, int]:
        rows = (
            self.db.query(ShopifyApp.external_app_id, ShopifyApp.id)
            .filter(ShopifyApp.company_id == company_id)
            .all()
        )
        return {r.external_app_id: int(r.id) for r in rows}

    def _load_category_map(self, company_id: int) -> Dict[str, int]:
        rows = (
            self.db.query(ShopifyCategory.external_category_id, ShopifyCategory.id)
            .filter(ShopifyCategory.company_id == company_id)
            .all()
        )
        return {r.external_category_id: int(r.id) for r in rows}

    def _upsert_app_categories(
        self,
        company_id: int,
        link_df: pd.DataFrame,
        app_map: Dict[str, int],
        category_map: Dict[str, int],
    ) -> _UpsertResult:
        result = _UpsertResult()
        if link_df.empty:
            return result

        pairs = set()
        for row in link_df.itertuples(index=False):
            app_ext = _to_string(getattr(row, "app_id", None))
            category_ext = _to_string(getattr(row, "category_id", None))
            app_id = app_map.get(app_ext or "")
            category_id = category_map.get(category_ext or "")
            if app_id is None or category_id is None:
                result.skipped += 1
                continue
            pairs.add((app_id, category_id))

        if not pairs:
            return result

        app_ids = sorted({p[0] for p in pairs})
        category_ids = sorted({p[1] for p in pairs})
        existing_rows = (
            self.db.query(ShopifyAppCategory.app_id, ShopifyAppCategory.category_id)
            .filter(
                ShopifyAppCategory.company_id == company_id,
                ShopifyAppCategory.app_id.in_(app_ids),
                ShopifyAppCategory.category_id.in_(category_ids),
            )
            .all()
        )
        existing = {(int(r.app_id), int(r.category_id)) for r in existing_rows}

        inserts = [
            {
                "company_id": company_id,
                "app_id": app_id,
                "category_id": category_id,
            }
            for (app_id, category_id) in pairs
            if (app_id, category_id) not in existing
        ]
        if inserts:
            self.db.bulk_insert_mappings(ShopifyAppCategory, inserts)
            self.db.commit()
            result.inserted = len(inserts)
        return result

    def _upsert_key_benefits(
        self,
        company_id: int,
        benefits_df: pd.DataFrame,
        app_map: Dict[str, int],
    ) -> _UpsertResult:
        result = _UpsertResult()
        if benefits_df.empty:
            return result

        candidate_by_hash: Dict[str, Dict] = {}
        valid_rows = 0
        for row in benefits_df.itertuples(index=False):
            app_ext = _to_string(getattr(row, "app_id", None))
            app_id = app_map.get(app_ext or "")
            description = _to_string(getattr(row, "description", None))
            if app_id is None or description is None:
                result.skipped += 1
                continue
            valid_rows += 1
            title = _to_string(getattr(row, "title", None))
            benefit_hash = _hash_key(company_id, app_id, title, description)
            candidate_by_hash[benefit_hash] = {
                "company_id": company_id,
                "app_id": app_id,
                "title": title,
                "description": description,
                "benefit_hash": benefit_hash,
            }

        result.skipped += max(0, valid_rows - len(candidate_by_hash))

        hashes = sorted(candidate_by_hash.keys())
        existing_hashes = set()
        for chunk in _chunked(hashes):
            rows = (
                self.db.query(ShopifyAppKeyBenefit.benefit_hash)
                .filter(
                    ShopifyAppKeyBenefit.company_id == company_id,
                    ShopifyAppKeyBenefit.benefit_hash.in_(chunk),
                )
                .all()
            )
            existing_hashes.update(r.benefit_hash for r in rows)

        inserts = [row for benefit_hash, row in candidate_by_hash.items() if benefit_hash not in existing_hashes]
        result.skipped += len(candidate_by_hash) - len(inserts)
        if inserts:
            self.db.bulk_insert_mappings(ShopifyAppKeyBenefit, inserts)
            self.db.commit()
            result.inserted = len(inserts)
        return result

    def _upsert_pricing_plans(
        self,
        company_id: int,
        plans_df: pd.DataFrame,
        app_map: Dict[str, int],
    ) -> _UpsertResult:
        result = _UpsertResult()
        if plans_df.empty:
            return result

        external_ids = []
        for row in plans_df.itertuples(index=False):
            external_id = _to_string(getattr(row, "id", None))
            if external_id:
                external_ids.append(external_id)
        external_ids = sorted(set(external_ids))

        existing_map: Dict[str, int] = {}
        for chunk in _chunked(external_ids):
            rows = (
                self.db.query(ShopifyAppPricingPlan.external_plan_id, ShopifyAppPricingPlan.id)
                .filter(
                    ShopifyAppPricingPlan.company_id == company_id,
                    ShopifyAppPricingPlan.external_plan_id.in_(chunk),
                )
                .all()
            )
            existing_map.update({r.external_plan_id: int(r.id) for r in rows})

        latest_by_external: Dict[str, Dict] = {}
        valid_rows = 0
        for row in plans_df.itertuples(index=False):
            app_ext = _to_string(getattr(row, "app_id", None))
            app_id = app_map.get(app_ext or "")
            if app_id is None:
                result.skipped += 1
                continue
            valid_rows += 1

            external_plan_id = _to_string(getattr(row, "id", None))
            title = _to_string(getattr(row, "title", None))
            price_raw = _to_string(getattr(row, "price", None))
            if external_plan_id is None:
                external_plan_id = _hash_key(company_id, app_id, title, price_raw)

            latest_by_external[external_plan_id] = {
                "company_id": company_id,
                "app_id": app_id,
                "external_plan_id": external_plan_id,
                "title": title,
                "price_amount": _to_float(price_raw, 0.0),
                "price_raw": price_raw,
            }

        result.skipped += max(0, valid_rows - len(latest_by_external))

        inserts = []
        updates = []
        for external_plan_id, payload in latest_by_external.items():
            existing_id = existing_map.get(external_plan_id)
            if existing_id is None:
                inserts.append(payload)
            else:
                payload["id"] = existing_id
                updates.append(payload)

        if inserts:
            self.db.bulk_insert_mappings(ShopifyAppPricingPlan, inserts)
            result.inserted = len(inserts)
        if updates:
            self.db.bulk_update_mappings(ShopifyAppPricingPlan, updates)
            result.updated = len(updates)
        self.db.commit()
        return result

    def _load_plan_map(self, company_id: int) -> Dict[str, int]:
        rows = (
            self.db.query(ShopifyAppPricingPlan.external_plan_id, ShopifyAppPricingPlan.id)
            .filter(ShopifyAppPricingPlan.company_id == company_id)
            .all()
        )
        return {r.external_plan_id: int(r.id) for r in rows}

    def _upsert_pricing_features(
        self,
        company_id: int,
        features_df: pd.DataFrame,
        app_map: Dict[str, int],
        plan_map: Dict[str, int],
    ) -> _UpsertResult:
        result = _UpsertResult()
        if features_df.empty:
            return result

        candidate_by_hash: Dict[str, Dict] = {}
        valid_rows = 0
        for row in features_df.itertuples(index=False):
            app_ext = _to_string(getattr(row, "app_id", None))
            app_id = app_map.get(app_ext or "")
            plan_ext = _to_string(getattr(row, "pricing_plan_id", None))
            plan_id = plan_map.get(plan_ext or "")
            feature = _to_string(getattr(row, "feature", None))
            if app_id is None or plan_id is None or feature is None:
                result.skipped += 1
                continue
            valid_rows += 1
            feature_hash = _hash_key(company_id, app_id, plan_id, feature)
            candidate_by_hash[feature_hash] = {
                "company_id": company_id,
                "app_id": app_id,
                "pricing_plan_id": plan_id,
                "feature": feature,
                "feature_hash": feature_hash,
            }

        result.skipped += max(0, valid_rows - len(candidate_by_hash))

        hashes = sorted(candidate_by_hash.keys())
        existing_hashes = set()
        for chunk in _chunked(hashes):
            rows = (
                self.db.query(ShopifyAppPricingFeature.feature_hash)
                .filter(
                    ShopifyAppPricingFeature.company_id == company_id,
                    ShopifyAppPricingFeature.feature_hash.in_(chunk),
                )
                .all()
            )
            existing_hashes.update(r.feature_hash for r in rows)

        inserts = [row for feature_hash, row in candidate_by_hash.items() if feature_hash not in existing_hashes]
        result.skipped += len(candidate_by_hash) - len(inserts)
        if inserts:
            self.db.bulk_insert_mappings(ShopifyAppPricingFeature, inserts)
            self.db.commit()
            result.inserted = len(inserts)
        return result

    def _upsert_reviews(
        self,
        company_id: int,
        reviews_df: pd.DataFrame,
        app_map: Dict[str, int],
    ) -> _UpsertResult:
        result = _UpsertResult()
        if reviews_df.empty:
            return result

        latest_by_hash: Dict[str, Dict] = {}
        valid_rows = 0
        for row in reviews_df.itertuples(index=False):
            app_ext = _to_string(getattr(row, "app_id", None))
            app_id = app_map.get(app_ext or "")
            if app_id is None:
                result.skipped += 1
                continue
            valid_rows += 1

            author = _to_string(getattr(row, "author", None))
            posted_at = _to_datetime(getattr(row, "posted_at", None))
            body = _to_string(getattr(row, "body", None))
            review_hash = _hash_key(company_id, app_id, author, posted_at, body)
            latest_by_hash[review_hash] = {
                "company_id": company_id,
                "app_id": app_id,
                "author": author,
                "rating": _to_float(getattr(row, "rating", None), 0.0),
                "posted_at": posted_at,
                "body": body,
                "helpful_count": _to_int(getattr(row, "helpful_count", None), 0),
                "developer_reply": _to_string(getattr(row, "developer_reply", None)),
                "developer_reply_posted_at": _to_datetime(
                    getattr(row, "developer_reply_posted_at", None)
                ),
                "review_hash": review_hash,
            }

        result.skipped += max(0, valid_rows - len(latest_by_hash))

        hashes = sorted(latest_by_hash.keys())
        existing_map: Dict[str, int] = {}
        for chunk in _chunked(hashes):
            rows = (
                self.db.query(ShopifyAppReview.review_hash, ShopifyAppReview.id)
                .filter(
                    ShopifyAppReview.company_id == company_id,
                    ShopifyAppReview.review_hash.in_(chunk),
                )
                .all()
            )
            existing_map.update({r.review_hash: int(r.id) for r in rows})

        inserts = []
        updates = []
        for review_hash, row in latest_by_hash.items():
            existing_id = existing_map.get(review_hash)
            if existing_id is None:
                inserts.append(row)
            else:
                payload = dict(row)
                payload["id"] = existing_id
                updates.append(payload)

        if inserts:
            self.db.bulk_insert_mappings(ShopifyAppReview, inserts)
            result.inserted = len(inserts)
        if updates:
            self.db.bulk_update_mappings(ShopifyAppReview, updates)
            result.updated = len(updates)
        self.db.commit()
        return result

    def _upsert_reviews_from_csv(
        self,
        company_id: int,
        reviews_path: Path,
        app_map: Dict[str, int],
        chunk_size: int = 50000,
        max_rows: Optional[int] = None,
    ) -> Tuple[_UpsertResult, int]:
        result = _UpsertResult()
        rows_input = 0
        if not reviews_path.exists():
            return result, rows_input

        for chunk in pd.read_csv(reviews_path, chunksize=chunk_size, low_memory=False):
            if max_rows is not None:
                remaining = max_rows - rows_input
                if remaining <= 0:
                    break
                if len(chunk.index) > remaining:
                    chunk = chunk.head(remaining)
            rows_input += len(chunk.index)
            chunk_result = self._upsert_reviews(company_id, chunk, app_map)
            result.inserted += chunk_result.inserted
            result.updated += chunk_result.updated
            result.skipped += chunk_result.skipped
        return result, rows_input

    def ingest_dataset(
        self,
        company_id: int,
        dataset_dir: str,
        include_reviews: bool = False,
        reviews_chunk_size: int = 50000,
        max_review_rows: Optional[int] = None,
    ) -> Dict:
        run = self.tracking.start_run(
            company_id=company_id,
            run_kind="shopify_marketplace",
            source_type="shopify_apps",
            source_name=dataset_dir,
        )

        try:
            frames, file_paths, issues = self._load_dataset(dataset_dir)
            if issues:
                self.tracking.add_issues(run, issues)
                if any(i.severity == "error" for i in issues):
                    self.tracking.finalize_run(
                        run,
                        status="failed",
                        error_message="Dataset validation failed. Check fact_ingestion_issue.",
                    )
                    return {
                        "status": "failed",
                        "ingestion_run_id": run.id,
                        "message": "Dataset validation failed",
                        "issues": [issue.__dict__ for issue in issues],
                    }

            apps_result = self._upsert_apps(company_id, frames["apps.csv"])
            categories_result = self._upsert_categories(company_id, frames["categories.csv"])
            app_map = self._load_app_map(company_id)
            category_map = self._load_category_map(company_id)

            links_result = self._upsert_app_categories(
                company_id,
                frames["apps_categories.csv"],
                app_map,
                category_map,
            )
            benefits_result = self._upsert_key_benefits(
                company_id,
                frames["key_benefits.csv"],
                app_map,
            )
            plans_result = self._upsert_pricing_plans(
                company_id,
                frames["pricing_plans.csv"],
                app_map,
            )
            plan_map = self._load_plan_map(company_id)
            features_result = self._upsert_pricing_features(
                company_id,
                frames["pricing_plan_features.csv"],
                app_map,
                plan_map,
            )
            reviews_input_rows = 0
            reviews_result = _UpsertResult()
            if include_reviews:
                reviews_result, reviews_input_rows = self._upsert_reviews_from_csv(
                    company_id,
                    file_paths["reviews.csv"],
                    app_map,
                    chunk_size=reviews_chunk_size,
                    max_rows=max_review_rows,
                )

            rows_input = sum(len(df.index) for df in frames.values()) + reviews_input_rows
            rows_inserted = sum(
                r.inserted
                for r in [
                    apps_result,
                    categories_result,
                    links_result,
                    benefits_result,
                    plans_result,
                    features_result,
                    reviews_result,
                ]
            )
            rows_updated = sum(
                r.updated
                for r in [
                    apps_result,
                    categories_result,
                    reviews_result,
                    plans_result,
                ]
            )
            rows_skipped = sum(
                r.skipped
                for r in [
                    apps_result,
                    categories_result,
                    links_result,
                    benefits_result,
                    plans_result,
                    features_result,
                    reviews_result,
                ]
            )

            summary = {
                "apps": apps_result.as_dict(),
                "categories": categories_result.as_dict(),
                "app_categories": links_result.as_dict(),
                "key_benefits": benefits_result.as_dict(),
                "pricing_plans": plans_result.as_dict(),
                "pricing_plan_features": features_result.as_dict(),
                "reviews": reviews_result.as_dict(),
                "rows_updated": rows_updated,
                "reviews_included": include_reviews,
                "max_review_rows": max_review_rows,
            }
            self.tracking.finalize_run(
                run,
                status="completed",
                rows_input=rows_input,
                rows_output=rows_inserted + rows_updated,
                rows_inserted=rows_inserted,
                rows_skipped=rows_skipped,
                summary=summary,
            )
            return {
                "status": "completed",
                "ingestion_run_id": run.id,
                "rows_input": rows_input,
                "rows_inserted": rows_inserted,
                "rows_updated": rows_updated,
                "rows_skipped": rows_skipped,
                "summary": summary,
            }
        except Exception as exc:  # noqa: BLE001
            self.db.rollback()
            self.tracking.finalize_run(
                run,
                status="failed",
                error_message=str(exc),
            )
            raise

    def marketplace_overview(self, company_id: int) -> Dict:
        app_count = self.db.query(ShopifyApp).filter(ShopifyApp.company_id == company_id).count()
        category_count = self.db.query(ShopifyCategory).filter(ShopifyCategory.company_id == company_id).count()
        review_count = self.db.query(ShopifyAppReview).filter(ShopifyAppReview.company_id == company_id).count()
        pricing_plan_count = (
            self.db.query(ShopifyAppPricingPlan).filter(ShopifyAppPricingPlan.company_id == company_id).count()
        )

        top_rated = (
            self.db.query(ShopifyApp.title, ShopifyApp.rating, ShopifyApp.reviews_count)
            .filter(
                ShopifyApp.company_id == company_id,
                ShopifyApp.reviews_count.isnot(None),
                ShopifyApp.reviews_count >= 25,
            )
            .order_by(ShopifyApp.rating.desc(), ShopifyApp.reviews_count.desc())
            .limit(10)
            .all()
        )

        return {
            "company_id": company_id,
            "apps": app_count,
            "categories": category_count,
            "reviews": review_count,
            "pricing_plans": pricing_plan_count,
            "top_rated_apps": [
                {
                    "title": row.title,
                    "rating": float(row.rating or 0.0),
                    "reviews_count": int(row.reviews_count or 0),
                }
                for row in top_rated
            ],
        }

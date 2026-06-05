from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy.orm import Session

from app.models.fact_feature_mapping import FactFeatureMapping
from app.services.ingestion.connector_templates import CONNECTOR_SCHEMA_TEMPLATES
from app.services.feature_store.canonical_schema import (
    CANONICAL_COLUMNS,
    NUMERIC_COLUMNS,
    REQUIRED_CANONICAL_COLUMNS,
    STRING_COLUMNS,
    CanonicalValidationResult,
    ensure_canonical_columns,
)


@dataclass
class CanonicalBuildResult:
    canonical_df: pd.DataFrame
    validation: CanonicalValidationResult
    applied_mapping: Dict[str, Any]
    source_type: str


class ColumnMappingRegistry:
    DEFAULT_MAPPINGS: Dict[str, Dict[str, List[str]]] = {
        "csv": {
            "timestamp": [
                "Order Date", "OrderDate", "date", "timestamp", "order_date",
                "transaction_date", "sale_date", "Invoice Date", "Date", "DATE",
                "created_at", "invoice_date", "Transaction Date", "Sale Date",
                "order date", "sale date", "Date of Sale",
            ],
            "sku_id": [
                "Product", "ProductName", "product", "sku", "sku_id", "item",
                "part_no", "Part Number", "part_number", "item_code", "product_id",
                "Product ID", "SKU", "Item", "Item Name", "item_name", "PRODUCT",
            ],
            "quantity": [
                "Quantity Ordered", "Units", "quantity", "qty", "Qty", "QTY",
                "units", "Quantity", "QUANTITY", "qty_ordered", "unit_count",
                "Qty Ordered",
            ],
            "price_per_unit": [
                "Price Each", "Price Eacch", "UnitPrice", "price_per_unit",
                "unit_price", "price", "Price", "PRICE", "unit price",
                "Unit Price", "price each", "Price Per Unit",
            ],
            "revenue_amount": [
                "Sales", "Revenue_USD", "RevenueUSD", "sales_amount", "revenue",
                "amount", "Revenue", "Amount", "value", "Value", "net_amount",
                "sale_amount", "Invoice Amount", "total_amount", "Total",
                "total", "net_revenue", "Net Revenue", "gross_revenue",
                "invoice_amount", "SALES", "REVENUE", "Sale Amount",
                "Sales Amount", "Total Revenue",
            ],
            "margin": ["Margin", "margin", "margin_amount"],
            "discount_rate": ["Discount Rate", "discount_rate", "discount"],
            "marketing_spend": ["Marketing Spend", "marketing_spend", "ad_spend"],
            "region": [
                "City", "Market", "region", "location", "market", "city",
                "territory", "Territory", "area", "Area", "Region", "REGION",
                "Location", "zone", "Zone", "City/Market",
            ],
            "channel": [
                "channel", "Channel", "source", "type", "Type", "mode", "Mode",
                "sales_channel", "sales channel", "Sales Channel", "CHANNEL",
            ],
            "currency": ["currency", "Currency", "CURRENCY"],
            "customer_id": [
                "customer_id", "Customer ID", "CustomerId", "CustomerID", "customer",
                "account_id", "buyer_id", "client", "client_id", "Customer",
                "Buyer ID", "Account ID", "cust_id", "Account", "Client",
            ],
        },
        "shopify": {
            "timestamp": ["Order Date", "created_at", "processed_at", "timestamp"],
            "sku_id": ["Product", "title", "sku", "sku_id", "variant_id"],
            "quantity": ["Quantity Ordered", "quantity", "qty"],
            "price_per_unit": ["Price Each", "price", "price_per_unit", "unit_price"],
            "revenue_amount": ["Sales", "sales_amount", "line_price", "total_price"],
            "margin": ["margin", "margin_amount"],
            "discount_rate": ["discount_rate", "discount"],
            "marketing_spend": ["marketing_spend"],
            "region": ["City", "city", "region"],
            "channel": ["channel", "source"],
            "currency": ["currency"],
            "customer_id": ["customer_id", "customer"],
        },
        "shopify_apps": {
            "timestamp": [
                "updated_at",
                "created_at",
                "last_updated",
                "published_at",
                "scraped_at",
                "date",
                "timestamp",
            ],
            "sku_id": ["app_id", "id", "app_name", "name", "title", "handle"],
            "quantity": ["reviews_count", "review_count", "rating_count", "installs", "downloads", "users"],
            "price_per_unit": ["price_usd", "price", "monthly_price", "plan_price", "listing_price"],
            "revenue_amount": ["revenue_amount", "estimated_revenue", "gmv", "sales_amount"],
            "margin": ["margin", "margin_amount"],
            "discount_rate": ["discount_rate", "discount_pct", "discount"],
            "marketing_spend": ["marketing_spend", "campaign_cost", "ad_spend"],
            "region": ["country", "merchant_country", "region", "city"],
            "channel": ["channel", "platform", "source"],
            "currency": ["currency", "currency_code"],
            "customer_id": ["merchant_id", "seller_id", "customer_id"],
        },
        "erp": {
            "timestamp": ["txn_timestamp", "timestamp", "posting_date", "date"],
            "sku_id": ["material_code", "sku_id", "product_code"],
            "quantity": ["qty", "quantity"],
            "price_per_unit": ["unit_price", "price_per_unit"],
            "revenue_amount": ["net_revenue", "revenue_amount", "sales_amount"],
            "margin": ["gross_margin", "margin"],
            "discount_rate": ["discount_pct", "discount_rate"],
            "marketing_spend": ["marketing_spend", "campaign_cost"],
            "region": ["region", "territory", "city"],
            "channel": ["channel", "sales_channel"],
            "currency": ["currency", "currency_code"],
            "customer_id": ["customer_id", "account_id"],
        },
    }

    @classmethod
    def get_default_mapping(cls, source_type: str) -> Dict[str, List[str]]:
        key = (source_type or "csv").strip().lower()
        if key in cls.DEFAULT_MAPPINGS:
            return cls.DEFAULT_MAPPINGS[key]
        template_mapping = CONNECTOR_SCHEMA_TEMPLATES.get(key, {}).get("mapping")
        if isinstance(template_mapping, dict) and template_mapping:
            return template_mapping
        return cls.DEFAULT_MAPPINGS["csv"]


class CompanySchemaAdapter:
    """
    In-memory adapter registry (MVP). Can be moved to persistent table later.
    """

    _registry: Dict[int, Dict[str, Dict[str, List[str]]]] = {}

    @classmethod
    def register(
        cls,
        company_id: int,
        source_type: str,
        canonical_to_raw_mapping: Dict[str, Any],
        db: Optional[Session] = None,
    ) -> None:
        source_key = (source_type or "csv").strip().lower()
        cls._registry.setdefault(company_id, {})[source_key] = canonical_to_raw_mapping
        if db is None:
            return

        payload = json.dumps(canonical_to_raw_mapping, sort_keys=True)
        existing = (
            db.query(FactFeatureMapping)
            .filter(
                FactFeatureMapping.company_id == company_id,
                FactFeatureMapping.source_type == source_key,
            )
            .first()
        )
        if existing:
            existing.mapping_json = payload
        else:
            db.add(
                FactFeatureMapping(
                    company_id=company_id,
                    source_type=source_key,
                    mapping_json=payload,
                )
            )
        db.commit()

    @classmethod
    def get(
        cls,
        company_id: int,
        source_type: str,
        db: Optional[Session] = None,
    ) -> Optional[Dict[str, Any]]:
        source_key = (source_type or "csv").strip().lower()
        cached = cls._registry.get(company_id, {}).get(source_key)
        if cached is not None:
            return cached
        if db is None:
            return None

        row = (
            db.query(FactFeatureMapping.mapping_json)
            .filter(
                FactFeatureMapping.company_id == company_id,
                FactFeatureMapping.source_type == source_key,
            )
            .first()
        )
        if row is None or not row.mapping_json:
            return None
        try:
            mapping = json.loads(row.mapping_json)
        except json.JSONDecodeError:
            return None
        if not isinstance(mapping, dict):
            return None
        cls._registry.setdefault(company_id, {})[source_key] = mapping
        return mapping


class FeatureValidationEngine:
    @staticmethod
    def validate(input_df: pd.DataFrame, canonical_df: pd.DataFrame) -> CanonicalValidationResult:
        errors: List[str] = []
        warnings: List[str] = []
        null_ratio_by_required: Dict[str, float] = {}

        row_in = len(input_df.index)
        row_out = len(canonical_df.index)

        for col in REQUIRED_CANONICAL_COLUMNS:
            if col not in canonical_df.columns:
                errors.append(f"Missing required canonical field: {col}")
                null_ratio_by_required[col] = 1.0
                continue
            ratio = 1.0 if row_out <= 0 else float(canonical_df[col].isna().mean())
            null_ratio_by_required[col] = round(ratio, 4)
            if ratio > 0.35:
                errors.append(f"High null ratio for required field '{col}': {ratio:.2%}")
            elif ratio > 0.10:
                warnings.append(f"Moderate null ratio for required field '{col}': {ratio:.2%}")

        # Revenue sanity checks.
        if "revenue_amount" in canonical_df.columns:
            negative_revenue = int((pd.to_numeric(canonical_df["revenue_amount"], errors="coerce") < 0).sum())
            if negative_revenue > 0:
                warnings.append(f"Found {negative_revenue} rows with negative revenue_amount.")

        is_valid = len(errors) == 0 and row_out > 0

        return CanonicalValidationResult(
            is_valid=is_valid,
            errors=errors,
            warnings=warnings,
            row_count_input=row_in,
            row_count_output=row_out,
            null_ratio_by_required_field=null_ratio_by_required,
        )


class CanonicalFeatureBuilder:
    def __init__(self, db: Optional[Session] = None):
        self.validator = FeatureValidationEngine()
        self.db = db

    @classmethod
    def _merge_mapping_spec(cls, base_spec: Any, override_spec: Any) -> Any:
        if override_spec in (None, "", [], {}):
            return base_spec

        merged_candidates: List[str] = []
        for candidate in cls._mapping_spec_candidates(override_spec) + cls._mapping_spec_candidates(base_spec):
            normalized = str(candidate).strip()
            if normalized and normalized not in merged_candidates:
                merged_candidates.append(normalized)

        expression = cls._mapping_spec_expression(override_spec) or cls._mapping_spec_expression(base_spec)
        default_present, default_value = cls._mapping_spec_default(override_spec)
        if not default_present:
            default_present, default_value = cls._mapping_spec_default(base_spec)

        if merged_candidates or expression or default_present:
            merged_spec: Dict[str, Any] = {}
            if merged_candidates:
                merged_spec["candidates"] = merged_candidates
            if expression:
                merged_spec["expression"] = expression
            if default_present:
                merged_spec["default"] = default_value
            return merged_spec

        return override_spec

    @staticmethod
    def _resolve_column(df: pd.DataFrame, options: List[str]) -> Optional[str]:
        for option in options:
            if option in df.columns:
                return option
        return None

    @staticmethod
    def _ambiguous_datetime_mask(series: pd.Series) -> pd.Series:
        normalized = series.astype("string").str.strip()
        parts = normalized.str.extract(
            r"^\s*(\d{1,2})([/-])(\d{1,2})\2(\d{2,4})(?:[ T]\d{1,2}:\d{2}(?::\d{2})?(?:\s?[AaPp][Mm])?)?\s*$"
        )
        if parts.empty:
            return pd.Series(False, index=series.index, dtype=bool)

        first = pd.to_numeric(parts[0], errors="coerce")
        second = pd.to_numeric(parts[2], errors="coerce")
        return parts[0].notna() & first.le(12) & second.le(12) & first.ne(second)

    @classmethod
    def _coerce_timestamps(cls, series: pd.Series) -> pd.Series:
        normalized = series.astype("string").str.strip()
        try:
            parsed = pd.to_datetime(normalized, errors="coerce", format="mixed")
        except TypeError:
            parsed = pd.to_datetime(normalized, errors="coerce")

        ambiguous_mask = cls._ambiguous_datetime_mask(series)
        if bool(ambiguous_mask.any()):
            parsed = parsed.mask(ambiguous_mask, pd.NaT)
        return parsed

    @staticmethod
    def _mapping_spec_candidates(spec: Any) -> List[str]:
        if isinstance(spec, list):
            return [str(item) for item in spec]
        if isinstance(spec, dict):
            for key in ("candidates", "columns", "source_columns"):
                if isinstance(spec.get(key), list):
                    return [str(item) for item in spec.get(key)]
        return []

    @staticmethod
    def _mapping_spec_expression(spec: Any) -> Optional[str]:
        if isinstance(spec, dict):
            expr = spec.get("expression")
            if isinstance(expr, str) and expr.strip():
                return expr.strip()
        return None

    @staticmethod
    def _mapping_spec_default(spec: Any) -> Tuple[bool, Any]:
        if isinstance(spec, dict) and "default" in spec:
            return True, spec.get("default")
        return False, None

    @staticmethod
    def _is_safe_expression(expression: str) -> bool:
        # Allow arithmetic expressions with column identifiers (optionally backticked).
        return bool(re.fullmatch(r"[A-Za-z0-9_`\s\+\-\*/\.\(\)]{1,200}", expression))

    def _evaluate_expression(
        self,
        raw_df: pd.DataFrame,
        expression: str,
    ) -> pd.Series:
        if not self._is_safe_expression(expression):
            raise ValueError(
                "Unsafe expression detected. Only arithmetic with columns is allowed."
            )
        try:
            return raw_df.eval(expression, engine="python")
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Failed to evaluate expression '{expression}': {exc}")

    def _resolve_mapping(
        self,
        company_id: int,
        source_type: str,
        mapping_override: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        mapping: Dict[str, Any] = dict(ColumnMappingRegistry.get_default_mapping(source_type))
        company_map = CompanySchemaAdapter.get(company_id, source_type, db=self.db)
        if company_map:
            for key, spec in company_map.items():
                mapping[str(key)] = self._merge_mapping_spec(mapping.get(str(key)), spec)
        if mapping_override:
            for key, spec in mapping_override.items():
                mapping[str(key)] = self._merge_mapping_spec(mapping.get(str(key)), spec)
        return mapping

    @staticmethod
    def _clean_currency_string(series: pd.Series) -> pd.Series:
        """Strip currency symbols, thousands separators, and expand Indian shorthand."""
        s = series.astype("string").str.strip()
        # Remove common currency symbols and trailing currency codes
        s = s.str.replace(r"[₹$€£¥]", "", regex=True)
        s = s.str.replace(r"\s*(INR|USD|EUR|GBP|JPY)\s*", "", regex=True)
        s = s.str.replace(",", "", regex=False)
        # Expand Indian shorthand: 1.5Cr → 15000000, 2L → 200000, 5K → 5000
        def _expand_suffix(val: str) -> str:
            try:
                if pd.isna(val):
                    return val
            except (TypeError, ValueError):
                pass
            s_val = str(val).strip()
            if s_val in ("", "<NA>", "nan", "None"):
                return val
            m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*([KkLlCc][Rr]?)", s_val)
            if not m:
                return s_val
            number, suffix = float(m.group(1)), m.group(2).upper()
            if suffix == "K":
                return str(number * 1_000)
            if suffix == "L":
                return str(number * 100_000)
            if suffix in ("CR", "C"):
                return str(number * 10_000_000)
            return val
        return s.apply(_expand_suffix)

    @staticmethod
    def _coerce_types(df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()

        out["timestamp"] = CanonicalFeatureBuilder._coerce_timestamps(out["timestamp"])

        for col in NUMERIC_COLUMNS:
            # Pre-clean currency symbols and Indian shorthand before numeric coercion.
            cleaned = CanonicalFeatureBuilder._clean_currency_string(out[col])
            direct_numeric = pd.to_numeric(cleaned, errors="coerce")
            if direct_numeric.isna().any():
                extracted = (
                    cleaned
                    .str.replace(",", "", regex=False)
                    .str.extract(r"(-?\d+(?:\.\d+)?)")[0]
                )
                fallback_numeric = pd.to_numeric(extracted, errors="coerce")
                direct_numeric = direct_numeric.fillna(fallback_numeric)
            out[col] = direct_numeric

        for col in STRING_COLUMNS:
            out[col] = out[col].astype("string").str.strip()
            out.loc[out[col].isin(["", "nan", "None"]), col] = pd.NA

        return out

    @staticmethod
    def _derive_fields(df: pd.DataFrame, source_type: str) -> pd.DataFrame:
        out = df.copy()
        source_key = str(source_type or "").strip().lower()

        # Primary derivation: revenue.
        missing_revenue = out["revenue_amount"].isna()
        out.loc[missing_revenue, "revenue_amount"] = (
            out.loc[missing_revenue, "quantity"].fillna(0)
            * out.loc[missing_revenue, "price_per_unit"].fillna(0)
        )

        if source_key == "shopify_apps":
            out["quantity"] = out["quantity"].fillna(1.0)
            out.loc[out["quantity"] <= 0, "quantity"] = 1.0

            has_revenue = out["revenue_amount"].notna() & (out["revenue_amount"] > 0)
            missing_price = out["price_per_unit"].isna()
            out.loc[missing_price & has_revenue, "price_per_unit"] = (
                out.loc[missing_price & has_revenue, "revenue_amount"] / out.loc[missing_price & has_revenue, "quantity"]
            )
            out["price_per_unit"] = out["price_per_unit"].fillna(0.0)

            if out["timestamp"].isna().all():
                base_ts = pd.Timestamp.now(tz="UTC").floor("h")
                out["timestamp"] = pd.date_range(start=base_ts, periods=len(out), freq="h")

            synthetic_ids = pd.Series([f"APP_{i}" for i in out.index], index=out.index, dtype="string")
            out["sku_id"] = out["sku_id"].fillna(synthetic_ids)

        # Discount defaults.
        out["discount_rate"] = out["discount_rate"].fillna(0.0)

        # Margin defaults to 20% heuristic when unknown.
        missing_margin = out["margin"].isna()
        out.loc[missing_margin, "margin"] = out.loc[missing_margin, "revenue_amount"] * 0.20

        out["channel"] = out["channel"].fillna(str(source_type).lower())
        out["currency"] = out["currency"].fillna("USD")

        # Normalize region names: strip whitespace, title-case, fill blanks with "Unknown".
        out["region"] = (
            out["region"]
            .astype("string")
            .str.strip()
            .str.title()
        )
        out.loc[out["region"].isin(["", "Nan", "None", "<Na>", "<NA>"]), "region"] = pd.NA
        out["region"] = out["region"].fillna("Unknown")

        # Missing SKU → group under MISC (walk-in/misc items).
        out["sku_id"] = out["sku_id"].astype("string")
        out.loc[out["sku_id"].isin(["", "nan", "None", "<NA>", "Nan"]), "sku_id"] = pd.NA
        out["sku_id"] = out["sku_id"].fillna("MISC")

        # Missing customer_id → group under WALK_IN (cash/anonymous sales).
        out["customer_id"] = out["customer_id"].astype("string")
        out.loc[out["customer_id"].isin(["", "nan", "None", "<NA>", "Nan"]), "customer_id"] = pd.NA
        out["customer_id"] = out["customer_id"].fillna("WALK_IN")

        return out

    def build(
        self,
        company_id: int,
        raw_df: pd.DataFrame,
        source_type: str = "csv",
        mapping_override: Optional[Dict[str, Any]] = None,
        strict: bool = False,
    ) -> CanonicalBuildResult:
        if raw_df.empty:
            empty = ensure_canonical_columns(pd.DataFrame())
            validation = CanonicalValidationResult(
                is_valid=False,
                errors=["Input dataframe is empty."],
                warnings=[],
                row_count_input=0,
                row_count_output=0,
                null_ratio_by_required_field={col: 1.0 for col in REQUIRED_CANONICAL_COLUMNS},
            )
            return CanonicalBuildResult(
                canonical_df=empty,
                validation=validation,
                applied_mapping={},
                source_type=source_type,
            )

        mapping = self._resolve_mapping(company_id, source_type, mapping_override)
        canonical = pd.DataFrame(index=raw_df.index)
        mapping_errors: List[str] = []

        for canonical_col, spec in mapping.items():
            if canonical_col not in CANONICAL_COLUMNS:
                # Allow forward compatibility custom canonical keys, but ignore unknown mapping keys for now.
                continue

            default_present, default_value = self._mapping_spec_default(spec)
            candidates = self._mapping_spec_candidates(spec)
            resolved_col = self._resolve_column(raw_df, candidates)
            if resolved_col is not None:
                column_values = raw_df[resolved_col]
                if default_present:
                    column_values = column_values.where(pd.notna(column_values), default_value)
                canonical[canonical_col] = column_values
                continue

            expression = self._mapping_spec_expression(spec)
            if expression:
                try:
                    evaluated = self._evaluate_expression(raw_df, expression)
                    if default_present:
                        evaluated = evaluated.where(pd.notna(evaluated), default_value)
                    canonical[canonical_col] = evaluated
                except ValueError as exc:
                    mapping_errors.append(str(exc))
            elif default_present:
                canonical[canonical_col] = default_value

        canonical = ensure_canonical_columns(canonical)
        canonical = self._coerce_types(canonical)
        canonical = self._derive_fields(canonical, source_type=source_type)

        # Keep rows that can support warehouse ingestion and intelligence.
        canonical = canonical.dropna(
            subset=["timestamp", "sku_id", "quantity", "price_per_unit", "revenue_amount", "region"]
        )
        canonical = canonical[canonical["quantity"] >= 0]

        validation = self.validator.validate(raw_df, canonical)
        if mapping_errors:
            validation.errors.extend(mapping_errors)
            validation.is_valid = False
        if strict and not validation.is_valid:
            error_text = "; ".join(validation.errors[:3]) or "Canonical validation failed."
            raise ValueError(error_text)

        return CanonicalBuildResult(
            canonical_df=canonical.reset_index(drop=True),
            validation=validation,
            applied_mapping=mapping,
            source_type=source_type,
        )

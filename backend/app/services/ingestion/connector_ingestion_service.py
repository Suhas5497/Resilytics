from __future__ import annotations

import base64
from datetime import datetime, timezone
from io import BytesIO, StringIO
import json
import logging
from typing import Any, Dict, List

import pandas as pd
import requests

logger = logging.getLogger(__name__)
from rq import get_current_job
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.fact_connector_health import FactConnectorHealth
from app.models.fact_connector_registry import FactConnectorRegistry
from app.services.ingestion.connector_error_contract import (
    build_trace_id,
    classify_connector_error,
    serialize_connector_error,
)
from app.services.feature_store.universal_schema import SUPPORTED_CONNECTOR_TYPES
from app.services.ingestion.connector_secrets import merge_runtime_config, redact_secret_payload
from app.services.pipeline.instant_insight_pipeline_service import InstantInsightPipelineService
from app.services.platform.secret_manager import SecretManager, redact_secret_text
from app.services.streaming.event_recalculation_service import EventRecalculationService
from app.services.streaming.event_stream_service import EventStreamService
from app.services.warehouse.aggregation_service import recompute_daily_revenue
from app.services.warehouse.ingestion_service import ingest_sales_dataframe
from app.services.warehouse.kpi_snapshot_service import generate_kpi_snapshot


def _safe_json_loads(payload: Any, default: Any) -> Any:
    if payload is None:
        return default
    if isinstance(payload, (dict, list)):
        return payload
    if not isinstance(payload, str):
        return default
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return default


class ConnectorIngestionService:
    STRIPE_ZERO_DECIMAL_CURRENCIES = {
        "BIF",
        "CLP",
        "DJF",
        "GNF",
        "JPY",
        "KMF",
        "KRW",
        "MGA",
        "PYG",
        "RWF",
        "UGX",
        "VND",
        "VUV",
        "XAF",
        "XOF",
        "XPF",
    }

    def __init__(self, db: Session):
        self.db = db

    def _connector_row(self, *, company_id: int, connector_registry_id: int | None) -> FactConnectorRegistry | None:
        if connector_registry_id is None:
            return None
        return (
            self.db.query(FactConnectorRegistry)
            .filter(
                FactConnectorRegistry.company_id == company_id,
                FactConnectorRegistry.id == int(connector_registry_id),
            )
            .first()
        )

    def _update_connector_status(self, row: FactConnectorRegistry | None, status: str) -> None:
        if row is None:
            return
        row.status = (status or row.status or "active").strip()[:20]
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

    def _upsert_health(
        self,
        *,
        connector_registry_id: int,
        company_id: int,
        connector_type: str,
        status: str,
        rows_processed_24h: int | None = None,
        last_error_message: str | None = None,
        details: Dict[str, Any] | None = None,
    ) -> None:
        row = (
            self.db.query(FactConnectorHealth)
            .filter(
                FactConnectorHealth.connector_registry_id == connector_registry_id,
                FactConnectorHealth.company_id == company_id,
            )
            .first()
        )
        if row is None:
            row = FactConnectorHealth(
                connector_registry_id=connector_registry_id,
                company_id=company_id,
                connector_type=connector_type,
            )
            self.db.add(row)

        prior_details = _safe_json_loads(row.details_json, {})
        merged_details = {**(prior_details or {}), **redact_secret_payload(details or {})}
        row.status = (status or "healthy").strip()[:20]
        row.rows_processed_24h = rows_processed_24h
        row.sync_lag_minutes = 0.0 if status == "healthy" else row.sync_lag_minutes
        row.error_rate_24h = 0.0 if status == "healthy" else row.error_rate_24h
        row.details_json = json.dumps(merged_details, sort_keys=True)
        now = datetime.now(timezone.utc)
        if status == "healthy":
            row.last_success_at = now
            row.last_error_message = None
        if status in {"failed", "degraded"}:
            row.last_error_at = now
            row.last_error_message = redact_secret_text(last_error_message)
        self.db.commit()

    @staticmethod
    def supported_connectors() -> List[Dict[str, str]]:
        return SUPPORTED_CONNECTOR_TYPES

    @staticmethod
    def _column_or_empty(frame: pd.DataFrame, column: str) -> pd.Series:
        if column in frame.columns:
            return frame[column]
        return pd.Series([pd.NA] * len(frame), index=frame.index, dtype="object")

    @classmethod
    def _coalesce_columns(cls, frame: pd.DataFrame, *columns: str) -> pd.Series:
        result = pd.Series([pd.NA] * len(frame), index=frame.index, dtype="object")
        for column in columns:
            candidate = cls._column_or_empty(frame, column)
            normalized = candidate.astype("string").str.strip()
            candidate = candidate.mask(normalized.isin(["", "nan", "None", "<NA>"]), pd.NA)
            result = result.fillna(candidate)
        return result

    @staticmethod
    def _to_number(value: Any) -> float | None:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError) as exc:
            logger.debug("pd.isna check skipped in _to_number for type %s: %s", type(value).__name__, exc)
        if isinstance(value, str) and not value.strip():
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _to_iso_datetime(cls, value: Any, *, unix_seconds: bool = False) -> str | None:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError) as exc:
            logger.debug("pd.isna check skipped in _to_iso_datetime for type %s: %s", type(value).__name__, exc)
        if isinstance(value, str) and not value.strip():
            return None

        if unix_seconds:
            numeric_value = cls._to_number(value)
            if numeric_value is None:
                return None
            return datetime.fromtimestamp(float(numeric_value), tz=timezone.utc).isoformat()

        try:
            parsed = pd.to_datetime(value, errors="coerce", utc=True)
        except TypeError:
            parsed = pd.to_datetime(value, errors="coerce")
        if pd.isna(parsed):
            return None
        return parsed.isoformat()

    @classmethod
    def _normalize_stripe_amount(cls, value: Any, currency: Any) -> float | None:
        numeric = cls._to_number(value)
        if numeric is None:
            return None

        currency_code = str(currency or "").strip().upper()
        raw_text = str(value).strip()
        raw_is_minor_unit = isinstance(value, int) or (
            isinstance(value, str) and raw_text.lstrip("-").isdigit()
        )
        if raw_is_minor_unit and currency_code not in cls.STRIPE_ZERO_DECIMAL_CURRENCIES:
            return numeric / 100.0
        return numeric

    @classmethod
    def _normalize_shopify_frame(cls, frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame

        exploded = frame.copy()
        if "line_items" in exploded.columns:
            exploded = exploded.explode("line_items")

        line_items = (
            exploded["line_items"].apply(lambda value: value if isinstance(value, dict) else {})
            if "line_items" in exploded.columns
            else pd.Series([{}] * len(exploded), index=exploded.index, dtype="object")
        )
        line_item_frame = pd.json_normalize(line_items.tolist(), sep=".").add_prefix("line_items.")
        result = pd.concat(
            [
                exploded.drop(columns=[column for column in ["line_items"] if column in exploded.columns]).reset_index(drop=True),
                line_item_frame.reset_index(drop=True),
            ],
            axis=1,
        )

        quantity = pd.to_numeric(cls._coalesce_columns(result, "line_items.quantity", "quantity"), errors="coerce")
        price = pd.to_numeric(cls._coalesce_columns(result, "line_items.price", "price"), errors="coerce")

        result["created_at"] = cls._coalesce_columns(result, "created_at").map(cls._to_iso_datetime)
        result["processed_at"] = cls._coalesce_columns(result, "processed_at", "processedAt").map(cls._to_iso_datetime)
        result["order_date"] = cls._coalesce_columns(result, "processed_at", "created_at", "order_date")
        result["sku"] = cls._coalesce_columns(result, "line_items.sku", "sku", "line_items.title", "line_items.name")
        result["title"] = cls._coalesce_columns(result, "line_items.title", "title", "line_items.name", "name")
        result["Product"] = cls._coalesce_columns(result, "title", "sku")
        result["quantity"] = quantity
        result["price"] = price
        result["line_items.quantity"] = quantity
        result["line_items.price"] = price
        result["total_price"] = quantity * price
        result["order_total_price"] = pd.to_numeric(cls._coalesce_columns(result, "total_price"), errors="coerce")
        result["customer.id"] = cls._coalesce_columns(result, "customer.id", "customer_id")
        result["customer_id"] = cls._coalesce_columns(result, "customer.id", "customer_id")
        result["shipping_address.city"] = cls._coalesce_columns(result, "shipping_address.city", "billing_address.city", "city")
        result["city"] = cls._coalesce_columns(result, "shipping_address.city", "billing_address.city", "city")
        result["region"] = cls._coalesce_columns(result, "shipping_address.city", "billing_address.city", "region")
        result["source_name"] = cls._coalesce_columns(result, "source_name", "source", "channel").fillna("shopify")
        result["channel"] = cls._coalesce_columns(result, "source_name", "channel").fillna("shopify")
        result["currency"] = cls._coalesce_columns(result, "currency", "presentment_currency").fillna("USD")
        return result.reset_index(drop=True)

    @classmethod
    def _normalize_hubspot_frame(cls, frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame

        result = frame.copy()
        result["createdAt"] = cls._coalesce_columns(result, "createdAt", "properties.createdate").map(cls._to_iso_datetime)
        result["closedate"] = cls._coalesce_columns(result, "properties.closedate", "closedate").map(cls._to_iso_datetime)
        result["timestamp"] = cls._coalesce_columns(result, "closedate", "createdAt")
        result["dealname"] = cls._coalesce_columns(result, "properties.dealname", "dealname", "name")
        result["amount"] = cls._coalesce_columns(result, "properties.amount", "amount").map(cls._to_number)
        result["revenue_amount"] = cls._coalesce_columns(result, "amount", "revenue_amount")
        result["quantity"] = pd.Series([1.0] * len(result), index=result.index)
        result["price_per_unit"] = cls._coalesce_columns(result, "amount", "price_per_unit")
        result["hs_object_id"] = cls._coalesce_columns(result, "properties.hs_object_id", "id")
        result["company_id"] = cls._coalesce_columns(
            result,
            "properties.associatedcompanyid",
            "properties.company_id",
            "company_id",
            "hs_object_id",
        )
        result["customer_id"] = cls._coalesce_columns(result, "company_id", "hs_object_id", "customer_id")
        result["city"] = cls._coalesce_columns(result, "properties.city", "city")
        result["region"] = cls._coalesce_columns(result, "properties.region", "properties.state", "region", "city")
        result["country"] = cls._coalesce_columns(result, "properties.country", "country")
        result["source"] = cls._coalesce_columns(
            result,
            "properties.source",
            "properties.hs_analytics_source",
            "properties.dealstage",
            "source",
        )
        result["channel"] = cls._coalesce_columns(result, "source", "channel").fillna("hubspot")
        result["deal_currency_code"] = cls._coalesce_columns(result, "properties.deal_currency_code", "deal_currency_code")
        result["currency"] = cls._coalesce_columns(result, "deal_currency_code", "currency").fillna("USD")
        return result.reset_index(drop=True)

    @classmethod
    def _normalize_stripe_frame(cls, frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame

        result = frame.copy()
        currency = cls._coalesce_columns(result, "currency").fillna("usd")
        result["created"] = cls._coalesce_columns(result, "created").map(lambda value: cls._to_iso_datetime(value, unix_seconds=True))
        result["timestamp"] = cls._coalesce_columns(result, "created", "invoice_date")
        result["amount"] = [
            cls._normalize_stripe_amount(value, current_currency)
            for value, current_currency in zip(cls._coalesce_columns(result, "amount"), currency, strict=False)
        ]
        result["amount_captured"] = [
            cls._normalize_stripe_amount(value, current_currency)
            for value, current_currency in zip(cls._coalesce_columns(result, "amount_captured", "amount"), currency, strict=False)
        ]
        result["product"] = cls._coalesce_columns(result, "description", "product", "sku_id")
        result["description"] = cls._coalesce_columns(result, "description", "product")
        result["quantity"] = pd.Series([1.0] * len(result), index=result.index)
        result["unit_price"] = cls._coalesce_columns(result, "amount", "amount_captured")
        result["customer"] = cls._coalesce_columns(result, "customer", "billing_details.name", "id")
        result["customer_id"] = cls._coalesce_columns(result, "customer", "customer_id")
        result["city"] = cls._coalesce_columns(result, "billing_details.address.city", "city")
        result["region"] = cls._coalesce_columns(result, "billing_details.address.city", "region", "city")
        result["payment_method_details.type"] = cls._coalesce_columns(result, "payment_method_details.type", "channel")
        result["channel"] = cls._coalesce_columns(result, "payment_method_details.type", "channel").fillna("stripe")
        result["currency"] = currency.astype("string").str.upper()
        return result.reset_index(drop=True)

    @classmethod
    def _normalize_quickbooks_frame(cls, frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame

        exploded = frame.copy()
        if "Line" in exploded.columns:
            exploded = exploded.explode("Line")

        lines = (
            exploded["Line"].apply(lambda value: value if isinstance(value, dict) else {})
            if "Line" in exploded.columns
            else pd.Series([{}] * len(exploded), index=exploded.index, dtype="object")
        )
        line_frame = pd.json_normalize(lines.tolist(), sep=".").add_prefix("Line.")
        result = pd.concat(
            [
                exploded.drop(columns=[column for column in ["Line"] if column in exploded.columns]).reset_index(drop=True),
                line_frame.reset_index(drop=True),
            ],
            axis=1,
        )

        result["TxnDate"] = cls._coalesce_columns(result, "TxnDate", "txn_date", "created_at").map(cls._to_iso_datetime)
        result["item_name"] = cls._coalesce_columns(
            result,
            "Line.SalesItemLineDetail.ItemRef.name",
            "Line.ItemRef.name",
            "item_name",
            "sku_id",
        )
        result["Line.ItemRef.name"] = cls._coalesce_columns(result, "item_name")
        result["quantity"] = pd.to_numeric(
            cls._coalesce_columns(result, "Line.SalesItemLineDetail.Qty", "Line.Qty", "quantity"),
            errors="coerce",
        ).fillna(1.0)
        result["Line.Qty"] = result["quantity"]
        result["unit_price"] = pd.to_numeric(
            cls._coalesce_columns(result, "Line.SalesItemLineDetail.UnitPrice", "Line.UnitPrice", "unit_price"),
            errors="coerce",
        )
        result["line_amount"] = pd.to_numeric(cls._coalesce_columns(result, "Line.Amount", "line_amount"), errors="coerce")
        derived_unit_price = result["line_amount"] / result["quantity"].replace({0: pd.NA})
        result["unit_price"] = result["unit_price"].fillna(derived_unit_price)
        result["Line.UnitPrice"] = result["unit_price"]
        result["TotalAmt"] = result["line_amount"]
        result["CustomerRef.value"] = cls._coalesce_columns(result, "CustomerRef.value", "customer_id")
        result["customer_id"] = cls._coalesce_columns(result, "CustomerRef.value", "customer_id")
        result["BillAddr.City"] = cls._coalesce_columns(result, "BillAddr.City", "city", "region")
        result["city"] = cls._coalesce_columns(result, "BillAddr.City", "city")
        result["region"] = cls._coalesce_columns(result, "BillAddr.City", "region", "city")
        result["SalesTermRef.name"] = cls._coalesce_columns(result, "SalesTermRef.name", "channel")
        result["channel"] = cls._coalesce_columns(result, "SalesTermRef.name", "channel").fillna("quickbooks")
        result["CurrencyRef.value"] = cls._coalesce_columns(result, "CurrencyRef.value", "currency").fillna("USD")
        result["currency"] = cls._coalesce_columns(result, "CurrencyRef.value", "currency").fillna("USD")

        detail_type = cls._coalesce_columns(result, "Line.DetailType")
        keep_mask = detail_type.eq("SalesItemLineDetail") | result["item_name"].notna()
        if bool(keep_mask.any()):
            result = result.loc[keep_mask].copy()
        return result.reset_index(drop=True)

    @classmethod
    def _normalize_salesforce_frame(cls, frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame

        result = frame.copy()
        result["CloseDate"] = cls._coalesce_columns(result, "CloseDate").map(cls._to_iso_datetime)
        result["CreatedDate"] = cls._coalesce_columns(result, "CreatedDate").map(cls._to_iso_datetime)
        result["timestamp"] = cls._coalesce_columns(result, "CloseDate", "CreatedDate")
        result["Quantity"] = pd.to_numeric(cls._coalesce_columns(result, "Quantity", "quantity"), errors="coerce").fillna(1.0)
        result["Amount"] = pd.to_numeric(cls._coalesce_columns(result, "Amount", "amount", "revenue_amount"), errors="coerce")
        result["UnitPrice"] = pd.to_numeric(cls._coalesce_columns(result, "UnitPrice", "unit_price"), errors="coerce")
        derived_unit_price = result["Amount"] / result["Quantity"].replace({0: pd.NA})
        result["UnitPrice"] = result["UnitPrice"].fillna(derived_unit_price).fillna(result["Amount"])
        result["Name"] = cls._coalesce_columns(result, "Product2.Name", "Name", "sku_id")
        result["AccountId"] = cls._coalesce_columns(result, "AccountId", "customer_id")
        result["BillingCity"] = cls._coalesce_columns(result, "BillingCity", "Account.BillingCity", "city")
        result["LeadSource"] = cls._coalesce_columns(result, "LeadSource", "channel").fillna("salesforce")
        result["CurrencyIsoCode"] = cls._coalesce_columns(result, "CurrencyIsoCode", "currency").fillna("USD")
        return result.reset_index(drop=True)

    @classmethod
    def _normalize_connector_frame(cls, *, connector_type: str | None, frame: pd.DataFrame) -> pd.DataFrame:
        key = (connector_type or "").strip().lower()
        if frame.empty:
            return frame
        if key == "shopify":
            return cls._normalize_shopify_frame(frame)
        if key == "hubspot":
            return cls._normalize_hubspot_frame(frame)
        if key == "stripe":
            return cls._normalize_stripe_frame(frame)
        if key == "quickbooks":
            return cls._normalize_quickbooks_frame(frame)
        if key == "salesforce":
            return cls._normalize_salesforce_frame(frame)
        return frame

    @classmethod
    def _rows_to_df(cls, rows: List[Dict[str, Any]], connector_type: str | None = None) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame()
        base_frame = pd.json_normalize(rows, sep=".")
        normalized = cls._normalize_connector_frame(connector_type=connector_type, frame=base_frame)
        return normalized.where(pd.notnull(normalized), None)

    @staticmethod
    def runtime_config_from_registry_row(row: FactConnectorRegistry) -> Dict[str, Any]:
        sanitized_config = _safe_json_loads(row.config_json, {})
        encrypted_credentials = getattr(row, "encrypted_credentials", None)
        if not encrypted_credentials:
            return dict(sanitized_config or {})
        credentials = SecretManager.from_env().decrypt_json(
            encrypted_credentials,
            default={},
            allow_legacy=True,
        )
        merged = merge_runtime_config(sanitized_config or {}, credentials or {})
        return dict(merged or {})

    @staticmethod
    def _connector_error(connector_type: str, exc: Exception) -> ValueError:
        key = (connector_type or "connector").strip().lower() or "connector"
        return ValueError(f"{key} connector fetch failed: {redact_secret_text(str(exc))}")

    @staticmethod
    def _current_retry_context() -> tuple[str | None, int]:
        job = get_current_job()
        if job is None:
            return None, 0
        try:
            retries_left = int(getattr(job, "retries_left", 0) or 0)
        except (TypeError, ValueError):
            retries_left = 0
        return str(getattr(job, "id", None) or None), max(0, retries_left)

    def _fetch_from_connector(self, *, connector_type: str, config: Dict[str, Any]) -> pd.DataFrame:
        key = (connector_type or "").strip().lower()
        try:
            if key == "rows_inline":
                rows = config.get("rows") or []
                if not isinstance(rows, list):
                    raise ValueError("rows_inline connector requires payload.rows as a list.")
                return self._rows_to_df(rows, connector_type=key)

            if key == "csv_upload":
                csv_text = config.get("csv_text")
                if not isinstance(csv_text, str) or not csv_text.strip():
                    raise ValueError("csv_upload connector requires payload.csv_text.")
                return pd.read_csv(StringIO(csv_text))

            if key == "excel_upload":
                excel_base64 = config.get("excel_base64")
                if not isinstance(excel_base64, str) or not excel_base64.strip():
                    raise ValueError("excel_upload connector requires payload.excel_base64.")
                binary = base64.b64decode(excel_base64)
                return pd.read_excel(BytesIO(binary), sheet_name=0)

            if key in {"postgresql", "mysql"}:
                connection_uri = str(config.get("connection_uri") or "").strip()
                query = str(config.get("query") or "").strip()
                if not connection_uri or not query:
                    raise ValueError(f"{key} connector requires payload.connection_uri and payload.query.")
                engine = create_engine(connection_uri)
                return pd.read_sql_query(query, engine)

            if key == "rest_api":
                url = str(config.get("url") or "").strip()
                method = str(config.get("method") or "GET").strip().upper()
                headers = config.get("headers") or {}
                params = config.get("params") or {}
                body = config.get("body") or {}
                if not url:
                    raise ValueError("rest_api connector requires payload.url.")
                if method == "GET":
                    response = requests.get(url, headers=headers, params=params, timeout=30)
                else:
                    response = requests.request(method, url, headers=headers, params=params, json=body, timeout=30)
                response.raise_for_status()
                data = response.json()
                rows = data.get("data") if isinstance(data, dict) else data
                if not isinstance(rows, list):
                    raise ValueError("rest_api connector response must be a JSON array or {data:[...]} object.")
                return self._rows_to_df(rows, connector_type=key)

            if key == "shopify":
                shop = str(config.get("shop") or "").strip()
                token = str(config.get("access_token") or "").strip()
                api_version = str(config.get("api_version") or "2024-10").strip()
                limit = int(config.get("limit") or 250)
                if not shop or not token:
                    raise ValueError("shopify connector requires payload.shop and payload.access_token.")
                url = f"https://{shop}/admin/api/{api_version}/orders.json?limit={max(1, min(limit, 250))}"
                response = requests.get(
                    url,
                    headers={"X-Shopify-Access-Token": token},
                    timeout=30,
                )
                response.raise_for_status()
                payload = response.json()
                rows = payload.get("orders") or []
                return self._rows_to_df(rows, connector_type=key)

            if key == "stripe":
                secret_key = str(config.get("secret_key") or "").strip()
                limit = int(config.get("limit") or 100)
                if not secret_key:
                    raise ValueError("stripe connector requires payload.secret_key.")
                response = requests.get(
                    "https://api.stripe.com/v1/charges",
                    auth=(secret_key, ""),
                    params={"limit": max(1, min(limit, 100))},
                    timeout=30,
                )
                response.raise_for_status()
                payload = response.json()
                rows = payload.get("data") or []
                return self._rows_to_df(rows, connector_type=key)

            if key == "quickbooks":
                realm_id = str(config.get("realm_id") or "").strip()
                access_token = str(config.get("access_token") or "").strip()
                query = str(config.get("query") or "select * from Invoice maxresults 1000").strip()
                if not realm_id or not access_token:
                    raise ValueError("quickbooks connector requires payload.realm_id and payload.access_token.")
                response = requests.get(
                    f"https://quickbooks.api.intuit.com/v3/company/{realm_id}/query",
                    params={"query": query, "minorversion": str(config.get("minorversion") or "75")},
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json",
                    },
                    timeout=30,
                )
                response.raise_for_status()
                payload = response.json()
                query_response = payload.get("QueryResponse") or {}
                rows = query_response.get("Invoice") or query_response.get("SalesReceipt") or []
                return self._rows_to_df(rows, connector_type=key)

            if key == "hubspot":
                access_token = str(config.get("access_token") or "").strip()
                object_type = str(config.get("object_type") or "deals").strip()
                limit = int(config.get("limit") or 200)
                if not access_token:
                    raise ValueError("hubspot connector requires payload.access_token.")
                response = requests.get(
                    f"https://api.hubapi.com/crm/v3/objects/{object_type}",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params={"limit": max(1, min(limit, 200))},
                    timeout=30,
                )
                response.raise_for_status()
                payload = response.json()
                rows = payload.get("results") or []
                return self._rows_to_df(rows, connector_type=key)

            if key == "salesforce":
                instance_url = str(config.get("instance_url") or "").strip().rstrip("/")
                access_token = str(config.get("access_token") or "").strip()
                soql = str(config.get("soql") or "SELECT Id, Name, Amount, CloseDate FROM Opportunity LIMIT 1000").strip()
                if not instance_url or not access_token:
                    raise ValueError("salesforce connector requires payload.instance_url and payload.access_token.")
                response = requests.get(
                    f"{instance_url}/services/data/v59.0/query",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params={"q": soql},
                    timeout=30,
                )
                response.raise_for_status()
                payload = response.json()
                rows = payload.get("records") or []
                return self._rows_to_df(rows, connector_type=key)

            if key in {"snowflake", "bigquery"}:
                connection_uri = str(config.get("connection_uri") or "").strip()
                query = str(config.get("query") or "").strip()
                if not connection_uri or not query:
                    raise ValueError(f"{key} connector requires payload.connection_uri and payload.query.")
                engine = create_engine(connection_uri)
                return pd.read_sql_query(query, engine)

            raise ValueError(f"Unsupported connector_type '{connector_type}'.")
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._connector_error(connector_type, exc) from exc

    def detect_schema(self, *, connector_type: str, config: Dict[str, Any]) -> Dict[str, Any]:
        df = self._fetch_from_connector(connector_type=connector_type, config=config)
        return {
            "connector_type": connector_type,
            "row_count": int(len(df)),
            "columns": [str(col) for col in df.columns.tolist()],
            "dtypes": {str(k): str(v) for k, v in df.dtypes.to_dict().items()},
            "preview_rows": redact_secret_payload(
                df.head(10).where(pd.notnull(df), None).to_dict(orient="records")
            ),
        }

    def run_ingestion(
        self,
        *,
        company_id: int,
        connector_type: str,
        config: Dict[str, Any],
        source_name: str,
        connector_registry_id: int | None = None,
        refresh_warehouse: bool = True,
    ) -> Dict[str, Any]:
        connector_row = self._connector_row(company_id=company_id, connector_registry_id=connector_registry_id)
        trace_id, retries_remaining = self._current_retry_context()
        trace_id = trace_id or build_trace_id(
            connector_type=connector_type,
            connector_registry_id=connector_registry_id,
            prefix="sync",
        )
        current_stage = "sync_initialization"
        if connector_row is not None:
            self._update_connector_status(connector_row, "syncing")
            self._upsert_health(
                connector_registry_id=int(connector_row.id),
                company_id=company_id,
                connector_type=connector_type,
                status="configured",
                details={
                    "lifecycle_state": "SYNCING",
                    "stage": current_stage,
                    "source_name": source_name,
                    "trace_id": trace_id,
                },
            )

        try:
            current_stage = "entity_synchronization"
            df = self._fetch_from_connector(connector_type=connector_type, config=config)
            stream_ingestion = EventStreamService.publish_ingestion_event(
                company_id=company_id,
                source_name=source_name,
                event_type="ingestion.connector.received",
                payload={
                    "connector_type": connector_type,
                    "rows_received": int(len(df)),
                },
            )
            result = ingest_sales_dataframe(
                db=self.db,
                company_id=company_id,
                df=df,
                source_type=connector_type,
                source_name=source_name,
            )
            warehouse = None
            recompute_event = None
            instant_insight = None
            if refresh_warehouse:
                current_stage = "post_sync_modeling"
                warehouse = {
                    "daily_revenue": recompute_daily_revenue(self.db, company_id),
                    "kpi_snapshot": generate_kpi_snapshot(self.db, company_id),
                }
                instant_insight = InstantInsightPipelineService(self.db).run(
                    company_id=company_id,
                    reason="connector_ingestion_refresh",
                )
                recompute_event = EventRecalculationService.request_intelligence_recompute(
                    db=self.db,
                    company_id=company_id,
                    reason="connector_ingestion",
                    payload={
                        "connector_type": connector_type,
                        "source_name": source_name,
                    },
                    submitted_by="connector-ingestion:fallback",
                )
            stream_analytics = EventStreamService.publish_analytics_update(
                company_id=company_id,
                update_type="analytics.ingestion.completed",
                payload={
                    "connector_type": connector_type,
                    "source_name": source_name,
                    "rows_received": int(len(df)),
                    "warehouse_refreshed": bool(refresh_warehouse),
                },
            )
            if connector_row is not None:
                self._update_connector_status(connector_row, "active")
                self._upsert_health(
                    connector_registry_id=int(connector_row.id),
                    company_id=company_id,
                    connector_type=connector_type,
                    status="healthy",
                    rows_processed_24h=int(len(df)),
                    details={
                        "lifecycle_state": "SYNC_COMPLETE",
                        "stage": "sync_complete",
                        "source_name": source_name,
                        "rows_received": int(len(df)),
                        "ingestion_run_id": (result.get("ingestion") or {}).get("ingestion_run_id"),
                        "trace_id": trace_id,
                    },
                )
            return {
                "company_id": company_id,
                "connector_type": connector_type,
                "source_name": source_name,
                "rows_received": int(len(df)),
                "ingestion": result,
                "warehouse_refresh": warehouse,
                "instant_insight": instant_insight,
                "intelligence_recompute_event": recompute_event,
                "stream": {
                    "ingestion_event": stream_ingestion,
                    "analytics_update": stream_analytics,
                },
            }
        except Exception as exc:  # noqa: BLE001
            error_payload = serialize_connector_error(
                classify_connector_error(
                    connector_type=connector_type,
                    stage=current_stage,
                    exc=exc,
                    trace_id=trace_id,
                    retries_remaining=retries_remaining,
                )
            )
            if connector_row is not None:
                lifecycle_state = "RETRYING" if retries_remaining > 0 else "SYNC_FAILED"
                connector_status = "retrying" if retries_remaining > 0 else "failed"
                health_status = "degraded" if retries_remaining > 0 else "failed"
                self._update_connector_status(connector_row, connector_status)
                self._upsert_health(
                    connector_registry_id=int(connector_row.id),
                    company_id=company_id,
                    connector_type=connector_type,
                    status=health_status,
                    last_error_message=str(error_payload.get("message") or exc),
                    details={
                        "lifecycle_state": lifecycle_state,
                        "stage": current_stage,
                        "source_name": source_name,
                        "trace_id": trace_id,
                        "error": error_payload,
                        "retrying": retries_remaining > 0,
                        "retries_remaining": retries_remaining,
                    },
                )
            raise

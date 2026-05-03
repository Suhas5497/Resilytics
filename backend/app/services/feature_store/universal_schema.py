from __future__ import annotations

from typing import Any, Dict, List


CANONICAL_FIELD_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "field": "company_id",
        "type": "integer",
        "required": True,
        "description": "Tenant identifier used for strict multi-tenant isolation.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "timestamp",
        "type": "datetime",
        "required": True,
        "description": "Transaction or event timestamp (UTC preferred).",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "revenue_amount",
        "type": "float",
        "required": True,
        "description": "Recognized or booked revenue amount for the event row.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "quantity",
        "type": "float",
        "required": True,
        "description": "Units sold, seats billed, or equivalent quantity measure.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "price_per_unit",
        "type": "float",
        "required": True,
        "description": "Per-unit price before/after discount depending on source policy.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "sku_id",
        "type": "string",
        "required": True,
        "description": "SKU, plan, or product identifier used for concentration analysis.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "customer_id",
        "type": "string",
        "required": False,
        "description": "Customer or account identifier used for churn/exposure intelligence.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "region",
        "type": "string",
        "required": True,
        "description": "Geographic area (city/state/country) used for exposure risk.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "channel",
        "type": "string",
        "required": True,
        "description": "Sales channel (online, retail, partner, direct, etc.).",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "cost",
        "type": "float",
        "required": False,
        "description": "Cost amount to derive margin intelligence.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
        "note": "Mapped into margin when available.",
    },
    {
        "field": "margin",
        "type": "float",
        "required": False,
        "description": "Row-level gross margin amount.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
    {
        "field": "currency",
        "type": "string",
        "required": False,
        "description": "Currency code, defaulting to USD when absent.",
        "domains": ["ecommerce", "saas", "retail", "b2b"],
    },
]


DOMAIN_MAPPING_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "ecommerce": {
        "description": "Order-centric transaction schema.",
        "mapping": {
            "timestamp": {"candidates": ["order_date", "created_at", "Order Date"]},
            "sku_id": {"candidates": ["product_name", "sku", "Product"]},
            "quantity": {"candidates": ["quantity", "qty", "Quantity Ordered"]},
            "price_per_unit": {"candidates": ["unit_price", "price", "Price Each"]},
            "revenue_amount": {
                "candidates": ["sales", "revenue", "Sales"],
                "expression": "`price` * `quantity`",
            },
            "region": {"candidates": ["city", "region", "location"]},
            "channel": {"candidates": ["channel", "source"]},
            "customer_id": {"candidates": ["customer_id", "customer"]},
            "currency": {"candidates": ["currency"]},
            "margin": {"candidates": ["margin", "margin_amount"]},
        },
    },
    "saas": {
        "description": "Subscription and billing event schema.",
        "mapping": {
            "timestamp": {"candidates": ["invoice_date", "event_time", "timestamp"]},
            "sku_id": {"candidates": ["plan_id", "product_id", "plan_name"]},
            "quantity": {"candidates": ["seats", "licenses", "quantity"]},
            "price_per_unit": {"candidates": ["price_per_seat", "unit_price"]},
            "revenue_amount": {"candidates": ["mrr", "arr", "invoice_amount", "revenue"]},
            "region": {"candidates": ["billing_country", "region", "geo"]},
            "channel": {"candidates": ["sales_channel", "channel"]},
            "customer_id": {"candidates": ["account_id", "customer_id"]},
            "currency": {"candidates": ["currency"]},
            "margin": {"candidates": ["margin", "gross_profit"]},
        },
    },
    "retail": {
        "description": "POS transaction schema.",
        "mapping": {
            "timestamp": {"candidates": ["txn_time", "transaction_date", "timestamp"]},
            "sku_id": {"candidates": ["item_code", "sku", "product"]},
            "quantity": {"candidates": ["units", "quantity"]},
            "price_per_unit": {"candidates": ["unit_price", "price"]},
            "revenue_amount": {"candidates": ["sales_amount", "net_sales", "revenue"]},
            "region": {"candidates": ["store_city", "store_region", "location"]},
            "channel": {"candidates": ["store_type", "channel"]},
            "customer_id": {"candidates": ["loyalty_id", "customer_id"]},
            "currency": {"candidates": ["currency"]},
            "margin": {"candidates": ["margin", "gross_margin"]},
        },
    },
}


SUPPORTED_CONNECTOR_TYPES: List[Dict[str, str]] = [
    {"key": "csv_upload", "label": "CSV Upload"},
    {"key": "excel_upload", "label": "Excel Upload"},
    {"key": "rows_inline", "label": "Inline Rows (API)"},
    {"key": "postgresql", "label": "PostgreSQL Connector"},
    {"key": "mysql", "label": "MySQL Connector"},
    {"key": "rest_api", "label": "REST API Connector"},
    {"key": "shopify", "label": "Shopify Connector"},
    {"key": "stripe", "label": "Stripe Connector"},
    {"key": "quickbooks", "label": "QuickBooks Connector"},
    {"key": "hubspot", "label": "HubSpot Connector"},
    {"key": "salesforce", "label": "Salesforce Connector"},
    {"key": "snowflake", "label": "Snowflake Connector"},
    {"key": "bigquery", "label": "BigQuery Connector"},
]


def universal_schema_payload() -> Dict[str, Any]:
    return {
        "schema_version": "RESILYTICS_CANONICAL_v2",
        "canonical_fields": CANONICAL_FIELD_DEFINITIONS,
        "domain_templates": DOMAIN_MAPPING_TEMPLATES,
        "supported_connectors": SUPPORTED_CONNECTOR_TYPES,
    }

from __future__ import annotations

from typing import Any, Dict


CONNECTOR_SCHEMA_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "shopify": {
        "source_object": "orders",
        "auth": {
            "mode": "oauth",
            "label": "OAuth or offline admin token",
            "supports_refresh": False,
            "required_scopes": ["read_orders"],
            "long_lived_token": True,
        },
        "mapping": {
            "timestamp": {"candidates": ["created_at", "processed_at", "order_date", "Order Date"]},
            "sku_id": {"candidates": ["sku", "line_items.sku", "title", "Product"]},
            "quantity": {"candidates": ["quantity", "line_items.quantity", "Quantity Ordered"]},
            "price_per_unit": {"candidates": ["price", "line_items.price", "Price Each"]},
            "revenue_amount": {"candidates": ["total_price", "line_items.price"], "expression": "`price` * `quantity`"},
            "customer_id": {"candidates": ["customer.id", "customer_id"]},
            "region": {"candidates": ["shipping_address.city", "city", "region"]},
            "channel": {"candidates": ["source_name", "channel"]},
            "currency": {"candidates": ["currency"]},
        },
    },
    "stripe": {
        "source_object": "charges",
        "auth": {
            "mode": "token",
            "label": "Secret API key",
            "supports_refresh": False,
            "required_scopes": [],
            "long_lived_token": True,
        },
        "mapping": {
            "timestamp": {"candidates": ["created", "timestamp", "invoice_date"]},
            "sku_id": {"candidates": ["product", "description", "sku_id"]},
            "quantity": {"candidates": ["quantity"], "default": 1},
            "price_per_unit": {"candidates": ["amount", "unit_price"]},
            "revenue_amount": {"candidates": ["amount", "amount_captured"]},
            "customer_id": {"candidates": ["customer", "customer_id"]},
            "region": {"candidates": ["billing_details.address.city", "city", "region"]},
            "channel": {"candidates": ["payment_method_details.type", "channel"]},
            "currency": {"candidates": ["currency"]},
        },
    },
    "quickbooks": {
        "source_object": "invoice",
        "auth": {
            "mode": "oauth",
            "label": "OAuth 2.0",
            "supports_refresh": True,
            "required_scopes": ["com.intuit.quickbooks.accounting"],
            "long_lived_token": False,
        },
        "mapping": {
            "timestamp": {"candidates": ["TxnDate", "txn_date", "created_at"]},
            "sku_id": {"candidates": ["Line.ItemRef.name", "item_name", "sku_id"]},
            "quantity": {"candidates": ["Line.Qty", "quantity"], "default": 1},
            "price_per_unit": {"candidates": ["Line.UnitPrice", "unit_price"]},
            "revenue_amount": {"candidates": ["TotalAmt", "line_amount", "revenue"]},
            "customer_id": {"candidates": ["CustomerRef.value", "customer_id"]},
            "region": {"candidates": ["BillAddr.City", "city", "region"]},
            "channel": {"candidates": ["SalesTermRef.name", "channel"]},
            "currency": {"candidates": ["CurrencyRef.value", "currency"]},
        },
    },
    "hubspot": {
        "source_object": "deals",
        "auth": {
            "mode": "oauth",
            "label": "OAuth 2.0 or private app token",
            "supports_refresh": True,
            "required_scopes": ["crm.objects.deals.read"],
            "long_lived_token": False,
        },
        "mapping": {
            "timestamp": {"candidates": ["createdAt", "closedate", "timestamp"]},
            "sku_id": {"candidates": ["dealname", "product_name", "sku_id"]},
            "quantity": {"candidates": ["quantity"], "default": 1},
            "price_per_unit": {"candidates": ["amount", "unit_price"]},
            "revenue_amount": {"candidates": ["amount", "revenue_amount"]},
            "customer_id": {"candidates": ["hs_object_id", "company_id", "customer_id"]},
            "region": {"candidates": ["city", "region", "country"]},
            "channel": {"candidates": ["source", "channel"]},
            "currency": {"candidates": ["deal_currency_code", "currency"]},
        },
    },
    "salesforce": {
        "source_object": "opportunity",
        "auth": {
            "mode": "oauth",
            "label": "OAuth 2.0",
            "supports_refresh": True,
            "required_scopes": ["api"],
            "long_lived_token": False,
        },
        "mapping": {
            "timestamp": {"candidates": ["CloseDate", "CreatedDate", "timestamp"]},
            "sku_id": {"candidates": ["Product2.Name", "Name", "sku_id"]},
            "quantity": {"candidates": ["Quantity", "quantity"], "default": 1},
            "price_per_unit": {"candidates": ["UnitPrice", "Amount"]},
            "revenue_amount": {"candidates": ["Amount", "revenue_amount"]},
            "customer_id": {"candidates": ["AccountId", "customer_id"]},
            "region": {"candidates": ["BillingCity", "city", "region"]},
            "channel": {"candidates": ["LeadSource", "channel"]},
            "currency": {"candidates": ["CurrencyIsoCode", "currency"]},
        },
    },
    "postgresql": {
        "source_object": "query_result",
        "auth": {"mode": "database_credentials", "label": "Database credentials", "supports_refresh": False, "required_scopes": []},
        "mapping": {},
    },
    "mysql": {
        "source_object": "query_result",
        "auth": {"mode": "database_credentials", "label": "Database credentials", "supports_refresh": False, "required_scopes": []},
        "mapping": {},
    },
    "snowflake": {
        "source_object": "query_result",
        "auth": {"mode": "warehouse_credentials", "label": "Warehouse credentials", "supports_refresh": False, "required_scopes": []},
        "mapping": {},
    },
    "bigquery": {
        "source_object": "query_result",
        "auth": {"mode": "warehouse_credentials", "label": "Warehouse credentials", "supports_refresh": False, "required_scopes": []},
        "mapping": {},
    },
    "csv_upload": {
        "source_object": "file_upload",
        "auth": {"mode": "none", "label": "Direct upload", "supports_refresh": False, "required_scopes": []},
        "mapping": {},
    },
    "excel_upload": {
        "source_object": "file_upload",
        "auth": {"mode": "none", "label": "Direct upload", "supports_refresh": False, "required_scopes": []},
        "mapping": {},
    },
}

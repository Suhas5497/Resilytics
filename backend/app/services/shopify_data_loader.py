import requests
from datetime import datetime
from urllib.parse import urlparse

import pandas as pd
from sqlalchemy.orm import Session

from app.services.platform.secret_manager import SecretManager
from app.services.warehouse.ingestion_service import ingest_sales_dataframe


class ShopifyDataLoader:

    def __init__(self, store_url: str, access_token: str):
        self.store_url = store_url
        self.access_token = access_token

    @classmethod
    def from_encrypted_credentials(cls, *, store_url: str, encrypted_credentials: str) -> "ShopifyDataLoader":
        credentials = SecretManager.from_env().decrypt_json(
            encrypted_credentials,
            default={},
            allow_legacy=True,
        )
        access_token = str((credentials or {}).get("access_token") or "").strip()
        if not access_token:
            raise ValueError("Shopify access token is missing from encrypted credentials.")
        return cls(store_url=store_url, access_token=access_token)

    def fetch_orders(self):
        parsed = urlparse(self.store_url if "://" in self.store_url else f"https://{self.store_url}")
        host = parsed.netloc or parsed.path
        host = host.strip().lower()
        if not host.endswith(".myshopify.com"):
            raise ValueError("Invalid Shopify store URL. Expected a *.myshopify.com domain.")

        url = f"https://{host}/admin/api/2023-10/orders.json?status=any&limit=250"

        headers = {
            "X-Shopify-Access-Token": self.access_token
        }

        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()

        return response.json().get("orders", [])

    def store_orders(self, company_id: int, db: Session):
        orders = self.fetch_orders()
        rows = []

        for order in orders:
            order_date = datetime.fromisoformat(order["created_at"].replace("Z", "+00:00"))

            for item in order.get("line_items", []):
                quantity = float(item.get("quantity", 0) or 0)
                price_each = float(item.get("price", 0) or 0)
                rows.append(
                    {
                        "Product": item.get("title", "Unknown"),
                        "Quantity Ordered": quantity,
                        "Price Each": price_each,
                        "Order Date": order_date.isoformat(),
                        "Sales": price_each * quantity,
                        "City": (order.get("shipping_address") or {}).get("city", "Unknown"),
                    }
                )

        if not rows:
            return {"rows_inserted": 0, "rows_skipped": 0}

        df = pd.DataFrame(rows)
        return ingest_sales_dataframe(db, company_id, df, source_type="shopify")

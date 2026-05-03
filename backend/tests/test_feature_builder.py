import pandas as pd

from app.services.feature_store.feature_builder import CanonicalFeatureBuilder, CompanySchemaAdapter


def test_shopify_apps_mapping_and_derivation():
    df = pd.DataFrame(
        {
            "id": ["app-1", "app-2"],
            "title": ["App One", "App Two"],
            "reviews_count": [10, 25],
            "price": ["$9.99/month", "Free"],
            "country": ["US", "IN"],
        }
    )

    builder = CanonicalFeatureBuilder()
    result = builder.build(
        company_id=1,
        raw_df=df,
        source_type="shopify_apps",
        strict=False,
    )

    out = result.canonical_df
    assert not out.empty
    assert "timestamp" in out.columns
    assert out["timestamp"].notna().all()
    assert out["sku_id"].notna().all()
    assert out["quantity"].notna().all()
    assert out["price_per_unit"].notna().all()
    assert out["region"].notna().all()


def test_company_mapping_keeps_default_fallback_candidates():
    df = pd.DataFrame(
        [
            {
                "Order Date": "2026-01-01 10:30:00",
                "Product": "SKU-ALPHA",
                "Quantity Ordered": 3,
                "Price Each": 120.5,
                "Sales": 361.5,
                "City": "New York",
            }
        ]
    )

    CompanySchemaAdapter._registry.clear()
    CompanySchemaAdapter.register(
        company_id=7,
        source_type="csv",
        canonical_to_raw_mapping={
            "timestamp": {"candidates": ["LegacyDate"]},
            "sku_id": {"candidates": ["LegacySku"]},
            "quantity": {"candidates": ["LegacyQty"]},
            "price_per_unit": {"candidates": ["LegacyPrice"]},
            "revenue_amount": {"candidates": ["LegacyRevenue"]},
            "region": {"candidates": ["LegacyRegion"]},
        },
    )

    builder = CanonicalFeatureBuilder()
    result = builder.build(
        company_id=7,
        raw_df=df,
        source_type="csv",
        strict=False,
    )

    assert result.validation.is_valid is True
    assert len(result.canonical_df.index) == 1
    assert result.canonical_df.loc[0, "sku_id"] == "SKU-ALPHA"
    assert result.applied_mapping["timestamp"]["candidates"][:2] == ["LegacyDate", "Order Date"]

from app.services.feature_store.auto_schema_detection_service import AutoSchemaDetectionService


def test_auto_schema_detection_infers_core_fields():
    rows = [
        {
            "order_date": "2026-03-01",
            "product_name": "Alpha",
            "price": 12.5,
            "quantity": 2,
            "customer_id": "c1",
            "city": "Bengaluru",
        },
        {
            "order_date": "2026-03-02",
            "product_name": "Beta",
            "price": 8.0,
            "quantity": 3,
            "customer_id": "c2",
            "city": "Mumbai",
        },
    ]

    result = AutoSchemaDetectionService().detect(sample_rows=rows, connector_type="csv_upload")
    mapping = result["auto_mapping"]

    assert "timestamp" in mapping
    assert "sku_id" in mapping
    assert "quantity" in mapping
    assert "revenue_amount" in mapping
    assert result["mapping_confidence"]["timestamp"] > 0.5


def test_auto_schema_detection_keeps_currency_separate_from_timestamp():
    rows = [
        {
            "OrderDate": "2026-03-01",
            "ProductName": "Alpha",
            "Units": 2,
            "UnitPrice": 12.5,
            "CurrencyCode": "USD",
            "City": "Bengaluru",
        },
        {
            "OrderDate": "2026-03-02",
            "ProductName": "Beta",
            "Units": 3,
            "UnitPrice": 8.0,
            "CurrencyCode": "EUR",
            "City": "Mumbai",
        },
    ]

    result = AutoSchemaDetectionService().detect(sample_rows=rows, connector_type="csv_upload")
    mapping = result["auto_mapping"]

    assert mapping["timestamp"]["candidates"] == ["OrderDate"]
    assert mapping["currency"]["candidates"] == ["CurrencyCode"]
    assert mapping["price_per_unit"]["candidates"] == ["UnitPrice"]


def test_auto_schema_detection_reviews_ambiguous_quantity_columns():
    rows = [
        {
            "OrderDate": "2026-03-01",
            "ProductName": "Alpha",
            "Units": 2,
            "Seats": 2,
            "UnitPrice": 12.5,
            "CurrencyCode": "USD",
            "City": "Bengaluru",
        },
        {
            "OrderDate": "2026-03-02",
            "ProductName": "Beta",
            "Units": 3,
            "Seats": 3,
            "UnitPrice": 8.0,
            "CurrencyCode": "EUR",
            "City": "Mumbai",
        },
    ]

    result = AutoSchemaDetectionService().detect(sample_rows=rows, connector_type="csv_upload")

    assert "quantity" in result["review_required"]
    assert "quantity" not in result["auto_mapping"]

from app.services.warehouse.ingestion_service import _sales_row_hash


def test_sales_row_hash_is_deterministic():
    row = {
        "company_id": 1,
        "product_id": 10,
        "region_id": 20,
        "time_id": 30,
        "quantity": 2.0,
        "price_per_unit": 4.5,
        "sales_amount": 9.0,
    }
    assert _sales_row_hash(row) == _sales_row_hash(dict(row))


def test_sales_row_hash_changes_with_hour_bucket():
    base = {
        "company_id": 1,
        "product_id": 10,
        "region_id": 20,
        "time_id": 30,
        "hour_of_day": 10,
        "quantity": 2.0,
        "price_per_unit": 4.5,
        "sales_amount": 9.0,
    }
    changed = dict(base)
    changed["hour_of_day"] = 11
    assert _sales_row_hash(base) != _sales_row_hash(changed)

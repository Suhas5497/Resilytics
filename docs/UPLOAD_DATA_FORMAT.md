# Resilytics Upload Data Format (CSV and Excel)

The upload pipeline now accepts:

- `.csv`
- `.xlsx`
- `.xls`

Use:

- `POST /api/v1/kpi/warehouse/upload-file?analyze=true`
- `POST /api/v1/kpi/warehouse/upload-csv?analyze=true` (legacy alias)

Template download:

- `GET /api/v1/kpi/warehouse/upload-template?format=csv`
- `GET /api/v1/kpi/warehouse/upload-template?format=xlsx`

## Recommended Columns

Use these headers for best compatibility:

- `Order Date`
- `Product`
- `Quantity Ordered`
- `Price Each`
- `Sales`
- `Margin`
- `Discount Rate`
- `Marketing Spend`
- `City`
- `channel`
- `currency`
- `customer_id`

## Minimum Required Business Fields

Mapped canonical fields that must be derivable:

- `timestamp` (for example `Order Date`)
- `sku_id` (for example `Product`)
- `quantity` (for example `Quantity Ordered`)
- `price_per_unit` (for example `Price Each`)
- `revenue_amount` (for example `Sales`)
- `region` (for example `City`)

## Notes

- Max upload size is controlled by `MAX_CONTENT_LENGTH_BYTES` (default 5 MB).
- First sheet is used for Excel files.
- After upload, backend returns ingestion + analysis payload (snapshot, growth, trend, top products, city revenue).

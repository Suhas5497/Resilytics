from dataclasses import dataclass
from typing import Dict, List

import pandas as pd


CANONICAL_COLUMNS: List[str] = [
    "timestamp",
    "sku_id",
    "quantity",
    "price_per_unit",
    "revenue_amount",
    "margin",
    "discount_rate",
    "marketing_spend",
    "region",
    "channel",
    "currency",
    "customer_id",
]

REQUIRED_CANONICAL_COLUMNS: List[str] = [
    "timestamp",
    "sku_id",
    "quantity",
    "price_per_unit",
    "revenue_amount",
    "region",
    "channel",
]

NUMERIC_COLUMNS: List[str] = [
    "quantity",
    "price_per_unit",
    "revenue_amount",
    "margin",
    "discount_rate",
    "marketing_spend",
]

STRING_COLUMNS: List[str] = [
    "sku_id",
    "region",
    "channel",
    "currency",
    "customer_id",
]


@dataclass
class CanonicalValidationResult:
    is_valid: bool
    errors: List[str]
    warnings: List[str]
    row_count_input: int
    row_count_output: int
    null_ratio_by_required_field: Dict[str, float]

    def as_dict(self) -> Dict:
        return {
            "is_valid": self.is_valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "row_count_input": self.row_count_input,
            "row_count_output": self.row_count_output,
            "null_ratio_by_required_field": self.null_ratio_by_required_field,
        }


def ensure_canonical_columns(df: pd.DataFrame) -> pd.DataFrame:
    aligned = df.copy()
    for col in CANONICAL_COLUMNS:
        if col not in aligned.columns:
            aligned[col] = None
    return aligned[CANONICAL_COLUMNS]


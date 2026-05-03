from __future__ import annotations

from pathlib import Path
from typing import Optional

import pandas as pd

from app.database import SessionLocal
from app.services.warehouse.ingestion_service import ingest_sales_dataframe


def _resolve_default_csv() -> Path:
    candidates = [
        Path("/code/app/data/sales.csv"),
        Path(__file__).resolve().parent / "data" / "sales.csv",
    ]
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    raise FileNotFoundError("sales.csv not found in expected locations.")


def load_sales_data(company_id: int = 1, csv_path: Optional[str] = None):
    source = Path(csv_path) if csv_path else _resolve_default_csv()
    if not source.exists():
        raise FileNotFoundError(f"CSV file not found: {source}")

    db = SessionLocal()
    try:
        df = pd.read_csv(source, low_memory=False)
        return ingest_sales_dataframe(
            db=db,
            company_id=company_id,
            df=df,
            source_type="csv",
            source_name=source.name,
        )
    finally:
        db.close()


if __name__ == "__main__":
    print(load_sales_data())

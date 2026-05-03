from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from app.services.ingestion.connector_templates import CONNECTOR_SCHEMA_TEMPLATES


SEMANTIC_KEYWORDS: Dict[str, List[str]] = {
    "timestamp": ["timestamp", "date", "time", "created", "order_date", "invoice", "txn"],
    "sku_id": ["sku", "product", "item", "plan", "name", "title"],
    "quantity": ["quantity", "qty", "units", "seats", "licenses", "count"],
    "price_per_unit": ["price", "unit", "rate", "unit_price", "unitprice"],
    "revenue_amount": ["revenue", "sales", "amount", "total", "mrr", "arr", "gmv"],
    "customer_id": ["customer", "account", "buyer", "merchant", "client", "user"],
    "region": ["city", "state", "region", "country", "geo", "location"],
    "channel": ["channel", "source", "platform", "origin"],
    "currency": ["currency", "iso", "ccy"],
}

FIELD_PRIORITY: List[str] = [
    "timestamp",
    "sku_id",
    "quantity",
    "price_per_unit",
    "revenue_amount",
    "region",
    "customer_id",
    "channel",
    "currency",
]

AUTO_MAP_MIN_CONFIDENCE: Dict[str, float] = {
    "timestamp": 0.72,
    "sku_id": 0.66,
    "quantity": 0.72,
    "price_per_unit": 0.72,
    "revenue_amount": 0.68,
    "region": 0.62,
    "customer_id": 0.62,
    "channel": 0.66,
    "currency": 0.74,
}

AUTO_MAP_AMBIGUITY_MARGIN: Dict[str, float] = {
    "timestamp": 0.08,
    "sku_id": 0.07,
    "quantity": 0.08,
    "price_per_unit": 0.08,
    "revenue_amount": 0.08,
    "region": 0.06,
    "customer_id": 0.06,
    "channel": 0.06,
    "currency": 0.06,
}


@dataclass
class MappingCandidate:
    source_column: str
    canonical_field: str
    confidence: float
    evidence: Dict[str, Any]


class AutoSchemaDetectionService:
    """
    Infers canonical field mappings from raw tabular data with confidence scores.
    """

    @staticmethod
    def _to_df(rows: List[Dict[str, Any]]) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame(rows)

    @staticmethod
    def _norm(text: str) -> str:
        return "".join(ch if ch.isalnum() else "_" for ch in text.lower()).strip("_")

    @staticmethod
    def _name_match_score(column_name: str, canonical_field: str) -> float:
        norm_col = AutoSchemaDetectionService._norm(column_name)
        tokens = SEMANTIC_KEYWORDS.get(canonical_field, [])
        if norm_col == canonical_field:
            return 1.0
        if canonical_field in norm_col:
            return 0.92
        best = 0.0
        for token in tokens:
            if token in norm_col:
                token_len = max(1, len(token))
                best = max(best, min(0.9, 0.45 + (token_len / max(6.0, len(norm_col) + 0.1))))
        return best

    @staticmethod
    def _to_datetime(series: pd.Series) -> pd.Series:
        try:
            return pd.to_datetime(series, errors="coerce", format="mixed")
        except TypeError:
            return pd.to_datetime(series, errors="coerce")

    @staticmethod
    def _series_type_score(series: pd.Series, canonical_field: str) -> float:
        if series.empty:
            return 0.0
        sample = series.dropna()
        if sample.empty:
            return 0.0

        if canonical_field == "timestamp":
            parsed = AutoSchemaDetectionService._to_datetime(sample)
            return float(parsed.notna().mean())

        numeric = pd.to_numeric(sample, errors="coerce")
        numeric_ratio = float(numeric.notna().mean())
        text_ratio = float(sample.astype("string").str.len().gt(0).mean())

        if canonical_field in {"quantity", "price_per_unit", "revenue_amount"}:
            return numeric_ratio
        if canonical_field in {"customer_id", "sku_id", "region", "channel", "currency"}:
            return text_ratio
        return 0.0

    @staticmethod
    def _value_pattern_score(series: pd.Series, canonical_field: str) -> float:
        if series.empty:
            return 0.0
        sample = series.dropna().astype("string")
        if sample.empty:
            return 0.0

        unique_ratio = float(sample.nunique(dropna=True) / max(1, len(sample)))
        mean_len = float(sample.str.len().mean() or 0.0)

        if canonical_field == "currency":
            ratio = float(sample.str.fullmatch(r"[A-Za-z]{3}").fillna(False).mean())
            return ratio
        if canonical_field == "customer_id":
            return min(1.0, 0.3 + unique_ratio * 0.8)
        if canonical_field == "sku_id":
            alpha_ratio = float(sample.str.contains(r"[A-Za-z]", regex=True).fillna(False).mean())
            return min(1.0, 0.25 + unique_ratio * 0.4 + alpha_ratio * 0.35)
        if canonical_field == "region":
            alpha_ratio = float(sample.str.contains(r"[A-Za-z]", regex=True).fillna(False).mean())
            return min(1.0, 0.3 + alpha_ratio * 0.6)
        if canonical_field in {"revenue_amount", "price_per_unit", "quantity"}:
            numeric = pd.to_numeric(sample, errors="coerce")
            positive_ratio = (
                float((numeric.fillna(0) > 0).mean())
                if not numeric.empty
                else 0.0
            )
            return min(1.0, 0.2 + positive_ratio * 0.8)
        if canonical_field == "timestamp":
            parsed = AutoSchemaDetectionService._to_datetime(sample)
            return float(parsed.notna().mean())
        if canonical_field == "channel":
            return min(1.0, 0.3 + max(0.0, 1.0 - unique_ratio) * 0.7)
        return min(1.0, mean_len / 20.0)

    @staticmethod
    def _distribution_score(series: pd.Series, canonical_field: str) -> float:
        sample = series.dropna()
        if sample.empty:
            return 0.0

        if canonical_field == "quantity":
            numeric = pd.to_numeric(sample, errors="coerce")
            valid = numeric.dropna()
            if valid.empty:
                return 0.0
            integer_like = float((valid.round(0) == valid).mean())
            return min(1.0, 0.2 + integer_like * 0.8)
        if canonical_field == "price_per_unit":
            numeric = pd.to_numeric(sample, errors="coerce").dropna()
            if numeric.empty:
                return 0.0
            return 0.8 if float((numeric > 0).mean()) > 0.8 else 0.4
        if canonical_field == "revenue_amount":
            numeric = pd.to_numeric(sample, errors="coerce").dropna()
            if numeric.empty:
                return 0.0
            return 0.85 if float((numeric > 0).mean()) > 0.85 else 0.5
        return 0.6

    @staticmethod
    def _connector_template_bonus(
        *,
        connector_type: str | None,
        source_column: str,
        canonical_field: str,
    ) -> float:
        if not connector_type:
            return 0.0
        template = CONNECTOR_SCHEMA_TEMPLATES.get(connector_type.lower(), {})
        mapping = template.get("mapping") or {}
        spec = mapping.get(canonical_field)
        if not isinstance(spec, dict):
            return 0.0
        candidates = [str(v).lower() for v in (spec.get("candidates") or [])]
        normalized = source_column.lower()
        if any(c in normalized or normalized in c for c in candidates):
            return 0.15
        return 0.0

    @classmethod
    def _score_candidate(
        cls,
        *,
        source_column: str,
        series: pd.Series,
        canonical_field: str,
        connector_type: str | None,
    ) -> MappingCandidate:
        name_score = cls._name_match_score(source_column, canonical_field)
        type_score = cls._series_type_score(series, canonical_field)
        pattern_score = cls._value_pattern_score(series, canonical_field)
        dist_score = cls._distribution_score(series, canonical_field)
        bonus = cls._connector_template_bonus(
            connector_type=connector_type,
            source_column=source_column,
            canonical_field=canonical_field,
        )
        confidence = (
            (0.40 * name_score)
            + (0.25 * type_score)
            + (0.20 * pattern_score)
            + (0.10 * dist_score)
            + bonus
        )
        confidence = max(0.0, min(0.99, confidence))
        return MappingCandidate(
            source_column=source_column,
            canonical_field=canonical_field,
            confidence=round(confidence, 4),
            evidence={
                "name_score": round(name_score, 4),
                "type_score": round(type_score, 4),
                "pattern_score": round(pattern_score, 4),
                "distribution_score": round(dist_score, 4),
                "connector_bonus": round(bonus, 4),
            },
        )

    @staticmethod
    def _derive_revenue_expression(
        *,
        selected_columns: Dict[str, str],
    ) -> Optional[Dict[str, Any]]:
        qty_col = selected_columns.get("quantity")
        price_col = selected_columns.get("price_per_unit")
        revenue_col = selected_columns.get("revenue_amount")
        if revenue_col:
            return {"candidates": [revenue_col]}
        if qty_col and price_col:
            return {"candidates": [], "expression": f"`{price_col}` * `{qty_col}`"}
        return None

    @staticmethod
    def _minimum_confidence(canonical_field: str) -> float:
        return float(AUTO_MAP_MIN_CONFIDENCE.get(canonical_field, 0.65))

    @staticmethod
    def _ambiguity_margin(canonical_field: str) -> float:
        return float(AUTO_MAP_AMBIGUITY_MARGIN.get(canonical_field, 0.06))

    def detect(
        self,
        *,
        sample_rows: List[Dict[str, Any]],
        connector_type: str | None = None,
    ) -> Dict[str, Any]:
        df = self._to_df(sample_rows)
        if df.empty:
            raise ValueError("Sample rows are required for auto schema detection.")

        candidates_by_field: Dict[str, List[MappingCandidate]] = {}
        for canonical_field in SEMANTIC_KEYWORDS:
            scores: List[MappingCandidate] = []
            for column in df.columns:
                score = self._score_candidate(
                    source_column=str(column),
                    series=df[column],
                    canonical_field=canonical_field,
                    connector_type=connector_type,
                )
                if score.confidence > 0.05:
                    scores.append(score)
            scores.sort(key=lambda x: x.confidence, reverse=True)
            candidates_by_field[canonical_field] = scores[:3]

        selected_columns: Dict[str, str] = {}
        mapping: Dict[str, Any] = {}
        mapping_confidence: Dict[str, float] = {}
        review_required: List[str] = []
        assigned_columns: set[str] = set()

        for canonical_field in FIELD_PRIORITY:
            candidates = candidates_by_field.get(canonical_field, [])
            if not candidates:
                if canonical_field in {"timestamp", "sku_id", "quantity", "price_per_unit", "region"}:
                    review_required.append(canonical_field)
                continue

            available_candidates = [candidate for candidate in candidates if candidate.source_column not in assigned_columns]
            if not available_candidates:
                review_required.append(canonical_field)
                continue

            best = available_candidates[0]
            second = available_candidates[1] if len(available_candidates) > 1 else None
            mapping_confidence[canonical_field] = best.confidence

            if best.confidence < self._minimum_confidence(canonical_field):
                review_required.append(canonical_field)
                continue

            if (
                second is not None
                and (best.confidence - second.confidence) < self._ambiguity_margin(canonical_field)
            ):
                review_required.append(canonical_field)
                continue

            selected_columns[canonical_field] = best.source_column
            assigned_columns.add(best.source_column)
            if canonical_field == "revenue_amount":
                continue
            mapping[canonical_field] = {"candidates": [best.source_column]}

        revenue_mapping = self._derive_revenue_expression(selected_columns=selected_columns)
        if revenue_mapping is not None:
            mapping["revenue_amount"] = revenue_mapping
            mapping_confidence["revenue_amount"] = max(
                mapping_confidence.get("revenue_amount", 0.0),
                0.88 if "expression" in revenue_mapping else mapping_confidence.get("revenue_amount", 0.0),
            )

        return {
            "connector_type": connector_type,
            "detected_columns": [str(col) for col in df.columns.tolist()],
            "auto_mapping": mapping,
            "mapping_confidence": mapping_confidence,
            "candidates": {
                field: [
                    {
                        "source_column": row.source_column,
                        "confidence": row.confidence,
                        "evidence": row.evidence,
                    }
                    for row in rows
                ]
                for field, rows in candidates_by_field.items()
            },
            "review_required": sorted(set(review_required)),
            "auto_accept_recommended": len(review_required) == 0,
        }

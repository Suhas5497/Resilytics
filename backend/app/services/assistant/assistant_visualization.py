from __future__ import annotations

import re
from typing import Any, Dict, List

from app.services.assistant.contracts import IntentResult, ToolExecutionResult


class AssistantVisualizationBuilder:
    """
    Builds chart-ready payloads for assistant responses.
    """

    PALETTE = [
        "#2dd4bf",
        "#38bdf8",
        "#818cf8",
        "#f59e0b",
        "#22c55e",
        "#f97316",
        "#e879f9",
        "#f43f5e",
    ]

    def build(
        self,
        *,
        message: str,
        intent: IntentResult,
        tool_results: List[ToolExecutionResult],
    ) -> List[Dict[str, Any]]:
        if not tool_results:
            return []

        normalized = self._normalize(message)
        tool_map = self._tool_map(tool_results)
        chart_type = self._chart_type(normalized, intent)

        if chart_type == "heatmap":
            heatmap = self._build_heatmap(tool_map)
            if heatmap:
                return [heatmap]

        if chart_type in {"pie", "donut"}:
            pie = self._build_pie(tool_map)
            if pie:
                return [pie]

        if chart_type == "scatter":
            scatter = self._build_scatter(tool_map)
            if scatter:
                return [scatter]

        if chart_type in {"line", "area", "bar"}:
            series = self._build_time_series(tool_map, chart_type=chart_type, query=normalized)
            if series:
                return [series]

        if intent.name == "risk_analysis":
            risk = self._build_risk_bar(tool_map)
            if risk:
                return [risk]

        # Auto mode fallback order.
        for builder in (
            lambda: self._build_time_series(tool_map, chart_type="line", query=normalized),
            lambda: self._build_pie(tool_map),
            lambda: self._build_risk_bar(tool_map),
            lambda: self._build_heatmap(tool_map),
        ):
            candidate = builder()
            if candidate:
                return [candidate]
        return []

    @staticmethod
    def _normalize(message: str) -> str:
        return re.sub(r"\s+", " ", (message or "").strip()).lower()

    @staticmethod
    def _tool_map(tool_results: List[ToolExecutionResult]) -> Dict[str, Dict[str, Any]]:
        return {
            item.tool: (item.data or {})
            for item in tool_results
            if item.status == "ok" and isinstance(item.data, dict)
        }

    @staticmethod
    def _chart_type(normalized: str, intent: IntentResult) -> str:
        from_entities = str(intent.entities.get("chart_type", "")).strip().lower()
        if from_entities in {"line", "bar", "area", "pie", "donut", "scatter", "heatmap"}:
            return from_entities

        if "heatmap" in normalized:
            return "heatmap"
        if "pie" in normalized or "donut" in normalized:
            return "pie"
        if "scatter" in normalized:
            return "scatter"
        if "area" in normalized:
            return "area"
        if "bar" in normalized or "histogram" in normalized:
            return "bar"
        if "line" in normalized:
            return "line"
        return "auto"

    def _build_time_series(
        self,
        tool_map: Dict[str, Dict[str, Any]],
        *,
        chart_type: str,
        query: str,
    ) -> Dict[str, Any] | None:
        monthly = tool_map.get("monthly_trend") or {}
        rows = monthly.get("recent_points") or monthly.get("points") or []
        if not isinstance(rows, list) or not rows:
            return None

        data: List[Dict[str, Any]] = []
        for row in rows[-24:]:
            if not isinstance(row, dict):
                continue
            year = int(row.get("year", 0) or 0)
            month = int(row.get("month", 0) or 0)
            label = f"{year}-{month:02d}" if year and month else "N/A"
            data.append(
                {
                    "label": label,
                    "revenue": float(row.get("revenue", 0.0) or 0.0),
                    "orders": float(row.get("orders", 0.0) or 0.0),
                    "growth_rate": float(row.get("growth_rate", 0.0) or 0.0),
                }
            )
        if not data:
            return None

        series = [
            {"key": "revenue", "label": "Revenue", "color": self.PALETTE[0]},
        ]
        if "order" in query:
            series.append({"key": "orders", "label": "Orders", "color": self.PALETTE[1]})
        if "growth" in query:
            series.append({"key": "growth_rate", "label": "Growth %", "color": self.PALETTE[2]})

        return {
            "id": "monthly-time-series",
            "chart_type": chart_type,
            "title": "Monthly Trend",
            "description": "Generated from tenant monthly revenue history.",
            "x_key": "label",
            "series": series,
            "data": data,
            "source_tools": ["monthly_trend"],
        }

    def _build_scatter(self, tool_map: Dict[str, Dict[str, Any]]) -> Dict[str, Any] | None:
        monthly = tool_map.get("monthly_trend") or {}
        rows = monthly.get("recent_points") or monthly.get("points") or []
        if not isinstance(rows, list) or len(rows) < 3:
            return None

        data: List[Dict[str, Any]] = []
        for row in rows[-24:]:
            if not isinstance(row, dict):
                continue
            year = int(row.get("year", 0) or 0)
            month = int(row.get("month", 0) or 0)
            label = f"{year}-{month:02d}" if year and month else "N/A"
            data.append(
                {
                    "label": label,
                    "orders": float(row.get("orders", 0.0) or 0.0),
                    "revenue": float(row.get("revenue", 0.0) or 0.0),
                }
            )
        if not data:
            return None
        return {
            "id": "monthly-scatter",
            "chart_type": "scatter",
            "title": "Orders vs Revenue",
            "description": "Scatter plot of monthly orders and revenue.",
            "x_key": "orders",
            "y_key": "revenue",
            "data": data,
            "source_tools": ["monthly_trend"],
        }

    def _build_pie(self, tool_map: Dict[str, Dict[str, Any]]) -> Dict[str, Any] | None:
        products = (tool_map.get("top_products") or {}).get("top_products") or []
        if isinstance(products, list) and products:
            data = [
                {
                    "name": str(item.get("product") or "Unknown"),
                    "value": float(item.get("revenue_share_percent", 0.0) or 0.0),
                    "raw_value": float(item.get("revenue", 0.0) or 0.0),
                }
                for item in products[:8]
                if isinstance(item, dict)
            ]
            if data:
                return {
                    "id": "product-share-pie",
                    "chart_type": "pie",
                    "title": "Revenue Share by Product",
                    "description": "Product-level concentration share in percent.",
                    "x_key": "name",
                    "y_key": "value",
                    "data": data,
                    "source_tools": ["top_products"],
                }

        cities = (tool_map.get("geography_distribution") or {}).get("cities") or []
        if isinstance(cities, list) and cities:
            data = [
                {
                    "name": str(item.get("city") or "Unknown"),
                    "value": float(item.get("share_percent", 0.0) or 0.0),
                    "raw_value": float(item.get("revenue", 0.0) or 0.0),
                }
                for item in cities[:8]
                if isinstance(item, dict)
            ]
            if data:
                return {
                    "id": "city-share-pie",
                    "chart_type": "pie",
                    "title": "Revenue Share by City",
                    "description": "Geographic concentration share in percent.",
                    "x_key": "name",
                    "y_key": "value",
                    "data": data,
                    "source_tools": ["geography_distribution"],
                }
        return None

    def _build_heatmap(self, tool_map: Dict[str, Dict[str, Any]]) -> Dict[str, Any] | None:
        monthly = tool_map.get("monthly_trend") or {}
        rows = monthly.get("recent_points") or monthly.get("points") or []
        if not isinstance(rows, list) or len(rows) < 2:
            return None

        x_labels: List[str] = []
        y_labels = ["Revenue", "Orders", "Growth %"]
        cells: List[Dict[str, Any]] = []

        for row in rows[-12:]:
            if not isinstance(row, dict):
                continue
            year = int(row.get("year", 0) or 0)
            month = int(row.get("month", 0) or 0)
            label = f"{year}-{month:02d}" if year and month else "N/A"
            x_labels.append(label)
            metrics = {
                "Revenue": float(row.get("revenue", 0.0) or 0.0),
                "Orders": float(row.get("orders", 0.0) or 0.0),
                "Growth %": float(row.get("growth_rate", 0.0) or 0.0),
            }
            for metric_name, metric_value in metrics.items():
                cells.append({"x": label, "y": metric_name, "value": metric_value})

        if not cells:
            return None
        values = [float(c.get("value", 0.0) or 0.0) for c in cells]
        return {
            "id": "monthly-heatmap",
            "chart_type": "heatmap",
            "title": "Monthly Performance Heatmap",
            "description": "Heatmap across monthly revenue, orders, and growth.",
            "x_labels": x_labels,
            "y_labels": y_labels,
            "cells": cells,
            "min_value": min(values),
            "max_value": max(values),
            "source_tools": ["monthly_trend"],
        }

    @staticmethod
    def _build_risk_bar(tool_map: Dict[str, Dict[str, Any]]) -> Dict[str, Any] | None:
        risk = tool_map.get("risk_hierarchical") or {}
        if not risk:
            return None

        keys = [
            "structural_risk_index",
            "operational_risk_index",
            "concentration_risk_index",
            "growth_fragility_index",
            "portfolio_risk_index",
        ]
        data = []
        for key in keys:
            if key not in risk:
                continue
            data.append(
                {
                    "metric": key.replace("_", " ").title(),
                    "value": float(risk.get(key, 0.0) or 0.0),
                }
            )
        if not data:
            return None
        return {
            "id": "risk-bar",
            "chart_type": "bar",
            "title": "Risk Component Comparison",
            "description": "Risk index decomposition across structural dimensions.",
            "x_key": "metric",
            "series": [{"key": "value", "label": "Risk Index", "color": "#f59e0b"}],
            "data": data,
            "source_tools": ["risk_hierarchical"],
        }

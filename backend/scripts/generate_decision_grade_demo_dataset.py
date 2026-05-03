#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import random
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app import models  # noqa: F401
from app.database import Base
from app.models.company import Company
from app.services.intelligence.composite_intelligence_service import CompositeIntelligenceService
from app.services.intelligence.forecast_service import ForecastService
from app.services.kpi_engine import KPIEngine
from app.services.platform.redis_cache_service import RedisCacheService
from app.services.simulation.strategic_shock_simulation_service import StrategicShockSimulationService
from app.services.warehouse.aggregation_service import recompute_daily_revenue
from app.services.warehouse.ingestion_service import ingest_sales_dataframe

SEED = 20260324
START_DATE = date(2025, 7, 1)
END_DATE = date(2026, 3, 31)
ORDER_COUNT = 1188
OUTPUT_DIR = BACKEND_ROOT / "app" / "data"
CSV_PATH = OUTPUT_DIR / "resilytics_decision_grade_sales_demo.csv"
GROUND_TRUTH_PATH = OUTPUT_DIR / "resilytics_decision_grade_ground_truth.json"
CROSSCHECK_PATH = OUTPUT_DIR / "resilytics_decision_grade_resilytics_crosscheck.json"
SUMMARY_PATH = OUTPUT_DIR / "resilytics_decision_grade_summary.md"


@dataclass(frozen=True)
class Product:
    product_id: str
    product_name: str
    category: str
    base_price: float
    base_cost_ratio: float
    base_weight: float


@dataclass(frozen=True)
class Customer:
    customer_id: str
    region: str
    city: str
    segment: str
    weight: float
    tier: str


PRODUCTS: list[Product] = [
    Product("RSL-ENT-001", "Resilytics Enterprise Suite", "Platform Suite", 1490.0, 0.27, 0.40),
    Product("RSL-FORE-002", "Forecast Intelligence Cloud", "Forecasting", 980.0, 0.24, 0.17),
    Product("RSL-RISK-003", "Risk Driver Monitor", "Risk Analytics", 820.0, 0.25, 0.10),
    Product("RSL-SCEN-004", "Scenario Planner Pro", "Scenario Planning", 760.0, 0.23, 0.08),
    Product("RSL-DATA-005", "DataHub Connector Pack", "Data Infrastructure", 420.0, 0.20, 0.07),
    Product("RSL-BOARD-006", "Board Reporting Studio", "Reporting", 560.0, 0.22, 0.05),
    Product("RSL-START-007", "Starter Pulse Essentials", "SMB Suite", 240.0, 0.30, 0.05),
    Product("RSL-MOBILE-008", "Mobile Ops Add-on", "Add-on", 180.0, 0.26, 0.03),
    Product("RSL-AUDIT-009", "Resilience Audit Advisory", "Services", 3200.0, 0.70, 0.02),
    Product("RSL-IMPL-010", "Implementation Sprint", "Services", 2500.0, 0.74, 0.02),
    Product("RSL-TRAIN-011", "Executive Enablement Workshop", "Training", 1900.0, 0.68, 0.008),
    Product("RSL-API-012", "Legacy API Bridge", "Data Infrastructure", 95.0, 0.38, 0.012),
]

REGION_CITIES: dict[str, list[str]] = {
    "North": ["Delhi", "Gurugram", "Noida", "Jaipur", "Chandigarh"],
    "South": ["Bengaluru", "Chennai", "Hyderabad", "Kochi"],
    "East": ["Kolkata", "Bhubaneswar", "Guwahati"],
    "West": ["Mumbai", "Pune", "Ahmedabad"],
}

SALES_REPS = {
    "North": ["Aisha Sharma", "Tarun Verma"],
    "South": ["Rohan Menon", "Priya Iyer"],
    "East": ["Kunal Sen", "Mitali Das"],
    "West": ["Dev Mehta", "Sana Rao"],
}

MONTH_WEIGHTS = {
    (2025, 7): 0.72,
    (2025, 8): 0.80,
    (2025, 9): 0.96,
    (2025, 10): 1.08,
    (2025, 11): 1.16,
    (2025, 12): 0.92,
    (2026, 1): 1.24,
    (2026, 2): 1.12,
    (2026, 3): 1.34,
}

WEEKDAY_WEIGHTS = {
    0: 1.08,
    1: 1.14,
    2: 1.18,
    3: 1.10,
    4: 0.98,
    5: 0.62,
    6: 0.50,
}

SEGMENT_DISCOUNT_BASE = {"Corporate": 0.055, "SMB": 0.135, "Retail": 0.205}
SEGMENT_SUPPORT_RATIO = {"Corporate": 0.050, "SMB": 0.072, "Retail": 0.098}


def _weighted_choice_index(rng: np.random.Generator, weights: list[float]) -> int:
    values = np.asarray(weights, dtype=float)
    values = values / values.sum()
    return int(rng.choice(len(weights), p=values))


def _build_customers() -> list[Customer]:
    tier_specs = [
        ("platinum", 12, 5.8),
        ("gold", 18, 2.4),
        ("silver", 30, 1.15),
        ("standard", 60, 0.42),
    ]
    region_distribution = [("South", 0.34), ("West", 0.28), ("North", 0.25), ("East", 0.13)]
    segment_distribution = [("Corporate", 0.49), ("SMB", 0.37), ("Retail", 0.14)]

    customers: list[Customer] = []
    customer_number = 1001
    region_cycle = []
    for region, share in region_distribution:
        region_cycle.extend([region] * int(share * 100))
    segment_cycle = []
    for segment, share in segment_distribution:
        segment_cycle.extend([segment] * int(share * 100))

    for tier, count, base_weight in tier_specs:
        for _ in range(count):
            region = random.choice(region_cycle)
            city = random.choice(REGION_CITIES[region])
            segment = random.choice(segment_cycle)
            if tier == "platinum":
                segment = "Corporate"
                if region == "East":
                    region = random.choice(["South", "West", "North"])
                    city = random.choice(REGION_CITIES[region])
            elif tier == "gold" and random.random() < 0.65:
                segment = random.choice(["Corporate", "SMB"])

            multiplier = random.uniform(0.82, 1.18)
            if tier == "platinum" and region == "South":
                multiplier *= 1.10
            if tier == "standard" and region == "East":
                multiplier *= 0.90

            customers.append(
                Customer(
                    customer_id=f"CUST-{customer_number}",
                    region=region,
                    city=city,
                    segment=segment,
                    weight=round(base_weight * multiplier, 4),
                    tier=tier,
                )
            )
            customer_number += 1
    return customers


def _date_candidates() -> tuple[list[date], list[float]]:
    current = START_DATE
    dates: list[date] = []
    weights: list[float] = []
    while current <= END_DATE:
        weight = MONTH_WEIGHTS[(current.year, current.month)] * WEEKDAY_WEIGHTS[current.weekday()]
        if current.day in {27, 28, 29, 30}:
            weight *= 1.08
        if current.day == 1:
            weight *= 0.88
        dates.append(current)
        weights.append(weight)
        current += timedelta(days=1)
    return dates, weights


def _progress_ratio(order_day: date) -> float:
    total_days = (END_DATE - START_DATE).days
    return (order_day - START_DATE).days / total_days if total_days else 0.0


def _customer_weights(customers: list[Customer], progress: float) -> list[float]:
    weights: list[float] = []
    for customer in customers:
        value = customer.weight
        if customer.region == "South":
            value *= 1.00 + (0.55 * progress)
        elif customer.region == "East":
            value *= 0.92 - (0.08 * progress)
        elif customer.region == "West":
            value *= 1.03 + (0.12 * progress)
        if customer.tier == "platinum":
            value *= 1.08 + (0.08 * progress)
        if customer.segment == "SMB" and customer.region == "South":
            value *= 1.05 + (0.12 * progress)
        weights.append(max(value, 0.01))
    return weights


def _product_weights(customer: Customer, progress: float) -> list[float]:
    segment_multiplier = {
        "Corporate": {
            "Platform Suite": 1.45,
            "Forecasting": 1.22,
            "Risk Analytics": 1.12,
            "Scenario Planning": 1.18,
            "Data Infrastructure": 1.00,
            "Reporting": 0.96,
            "SMB Suite": 0.20,
            "Add-on": 0.60,
            "Services": 1.06,
            "Training": 0.88,
        },
        "SMB": {
            "Platform Suite": 0.64,
            "Forecasting": 0.86,
            "Risk Analytics": 0.76,
            "Scenario Planning": 1.06,
            "Data Infrastructure": 1.18,
            "Reporting": 1.02,
            "SMB Suite": 1.74,
            "Add-on": 1.30,
            "Services": 0.46,
            "Training": 0.32,
        },
        "Retail": {
            "Platform Suite": 0.24,
            "Forecasting": 0.42,
            "Risk Analytics": 0.34,
            "Scenario Planning": 0.48,
            "Data Infrastructure": 0.92,
            "Reporting": 0.62,
            "SMB Suite": 2.10,
            "Add-on": 1.48,
            "Services": 0.08,
            "Training": 0.10,
        },
    }
    region_multiplier = {
        "North": {"Scenario Planning": 1.00, "Forecasting": 1.02, "SMB Suite": 0.96},
        "South": {"Scenario Planning": 1.22, "Forecasting": 1.18, "SMB Suite": 0.92},
        "East": {"Scenario Planning": 0.82, "Forecasting": 0.88, "SMB Suite": 1.22},
        "West": {"Scenario Planning": 1.08, "Forecasting": 1.06, "SMB Suite": 0.98},
    }

    weights: list[float] = []
    for product in PRODUCTS:
        value = product.base_weight
        value *= segment_multiplier[customer.segment].get(product.category, 1.0)
        value *= region_multiplier[customer.region].get(product.category, 1.0)

        if product.product_name == "Scenario Planner Pro":
            value *= 1.00 + (1.60 * progress)
            if customer.region == "South":
                value *= 1.18
        elif product.product_name == "Forecast Intelligence Cloud":
            value *= 1.00 + (0.48 * progress)
        elif product.product_name == "Resilytics Enterprise Suite":
            value *= 1.12 + (0.16 * (1.0 - progress))
            if customer.tier == "platinum":
                value *= 1.30
        elif product.category == "Services":
            value *= 1.08 if customer.segment == "Corporate" else 0.74
        elif product.product_name == "Starter Pulse Essentials" and customer.region == "East":
            value *= 1.20

        weights.append(max(value, 0.001))
    return weights


def _sample_units(rng: np.random.Generator, product: Product, customer: Customer, progress: float) -> int:
    if product.product_name == "Resilytics Enterprise Suite":
        base = rng.integers(4, 18) if customer.segment == "Corporate" else rng.integers(2, 7)
        if customer.tier == "platinum" and rng.random() < 0.28:
            base += int(rng.integers(18, 42))
        if progress > 0.72 and customer.region == "South":
            base += int(rng.integers(0, 6))
        return int(max(base, 1))

    if product.product_name == "Forecast Intelligence Cloud":
        base = rng.integers(3, 13) if customer.segment != "Retail" else rng.integers(1, 5)
        if customer.tier in {"platinum", "gold"} and rng.random() < 0.10:
            base += int(rng.integers(10, 20))
        return int(max(base, 1))

    if product.product_name == "Scenario Planner Pro":
        base = rng.integers(2, 10)
        if progress > 0.65 and customer.region == "South" and rng.random() < 0.18:
            base += int(rng.integers(4, 12))
        return int(max(base, 1))

    if product.category in {"Services", "Training"}:
        return int(rng.integers(1, 4))

    if product.product_name == "Starter Pulse Essentials":
        return int(rng.integers(2, 16))

    if product.product_name == "Legacy API Bridge":
        return int(rng.integers(1, 12))

    return int(rng.integers(1, 9))


def _sample_unit_price(rng: np.random.Generator, product: Product, customer: Customer, progress: float) -> float:
    noise = 1.0 + float(rng.normal(0.0, 0.065))
    if product.category == "Services":
        noise += float(rng.normal(0.0, 0.04))
    if customer.tier == "platinum" and product.product_name == "Resilytics Enterprise Suite":
        noise *= 1.03
    if customer.segment == "Retail" and product.product_name in {"Starter Pulse Essentials", "Legacy API Bridge"}:
        noise *= 0.96
    if rng.random() < 0.018:
        noise *= rng.uniform(0.42, 0.70)
    if rng.random() < 0.014:
        noise *= rng.uniform(1.18, 1.42)
    if progress > 0.78 and product.product_name == "Scenario Planner Pro":
        noise *= 1.04
    return round(max(29.0, product.base_price * noise), 2)


def _sample_channel(rng: np.random.Generator, customer: Customer) -> str:
    online_bias = {"Corporate": 0.34, "SMB": 0.72, "Retail": 0.90}[customer.segment]
    if customer.region == "South":
        online_bias += 0.05
    if customer.tier == "platinum":
        online_bias -= 0.10
    return "Online" if rng.random() < max(0.05, min(0.95, online_bias)) else "Offline"


def _sample_discount(
    rng: np.random.Generator,
    *,
    customer: Customer,
    product: Product,
    units: int,
    channel: str,
    order_day: date,
) -> float:
    discount = SEGMENT_DISCOUNT_BASE[customer.segment]
    discount += float(rng.normal(0.0, 0.028))

    if customer.region == "East":
        discount += 0.028
    elif customer.region == "South":
        discount -= 0.008

    if channel == "Offline":
        discount += 0.015

    if order_day.month in {9, 11, 1}:
        discount += 0.018
    if units >= 12:
        discount += 0.025
    if units >= 25:
        discount += 0.035

    if product.category == "Services":
        discount += 0.030
    if product.product_name in {"Starter Pulse Essentials", "Legacy API Bridge"}:
        discount += 0.022
    if product.product_name == "Scenario Planner Pro" and customer.region == "South":
        discount -= 0.010

    return round(min(max(discount, 0.0), 0.42), 4)


def _calculate_cost(
    rng: np.random.Generator,
    *,
    product: Product,
    customer: Customer,
    units: int,
    unit_price: float,
    revenue: float,
    discount: float,
    channel: str,
) -> float:
    list_amount = units * unit_price
    ratio = product.base_cost_ratio
    ratio += SEGMENT_SUPPORT_RATIO[customer.segment]
    ratio += 0.028 if channel == "Offline" else 0.010
    ratio += 0.018 if customer.region == "East" else 0.0
    ratio += max(0.0, discount - 0.10) * 0.84
    ratio += float(rng.normal(0.0, 0.018))

    if units >= 15 and product.category not in {"Services", "Training"}:
        ratio -= 0.026
    if product.product_name == "Starter Pulse Essentials":
        ratio += 0.045
    if product.product_name == "Resilytics Enterprise Suite" and customer.tier == "platinum":
        ratio -= 0.020

    ratio = min(max(ratio, 0.18), 0.98)

    fixed_overhead = {
        "Platform Suite": 180.0,
        "Forecasting": 120.0,
        "Risk Analytics": 95.0,
        "Scenario Planning": 110.0,
        "Data Infrastructure": 70.0,
        "Reporting": 80.0,
        "SMB Suite": 55.0,
        "Add-on": 45.0,
        "Services": 240.0,
        "Training": 150.0,
    }[product.category]

    if customer.segment == "Retail":
        fixed_overhead *= 0.75
    elif customer.segment == "Corporate":
        fixed_overhead *= 1.15

    cost = (list_amount * ratio) + fixed_overhead
    if revenue > 0:
        cost = min(cost, revenue * (1.16 if product.category in {"Services", "Training"} else 1.10))
    return round(max(cost, revenue * 0.18 if revenue > 0 else cost), 2)


def _sample_order_time(rng: np.random.Generator, channel: str, customer: Customer) -> tuple[int, int]:
    if channel == "Online":
        if customer.segment == "Retail":
            hours = list(range(10, 22))
            weights = [0.03, 0.04, 0.05, 0.07, 0.09, 0.11, 0.12, 0.13, 0.13, 0.11, 0.07, 0.05]
        else:
            hours = list(range(8, 21))
            weights = [0.03, 0.05, 0.07, 0.08, 0.09, 0.10, 0.11, 0.11, 0.10, 0.09, 0.07, 0.06, 0.04]
    else:
        hours = list(range(8, 19))
        weights = [0.06, 0.09, 0.11, 0.12, 0.13, 0.12, 0.11, 0.10, 0.08, 0.05, 0.03]
    hour = int(rng.choice(hours, p=np.asarray(weights, dtype=float) / np.sum(weights)))
    minute = int(rng.integers(0, 60))
    return hour, minute


def _inject_missing_values(df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    out = df.copy()
    config = {
        "SalesRep": 0.041,
        "ReturnFlag": 0.029,
        "CustomerSegment": 0.024,
        "ProductID": 0.026,
    }
    for column, ratio in config.items():
        count = int(round(len(out) * ratio))
        indices = rng.choice(out.index.to_numpy(), size=count, replace=False)
        out.loc[indices, column] = pd.NA
    return out


def build_dataset() -> pd.DataFrame:
    random.seed(SEED)
    rng = np.random.default_rng(SEED)
    customers = _build_customers()
    date_list, date_weights = _date_candidates()
    sampled_date_indexes = rng.choice(
        len(date_list),
        size=ORDER_COUNT,
        replace=True,
        p=np.asarray(date_weights, dtype=float) / np.sum(date_weights),
    )
    sampled_dates = sorted(date_list[int(idx)] for idx in sampled_date_indexes)

    rows: list[dict[str, Any]] = []

    for order_number, order_day in enumerate(sampled_dates, start=1):
        progress = _progress_ratio(order_day)
        customer = customers[_weighted_choice_index(rng, _customer_weights(customers, progress))]
        product = PRODUCTS[_weighted_choice_index(rng, _product_weights(customer, progress))]
        channel = _sample_channel(rng, customer)
        units = _sample_units(rng, product, customer, progress)
        unit_price = _sample_unit_price(rng, product, customer, progress)
        discount = _sample_discount(
            rng,
            customer=customer,
            product=product,
            units=units,
            channel=channel,
            order_day=order_day,
        )
        revenue = round(units * unit_price * (1.0 - discount), 2)
        cost = _calculate_cost(
            rng,
            product=product,
            customer=customer,
            units=units,
            unit_price=unit_price,
            revenue=revenue,
            discount=discount,
            channel=channel,
        )
        profit = round(revenue - cost, 2)
        hour, minute = _sample_order_time(rng, channel, customer)
        order_dt = datetime(order_day.year, order_day.month, order_day.day, hour, minute, 0)

        sales_rep = random.choice(SALES_REPS[customer.region])
        if customer.tier == "platinum" and channel == "Offline":
            sales_rep = SALES_REPS[customer.region][0]

        return_probability = 0.013
        if customer.segment == "Retail":
            return_probability += 0.016
        if discount >= 0.22:
            return_probability += 0.020
        if customer.region == "East":
            return_probability += 0.010

        rows.append(
            {
                "OrderID": f"RSL-{order_dt.strftime('%y%m')}-{10000 + order_number + random.randint(0, 6500)}",
                "OrderDate": order_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "ProductID": product.product_id,
                "ProductName": product.product_name,
                "Category": product.category,
                "CustomerID": customer.customer_id,
                "CustomerSegment": customer.segment,
                "Region": customer.region,
                "City": customer.city,
                "Units": units,
                "UnitPrice": round(unit_price, 2),
                "Discount Rate": round(discount, 4),
                "Revenue_USD": revenue,
                "Cost": cost,
                "Profit": profit,
                "Margin": profit,
                "Channel": channel,
                "SalesRep": sales_rep,
                "ReturnFlag": "Yes" if random.random() < return_probability else "No",
            }
        )

    df = pd.DataFrame(rows)
    df = _inject_missing_values(df, rng)
    df = df.sort_values(["OrderDate", "OrderID"]).reset_index(drop=True)
    return df


def _null_ratio(df: pd.DataFrame) -> dict[str, float]:
    return {
        column: round(float(df[column].isna().mean()) * 100.0, 2)
        for column in ["ProductID", "CustomerSegment", "SalesRep", "ReturnFlag"]
    }


def _segment_profitability(df: pd.DataFrame) -> list[dict[str, Any]]:
    clean = df.dropna(subset=["CustomerSegment"]).copy()
    grouped = (
        clean.groupby("CustomerSegment", dropna=True)
        .agg(
            revenue=("Revenue_USD", "sum"),
            profit=("Profit", "sum"),
            avg_discount=("Discount Rate", "mean"),
            orders=("OrderID", "count"),
        )
        .reset_index()
    )
    grouped["profit_margin_percent"] = np.where(
        grouped["revenue"] > 0,
        grouped["profit"] / grouped["revenue"] * 100.0,
        0.0,
    )
    grouped["avg_discount_percent"] = grouped["avg_discount"] * 100.0
    return [
        {
            "segment": row["CustomerSegment"],
            "revenue": round(float(row["revenue"]), 2),
            "profit": round(float(row["profit"]), 2),
            "orders": int(row["orders"]),
            "avg_discount_percent": round(float(row["avg_discount_percent"]), 2),
            "profit_margin_percent": round(float(row["profit_margin_percent"]), 2),
        }
        for _, row in grouped.sort_values("revenue", ascending=False).iterrows()
    ]


def _monthly_summary(df: pd.DataFrame) -> list[dict[str, Any]]:
    trend = (
        df.assign(Month=pd.to_datetime(df["OrderDate"]).dt.to_period("M").astype(str))
        .groupby("Month", as_index=False)
        .agg(
            revenue=("Revenue_USD", "sum"),
            profit=("Profit", "sum"),
            orders=("OrderID", "count"),
        )
        .sort_values("Month")
    )
    trend["growth_percent"] = trend["revenue"].pct_change() * 100.0
    return [
        {
            "month": row["Month"],
            "revenue": round(float(row["revenue"]), 2),
            "profit": round(float(row["profit"]), 2),
            "orders": int(row["orders"]),
            "growth_percent": None if pd.isna(row["growth_percent"]) else round(float(row["growth_percent"]), 2),
        }
        for _, row in trend.iterrows()
    ]


def _top_products(df: pd.DataFrame, limit: int = 3) -> list[dict[str, Any]]:
    grouped = (
        df.groupby(["ProductName", "Category"], as_index=False)
        .agg(revenue=("Revenue_USD", "sum"), profit=("Profit", "sum"), units=("Units", "sum"))
        .sort_values("revenue", ascending=False)
    )
    total_revenue = float(grouped["revenue"].sum())
    payload = []
    for _, row in grouped.head(limit).iterrows():
        payload.append(
            {
                "product": row["ProductName"],
                "category": row["Category"],
                "revenue": round(float(row["revenue"]), 2),
                "profit": round(float(row["profit"]), 2),
                "units": int(row["units"]),
                "revenue_share_percent": round(float(row["revenue"]) / total_revenue * 100.0, 2),
            }
        )
    return payload


def _revenue_by_region(df: pd.DataFrame) -> list[dict[str, Any]]:
    grouped = (
        df.groupby("Region", as_index=False)
        .agg(revenue=("Revenue_USD", "sum"), profit=("Profit", "sum"), orders=("OrderID", "count"))
        .sort_values("revenue", ascending=False)
    )
    total_revenue = float(grouped["revenue"].sum())
    grouped["profit_margin_percent"] = np.where(grouped["revenue"] > 0, grouped["profit"] / grouped["revenue"] * 100.0, 0.0)
    return [
        {
            "region": row["Region"],
            "revenue": round(float(row["revenue"]), 2),
            "profit": round(float(row["profit"]), 2),
            "orders": int(row["orders"]),
            "revenue_share_percent": round(float(row["revenue"]) / total_revenue * 100.0, 2),
            "profit_margin_percent": round(float(row["profit_margin_percent"]), 2),
        }
        for _, row in grouped.iterrows()
    ]


def _customer_concentration(df: pd.DataFrame) -> dict[str, Any]:
    grouped = (
        df.groupby("CustomerID", as_index=False)
        .agg(revenue=("Revenue_USD", "sum"), profit=("Profit", "sum"), orders=("OrderID", "count"))
        .sort_values("revenue", ascending=False)
    )
    total_revenue = float(grouped["revenue"].sum())
    customer_count = len(grouped)
    top_n = max(1, math.ceil(customer_count * 0.10))
    top_slice = grouped.head(top_n)
    return {
        "customer_count": customer_count,
        "top_10_percent_customer_count": top_n,
        "revenue_share_from_top_10_percent_customers": round(float(top_slice["revenue"].sum()) / total_revenue * 100.0, 2),
        "top_5_customers": [
            {
                "customer_id": row["CustomerID"],
                "revenue": round(float(row["revenue"]), 2),
                "profit": round(float(row["profit"]), 2),
                "orders": int(row["orders"]),
                "revenue_share_percent": round(float(row["revenue"]) / total_revenue * 100.0, 2),
            }
            for _, row in grouped.head(5).iterrows()
        ],
    }


def _growth_opportunity(df: pd.DataFrame) -> dict[str, Any]:
    enriched = df.copy()
    enriched["Month"] = pd.to_datetime(enriched["OrderDate"]).dt.to_period("M").astype(str)
    months = sorted(enriched["Month"].unique().tolist())
    early_months = months[:3]
    late_months = months[-3:]

    category_window = (
        enriched.groupby(["Category", "Month"], as_index=False)["Revenue_USD"].sum()
        .pivot(index="Category", columns="Month", values="Revenue_USD")
        .fillna(0.0)
    )
    category_payload: list[dict[str, Any]] = []
    for category, row in category_window.iterrows():
        early_revenue = float(row[early_months].sum())
        late_revenue = float(row[late_months].sum())
        growth = ((late_revenue - early_revenue) / early_revenue * 100.0) if early_revenue > 0 else None
        category_payload.append(
            {
                "category": category,
                "early_3m_revenue": round(early_revenue, 2),
                "late_3m_revenue": round(late_revenue, 2),
                "growth_percent": None if growth is None else round(growth, 2),
            }
        )

    region_window = (
        enriched.groupby(["Region", "Month"], as_index=False)["Revenue_USD"].sum()
        .pivot(index="Region", columns="Month", values="Revenue_USD")
        .fillna(0.0)
    )
    region_payload: list[dict[str, Any]] = []
    for region, row in region_window.iterrows():
        early_revenue = float(row[early_months].sum())
        late_revenue = float(row[late_months].sum())
        growth = ((late_revenue - early_revenue) / early_revenue * 100.0) if early_revenue > 0 else None
        region_payload.append(
            {
                "region": region,
                "early_3m_revenue": round(early_revenue, 2),
                "late_3m_revenue": round(late_revenue, 2),
                "growth_percent": None if growth is None else round(growth, 2),
            }
        )

    material_categories = [
        item
        for item in category_payload
        if float(item["early_3m_revenue"]) >= 100000.0 or float(item["late_3m_revenue"]) >= 250000.0
    ]
    best_category = max(
        material_categories or category_payload,
        key=lambda item: float(item.get("growth_percent") or -9999.0),
    )
    best_region = max(region_payload, key=lambda item: float(item.get("growth_percent") or -9999.0))
    return {
        "best_growth_category": best_category,
        "best_growth_region": best_region,
        "category_growth_table": sorted(category_payload, key=lambda item: float(item.get("growth_percent") or -9999.0), reverse=True),
        "region_growth_table": sorted(region_payload, key=lambda item: float(item.get("growth_percent") or -9999.0), reverse=True),
    }


def _key_risks(
    *,
    top_products: list[dict[str, Any]],
    revenue_by_region: list[dict[str, Any]],
    customer_concentration: dict[str, Any],
    segment_profitability: list[dict[str, Any]],
) -> list[str]:
    top_product = top_products[0]
    worst_region = revenue_by_region[-1]
    smb = next((item for item in segment_profitability if item["segment"] == "SMB"), None)
    retail = next((item for item in segment_profitability if item["segment"] == "Retail"), None)
    risks = [
        (
            f"SKU dependency risk: {top_product['product']} contributes "
            f"{top_product['revenue_share_percent']}% of revenue, leaving the business exposed to a single-SKU shock."
        ),
        (
            f"Customer concentration risk: the top 10% of customers drive "
            f"{customer_concentration['revenue_share_from_top_10_percent_customers']}% of revenue."
        ),
        (
            f"Regional performance gap: {worst_region['region']} contributes only "
            f"{worst_region['revenue_share_percent']}% of revenue with a {worst_region['profit_margin_percent']}% margin."
        ),
    ]
    if smb and retail:
        risks.append(
            f"Margin pressure: SMB average discount is {smb['avg_discount_percent']}% with a "
            f"{smb['profit_margin_percent']}% margin; Retail discount averages {retail['avg_discount_percent']}%."
        )
    return risks


def _recommended_actions(
    *,
    top_products: list[dict[str, Any]],
    revenue_by_region: list[dict[str, Any]],
    customer_concentration: dict[str, Any],
    segment_profitability: list[dict[str, Any]],
    growth_opportunity: dict[str, Any],
) -> list[str]:
    top_product = top_products[0]
    worst_region = revenue_by_region[-1]
    top_customer_share = customer_concentration["revenue_share_from_top_10_percent_customers"]
    best_category = growth_opportunity["best_growth_category"]
    best_region = growth_opportunity["best_growth_region"]
    smb = next((item for item in segment_profitability if item["segment"] == "SMB"), None)

    actions = [
        (
            f"Reduce dependence on {top_product['product']} by bundling it with Forecast Intelligence Cloud and "
            f"Scenario Planner Pro, targeting a top-product share below 45%."
        ),
        (
            f"Launch a focused recovery plan for {worst_region['region']}: discount cleanup, local channel mix review, "
            f"and city-level pipeline development in its stronger urban pockets."
        ),
        (
            f"Protect the largest accounts immediately; {top_customer_share}% of revenue sits inside the top 10% customer cohort."
        ),
        (
            f"Reallocate GTM capacity toward {best_region['region']} and {best_category['category']}, which show the strongest late-period growth."
        ),
    ]
    if smb:
        actions.append(
            f"Add discount guardrails in SMB deals and require approval above {round(smb['avg_discount_percent'] + 3.0, 1)}%."
        )
    return actions


def build_ground_truth(df: pd.DataFrame) -> dict[str, Any]:
    total_revenue = round(float(df["Revenue_USD"].sum()), 2)
    total_profit = round(float(df["Profit"].sum()), 2)
    profit_margin_percent = round((total_profit / total_revenue) * 100.0, 2)
    top_products = _top_products(df)
    revenue_by_region = _revenue_by_region(df)
    customer_concentration = _customer_concentration(df)
    segment_profitability = _segment_profitability(df)
    growth_opportunity = _growth_opportunity(df)
    monthly_trend = _monthly_summary(df)
    risks = _key_risks(
        top_products=top_products,
        revenue_by_region=revenue_by_region,
        customer_concentration=customer_concentration,
        segment_profitability=segment_profitability,
    )
    actions = _recommended_actions(
        top_products=top_products,
        revenue_by_region=revenue_by_region,
        customer_concentration=customer_concentration,
        segment_profitability=segment_profitability,
        growth_opportunity=growth_opportunity,
    )

    return {
        "dataset": {
            "row_count": int(len(df)),
            "date_range": {
                "start": str(pd.to_datetime(df["OrderDate"]).min().date()),
                "end": str(pd.to_datetime(df["OrderDate"]).max().date()),
            },
            "null_ratio_percent": _null_ratio(df),
            "columns": df.columns.tolist(),
        },
        "totals": {
            "total_revenue": total_revenue,
            "total_profit": total_profit,
            "profit_margin_percent": profit_margin_percent,
        },
        "top_products_by_revenue": top_products,
        "top_product_revenue_share_percent": top_products[0]["revenue_share_percent"],
        "revenue_by_region": revenue_by_region,
        "top_region": revenue_by_region[0]["region"],
        "worst_region": revenue_by_region[-1]["region"],
        "customer_concentration": customer_concentration,
        "monthly_revenue_trend": monthly_trend,
        "segment_profitability": segment_profitability,
        "growth_opportunity": growth_opportunity,
        "key_risks": risks,
        "recommended_actions": actions,
        "expected_resilytics_outputs": [
            "KPI snapshot should show total revenue, total orders, total quantity, average order value, top product, and top city.",
            "Monthly revenue trend should show nine monthly periods with stronger revenue in November, January, and March.",
            "Top products concentration should show a high top-1 share driven by Resilytics Enterprise Suite.",
            "Revenue by city should show Bengaluru, Mumbai, Delhi, and Hyderabad as the strongest city clusters.",
            "Customer concentration should indicate that a small top-customer cohort drives a majority share of revenue.",
            "Forecast should have enough daily history to produce a 90-day projection with calibration metadata.",
            "Shock scenarios should be meaningful for revenue decline, customer churn, product demand collapse, price change, and cost increase.",
        ],
    }


def _normalize_scalar(value: Any) -> Any:
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    return value


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    return _normalize_scalar(value)


def _build_resilytics_crosscheck(df: pd.DataFrame, ground_truth: dict[str, Any]) -> dict[str, Any]:
    RedisCacheService.reset_for_tests()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    session = Session()
    try:
        company = Company(id=1, name="Decision Grade Demo Co")
        session.add(company)
        session.commit()

        ingest_result = ingest_sales_dataframe(
            db=session,
            company_id=1,
            df=df,
            source_type="upload_csv",
            source_name=CSV_PATH.name,
        )
        daily_revenue_result = recompute_daily_revenue(session, company_id=1)
        kpi = KPIEngine(session)
        snapshot = kpi.revenue_snapshot(company_id=1)
        monthly_trend = kpi.monthly_trend(company_id=1)
        top_products = kpi.top_products(company_id=1)
        revenue_by_city = kpi.revenue_by_city(company_id=1)
        customer_concentration = kpi.customer_concentration(company_id=1)
        growth_metrics = kpi.growth_metrics(company_id=1)
        forecast = ForecastService(session).forecast_3m(company_id=1, simulations=400)
        intelligence = CompositeIntelligenceService(session).compute(company_id=1, persist=True)

        shock_service = StrategicShockSimulationService(session)
        shocks = {
            "revenue_decline_20": shock_service.run(
                company_id=1,
                user_id=1,
                question="What happens if revenue drops 20%?",
                assumptions={},
                iterations=3000,
                persist=False,
            ),
            "customer_churn_10": shock_service.run(
                company_id=1,
                user_id=1,
                question="What happens if customer churn rises 10%?",
                assumptions={},
                iterations=3000,
                persist=False,
            ),
            "top_product_collapse_25": shock_service.run(
                company_id=1,
                user_id=1,
                question="What happens if our top product demand collapses 25%?",
                assumptions={},
                iterations=3000,
                persist=False,
            ),
            "cost_increase_15": shock_service.run(
                company_id=1,
                user_id=1,
                question="What happens if costs increase 15%?",
                assumptions={},
                iterations=3000,
                persist=False,
            ),
        }

        raw_total_revenue = float(ground_truth["totals"]["total_revenue"])
        raw_total_profit = float(ground_truth["totals"]["total_profit"])
        raw_total_quantity = int(df["Units"].sum())
        raw_top_product = ground_truth["top_products_by_revenue"][0]["product"]
        raw_top_product_share = float(ground_truth["top_product_revenue_share_percent"])
        raw_monthly = {item["month"]: item["revenue"] for item in ground_truth["monthly_revenue_trend"]}
        product_top = (top_products.get("top_products") or [{}])[0]
        city_top = (revenue_by_city.get("cities") or [{}])[0]

        monthly_diffs = []
        for item in monthly_trend:
            month_key = f"{int(item['year']):04d}-{int(item['month']):02d}"
            monthly_diffs.append(
                {
                    "month": month_key,
                    "ground_truth_revenue": round(float(raw_monthly.get(month_key, 0.0)), 2),
                    "resilytics_revenue": round(float(item["revenue"]), 2),
                    "difference": round(float(item["revenue"]) - float(raw_monthly.get(month_key, 0.0)), 2),
                }
            )

        cross_checks = {
            "total_revenue_match": round(float(snapshot["total_revenue"]) - raw_total_revenue, 2),
            "total_quantity_match": int(snapshot["total_quantity"]) - raw_total_quantity,
            "top_product_match": snapshot["top_product"] == raw_top_product,
            "top_product_share_difference": round(
                float(product_top.get("revenue_share_percent") or 0.0) - raw_top_product_share,
                2,
            ),
            "excluded_invalid_rows": int(snapshot["excluded_invalid_rows"]),
            "rows_received": int(ingest_result["rows_received"]),
            "rows_inserted": int(ingest_result["rows_inserted"]),
            "rejection_rate": float(ingest_result["rejection_rate"]),
        }

        return {
            "ingestion": _json_safe(ingest_result),
            "daily_revenue_refresh": _json_safe(daily_revenue_result),
            "kpi_snapshot": _json_safe(snapshot),
            "monthly_trend": _json_safe(monthly_trend),
            "top_products": _json_safe(top_products),
            "revenue_by_city": _json_safe(revenue_by_city),
            "customer_concentration": _json_safe(customer_concentration),
            "growth_metrics": _json_safe(growth_metrics),
            "forecast_3m": _json_safe(forecast),
            "composite_intelligence": _json_safe(intelligence),
            "shock_scenarios": {
                key: {
                    "status": value["status"],
                    "problem": value["problem"],
                    "recommended_decision": value["recommended_decision"],
                    "projected_revenue_delta_pct": value["impact"]["projected_revenue_delta_pct"],
                    "projected_margin_delta_bps": value["impact"]["projected_margin_delta_bps"],
                    "top_strategy_score": (value["ranked_strategies"][0]["strategy_score"] if value["ranked_strategies"] else None),
                    "top_three_strategies": [item["strategy_name"] for item in value["ranked_strategies"][:3]],
                }
                for key, value in shocks.items()
            },
            "cross_check_summary": {
                "ground_truth_totals": {
                    "total_revenue": raw_total_revenue,
                    "total_profit": raw_total_profit,
                    "profit_margin_percent": ground_truth["totals"]["profit_margin_percent"],
                },
                "resilytics_snapshot": {
                    "total_revenue": snapshot["total_revenue"],
                    "total_orders": snapshot["total_orders"],
                    "total_quantity": snapshot["total_quantity"],
                    "top_product": snapshot["top_product"],
                    "top_city": snapshot["top_city"],
                    "top_product_share_percent": round(float(product_top.get("revenue_share_percent") or 0.0), 2),
                    "top_city_share_percent": round(float(city_top.get("share_percent") or 0.0), 2),
                },
                "validation": cross_checks,
                "monthly_revenue_differences": monthly_diffs,
            },
        }
    finally:
        session.close()
        engine.dispose()


def _write_summary_markdown(ground_truth: dict[str, Any], crosscheck: dict[str, Any]) -> None:
    top_product = ground_truth["top_products_by_revenue"][0]
    top_region = ground_truth["revenue_by_region"][0]
    worst_region = ground_truth["revenue_by_region"][-1]
    concentration = ground_truth["customer_concentration"]
    best_category = ground_truth["growth_opportunity"]["best_growth_category"]
    best_growth_region = ground_truth["growth_opportunity"]["best_growth_region"]
    intelligence = crosscheck["composite_intelligence"]
    forecast = crosscheck["forecast_3m"]

    lines = [
        "# Resilytics Decision-Grade Demo Dataset",
        "",
        f"- CSV: `{CSV_PATH}`",
        f"- Ground truth: `{GROUND_TRUTH_PATH}`",
        f"- Resilytics cross-check: `{CROSSCHECK_PATH}`",
        "",
        "## Core totals",
        "",
        f"- Rows: {ground_truth['dataset']['row_count']}",
        f"- Date range: {ground_truth['dataset']['date_range']['start']} to {ground_truth['dataset']['date_range']['end']}",
        f"- Total revenue: {ground_truth['totals']['total_revenue']}",
        f"- Total profit: {ground_truth['totals']['total_profit']}",
        f"- Profit margin: {ground_truth['totals']['profit_margin_percent']}%",
        "",
        "## Main business signals",
        "",
        f"- SKU dependency: {top_product['product']} generates {top_product['revenue_share_percent']}% of revenue.",
        (
            f"- Regional gap: {top_region['region']} leads revenue while {worst_region['region']} trails at "
            f"{worst_region['revenue_share_percent']}% share."
        ),
        (
            f"- Customer concentration: top 10% customers contribute "
            f"{concentration['revenue_share_from_top_10_percent_customers']}% of revenue."
        ),
        (
            f"- Growth opportunity: {best_category['category']} and {best_growth_region['region']} show the strongest late-period growth."
        ),
        "",
        "## Resilytics cross-check",
        "",
        f"- Top city: {crosscheck['cross_check_summary']['resilytics_snapshot']['top_city']}",
        f"- Composite intelligence dominant risk: {intelligence['dominant_risk_driver']}",
        f"- Recommended decision: {intelligence['recommended_decision']['primary']}",
        f"- Forecast expected 3M revenue: {forecast.get('expected_total_revenue_3m')}",
        f"- Forecast confidence label: {forecast.get('output_confidence_label')}",
        "",
        "## Upload command",
        "",
        "```powershell",
        f"..\\.venv\\Scripts\\python.exe .\\scripts\\demo_state.py prepare-demo-state --company-id 1 --preset live-data --file \"{CSV_PATH}\" --yes",
        "```",
        "",
    ]
    SUMMARY_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    dataset = build_dataset()
    dataset.to_csv(CSV_PATH, index=False)

    ground_truth = build_ground_truth(dataset)
    crosscheck = _build_resilytics_crosscheck(dataset, ground_truth)

    GROUND_TRUTH_PATH.write_text(json.dumps(_json_safe(ground_truth), indent=2), encoding="utf-8")
    CROSSCHECK_PATH.write_text(json.dumps(_json_safe(crosscheck), indent=2), encoding="utf-8")
    _write_summary_markdown(ground_truth, crosscheck)

    print(json.dumps(
        {
            "csv_path": str(CSV_PATH),
            "ground_truth_path": str(GROUND_TRUTH_PATH),
            "crosscheck_path": str(CROSSCHECK_PATH),
            "summary_path": str(SUMMARY_PATH),
            "rows": len(dataset),
        },
        indent=2,
    ))


if __name__ == "__main__":
    main()

from sqlalchemy.orm import Session
from sqlalchemy import func
from datetime import date
import statistics

from app.models.fact_sales import FactSales
from app.models.fact_daily_revenue import FactDailyRevenue
from app.models.dim_time import DimTime
from app.services.simulation.simulation_calibration_service import SimulationCalibrationService


def _valid_sales_filters():
    return (
        FactSales.sales_amount.isnot(None),
        FactSales.sales_amount > 0,
        FactSales.quantity.isnot(None),
        FactSales.quantity > 0,
        FactSales.price_per_unit.isnot(None),
        FactSales.price_per_unit >= 0,
    )


def recompute_daily_revenue(db: Session, company_id: int):

    # Step 1: Get distinct dates from fact_sales
    results = (
        db.query(
            DimTime.date,
            func.sum(FactSales.sales_amount).label("total_revenue"),
            func.count(FactSales.id).label("total_orders"),
        )
        .join(DimTime, FactSales.time_id == DimTime.id)
        .filter(FactSales.company_id == company_id, *_valid_sales_filters())
        .group_by(DimTime.date)
        .all()
    )

    daily_revenues = []
    processed_dates = set()

    for row in results:
        processed_dates.add(row.date)

        avg_order_value = row.total_revenue / row.total_orders if row.total_orders else 0

        daily_revenues.append(row.total_revenue)

        existing = (
            db.query(FactDailyRevenue)
            .filter(
                FactDailyRevenue.company_id == company_id,
                FactDailyRevenue.date == row.date,
            )
            .first()
        )

        if existing:
            existing.total_revenue = float(row.total_revenue)
            existing.total_orders = int(row.total_orders)
            existing.avg_order_value = float(avg_order_value)
        else:
            new_record = FactDailyRevenue(
                company_id=company_id,
                date=row.date,
                total_revenue=float(row.total_revenue),
                total_orders=int(row.total_orders),
                avg_order_value=float(avg_order_value),
                volatility_index=0.0,  # temporary placeholder
            )
            db.add(new_record)

    if processed_dates:
        (
            db.query(FactDailyRevenue)
            .filter(
                FactDailyRevenue.company_id == company_id,
                ~FactDailyRevenue.date.in_(processed_dates),
            )
            .delete(synchronize_session=False)
        )
    else:
        (
            db.query(FactDailyRevenue)
            .filter(FactDailyRevenue.company_id == company_id)
            .delete(synchronize_session=False)
        )

    # Step 2: Compute volatility index (std dev of daily revenue)
    if len(daily_revenues) > 1:
        volatility = statistics.pstdev(daily_revenues)
    else:
        volatility = 0.0

    # Update volatility for all records
    (
        db.query(FactDailyRevenue)
        .filter(FactDailyRevenue.company_id == company_id)
        .update({"volatility_index": volatility}, synchronize_session=False)
    )

    db.commit()
    SimulationCalibrationService.invalidate_company_cache(company_id)

    return {
        "status": "Daily revenue aggregation completed",
        "days_processed": len(results),
        "volatility_index": volatility,
    }

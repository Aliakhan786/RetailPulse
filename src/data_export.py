"""
Phase 8 - Run the whole pipeline and export Power BI tables.

Steps (each is its own module and can also be run alone):
  1. data_cleaning.py       raw CSV -> clean CSV + data-quality report
  2. inventory_analysis.py  reorder points, risk, movement (--update-db writes reorder levels)
  3. forecasting.py         weekly forecasts and demand trends (--update-db writes forecasts)
  4. recommendations.py     rule-based recommendations
  5. this file              star-schema CSVs for Power BI in data/processed/powerbi/,
                            plus validation_totals.csv: the numbers Power BI must show.

The PostgreSQL tables themselves are (re)loaded with database/create_tables.sql and
database/load_data.sql (see README).

Run from the project root:
    python src/data_export.py              # full pipeline + exports
    python src/data_export.py --update-db  # also refresh reorder levels and forecasts in PostgreSQL
    python src/data_export.py --export-only
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
POWERBI_DIR = PROCESSED_DIR / "powerbi"

STEPS = ["data_cleaning.py", "inventory_analysis.py", "forecasting.py", "recommendations.py"]
DB_STEPS = {"inventory_analysis.py", "forecasting.py"}


def run_pipeline(update_db: bool) -> None:
    for step in STEPS:
        cmd = [sys.executable, str(PROJECT_ROOT / "src" / step)]
        if update_db and step in DB_STEPS:
            cmd.append("--update-db")
        print(f"--> {' '.join(cmd[1:])}")
        result = subprocess.run(cmd, cwd=PROJECT_ROOT, capture_output=True, text=True)
        if result.returncode != 0:
            print(result.stdout[-2000:], result.stderr[-4000:])
            raise SystemExit(f"Step failed: {step}")


# --------------------------------------------------------------------------- #
# Power BI tables
# --------------------------------------------------------------------------- #
def dim_date(start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """One row per calendar day (Power BI needs a continuous date table)."""
    d = pd.DataFrame({"date": pd.date_range(start, end, freq="D")})
    d["year"] = d["date"].dt.year
    d["quarter"] = "Q" + d["date"].dt.quarter.astype(str)
    d["year_quarter"] = d["year"].astype(str) + " " + d["quarter"]
    d["month_number"] = d["date"].dt.month
    d["month_name"] = d["date"].dt.strftime("%b")
    d["year_month"] = d["date"].dt.strftime("%Y-%m")
    d["month_start"] = d["date"].dt.to_period("M").dt.start_time
    d["week_start"] = d["date"] - pd.to_timedelta(d["date"].dt.dayofweek, unit="D")
    d["day_name"] = d["date"].dt.strftime("%a")
    d["day_of_week"] = d["date"].dt.dayofweek + 1  # Monday = 1, for sorting
    return d


def build_exports() -> dict[str, pd.DataFrame]:
    P = PROCESSED_DIR
    sales = pd.read_csv(P / "sales_clean.csv", parse_dates=["order_date"])
    products = pd.read_csv(P / "products_clean.csv")
    stores = pd.read_csv(P / "stores_clean.csv")
    status = pd.read_csv(P / "inventory_status.csv")
    weekly = pd.read_csv(P / "weekly_demand.csv", parse_dates=["week_start"])
    test_pred = pd.read_csv(P / "forecast_test_predictions.csv", parse_dates=["week_start"])
    future = pd.read_csv(P / "forecast_future.csv", parse_dates=["forecast_date"])

    fact_sales = sales.rename(columns={"total_amount": "revenue", "total_cost": "cost"})[
        ["order_id", "order_date", "store_id", "product_id", "quantity", "unit_price", "unit_cost", "revenue", "cost", "profit"]
    ]

    dim_product = products.copy()
    dim_product["list_margin_pct"] = (100 * (products["selling_price"] - products["unit_cost"]) / products["selling_price"]).round(2)

    inventory = status[[
        "store_id", "product_id", "has_inventory_record", "available_stock", "avg_daily_demand", "demand_std",
        "safety_stock", "reorder_point", "target_stock", "days_of_cover", "suggested_reorder_qty", "reorder_needed",
        "reorder_priority_rank", "reorder_cost", "stock_value_at_cost", "stock_status", "stockout_risk",
        "movement_class", "not_sold_long_period", "last_sale", "days_since_last_sale", "snapshot_date",
    ]].copy()
    inventory["days_of_cover"] = inventory["days_of_cover"].replace([float("inf")], pd.NA)  # no demand -> blank

    # Weekly demand: actuals, one-week-ahead test predictions and future forecasts in one long table
    sel = pd.read_csv(P / "forecast_metrics_overall.csv")
    selected = sel.loc[sel["selected"], "model"].iloc[0]
    parts = [weekly[["product_id", "week_start", "units"]].assign(series="Actual")]
    for m, label in (("moving_average_4w", "Moving average (test)"), ("linear_regression_lags", "Regression (test)")):
        parts.append(test_pred[["product_id", "week_start", m]].rename(columns={m: "units"}).assign(series=label))
    fut = future[future["selected"]].rename(columns={"forecast_date": "week_start", "predicted_quantity": "units"})
    parts.append(fut[["product_id", "week_start", "units"]].assign(series="Forecast"))
    forecast_weekly = pd.concat(parts, ignore_index=True)
    forecast_weekly["units"] = forecast_weekly["units"].round(2)

    metrics = sel.copy()
    metrics["model_label"] = metrics["model"].map({"moving_average_4w": "4-week moving average",
                                                   "linear_regression_lags": "Linear regression (lags 1-4)"})
    trend = pd.read_csv(P / "demand_trend.csv").drop(columns=["product_name"])
    recs = pd.read_csv(P / "recommendations.csv").drop(columns=["product_name", "category"])

    k = {
        "Total Revenue": fact_sales["revenue"].sum(),
        "Total Profit": fact_sales["profit"].sum(),
        "Profit Margin %": 100 * fact_sales["profit"].sum() / fact_sales["revenue"].sum(),
        "Total Orders": fact_sales["order_id"].nunique(),
        "Units Sold": fact_sales["quantity"].sum(),
        "Average Order Value": fact_sales["revenue"].sum() / fact_sales["order_id"].nunique(),
        "Revenue Jan-Sep 2022": fact_sales.loc[(fact_sales["order_date"].dt.year == 2022) & (fact_sales["order_date"].dt.month <= 9), "revenue"].sum(),
        "Revenue Jan-Sep 2023": fact_sales.loc[fact_sales["order_date"].dt.year == 2023, "revenue"].sum(),
        "Units In Stock": inventory["available_stock"].sum(),
        "Stock Value at Cost": inventory["stock_value_at_cost"].sum(),
        "Out of Stock Items": (inventory["stock_status"] == "Out of stock").sum(),
        "Below Reorder Point Items": (inventory["stock_status"] == "Below reorder point").sum(),
        "Items Needing Reorder": inventory["reorder_needed"].sum(),
        "High Risk Items": (inventory["stockout_risk"] == "High").sum(),
        "Slow-Moving Items": (inventory["movement_class"].isin(["Slow-moving", "Not selling"])
                              & (inventory["available_stock"] > 0)).sum(),
        "Units To Reorder": inventory["suggested_reorder_qty"].sum(),
        "Recommendations": len(recs),
        "High Priority Recommendations": (recs["priority"] == "High").sum(),
    }
    validation = pd.DataFrame({"measure": list(k), "expected_value": [round(float(v), 2) for v in k.values()]})

    return {
        "fact_sales": fact_sales,
        "dim_date": dim_date(sales["order_date"].min(), sales["order_date"].max() + pd.Timedelta(28, unit="D")),
        "dim_product": dim_product,
        "dim_store": stores,
        "inventory_status": inventory,
        "forecast_weekly": forecast_weekly,
        "forecast_metrics": metrics,
        "demand_trend": trend,
        "recommendations": recs,
        "validation_totals": validation,
    }


def write_exports(tables: dict[str, pd.DataFrame]) -> None:
    POWERBI_DIR.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df.to_csv(POWERBI_DIR / f"{name}.csv", index=False, date_format="%Y-%m-%d")
        print(f"  {name:<18} {len(df):>9,} rows")


def check_against_database(validation: pd.DataFrame) -> None:
    """Compare the headline totals with PostgreSQL, if it is reachable."""
    try:
        import psycopg2

        conn = psycopg2.connect(host="127.0.0.1", dbname="retailpulse_db", user="postgres", connect_timeout=3)
    except Exception as exc:  # noqa: BLE001
        print(f"  (PostgreSQL check skipped: {exc.__class__.__name__})")
        return
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT SUM(total_amount), SUM(profit), COUNT(DISTINCT order_id), SUM(quantity) FROM sales""")
        rev, prof, orders, units = cur.fetchone()
        cur.execute("""SELECT COUNT(*) FILTER (WHERE reorder_level > 0 AND available_stock <= reorder_level),
                              SUM(available_stock) FROM inventory""")
        reorder, stock = cur.fetchone()
    conn.close()
    v = validation.set_index("measure")["expected_value"]
    checks = [("Total Revenue", float(rev)), ("Total Profit", float(prof)), ("Total Orders", orders),
              ("Units Sold", units), ("Items Needing Reorder", reorder), ("Units In Stock", stock)]
    for name, db in checks:
        ok = abs(v[name] - float(db)) < 0.005
        print(f"  {'OK ' if ok else 'MISMATCH'} {name:<22} Python {v[name]:>16,.2f} | PostgreSQL {float(db):>16,.2f}")
        if not ok:
            raise SystemExit(f"Python and PostgreSQL disagree on {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update-db", action="store_true", help="refresh reorder levels and forecasts in PostgreSQL")
    parser.add_argument("--export-only", action="store_true", help="skip the pipeline, only write Power BI files")
    args = parser.parse_args()

    if not args.export_only:
        print("Running pipeline:")
        run_pipeline(args.update_db)
    print(f"\nWriting Power BI tables to {POWERBI_DIR.relative_to(PROJECT_ROOT)}:")
    tables = build_exports()
    write_exports(tables)
    print("\nCross-check with PostgreSQL:")
    check_against_database(tables["validation_totals"])
    print("\nExpected values for the Power BI cards (validation_totals.csv):")
    print(tables["validation_totals"].to_string(index=False))


if __name__ == "__main__":
    main()

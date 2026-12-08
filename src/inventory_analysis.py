"""
Phase 5 - Inventory intelligence.

For every store-product pair, measures recent demand and compares it with the
stock on hand to answer the Module 2 business questions:
  1. Which products are below their reorder levels?
  2. Which products are at risk of stockouts?
  3. Which products have not sold for a long period?
  4. Which products have excessive inventory?
  5. Which products should be reordered first?

Formulas (all assumptions are in InventoryConfig below and can be changed):
  Average daily demand  d  = units sold in the demand window / selling days
  Daily demand std dev  s  = sample std dev of daily units over the same days (zero-sale days count as 0)
  Safety stock          SS = z x s x sqrt(lead time)
  Reorder point         ROP = d x lead time + SS
  Target stock          T  = d x (lead time + review period) + SS
  Suggested reorder qty Q  = max(0, T - available stock), only when stock <= ROP
  Days of cover            = available stock / d
  Inventory turnover       = annual cost of goods sold / stock value at cost

"Selling days" = days in the demand window since the product's first sale at that
store, so a product launched recently is not under-estimated by dividing its
sales by days before it existed.

Run from the project root:
    python src/inventory_analysis.py            # analyse and save CSVs
    python src/inventory_analysis.py --update-db  # also write reorder levels to PostgreSQL
"""

from __future__ import annotations

import argparse
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"


# --------------------------------------------------------------------------- #
# Assumptions (none of these are in the dataset)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class InventoryConfig:
    demand_window_days: int = 90        # recent period used to measure demand
    lead_time_days: int = 7             # days between placing and receiving an order
    review_period_days: int = 14        # days between stock reviews; target covers lead time + review
    service_level_z: float = 1.65       # z-score for ~95% chance of no stockout during lead time
    min_history_days: int = 28          # fewer selling days than this = "New" (too little history)
    fast_moving_per_day: float = 2.0    # >= 2 units/day (about 14 a week) = fast-moving
    slow_moving_per_day: float = 0.2    # < 0.2 units/day (fewer than ~1.4 a week) = slow-moving
    long_no_sale_days: int = 60         # stock unsold this long = "not sold for a long period"
    excess_cover_days: int = 90         # stock that would last longer than this = excess
    turnover_period_days: int = 365     # period of cost of goods sold used for turnover


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def load_inputs(processed_dir: Path = PROCESSED_DIR) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    sales = pd.read_csv(
        processed_dir / "sales_clean.csv",
        usecols=["order_date", "store_id", "product_id", "quantity", "total_cost"],
        dtype={"store_id": "int16", "product_id": "int16", "quantity": "int16", "total_cost": "float64"},
        parse_dates=["order_date"],
    )
    inventory = pd.read_csv(processed_dir / "inventory_clean.csv")
    products = pd.read_csv(processed_dir / "products_clean.csv")
    stores = pd.read_csv(processed_dir / "stores_clean.csv")
    return sales, inventory, products, stores


# --------------------------------------------------------------------------- #
# Step 1 - demand per store-product
# --------------------------------------------------------------------------- #
def demand_stats(sales: pd.DataFrame, snapshot_date: pd.Timestamp, cfg: InventoryConfig) -> pd.DataFrame:
    """Average daily demand and its variability for every store-product that has sold.

    Days with no sales count as zero demand. The window starts at the later of
    (snapshot - window + 1) and the pair's first-ever sale.
    """
    keys = ["store_id", "product_id"]
    window_start = snapshot_date - pd.Timedelta(cfg.demand_window_days - 1, unit="D")

    life = sales.groupby(keys).agg(
        first_sale=("order_date", "min"),
        last_sale=("order_date", "max"),
        lifetime_units=("quantity", "sum"),
    )

    recent = sales[(sales["order_date"] >= window_start) & (sales["order_date"] <= snapshot_date)]
    daily = recent.groupby(keys + ["order_date"])["quantity"].sum()
    sums = daily.groupby(level=keys).agg(window_units="sum", sum_sq=lambda x: float((x.astype(float) ** 2).sum()))

    out = life.join(sums, how="left").fillna({"window_units": 0, "sum_sq": 0.0})
    start = out["first_sale"].clip(lower=window_start)
    out["selling_days"] = ((snapshot_date - start).dt.days + 1).clip(lower=0).astype(int)

    n = out["selling_days"].astype(float)
    mean = np.where(n > 0, out["window_units"] / n.replace(0, np.nan), 0.0)
    # Sample variance from sums: (sum x^2 - n * mean^2) / (n - 1)
    var = np.where(n > 1, (out["sum_sq"] - n * mean**2) / (n - 1), 0.0)
    out["avg_daily_demand"] = mean
    out["demand_std"] = np.sqrt(np.clip(var, 0, None))
    out["days_since_last_sale"] = (snapshot_date - out["last_sale"]).dt.days
    return out.drop(columns="sum_sq").reset_index()


# --------------------------------------------------------------------------- #
# Step 2 - reorder calculations and classification
# --------------------------------------------------------------------------- #
def reorder_metrics(avg_daily: pd.Series, demand_std: pd.Series, cfg: InventoryConfig) -> pd.DataFrame:
    """Safety stock, reorder point and target stock, rounded UP to whole units."""
    ss_raw = cfg.service_level_z * demand_std * math.sqrt(cfg.lead_time_days)
    return pd.DataFrame(
        {
            "safety_stock": np.ceil(ss_raw).astype(int),
            "reorder_point": np.ceil(avg_daily * cfg.lead_time_days + ss_raw).astype(int),
            "target_stock": np.ceil(avg_daily * (cfg.lead_time_days + cfg.review_period_days) + ss_raw).astype(int),
        },
        index=avg_daily.index,
    )


def movement_class(row: pd.Series, cfg: InventoryConfig) -> str:
    """Sales velocity class. Uses demand per selling day, not revenue."""
    if row["window_units"] == 0:
        return "Not selling"
    if row["selling_days"] < cfg.min_history_days:
        return "New (too little history)"
    if row["avg_daily_demand"] >= cfg.fast_moving_per_day:
        return "Fast-moving"
    if row["avg_daily_demand"] < cfg.slow_moving_per_day:
        return "Slow-moving"
    return "Normal"


def stock_status(row: pd.Series, cfg: InventoryConfig) -> str:
    if pd.isna(row["available_stock"]):
        return "Unknown (no inventory record)"
    if row["available_stock"] == 0:
        return "Out of stock"
    if row["avg_daily_demand"] > 0 and row["available_stock"] <= row["reorder_point"]:
        return "Below reorder point"
    if row["avg_daily_demand"] == 0 or row["days_of_cover"] > cfg.excess_cover_days:
        return "Excess stock"
    return "Healthy"


def stockout_risk(row: pd.Series, cfg: InventoryConfig) -> str:
    """High   : out of stock while there is demand, or stock will run out before a new order arrives
       Medium : stock at or below the reorder point (now using safety stock)
       Low    : enough stock, or no demand"""
    if pd.isna(row["available_stock"]):
        return "Unknown"
    if row["avg_daily_demand"] == 0:
        return "Low"
    if row["available_stock"] == 0 or row["days_of_cover"] < cfg.lead_time_days:
        return "High"
    if row["available_stock"] <= row["reorder_point"]:
        return "Medium"
    return "Low"


def analyse(
    sales: pd.DataFrame,
    inventory: pd.DataFrame,
    products: pd.DataFrame,
    stores: pd.DataFrame,
    cfg: InventoryConfig = InventoryConfig(),
    snapshot_date: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """One row per store-product: demand, reorder metrics, status, risk and reorder suggestion.

    Includes every inventory record plus pairs that sold but have no inventory record
    (their stock is unknown and they get no reorder suggestion).
    """
    keys = ["store_id", "product_id"]
    if snapshot_date is None:
        snapshot_date = sales["order_date"].max()  # assumption: stock snapshot taken on the last sales date

    demand = demand_stats(sales, snapshot_date, cfg)
    df = inventory[keys + ["available_stock"]].merge(demand, on=keys, how="outer")
    df["has_inventory_record"] = df["available_stock"].notna()

    for col in ("window_units", "lifetime_units", "selling_days", "avg_daily_demand", "demand_std"):
        df[col] = df[col].fillna(0)  # never sold: no demand

    df = df.join(reorder_metrics(df["avg_daily_demand"], df["demand_std"], cfg))
    df["days_of_cover"] = np.where(
        df["avg_daily_demand"] > 0, df["available_stock"] / df["avg_daily_demand"].replace(0, np.nan), np.inf
    )
    df.loc[df["available_stock"].isna(), "days_of_cover"] = np.nan

    df["movement_class"] = df.apply(movement_class, axis=1, cfg=cfg)
    df["stock_status"] = df.apply(stock_status, axis=1, cfg=cfg)
    df["stockout_risk"] = df.apply(stockout_risk, axis=1, cfg=cfg)
    df["not_sold_long_period"] = df["has_inventory_record"] & (df["available_stock"] > 0) & (
        df["days_since_last_sale"].isna() | (df["days_since_last_sale"] >= cfg.long_no_sale_days)
    )

    df["reorder_needed"] = (
        df["has_inventory_record"] & (df["avg_daily_demand"] > 0) & (df["available_stock"] <= df["reorder_point"])
    )
    gap = (df["target_stock"] - df["available_stock"]).clip(lower=0)
    df["suggested_reorder_qty"] = np.where(df["reorder_needed"], np.ceil(gap), 0).astype(int)

    # Attributes for reporting
    df = df.merge(products[["product_id", "product_name", "category", "unit_cost", "selling_price"]], on="product_id")
    df = df.merge(stores[["store_id", "store_name", "city", "location"]], on="store_id")
    df["stock_value_at_cost"] = (df["available_stock"] * df["unit_cost"]).round(2)
    df["daily_revenue_at_risk"] = (df["avg_daily_demand"] * df["selling_price"]).round(2)
    df["reorder_cost"] = (df["suggested_reorder_qty"] * df["unit_cost"]).round(2)
    df["snapshot_date"] = snapshot_date.date()

    df["reorder_priority_rank"] = reorder_priority(df)
    return df.sort_values(keys).reset_index(drop=True)


def reorder_priority(df: pd.DataFrame) -> pd.Series:
    """Order in which to reorder: highest risk first, then fewest days of cover,
    then the most revenue lost per day if the item runs out. Rank 1 = most urgent."""
    risk_order = {"High": 0, "Medium": 1}
    need = df[df["reorder_needed"]].copy()
    need["_risk"] = need["stockout_risk"].map(risk_order).fillna(2)
    need = need.sort_values(["_risk", "days_of_cover", "daily_revenue_at_risk"], ascending=[True, True, False])
    rank = pd.Series(pd.NA, index=df.index, dtype="Int64")
    rank.loc[need.index] = range(1, len(need) + 1)
    return rank


# --------------------------------------------------------------------------- #
# Step 3 - product-level views
# --------------------------------------------------------------------------- #
def inventory_turnover(
    sales: pd.DataFrame,
    inventory: pd.DataFrame,
    products: pd.DataFrame,
    cfg: InventoryConfig = InventoryConfig(),
    snapshot_date: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Turnover per product = annual cost of goods sold / stock value at cost.

    Annual COGS = COGS in the last `turnover_period_days`, scaled to 365 days when the
    product has sold for less than that period (e.g. launched recently).
    Approximation: only one stock snapshot exists, so it stands in for average inventory.
    """
    if snapshot_date is None:
        snapshot_date = sales["order_date"].max()
    start = snapshot_date - pd.Timedelta(cfg.turnover_period_days - 1, unit="D")
    recent = sales[sales["order_date"] >= start]

    cogs = recent.groupby("product_id")["total_cost"].sum().rename("cogs_period")
    first = sales.groupby("product_id")["order_date"].min()
    days = ((snapshot_date - first.clip(lower=start)).dt.days + 1).rename("days_on_sale")

    stock = inventory.merge(products[["product_id", "unit_cost"]], on="product_id")
    stock_value = (stock["available_stock"] * stock["unit_cost"]).groupby(stock["product_id"]).sum().rename("stock_value_at_cost")

    out = products[["product_id", "product_name", "category"]].set_index("product_id")
    out = out.join([cogs, days, stock_value]).fillna({"cogs_period": 0, "stock_value_at_cost": 0})
    out["annual_cogs"] = (out["cogs_period"] / out["days_on_sale"] * 365).round(2)
    out["turnover_per_year"] = np.where(
        out["stock_value_at_cost"] > 0, out["annual_cogs"] / out["stock_value_at_cost"].replace(0, np.nan), np.nan
    )
    out["days_of_inventory"] = 365 / out["turnover_per_year"]
    return out.reset_index()


def product_summary(status: pd.DataFrame, turnover: pd.DataFrame) -> pd.DataFrame:
    """One row per product: how many stores are in each condition."""
    g = status.groupby(["product_id", "product_name", "category"])
    out = g.agg(
        stores_selling=("window_units", lambda s: int((s > 0).sum())),
        units_in_stock=("available_stock", "sum"),
        avg_daily_demand_all_stores=("avg_daily_demand", "sum"),
        stores_out_of_stock=("stock_status", lambda s: int((s == "Out of stock").sum())),
        stores_below_reorder_point=("stock_status", lambda s: int((s == "Below reorder point").sum())),
        stores_high_risk=("stockout_risk", lambda s: int((s == "High").sum())),
        stores_excess_stock=("stock_status", lambda s: int((s == "Excess stock").sum())),
        stores_unknown_stock=("stock_status", lambda s: int(s.str.startswith("Unknown").sum())),
        units_to_reorder=("suggested_reorder_qty", "sum"),
    ).reset_index()
    out["days_of_cover_all_stores"] = out["units_in_stock"] / out["avg_daily_demand_all_stores"].replace(0, np.nan)
    out = out.merge(turnover[["product_id", "turnover_per_year", "days_of_inventory"]], on="product_id")
    return out.sort_values("stores_high_risk", ascending=False).reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Step 4 - write reorder levels back to PostgreSQL
# --------------------------------------------------------------------------- #
def update_database(status: pd.DataFrame, cfg: InventoryConfig) -> int:
    """Set inventory.reorder_level and lead_time_days for every inventory record."""
    import psycopg2
    from psycopg2.extras import execute_values

    rows = status[status["has_inventory_record"]][["store_id", "product_id", "reorder_point"]]
    values = [(int(s), int(p), int(r)) for s, p, r in rows.itertuples(index=False)]
    # The password is read by libpq from the user's own pgpass file - never stored here.
    with psycopg2.connect(host="127.0.0.1", dbname="retailpulse_db", user="postgres") as conn, conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE rl (store_id INT, product_id INT, reorder_level INT) ON COMMIT DROP")
        execute_values(cur, "INSERT INTO rl VALUES %s", values)
        cur.execute(
            """
            UPDATE inventory i
            SET reorder_level = rl.reorder_level, lead_time_days = %s
            FROM rl
            WHERE i.store_id = rl.store_id AND i.product_id = rl.product_id
            """,
            (cfg.lead_time_days,),
        )
        updated = cur.rowcount
    if updated != len(values):
        raise RuntimeError(f"Expected to update {len(values)} inventory rows, updated {updated}")
    return updated


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update-db", action="store_true", help="write reorder levels to PostgreSQL")
    args = parser.parse_args()

    pd.set_option("display.width", 170)
    pd.set_option("display.max_columns", 20)
    cfg = InventoryConfig()
    sales, inventory, products, stores = load_inputs()
    status = analyse(sales, inventory, products, stores, cfg)
    turnover = inventory_turnover(sales, inventory, products, cfg)
    summary = product_summary(status, turnover)

    status.to_csv(PROCESSED_DIR / "inventory_status.csv", index=False)
    summary.to_csv(PROCESSED_DIR / "inventory_product_summary.csv", index=False)

    rec = status[status["has_inventory_record"]]
    print("=== Assumptions ===")
    for k, v in asdict(cfg).items():
        print(f"  {k:<22} {v}")
    print(f"  snapshot_date          {status['snapshot_date'].iloc[0]}")

    print("\n=== Overview ===")
    print(f"  store-product pairs with an inventory record : {len(rec):,}")
    print(f"  pairs that sold but have no record (unknown)  : {(~status['has_inventory_record']).sum():,}")
    print(f"  total units in stock                          : {int(rec['available_stock'].sum()):,}")
    print(f"  stock value at cost                           : {rec['stock_value_at_cost'].sum():,.2f}")
    print("\n  Stock status:\n" + status["stock_status"].value_counts().to_string())
    print("\n  Stockout risk:\n" + status["stockout_risk"].value_counts().to_string())
    print("\n  Movement class:\n" + status["movement_class"].value_counts().to_string())

    cols = ["reorder_priority_rank", "store_name", "product_name", "available_stock", "avg_daily_demand",
            "days_of_cover", "reorder_point", "target_stock", "suggested_reorder_qty", "stockout_risk"]
    print(f"\n=== Q1/Q5: reorder needed at {int(rec['reorder_needed'].sum())} store-product pairs. Top 15 by priority ===")
    print(status.sort_values("reorder_priority_rank").head(15)[cols].round(2).to_string(index=False))
    print(f"  total suggested units: {status['suggested_reorder_qty'].sum():,}  cost: {status['reorder_cost'].sum():,.2f}")

    print("\n=== Q2: products with the most high-risk stores ===")
    print(summary.head(10)[["product_name", "stores_selling", "stores_out_of_stock", "stores_high_risk",
                            "stores_below_reorder_point", "days_of_cover_all_stores"]].round(1).to_string(index=False))

    print(f"\n=== Q3: stock not sold for {cfg.long_no_sale_days}+ days ({int(status['not_sold_long_period'].sum())} pairs) ===")
    nl = status[status["not_sold_long_period"]].sort_values("days_since_last_sale", ascending=False, na_position="first")
    print(nl.head(10)[["store_name", "product_name", "available_stock", "last_sale", "days_since_last_sale",
                       "stock_value_at_cost"]].to_string(index=False))

    print("\n=== Q4: excess stock by product (stores with > %d days of cover or no demand) ===" % cfg.excess_cover_days)
    print(summary.sort_values("stores_excess_stock", ascending=False).head(8)[
        ["product_name", "stores_excess_stock", "units_in_stock", "days_of_cover_all_stores", "turnover_per_year"]
    ].round(1).to_string(index=False))

    print("\n=== Inventory turnover (lowest and highest) ===")
    t = turnover.dropna(subset=["turnover_per_year"]).sort_values("turnover_per_year")
    tc = ["product_name", "category", "annual_cogs", "stock_value_at_cost", "turnover_per_year", "days_of_inventory"]
    print(pd.concat([t.head(5), t.tail(5)])[tc].round(1).to_string(index=False))

    print("\n=== Unknown stock (sold, but no inventory record) ===")
    unk = status[~status["has_inventory_record"]]
    print(unk.groupby("product_name")["store_id"].count().sort_values(ascending=False).to_string())

    if args.update_db:
        n = update_database(status, cfg)
        print(f"\nPostgreSQL: reorder_level written for {n:,} inventory rows.")


if __name__ == "__main__":
    main()

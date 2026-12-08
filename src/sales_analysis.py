"""
Phase 4 - Sales performance analysis.

Answers the Module 1 business questions using the cleaned data:
  1. Which products generate the highest revenue?
  2. Which product categories are most profitable?
  3. Which stores perform best and worst?
  4. During which months do sales increase or decrease?
  5. (Discount impact cannot be analysed: the dataset has no discount data.)
Plus: why did the profit margin fall in 2023?

Metric definitions (identical in SQL and Power BI):
  Revenue          = SUM(quantity x unit_price)
  Cost             = SUM(quantity x unit_cost)
  Profit           = Revenue - Cost
  Profit margin %  = Profit / Revenue x 100
  Orders           = number of distinct order_id (one Sale_ID = one order)
  Units sold       = SUM(quantity)
  Average order value (AOV) = Revenue / Orders

All functions take a DataFrame and return a DataFrame or dict, so they can be
tested with small hand-made tables.

Run from the project root:
    python src/sales_analysis.py
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
# Compact column types keep memory low (the laptop this was built on has 8 GB RAM).
# Money stays float64 so that totals over 800k rows remain exact to the cent after rounding.
SALES_DTYPES = {
    "order_id": "int32",
    "store_id": "int16",
    "product_id": "int16",
    "quantity": "int16",
    "unit_price": "float64",
    "unit_cost": "float64",
    "total_amount": "float64",
    "total_cost": "float64",
    "profit": "float64",
}


def load_sales(processed_dir: Path = PROCESSED_DIR) -> pd.DataFrame:
    """Cleaned sales joined with product and store attributes.

    Product and store attributes are added as categorical columns: each name is
    stored once instead of once per sale, which saves several hundred MB.
    """
    sales = pd.read_csv(processed_dir / "sales_clean.csv", dtype=SALES_DTYPES, parse_dates=["order_date"])
    products = pd.read_csv(processed_dir / "products_clean.csv").set_index("product_id")
    stores = pd.read_csv(processed_dir / "stores_clean.csv").set_index("store_id")

    for col in ("product_name", "category"):
        sales[col] = sales["product_id"].map(products[col]).astype("category")
    for col in ("store_name", "city", "location"):
        sales[col] = sales["store_id"].map(stores[col]).astype("category")

    if sales[["product_name", "store_name"]].isna().any().any():
        raise ValueError("Some sales could not be matched to a product or store")
    return sales


# --------------------------------------------------------------------------- #
# Core metric helper
# --------------------------------------------------------------------------- #
def summarise(df: pd.DataFrame, by: list[str] | None = None) -> pd.DataFrame:
    """Revenue, cost, profit, margin, orders, units and AOV, optionally grouped."""
    grouped = df.groupby(by, observed=True) if by else df.groupby(lambda _: "total")
    out = grouped.agg(
        revenue=("total_amount", "sum"),
        cost=("total_cost", "sum"),
        profit=("profit", "sum"),
        orders=("order_id", "nunique"),
        units=("quantity", "sum"),
    )
    out["margin_pct"] = 100 * out["profit"] / out["revenue"]
    out["aov"] = out["revenue"] / out["orders"]
    out[["revenue", "cost", "profit"]] = out[["revenue", "cost", "profit"]].round(2)
    return out.reset_index() if by else out


def kpis(df: pd.DataFrame) -> dict:
    """Headline KPIs for the whole data set (or a filtered part of it)."""
    s = summarise(df).iloc[0]
    return {
        "revenue": round(float(s["revenue"]), 2),
        "cost": round(float(s["cost"]), 2),
        "profit": round(float(s["profit"]), 2),
        "margin_pct": round(float(s["margin_pct"]), 2),
        "orders": int(s["orders"]),
        "units": int(s["units"]),
        "aov": round(float(s["aov"]), 2),
        "first_date": df["order_date"].min().date(),
        "last_date": df["order_date"].max().date(),
    }


# --------------------------------------------------------------------------- #
# Time trends
# --------------------------------------------------------------------------- #
def monthly_trend(df: pd.DataFrame) -> pd.DataFrame:
    """One row per calendar month, with month-over-month revenue change."""
    d = df.assign(month=df["order_date"].dt.to_period("M"))
    out = summarise(d, ["month"]).sort_values("month")
    out["revenue_mom_pct"] = out["revenue"].pct_change() * 100
    out["cumulative_revenue"] = out["revenue"].cumsum().round(2)
    return out.reset_index(drop=True)


def quarterly_trend(df: pd.DataFrame) -> pd.DataFrame:
    d = df.assign(quarter=df["order_date"].dt.to_period("Q"))
    return summarise(d, ["quarter"]).sort_values("quarter").reset_index(drop=True)


def comparable_months(df: pd.DataFrame, year_a: int, year_b: int) -> list[int]:
    """Calendar months that have sales in BOTH years (for a fair YoY comparison)."""
    months = df.groupby(df["order_date"].dt.year)["order_date"].apply(lambda s: set(s.dt.month))
    if year_a not in months.index or year_b not in months.index:
        return []
    return sorted(months[year_a] & months[year_b])


def yoy_comparison(df: pd.DataFrame, year_a: int, year_b: int) -> pd.DataFrame:
    """Compare two years using only the months present in both.

    Returns one row per comparable month plus a 'Total' row.
    """
    months = comparable_months(df, year_a, year_b)
    d = df[df["order_date"].dt.month.isin(months) & df["order_date"].dt.year.isin([year_a, year_b])]
    d = d.assign(year=d["order_date"].dt.year, month_no=d["order_date"].dt.month)

    def wide(frame: pd.DataFrame) -> pd.DataFrame:
        pivot = frame.pivot_table(index="month_no", columns="year", values=["total_amount", "profit"], aggfunc="sum")
        return pd.DataFrame(
            {
                f"revenue_{year_a}": pivot[("total_amount", year_a)],
                f"revenue_{year_b}": pivot[("total_amount", year_b)],
                f"profit_{year_a}": pivot[("profit", year_a)],
                f"profit_{year_b}": pivot[("profit", year_b)],
            }
        )

    out = wide(d)
    out.loc["Total"] = out.sum()
    out["revenue_change_pct"] = 100 * (out[f"revenue_{year_b}"] / out[f"revenue_{year_a}"] - 1)
    out["profit_change_pct"] = 100 * (out[f"profit_{year_b}"] / out[f"profit_{year_a}"] - 1)
    out.index.name = "month"
    return out.round(2).reset_index()


# --------------------------------------------------------------------------- #
# Products, categories, stores
# --------------------------------------------------------------------------- #
def product_performance(df: pd.DataFrame) -> pd.DataFrame:
    out = summarise(df, ["product_name", "category"])
    out["revenue_share_pct"] = 100 * out["revenue"] / out["revenue"].sum()
    out["revenue_rank"] = out["revenue"].rank(ascending=False, method="min").astype(int)
    out["profit_rank"] = out["profit"].rank(ascending=False, method="min").astype(int)
    return out.sort_values("revenue_rank").reset_index(drop=True)


def top_products(df: pd.DataFrame, n: int = 10, by: str = "revenue") -> pd.DataFrame:
    return product_performance(df).nlargest(n, by).reset_index(drop=True)


def bottom_products(df: pd.DataFrame, n: int = 5, by: str = "revenue") -> pd.DataFrame:
    return product_performance(df).nsmallest(n, by).reset_index(drop=True)


def category_performance(df: pd.DataFrame) -> pd.DataFrame:
    out = summarise(df, ["category"])
    out["products"] = df.groupby("category", observed=True)["product_name"].nunique().reindex(out["category"]).values
    out["revenue_share_pct"] = 100 * out["revenue"] / out["revenue"].sum()
    out["profit_share_pct"] = 100 * out["profit"] / out["profit"].sum()
    return out.sort_values("profit", ascending=False).reset_index(drop=True)


def store_performance(df: pd.DataFrame) -> pd.DataFrame:
    out = summarise(df, ["store_id", "store_name", "city", "location"])
    out["revenue_rank"] = out["revenue"].rank(ascending=False, method="min").astype(int)
    return out.sort_values("revenue_rank").reset_index(drop=True)


def location_performance(df: pd.DataFrame) -> pd.DataFrame:
    """Compare store types fairly: totals AND revenue per store."""
    out = summarise(df, ["location"])
    out["stores"] = df.groupby("location", observed=True)["store_id"].nunique().reindex(out["location"]).values
    out["revenue_per_store"] = (out["revenue"] / out["stores"]).round(2)
    out["profit_per_store"] = (out["profit"] / out["stores"]).round(2)
    return out.sort_values("revenue_per_store", ascending=False).reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Why did margin change? (product-mix analysis)
# --------------------------------------------------------------------------- #
def margin_mix_analysis(df: pd.DataFrame, year_a: int, year_b: int) -> tuple[pd.DataFrame, dict]:
    """Explain the change in overall profit margin between two years.

    Overall margin = sum over products of (revenue share x product margin).
    Each product's contribution to the change is split into:
      mix effect  = change in revenue share x (product margin in year A - overall margin in year A)
      rate effect = revenue share in year B x (change in product margin)
    The contributions add up exactly to the change in overall margin.
    Selling more of a product whose margin is below the average lowers the overall margin.

    Only months present in both years are compared.
    """
    months = comparable_months(df, year_a, year_b)
    d = df[df["order_date"].dt.month.isin(months)]
    rows = {}
    for year in (year_a, year_b):
        y = d[d["order_date"].dt.year == year]
        p = y.groupby("product_name", observed=True).agg(revenue=("total_amount", "sum"), profit=("profit", "sum"))
        p["share"] = p["revenue"] / p["revenue"].sum()
        p["margin"] = p["profit"] / p["revenue"]
        rows[year] = p

    a, b = rows[year_a], rows[year_b]
    base_margin = a["profit"].sum() / a["revenue"].sum()
    new_margin = b["profit"].sum() / b["revenue"].sum()

    t = a[["share", "margin"]].join(b[["share", "margin"]], lsuffix="_a", rsuffix="_b", how="outer")
    # A product sold in only one of the two years has no margin in the other year.
    # Use its margin from the year it was sold, so that its whole effect counts as
    # a change in product mix (a new or dropped product), not as a price/cost change.
    t["margin_a"] = t["margin_a"].fillna(t["margin_b"])
    t["margin_b"] = t["margin_b"].fillna(t["margin_a"])
    t[["share_a", "share_b"]] = t[["share_a", "share_b"]].fillna(0)
    t["mix_effect_pts"] = 100 * (t["share_b"] - t["share_a"]) * (t["margin_a"] - base_margin)
    t["rate_effect_pts"] = 100 * t["share_b"] * (t["margin_b"] - t["margin_a"])
    t["total_effect_pts"] = t["mix_effect_pts"] + t["rate_effect_pts"]
    t["share_a"] *= 100
    t["share_b"] *= 100
    t["margin_a"] *= 100
    t["margin_b"] *= 100
    t = t.rename(
        columns={
            "share_a": f"revenue_share_{year_a}_pct",
            "share_b": f"revenue_share_{year_b}_pct",
            "margin_a": f"margin_{year_a}_pct",
            "margin_b": f"margin_{year_b}_pct",
        }
    )
    summary = {
        "months_compared": months,
        f"margin_{year_a}_pct": round(float(100 * base_margin), 2),
        f"margin_{year_b}_pct": round(float(100 * new_margin), 2),
        "change_pts": round(float(100 * (new_margin - base_margin)), 2),
        "mix_effect_pts": round(float(t["mix_effect_pts"].sum()), 2),
        "rate_effect_pts": round(float(t["rate_effect_pts"].sum()), 2),
    }
    return t.sort_values("total_effect_pts").reset_index().round(2), summary


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def main() -> None:
    pd.set_option("display.width", 160)
    pd.set_option("display.max_columns", 20)
    pd.set_option("display.float_format", lambda v: f"{v:,.2f}")
    df = load_sales()

    print("=== Headline KPIs ===")
    for k, v in kpis(df).items():
        print(f"  {k:<12} {v:,}" if isinstance(v, (int, float)) else f"  {k:<12} {v}")

    print("\n=== Monthly trend ===")
    print(monthly_trend(df)[["month", "revenue", "profit", "margin_pct", "orders", "revenue_mom_pct"]].to_string(index=False))

    print("\n=== Quarterly trend ===")
    print(quarterly_trend(df)[["quarter", "revenue", "profit", "margin_pct"]].to_string(index=False))

    print("\n=== Year over year (months present in both years) ===")
    print(yoy_comparison(df, 2022, 2023).to_string(index=False))

    cols = ["revenue_rank", "product_name", "category", "units", "revenue", "profit", "margin_pct", "revenue_share_pct"]
    print("\n=== Top 10 products by revenue ===")
    print(top_products(df)[cols].to_string(index=False))
    print("\n=== Bottom 5 products by revenue ===")
    print(bottom_products(df)[cols].to_string(index=False))
    print("\n=== Bottom 5 products by profit ===")
    print(bottom_products(df, by="profit")[cols].to_string(index=False))

    print("\n=== Categories ===")
    print(category_performance(df)[["category", "products", "revenue", "profit", "margin_pct", "profit_share_pct"]].to_string(index=False))

    stores = store_performance(df)
    scols = ["revenue_rank", "store_name", "location", "revenue", "profit", "margin_pct"]
    print("\n=== Best 5 stores ===")
    print(stores.head(5)[scols].to_string(index=False))
    print("\n=== Worst 5 stores ===")
    print(stores.tail(5)[scols].to_string(index=False))

    print("\n=== Store location types ===")
    print(location_performance(df)[["location", "stores", "revenue", "revenue_per_store", "margin_pct"]].to_string(index=False))

    table, summary = margin_mix_analysis(df, 2022, 2023)
    print("\n=== Why did margin change from 2022 to 2023? ===")
    print("  ", summary)
    print(table.head(6).to_string(index=False))
    print("  ...")
    print(table.tail(4).to_string(index=False))


if __name__ == "__main__":
    main()

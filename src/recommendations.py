"""
Phase 7 - Rule-based business recommendation engine.

Turns the results of the sales, inventory and forecasting phases into
explainable actions. One recommendation per product per rule. Every
recommendation carries: product, problem, supporting metric, recommendation,
reason and priority (High / Medium / Low). No randomness, no AI-generated text:
each sentence is filled in from the numbers.

Rules (thresholds in RuleConfig):
  1. LOW STOCK ALERT       stores at or below their reorder point -> replenish
  2. STOCKOUT RISK         forecast demand over the lead time (or lead time + review)
                           exceeds the stock held across all stores
  3. SLOW-MOVING INVENTORY stock in stores where the product sells < 0.2 units a day
                           or has not sold in the last 90 days -> review that stock
  4. DECLINING SALES       last 8 weeks more than 10% below the same weeks last year
  5. HIGH-PERFORMING       top 20% by profit in the last 90 days, margin >= average,
                           demand not declining -> keep it well stocked
  6. LOW PROFITABILITY     profit margin below 15% -> review price, cost or discounts

Run from the project root (after the earlier phases):
    python src/recommendations.py
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

PRIORITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}


@dataclass(frozen=True)
class RuleConfig:
    # 1. Low stock
    low_stock_high_share: float = 0.30      # >= 30% of stores at High stockout risk -> High
    low_stock_medium_share: float = 0.50    # >= 50% of stores at/below reorder point -> Medium
    # 2. Stockout risk (forecast vs chain stock)
    lead_time_weeks: int = 1                # 7-day lead time
    review_weeks: int = 2                   # 14-day review period
    # 3. Slow-moving
    slow_min_stores: int = 3                # flag when slow/not-selling stock sits in >= 3 stores
    slow_high_value: float = 1000.0         # stock value at cost tied up -> High
    slow_medium_value: float = 300.0        # -> Medium
    # 4. Declining sales
    decline_high_pct: float = -40.0         # <= -40% -> High
    decline_medium_pct: float = -20.0       # <= -20% -> Medium
    # 5. High performers
    top_profit_share: float = 0.20          # top 20% of products by recent profit
    recent_days: int = 90
    # 6. Low profitability
    low_margin_pct: float = 15.0
    low_margin_high_revenue_share: float = 5.0    # >= 5% of revenue -> High
    low_margin_medium_revenue_share: float = 1.0  # >= 1% -> Medium


def money(v: float) -> str:
    return f"${v:,.0f}"


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
def product_profit(sales: pd.DataFrame, products: pd.DataFrame, recent_days: int) -> pd.DataFrame:
    """Full-period revenue, profit, margin and recent (last N days) profit per product."""
    end = sales["order_date"].max()
    recent = sales[sales["order_date"] > end - pd.Timedelta(recent_days, unit="D")]
    full = sales.groupby("product_id").agg(revenue=("total_amount", "sum"), profit=("profit", "sum"))
    rec = recent.groupby("product_id").agg(recent_revenue=("total_amount", "sum"), recent_profit=("profit", "sum"))
    out = products[["product_id", "product_name", "category"]].set_index("product_id").join(full).join(rec).fillna(0)
    out["margin_pct"] = 100 * out["profit"] / out["revenue"].replace(0, np.nan)
    out["revenue_share_pct"] = 100 * out["revenue"] / out["revenue"].sum()
    return out.reset_index()


def load_inputs(processed_dir: Path = PROCESSED_DIR) -> dict[str, pd.DataFrame]:
    sales = pd.read_csv(
        processed_dir / "sales_clean.csv",
        usecols=["order_date", "product_id", "total_amount", "profit"],
        dtype={"product_id": "int16"},
        parse_dates=["order_date"],
    )
    future = pd.read_csv(processed_dir / "forecast_future.csv", parse_dates=["forecast_date"])
    return {
        "sales": sales,
        "products": pd.read_csv(processed_dir / "products_clean.csv"),
        "status": pd.read_csv(processed_dir / "inventory_status.csv"),
        "summary": pd.read_csv(processed_dir / "inventory_product_summary.csv"),
        "trend": pd.read_csv(processed_dir / "demand_trend.csv"),
        "forecast": future[future["selected"]],
    }


# --------------------------------------------------------------------------- #
# Rules: each returns a list of recommendation dicts
# --------------------------------------------------------------------------- #
def rec(rule, row, problem, metric, action, reason, priority) -> dict:
    return {
        "rule": rule,
        "product_id": int(row["product_id"]),
        "product_name": row["product_name"],
        "category": row["category"],
        "problem": problem,
        "supporting_metric": metric,
        "recommendation": action,
        "reason": reason,
        "priority": priority,
    }


def rule_low_stock(summary: pd.DataFrame, status: pd.DataFrame, cfg: RuleConfig) -> list[dict]:
    out = []
    recorded = status[status["has_inventory_record"]]
    stores = recorded.groupby("product_id").size()
    cost = status.groupby("product_id")["reorder_cost"].sum()
    for _, r in summary.iterrows():
        need = int(r["stores_out_of_stock"] + r["stores_below_reorder_point"])
        if need == 0:
            continue
        n = int(stores.get(r["product_id"], 0))
        high_share = r["stores_high_risk"] / n if n else 0
        need_share = need / n if n else 0
        priority = ("High" if high_share >= cfg.low_stock_high_share
                    else "Medium" if need_share >= cfg.low_stock_medium_share else "Low")
        out.append(rec(
            "LOW STOCK ALERT", r,
            f"Stock at or below the reorder point in {need} of {n} stores ({int(r['stores_out_of_stock'])} out of stock)",
            f"{int(r['stores_high_risk'])} stores at High stockout risk; suggested order {int(r['units_to_reorder']):,} units "
            f"({money(cost.get(r['product_id'], 0))} at cost)",
            f"Replenish the {need} stores, most urgent first (see reorder priority list)",
            "Available stock has fallen to or below the reorder point (average daily demand x 7-day lead time + safety stock), "
            "so a new order is needed now to avoid running out before it arrives",
            priority,
        ))
    return out


def rule_stockout_risk(summary: pd.DataFrame, forecast: pd.DataFrame, cfg: RuleConfig) -> list[dict]:
    out = []
    f = forecast.sort_values("forecast_date").groupby("product_id")["predicted_quantity"].apply(list)
    for _, r in summary.iterrows():
        weeks = f.get(r["product_id"])
        if weeks is None or pd.isna(r["units_in_stock"]):
            continue
        stock = float(r["units_in_stock"])
        lead = sum(weeks[: cfg.lead_time_weeks])
        cycle = sum(weeks[: cfg.lead_time_weeks + cfg.review_weeks])
        if lead > stock:
            priority, horizon, demand = "High", "the 7-day lead time", lead
        elif cycle > stock:
            priority, horizon, demand = "Medium", "the next 3 weeks (lead time + review period)", cycle
        else:
            continue
        out.append(rec(
            "STOCKOUT RISK", r,
            f"Forecast demand over {horizon} exceeds the stock held across all stores",
            f"Forecast {demand:,.0f} units vs {stock:,.0f} in stock (weekly forecast {weeks[0]:,.0f}; "
            f"{stock / weeks[0] if weeks[0] else float('nan'):.1f} weeks of cover)",
            "Place a chain-level replenishment order now and prioritise this product in the next delivery",
            "Even if all store stock were pooled, it would not cover forecast demand before new stock can arrive "
            "(forecast: 4-week moving average of weekly units)",
            priority,
        ))
    return out


def rule_slow_moving(status: pd.DataFrame, cfg: RuleConfig) -> list[dict]:
    out = []
    slow = status[status["has_inventory_record"] & (status["available_stock"] > 0)
                  & status["movement_class"].isin(["Slow-moving", "Not selling"])]
    for pid, g in slow.groupby("product_id"):
        if len(g) < cfg.slow_min_stores:
            continue
        value = g["stock_value_at_cost"].sum()
        priority = "High" if value >= cfg.slow_high_value else "Medium" if value >= cfg.slow_medium_value else "Low"
        not_selling = int((g["movement_class"] == "Not selling").sum())
        r = g.iloc[0]
        out.append(rec(
            "SLOW-MOVING INVENTORY", r,
            f"Stock is barely moving in {len(g)} stores ({not_selling} with no sales in the last 90 days)",
            f"{int(g['available_stock'].sum()):,} units worth {money(value)} at cost; "
            f"average {g['avg_daily_demand'].mean():.2f} units/day in these stores",
            "Review this stock: stop reordering for these stores, move units to stores where it sells, or promote it",
            "Sales velocity is below 0.2 units a day (or zero) over the last 90 days, measured per selling day, "
            "so this stock ties up cash and shelf space",
            priority,
        ))
    return out


def rule_declining(trend: pd.DataFrame, profit: pd.DataFrame, cfg: RuleConfig) -> list[dict]:
    out = []
    t = trend[trend["trend"] == "Decreasing"].merge(profit[["product_id", "category", "revenue_share_pct"]], on="product_id")
    for _, r in t.iterrows():
        ch = r["change_vs_last_year_pct"]
        priority = "High" if ch <= cfg.decline_high_pct else "Medium" if ch <= cfg.decline_medium_pct else "Low"
        out.append(rec(
            "DECLINING SALES", r,
            f"Weekly demand is {abs(ch):.0f}% lower than in the same weeks last year",
            f"Last 8 weeks: {r['recent_avg']:,.0f} units/week vs {r['same_weeks_last_year_avg']:,.0f} a year earlier; "
            f"{r['revenue_share_pct']:.1f}% of total revenue",
            "Investigate the cause (price, competition, availability, range) and lower future order quantities until demand recovers",
            "Comparing with the same weeks a year earlier removes seasonality, so the fall is not just the summer dip",
            priority,
        ))
    return out


def rule_high_performers(profit: pd.DataFrame, trend: pd.DataFrame, summary: pd.DataFrame, cfg: RuleConfig) -> list[dict]:
    out = []
    overall_margin = 100 * profit["profit"].sum() / profit["revenue"].sum()
    n_top = max(1, int(round(len(profit) * cfg.top_profit_share)))
    top = profit.nlargest(n_top, "recent_profit")
    top = top.merge(trend[["product_id", "trend"]], on="product_id", how="left")
    top = top.merge(summary[["product_id", "stores_out_of_stock", "stores_high_risk"]], on="product_id", how="left")
    rank = profit["recent_profit"].rank(ascending=False, method="min")
    for _, r in top.iterrows():
        if r["margin_pct"] < overall_margin or r["trend"] == "Decreasing":
            continue
        oos = int(r["stores_out_of_stock"])
        priority = "High" if oos > 0 or r["stores_high_risk"] > 0 else "Medium"
        out.append(rec(
            "HIGH-PERFORMING PRODUCT", r,
            "Top profit earner" + (f", but out of stock in {oos} stores" if oos else ""),
            f"#{int(rank[profit['product_id'] == r['product_id']].iloc[0])} by profit in the last {cfg.recent_days} days "
            f"({money(r['recent_profit'])}); margin {r['margin_pct']:.1f}% vs {overall_margin:.1f}% average; trend {r['trend']}",
            "Keep this product well stocked in every store and protect its availability first",
            f"It is in the top {int(cfg.top_profit_share * 100)}% of products by recent profit, earns an above-average margin, "
            "and its demand is not declining, so lost sales here cost the most profit",
            priority,
        ))
    return out


def rule_low_profitability(profit: pd.DataFrame, cfg: RuleConfig) -> list[dict]:
    out = []
    low = profit[(profit["revenue"] > 0) & (profit["margin_pct"] < cfg.low_margin_pct)]
    for _, r in low.iterrows():
        share = r["revenue_share_pct"]
        priority = ("High" if share >= cfg.low_margin_high_revenue_share
                    else "Medium" if share >= cfg.low_margin_medium_revenue_share else "Low")
        out.append(rec(
            "LOW PROFITABILITY", r,
            f"Sells well but keeps only {r['margin_pct']:.1f}% of revenue as profit",
            f"Revenue {money(r['revenue'])} ({share:.1f}% of total), profit {money(r['profit'])}; margin below {cfg.low_margin_pct:.0f}%",
            "Review the selling price and the supplier cost; check any discounting",
            "Its margin is well below the business average, so each sale adds little profit; "
            "a small price or cost improvement on a high-revenue product has a large effect",
            priority,
        ))
    return out


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #
def generate(inputs: dict[str, pd.DataFrame], cfg: RuleConfig = RuleConfig()) -> pd.DataFrame:
    profit = product_profit(inputs["sales"], inputs["products"], cfg.recent_days)
    summary = inputs["summary"].merge(inputs["products"][["product_id"]], on="product_id")
    recs = (
        rule_stockout_risk(summary, inputs["forecast"], cfg)
        + rule_low_stock(summary, inputs["status"], cfg)
        + rule_high_performers(profit, inputs["trend"], summary, cfg)
        + rule_declining(inputs["trend"], profit, cfg)
        + rule_low_profitability(profit, cfg)
        + rule_slow_moving(inputs["status"], cfg)
    )
    cols = ["rule", "product_id", "product_name", "category", "problem", "supporting_metric",
            "recommendation", "reason", "priority"]
    df = pd.DataFrame(recs, columns=cols)
    if df.empty:
        return df
    rule_order = {"STOCKOUT RISK": 0, "LOW STOCK ALERT": 1, "HIGH-PERFORMING PRODUCT": 2,
                  "DECLINING SALES": 3, "LOW PROFITABILITY": 4, "SLOW-MOVING INVENTORY": 5}
    df["_p"] = df["priority"].map(PRIORITY_ORDER)
    df["_r"] = df["rule"].map(rule_order)
    df = df.sort_values(["_p", "_r", "product_name"]).drop(columns=["_p", "_r"]).reset_index(drop=True)
    df.insert(0, "recommendation_id", [f"R{i:03d}" for i in range(1, len(df) + 1)])
    return df


def main() -> None:
    pd.set_option("display.width", 200)
    pd.set_option("display.max_colwidth", 90)
    recs = generate(load_inputs())
    recs.to_csv(PROCESSED_DIR / "recommendations.csv", index=False)
    print(f"{len(recs)} recommendations\n")
    print(pd.crosstab(recs["rule"], recs["priority"])[["High", "Medium", "Low"]].to_string())
    print("\n=== High priority ===")
    print(recs[recs["priority"] == "High"][["recommendation_id", "rule", "product_name", "supporting_metric"]].to_string(index=False))


if __name__ == "__main__":
    main()

"""
Tests for src/inventory_analysis.py.

Each test uses a tiny hand-made data set where the right answer can be worked
out on paper. Run from the project root:
    python -m unittest discover -s tests -v
"""

import math
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import inventory_analysis as ia  # noqa: E402

SNAPSHOT = pd.Timestamp("2023-01-10")
# Short windows keep the arithmetic easy to check by hand.
CFG = ia.InventoryConfig(
    demand_window_days=10,
    lead_time_days=2,
    review_period_days=3,
    service_level_z=1.65,
    min_history_days=4,
    fast_moving_per_day=2.0,
    slow_moving_per_day=0.2,
    long_no_sale_days=5,
    excess_cover_days=20,
    turnover_period_days=10,
)

PRODUCTS = pd.DataFrame(
    {
        "product_id": [1, 2, 3, 4],
        "product_name": ["Cheap fast toy", "Expensive slow toy", "New toy", "Never sold toy"],
        "category": ["Toys"] * 4,
        "unit_cost": [1.0, 100.0, 2.0, 5.0],
        "selling_price": [2.0, 200.0, 4.0, 10.0],
    }
)
STORES = pd.DataFrame({"store_id": [1], "store_name": ["S1"], "city": ["C"], "location": ["Downtown"]})


def sales_rows(rows):
    """rows: (date, product_id, quantity) at store 1."""
    df = pd.DataFrame(rows, columns=["order_date", "product_id", "quantity"])
    df["order_date"] = pd.to_datetime(df["order_date"])
    df["store_id"] = 1
    df = df.merge(PRODUCTS[["product_id", "unit_cost"]], on="product_id")
    df["total_cost"] = df["quantity"] * df["unit_cost"]
    return df.drop(columns="unit_cost")


def standard_sales():
    rows = []
    # Product 1: 3 units every day for the 10-day window 1-10 Jan (and earlier in December).
    for day in pd.date_range("2022-12-20", "2023-01-10"):
        rows.append((day, 1, 3))
    # Product 2: sold once in the window (1 unit on 5 Jan), plus once long ago.
    rows += [("2022-12-01", 2, 1), ("2023-01-05", 2, 1)]
    # Product 3: launched 8 Jan -> only 3 selling days (8, 9, 10 Jan): 2, 0, 4 units.
    rows += [("2023-01-08", 3, 2), ("2023-01-10", 3, 4)]
    return sales_rows(rows)


def inventory(stock_by_product):
    return pd.DataFrame(
        {"store_id": 1, "product_id": list(stock_by_product), "available_stock": list(stock_by_product.values())}
    )


def run(stock_by_product, sales=None):
    sales = standard_sales() if sales is None else sales
    out = ia.analyse(sales, inventory(stock_by_product), PRODUCTS, STORES, CFG, SNAPSHOT)
    return out.set_index("product_id")


class TestDemand(unittest.TestCase):
    def setUp(self):
        self.d = ia.demand_stats(standard_sales(), SNAPSHOT, CFG).set_index("product_id")

    def test_steady_product(self):
        self.assertEqual(self.d.loc[1, "selling_days"], 10)
        self.assertAlmostEqual(self.d.loc[1, "avg_daily_demand"], 3.0)
        self.assertAlmostEqual(self.d.loc[1, "demand_std"], 0.0)

    def test_zero_sale_days_count_as_zero_demand(self):
        # Product 2: one unit in 10 days -> 0.1 a day. Daily values: nine 0s and one 1.
        self.assertAlmostEqual(self.d.loc[2, "avg_daily_demand"], 0.1)
        self.assertAlmostEqual(self.d.loc[2, "demand_std"], np.std([0] * 9 + [1], ddof=1))

    def test_sales_before_window_are_ignored(self):
        self.assertEqual(self.d.loc[2, "window_units"], 1)    # the 1 Dec sale is outside the window
        self.assertEqual(self.d.loc[2, "lifetime_units"], 2)

    def test_new_product_measured_from_first_sale(self):
        # 6 units over 3 selling days = 2.0 a day (NOT 6 / 10 = 0.6).
        self.assertEqual(self.d.loc[3, "selling_days"], 3)
        self.assertAlmostEqual(self.d.loc[3, "avg_daily_demand"], 2.0)
        self.assertAlmostEqual(self.d.loc[3, "demand_std"], np.std([2, 0, 4], ddof=1))

    def test_days_since_last_sale(self):
        self.assertEqual(self.d.loc[1, "days_since_last_sale"], 0)
        self.assertEqual(self.d.loc[2, "days_since_last_sale"], 5)


class TestReorderFormulas(unittest.TestCase):
    def test_safety_stock_reorder_point_target(self):
        # d = 2, sd = 1, lead time 7, review 14, z = 1.65
        # SS  = 1.65 x 1 x sqrt(7)       = 4.365 -> 5
        # ROP = 2 x 7 + 4.365            = 18.37 -> 19
        # T   = 2 x (7 + 14) + 4.365     = 46.37 -> 47
        m = ia.reorder_metrics(pd.Series([2.0]), pd.Series([1.0]), ia.InventoryConfig()).iloc[0]
        self.assertEqual(m["safety_stock"], 5)
        self.assertEqual(m["reorder_point"], 19)
        self.assertEqual(m["target_stock"], 47)

    def test_zero_demand_gives_zero_levels(self):
        m = ia.reorder_metrics(pd.Series([0.0]), pd.Series([0.0]), ia.InventoryConfig()).iloc[0]
        self.assertEqual((m["safety_stock"], m["reorder_point"], m["target_stock"]), (0, 0, 0))


class TestClassification(unittest.TestCase):
    # Product 1 in CFG: d = 3, sd = 0 -> SS 0, ROP = 3 x 2 = 6, target = 3 x 5 = 15.

    def test_out_of_stock_is_high_risk_and_reordered_to_target(self):
        r = run({1: 0}).loc[1]
        self.assertEqual(r["reorder_point"], 6)
        self.assertEqual(r["target_stock"], 15)
        self.assertEqual(r["stock_status"], "Out of stock")
        self.assertEqual(r["stockout_risk"], "High")
        self.assertTrue(r["reorder_needed"])
        self.assertEqual(r["suggested_reorder_qty"], 15)  # 15 - 0

    def test_stock_lasting_less_than_lead_time_is_high_risk(self):
        r = run({1: 5}).loc[1]               # 5 / 3 = 1.67 days < 2-day lead time
        self.assertAlmostEqual(r["days_of_cover"], 5 / 3)
        self.assertEqual(r["stockout_risk"], "High")
        self.assertEqual(r["suggested_reorder_qty"], 10)  # 15 - 5

    def test_stock_at_reorder_point_is_medium_risk(self):
        r = run({1: 6}).loc[1]               # exactly the reorder point, 2 days of cover
        self.assertEqual(r["stock_status"], "Below reorder point")
        self.assertEqual(r["stockout_risk"], "Medium")
        self.assertEqual(r["suggested_reorder_qty"], 9)   # 15 - 6

    def test_stock_above_reorder_point_is_not_reordered(self):
        r = run({1: 7}).loc[1]
        self.assertEqual(r["stock_status"], "Healthy")
        self.assertEqual(r["stockout_risk"], "Low")
        self.assertFalse(r["reorder_needed"])
        self.assertEqual(r["suggested_reorder_qty"], 0)

    def test_excess_stock(self):
        r = run({1: 61}).loc[1]              # 61 / 3 = 20.3 days > 20
        self.assertEqual(r["stock_status"], "Excess stock")

    def test_slow_moving_uses_velocity_not_revenue(self):
        out = run({1: 10, 2: 10})
        # Product 2 earns more revenue per unit ($200) but sells 0.1 a day -> slow.
        self.assertEqual(out.loc[2, "movement_class"], "Slow-moving")
        # Product 1 sells only $2 items but 3 a day -> fast.
        self.assertEqual(out.loc[1, "movement_class"], "Fast-moving")

    def test_new_product_with_short_history(self):
        self.assertEqual(run({3: 10}).loc[3, "movement_class"], "New (too little history)")

    def test_never_sold_product_with_stock(self):
        r = run({4: 8}).loc[4]
        self.assertEqual(r["movement_class"], "Not selling")
        self.assertEqual(r["stock_status"], "Excess stock")
        self.assertEqual(r["stockout_risk"], "Low")
        self.assertTrue(r["not_sold_long_period"])
        self.assertFalse(r["reorder_needed"])

    def test_not_sold_for_long_period(self):
        out = run({1: 10, 2: 10})
        self.assertTrue(out.loc[2, "not_sold_long_period"])    # last sale 5 days ago (threshold 5)
        self.assertFalse(out.loc[1, "not_sold_long_period"])   # sold today

    def test_missing_inventory_record_is_unknown_not_zero(self):
        out = run({2: 10})                   # product 1 sells but has no inventory row
        r = out.loc[1]
        self.assertFalse(r["has_inventory_record"])
        self.assertEqual(r["stock_status"], "Unknown (no inventory record)")
        self.assertEqual(r["stockout_risk"], "Unknown")
        self.assertFalse(r["reorder_needed"])
        self.assertEqual(r["suggested_reorder_qty"], 0)


class TestPriority(unittest.TestCase):
    def test_high_risk_first_then_fewest_days_of_cover(self):
        out = run({1: 6, 3: 0, 2: 0})
        # Product 3 (out of stock, d = 2) and product 2 (out of stock, d = 0.1) are High.
        # Both have 0 days of cover, so the tie is broken by revenue lost per day:
        # product 3: 2 x $4 = $8 a day; product 2: 0.1 x $200 = $20 a day -> product 2 first.
        # Product 1 is Medium -> last.
        self.assertEqual(out.loc[2, "reorder_priority_rank"], 1)
        self.assertEqual(out.loc[3, "reorder_priority_rank"], 2)
        self.assertEqual(out.loc[1, "reorder_priority_rank"], 3)

    def test_items_not_needing_reorder_have_no_rank(self):
        self.assertTrue(pd.isna(run({1: 100}).loc[1, "reorder_priority_rank"]))


class TestTurnover(unittest.TestCase):
    def test_turnover_and_annualisation(self):
        sales = standard_sales()
        inv = inventory({1: 10, 3: 5})
        t = ia.inventory_turnover(sales, inv, PRODUCTS, CFG, SNAPSHOT).set_index("product_id")
        # Product 1: COGS in the 10-day period = 30 units x $1 = $30 -> $30 / 10 x 365 = $1,095 a year.
        # Stock value = 10 x $1 = $10 -> turnover 109.5, days of inventory = 365 / 109.5 = 3.33.
        self.assertAlmostEqual(t.loc[1, "annual_cogs"], 1095.0)
        self.assertAlmostEqual(t.loc[1, "turnover_per_year"], 109.5)
        self.assertAlmostEqual(t.loc[1, "days_of_inventory"], 365 / 109.5)
        # Product 3 sold for only 3 days: COGS 6 x $2 = $12 -> $12 / 3 x 365 = $1,460 a year.
        self.assertAlmostEqual(t.loc[3, "annual_cogs"], 1460.0)
        self.assertAlmostEqual(t.loc[3, "turnover_per_year"], 1460.0 / 10.0)

    def test_no_stock_means_no_turnover_figure(self):
        t = ia.inventory_turnover(standard_sales(), inventory({1: 10}), PRODUCTS, CFG, SNAPSHOT).set_index("product_id")
        self.assertTrue(math.isnan(t.loc[2, "turnover_per_year"]))


if __name__ == "__main__":
    unittest.main()

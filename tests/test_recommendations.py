"""
Tests for src/recommendations.py: each rule fires exactly when its condition is
met, carries all required fields, and gets the documented priority.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import recommendations as rc  # noqa: E402

CFG = rc.RuleConfig()
REQUIRED = ["product_name", "problem", "supporting_metric", "recommendation", "reason", "priority"]


def summary_row(pid=1, name="Toy", oos=0, below=0, high=0, stock=100, to_order=0):
    return {"product_id": pid, "product_name": name, "category": "Toys", "stores_out_of_stock": oos,
            "stores_below_reorder_point": below, "stores_high_risk": high, "units_in_stock": stock,
            "units_to_reorder": to_order}


def status_rows(pid=1, n=10, movement="Normal", stock=5, value=50.0, demand=1.0, cost=0.0):
    return pd.DataFrame({"product_id": pid, "product_name": "Toy", "category": "Toys",
                         "has_inventory_record": True, "available_stock": stock,
                         "movement_class": movement, "stock_value_at_cost": value,
                         "avg_daily_demand": demand, "reorder_cost": cost}, index=range(n))


class TestLowStock(unittest.TestCase):
    def run_rule(self, **kw):
        return rc.rule_low_stock(pd.DataFrame([summary_row(**kw)]), status_rows(n=10), CFG)

    def test_no_alert_when_no_store_needs_stock(self):
        self.assertEqual(self.run_rule(), [])

    def test_priorities(self):
        self.assertEqual(self.run_rule(below=4, high=3)[0]["priority"], "High")      # 30% high risk
        self.assertEqual(self.run_rule(below=5, high=2)[0]["priority"], "Medium")    # 50% need stock
        self.assertEqual(self.run_rule(below=2, high=1)[0]["priority"], "Low")

    def test_has_all_required_fields(self):
        r = self.run_rule(oos=2, below=3, high=2, to_order=40)[0]
        for f in REQUIRED:
            self.assertTrue(str(r[f]).strip(), f)
        self.assertIn("5 of 10 stores", r["problem"])
        self.assertIn("40 units", r["supporting_metric"])


class TestStockoutRisk(unittest.TestCase):
    def forecast(self, weekly):
        return pd.DataFrame({"product_id": 1, "forecast_date": pd.date_range("2023-09-25", periods=len(weekly), freq="7D"),
                             "predicted_quantity": weekly})

    def run_rule(self, stock, weekly):
        return rc.rule_stockout_risk(pd.DataFrame([summary_row(stock=stock)]), self.forecast(weekly), CFG)

    def test_high_when_lead_time_demand_exceeds_stock(self):
        self.assertEqual(self.run_rule(stock=90, weekly=[100, 100, 100, 100])[0]["priority"], "High")

    def test_medium_when_three_week_demand_exceeds_stock(self):
        # 1 week (100) <= 250 < 3 weeks (300)
        self.assertEqual(self.run_rule(stock=250, weekly=[100, 100, 100, 100])[0]["priority"], "Medium")

    def test_no_alert_when_stock_covers_three_weeks(self):
        self.assertEqual(self.run_rule(stock=300, weekly=[100, 100, 100, 100]), [])


class TestSlowMoving(unittest.TestCase):
    def test_needs_minimum_number_of_stores(self):
        self.assertEqual(rc.rule_slow_moving(status_rows(n=2, movement="Slow-moving"), CFG), [])
        self.assertEqual(len(rc.rule_slow_moving(status_rows(n=3, movement="Slow-moving"), CFG)), 1)

    def test_priority_by_value_tied_up(self):
        def prio(value_each):
            return rc.rule_slow_moving(status_rows(n=4, movement="Not selling", value=value_each), CFG)[0]["priority"]
        self.assertEqual(prio(250.0), "High")     # 4 x 250 = 1,000
        self.assertEqual(prio(75.0), "Medium")    # 300
        self.assertEqual(prio(10.0), "Low")

    def test_normal_movers_and_empty_shelves_are_ignored(self):
        self.assertEqual(rc.rule_slow_moving(status_rows(n=5, movement="Normal"), CFG), [])
        self.assertEqual(rc.rule_slow_moving(status_rows(n=5, movement="Slow-moving", stock=0), CFG), [])


class TestDeclining(unittest.TestCase):
    def run_rule(self, change, trend="Decreasing"):
        t = pd.DataFrame([{"product_id": 1, "product_name": "Toy", "trend": trend, "change_vs_last_year_pct": change,
                           "recent_avg": 50.0, "same_weeks_last_year_avg": 100.0}])
        p = pd.DataFrame([{"product_id": 1, "category": "Toys", "revenue_share_pct": 2.0}])
        return rc.rule_declining(t, p, CFG)

    def test_priorities(self):
        self.assertEqual(self.run_rule(-45)[0]["priority"], "High")
        self.assertEqual(self.run_rule(-25)[0]["priority"], "Medium")
        self.assertEqual(self.run_rule(-12)[0]["priority"], "Low")

    def test_only_decreasing_products(self):
        self.assertEqual(self.run_rule(5, trend="Stable"), [])


def profit_table(rows):
    """rows: (pid, revenue, profit, recent_profit)"""
    df = pd.DataFrame(rows, columns=["product_id", "revenue", "profit", "recent_profit"])
    df["product_name"] = "P" + df["product_id"].astype(str)
    df["category"] = "Toys"
    df["recent_revenue"] = 0
    df["margin_pct"] = 100 * df["profit"] / df["revenue"]
    df["revenue_share_pct"] = 100 * df["revenue"] / df["revenue"].sum()
    return df


class TestHighPerformers(unittest.TestCase):
    def setUp(self):
        # 10 products -> top 20% = 2 by recent profit (products 1 and 2).
        rows = [(1, 100, 60, 1000), (2, 100, 10, 900)] + [(i, 100, 30, 10) for i in range(3, 11)]
        self.profit = profit_table(rows)
        self.summary = pd.DataFrame([summary_row(pid=i) for i in range(1, 11)])

    def trend(self, t1="Stable"):
        return pd.DataFrame({"product_id": range(1, 11), "trend": [t1] + ["Stable"] * 9})

    def test_top_profit_with_good_margin(self):
        out = rc.rule_high_performers(self.profit, self.trend(), self.summary, CFG)
        self.assertEqual([r["product_id"] for r in out], [1])   # product 2 has a below-average margin
        self.assertEqual(out[0]["priority"], "Medium")

    def test_declining_products_are_excluded(self):
        self.assertEqual(rc.rule_high_performers(self.profit, self.trend("Decreasing"), self.summary, CFG), [])

    def test_out_of_stock_raises_priority(self):
        self.summary.loc[0, "stores_out_of_stock"] = 2
        out = rc.rule_high_performers(self.profit, self.trend(), self.summary, CFG)
        self.assertEqual(out[0]["priority"], "High")
        self.assertIn("out of stock in 2 stores", out[0]["problem"])


class TestLowProfitability(unittest.TestCase):
    def test_margin_threshold_and_priority(self):
        # revenue shares: 60%, 30%, 9.5%, 0.5%
        p = profit_table([(1, 600, 60, 0), (2, 300, 90, 0), (3, 95, 9, 0), (4, 5, 0.5, 0)])
        out = {r["product_id"]: r["priority"] for r in rc.rule_low_profitability(p, CFG)}
        self.assertEqual(out, {1: "High", 3: "High", 4: "Low"})   # product 2 has a 30% margin

    def test_exactly_15_percent_is_not_flagged(self):
        p = profit_table([(1, 100, 15, 0)])
        self.assertEqual(rc.rule_low_profitability(p, CFG), [])


class TestEngineOutput(unittest.TestCase):
    def test_real_output_is_complete_and_ordered(self):
        path = rc.PROCESSED_DIR / "recommendations.csv"
        if not path.exists():
            self.skipTest("run src/recommendations.py first")
        recs = pd.read_csv(path)
        self.assertTrue(recs[REQUIRED].notna().all().all())
        self.assertTrue(recs["recommendation_id"].is_unique)
        order = recs["priority"].map(rc.PRIORITY_ORDER)
        self.assertTrue(order.is_monotonic_increasing)
        self.assertEqual(set(recs["rule"]), {"LOW STOCK ALERT", "STOCKOUT RISK", "SLOW-MOVING INVENTORY",
                                             "DECLINING SALES", "HIGH-PERFORMING PRODUCT", "LOW PROFITABILITY"})


if __name__ == "__main__":
    unittest.main()

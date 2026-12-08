"""
Tests for sales data cleaning and sales calculations.

Each test builds a tiny hand-made table where the correct answer can be worked
out by hand, then checks the code gives exactly that answer.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import data_cleaning as dc  # noqa: E402
import sales_analysis as sa  # noqa: E402


def make_products() -> pd.DataFrame:
    raw = pd.DataFrame(
        {
            "Product_ID": ["1", "2"],
            "Product_Name": ["Toy A", "Toy B"],
            "Product_Category": ["Toys", "Games"],
            "Product_Cost": ["$5.00 ", "$10.00 "],
            "Product_Price": ["$9.99 ", "$8.00 "],
        }
    )
    return dc.clean_products(raw, dc.QualityReport())


def make_stores() -> pd.DataFrame:
    raw = pd.DataFrame(
        {
            "Store_ID": ["1", "2"],
            "Store_Name": ["Store 1", "Store 2"],
            "Store_City": ["Cuidad de Mexico", "Monterrey"],
            "Store_Location": ["Downtown", "Airport"],
            "Store_Open_Date": ["2010-01-01", "2023-06-01"],
        }
    )
    return dc.clean_stores(raw, dc.QualityReport())


def sales_frame(rows: list[list[str]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["Sale_ID", "Date", "Store_ID", "Product_ID", "Units"])


def check(report: dc.QualityReport, table: str, name: str) -> int:
    q = report.to_frame()
    return int(q.loc[(q["table"] == table) & (q["check"] == name), "rows_affected"].iloc[0])


class TestProductCleaning(unittest.TestCase):
    def test_money_strings_are_parsed(self):
        products = make_products()
        self.assertEqual(products.loc[0, "unit_cost"], 5.00)
        self.assertEqual(products.loc[0, "selling_price"], 9.99)

    def test_price_below_cost_is_kept_and_reported(self):
        report = dc.QualityReport()
        raw = pd.DataFrame(
            {
                "Product_ID": ["1"],
                "Product_Name": ["Toy"],
                "Product_Category": ["Toys"],
                "Product_Cost": ["$10.00"],
                "Product_Price": ["$8.00"],
            }
        )
        products = dc.clean_products(raw, report)
        self.assertEqual(len(products), 1)
        self.assertEqual(check(report, "products", "price below cost"), 1)


class TestStoreCleaning(unittest.TestCase):
    def test_city_typo_is_corrected(self):
        stores = make_stores()
        self.assertEqual(stores.loc[0, "city"], "Ciudad de Mexico")


class TestSalesCleaning(unittest.TestCase):
    def setUp(self):
        self.products = make_products()
        self.stores = make_stores()

    def clean(self, rows):
        report = dc.QualityReport()
        sales = dc.clean_sales(sales_frame(rows), self.products, self.stores, report)
        return sales, report

    def test_exact_duplicate_row_is_removed_once(self):
        sales, report = self.clean(
            [
                ["1", "2023-01-01", "1", "1", "2"],
                ["1", "2023-01-01", "1", "1", "2"],
            ]
        )
        self.assertEqual(len(sales), 1)
        self.assertEqual(check(report, "sales", "exact duplicate rows"), 1)

    def test_reused_sale_id_keeps_first_record(self):
        sales, report = self.clean(
            [
                ["7", "2023-01-01", "1", "1", "1"],
                ["7", "2023-01-02", "1", "2", "3"],
            ]
        )
        self.assertEqual(len(sales), 1)
        self.assertEqual(sales.loc[0, "product_id"], 1)
        self.assertEqual(check(report, "sales", "duplicate Sale_ID (different content)"), 1)

    def test_missing_values_are_dropped_and_counted(self):
        sales, report = self.clean(
            [
                ["1", "2023-01-01", "1", "1", "1"],
                ["2", "2023-01-01", "", "1", "1"],  # missing store
                ["3", "2023-01-01", "1", "1", ""],  # missing units
            ]
        )
        self.assertEqual(len(sales), 1)
        self.assertEqual(check(report, "sales", "missing Store_ID"), 1)
        self.assertEqual(check(report, "sales", "missing Units"), 1)

    def test_invalid_date_is_dropped_and_counted_once(self):
        sales, report = self.clean(
            [
                ["1", "2023-01-01", "1", "1", "1"],
                ["2", "31/01/2023", "1", "1", "1"],  # not ISO format
                ["3", "2023-02-30", "1", "1", "1"],  # impossible date
            ]
        )
        self.assertEqual(len(sales), 1)
        self.assertEqual(check(report, "sales", "invalid Date (unparseable)"), 2)
        self.assertEqual(check(report, "sales", "missing Date"), 0)

    def test_zero_and_negative_units_are_dropped(self):
        sales, report = self.clean(
            [
                ["1", "2023-01-01", "1", "1", "1"],
                ["2", "2023-01-01", "1", "1", "0"],
                ["3", "2023-01-01", "1", "1", "-2"],
            ]
        )
        self.assertEqual(len(sales), 1)
        self.assertEqual(check(report, "sales", "Units <= 0"), 2)

    def test_unknown_product_and_store_are_dropped(self):
        sales, report = self.clean(
            [
                ["1", "2023-01-01", "1", "1", "1"],
                ["2", "2023-01-01", "1", "99", "1"],
                ["3", "2023-01-01", "99", "1", "1"],
            ]
        )
        self.assertEqual(len(sales), 1)
        self.assertEqual(check(report, "sales", "unknown Product_ID"), 1)
        self.assertEqual(check(report, "sales", "unknown Store_ID"), 1)

    def test_sale_before_store_opened_is_reported_not_dropped(self):
        sales, report = self.clean([["1", "2023-01-01", "2", "1", "1"]])  # store 2 opens 2023-06-01
        self.assertEqual(len(sales), 1)
        self.assertEqual(check(report, "sales", "sale before store open date"), 1)


class TestSalesCalculations(unittest.TestCase):
    def setUp(self):
        sales_rows = [
            ["1", "2023-01-01", "1", "1", "2"],  # Toy A: 2 x 9.99 = 19.98 revenue, 2 x 5 = 10 cost
            ["2", "2023-01-02", "1", "2", "3"],  # Toy B: 3 x 8.00 = 24.00 revenue, 3 x 10 = 30 cost
        ]
        self.sales = dc.clean_sales(sales_frame(sales_rows), make_products(), make_stores(), dc.QualityReport())

    def test_revenue_is_units_times_price(self):
        self.assertEqual(list(self.sales["total_amount"]), [19.98, 24.00])

    def test_profit_is_revenue_minus_cost(self):
        self.assertEqual(list(self.sales["profit"]), [9.98, -6.00])

    def test_totals(self):
        self.assertAlmostEqual(self.sales["total_amount"].sum(), 43.98, places=2)
        self.assertAlmostEqual(self.sales["profit"].sum(), 3.98, places=2)


class TestInventoryCoverage(unittest.TestCase):
    def test_sold_without_inventory_and_unsold_inventory_are_counted(self):
        sales = pd.DataFrame({"store_id": [1, 1, 2], "product_id": [1, 2, 1]})
        inventory = pd.DataFrame({"store_id": [1, 2], "product_id": [1, 2], "available_stock": [5, 3]})
        report = dc.QualityReport()
        dc.check_coverage(sales, inventory, report)
        self.assertEqual(check(report, "inventory", "sold but no inventory record"), 2)
        self.assertEqual(check(report, "inventory", "inventory record never sold"), 1)


# --------------------------------------------------------------------------- #
# Sales analysis (src/sales_analysis.py)
# --------------------------------------------------------------------------- #
def analysis_frame() -> pd.DataFrame:
    """Five hand-made sales. Expected answers are worked out in the comments.

    order  date        product  category  store  qty  price  cost  revenue  profit
      1    2022-01-31  A        Toys      S1     2    10     6      20.00    8.00
      2    2022-02-01  B        Games     S1     1    30    10      30.00   20.00
      3    2022-02-15  A        Toys      S2     3    10     6      30.00   12.00
      4    2023-01-10  A        Toys      S2     1    10     6      10.00    4.00
      5    2023-03-05  B        Games     S1     2    30    10      60.00   40.00
    """
    rows = [
        (1, "2022-01-31", "A", "Toys", 1, "S1", "Downtown", 2, 10.0, 6.0),
        (2, "2022-02-01", "B", "Games", 1, "S1", "Downtown", 1, 30.0, 10.0),
        (3, "2022-02-15", "A", "Toys", 2, "S2", "Airport", 3, 10.0, 6.0),
        (4, "2023-01-10", "A", "Toys", 2, "S2", "Airport", 1, 10.0, 6.0),
        (5, "2023-03-05", "B", "Games", 1, "S1", "Downtown", 2, 30.0, 10.0),
    ]
    df = pd.DataFrame(
        rows,
        columns=["order_id", "order_date", "product_name", "category", "store_id",
                 "store_name", "location", "quantity", "unit_price", "unit_cost"],
    )
    df["order_date"] = pd.to_datetime(df["order_date"])
    df["city"] = "City"
    df["total_amount"] = df["quantity"] * df["unit_price"]
    df["total_cost"] = df["quantity"] * df["unit_cost"]
    df["profit"] = df["total_amount"] - df["total_cost"]
    return df


class TestSalesAnalysis(unittest.TestCase):
    def setUp(self):
        self.df = analysis_frame()

    def test_kpis(self):
        k = sa.kpis(self.df)
        self.assertEqual(k["revenue"], 150.00)   # 20 + 30 + 30 + 10 + 60
        self.assertEqual(k["profit"], 84.00)     # 8 + 20 + 12 + 4 + 40
        self.assertEqual(k["orders"], 5)
        self.assertEqual(k["units"], 9)
        self.assertEqual(k["aov"], 30.00)        # 150 / 5
        self.assertEqual(k["margin_pct"], 56.00)  # 84 / 150

    def test_aov_counts_distinct_orders(self):
        # Two lines with the same order_id are ONE order: AOV = 150 / 4 orders.
        df = self.df.copy()
        df.loc[4, "order_id"] = 4
        self.assertEqual(sa.kpis(df)["orders"], 4)
        self.assertEqual(sa.kpis(df)["aov"], 37.50)

    def test_monthly_aggregation_respects_month_boundaries(self):
        m = sa.monthly_trend(self.df).set_index(sa.monthly_trend(self.df)["month"].astype(str))
        self.assertEqual(m.loc["2022-01", "revenue"], 20.00)  # 31 Jan stays in January
        self.assertEqual(m.loc["2022-02", "revenue"], 60.00)  # 1 Feb + 15 Feb
        self.assertEqual(m.loc["2023-01", "revenue"], 10.00)
        self.assertEqual(m.loc["2023-03", "revenue"], 60.00)
        self.assertAlmostEqual(m["revenue"].sum(), 150.00)   # nothing lost or double counted
        self.assertAlmostEqual(m.loc["2022-02", "revenue_mom_pct"], 200.0)  # 20 -> 60

    def test_yoy_uses_only_months_present_in_both_years(self):
        # 2022 has Jan, Feb; 2023 has Jan, Mar -> only January is comparable.
        self.assertEqual(sa.comparable_months(self.df, 2022, 2023), [1])
        yoy = sa.yoy_comparison(self.df, 2022, 2023).set_index("month")
        self.assertEqual(yoy.loc["Total", "revenue_2022"], 20.00)
        self.assertEqual(yoy.loc["Total", "revenue_2023"], 10.00)
        self.assertEqual(yoy.loc["Total", "revenue_change_pct"], -50.00)

    def test_product_ranking_and_share(self):
        p = sa.product_performance(self.df).set_index("product_name")
        self.assertEqual(p.loc["B", "revenue"], 90.00)
        self.assertEqual(p.loc["B", "revenue_rank"], 1)
        self.assertAlmostEqual(p.loc["B", "revenue_share_pct"], 60.0)
        self.assertEqual(sa.top_products(self.df, n=1)["product_name"].iloc[0], "B")
        self.assertEqual(sa.bottom_products(self.df, n=1)["product_name"].iloc[0], "A")

    def test_category_profit_share(self):
        c = sa.category_performance(self.df).set_index("category")
        self.assertEqual(c.loc["Games", "profit"], 60.00)
        self.assertAlmostEqual(c.loc["Games", "profit_share_pct"], 100 * 60 / 84)

    def test_location_revenue_is_also_given_per_store(self):
        loc = sa.location_performance(self.df).set_index("location")
        self.assertEqual(loc.loc["Downtown", "revenue"], 110.00)
        self.assertEqual(loc.loc["Downtown", "stores"], 1)
        self.assertEqual(loc.loc["Downtown", "revenue_per_store"], 110.00)

    def test_margin_mix_effects_add_up_to_total_change(self):
        # Jan only: 2022 sells A (margin 40%); 2023 sells A (40%). No change.
        # Add a new high-margin product in Jan 2023 to create a mix change.
        df = pd.concat([self.df, self.df.iloc[[1]].assign(order_id=6, order_date=pd.Timestamp("2023-01-20"))])
        table, s = sa.margin_mix_analysis(df, 2022, 2023)
        # Jan 2022: revenue 20, profit 8 -> 40%. Jan 2023: revenue 40, profit 24 -> 60%.
        self.assertEqual(s["margin_2022_pct"], 40.0)
        self.assertEqual(s["margin_2023_pct"], 60.0)
        self.assertEqual(s["change_pts"], 20.0)
        self.assertAlmostEqual(s["mix_effect_pts"] + s["rate_effect_pts"], s["change_pts"], places=6)
        # Prices never change, and B is new in 2023: the whole change is product mix.
        self.assertAlmostEqual(s["rate_effect_pts"], 0.0, places=6)


# --------------------------------------------------------------------------- #
# Cross-check against PostgreSQL (skipped if the database is not available)
# --------------------------------------------------------------------------- #
class TestSqlReconciliation(unittest.TestCase):
    """Python results must equal the SQL results from database/analysis_queries.sql."""

    @classmethod
    def setUpClass(cls):
        try:
            import psycopg2

            # The password is read by libpq from the user's own pgpass file.
            cls.conn = psycopg2.connect(host="127.0.0.1", dbname="retailpulse_db", user="postgres", connect_timeout=3)
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"PostgreSQL not available: {exc}")
        cls.df = sa.load_sales()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def sql(self, query: str) -> list[tuple]:
        with self.conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()

    def test_headline_kpis_match(self):
        k = sa.kpis(self.df)
        revenue, profit, orders, units = self.sql(
            "SELECT SUM(total_amount), SUM(profit), COUNT(DISTINCT order_id), SUM(quantity) FROM sales"
        )[0]
        self.assertEqual(round(float(revenue), 2), k["revenue"])
        self.assertEqual(round(float(profit), 2), k["profit"])
        self.assertEqual(orders, k["orders"])
        self.assertEqual(units, k["units"])

    def test_monthly_revenue_matches(self):
        sql = dict(self.sql(
            "SELECT TO_CHAR(order_date, 'YYYY-MM'), SUM(total_amount) FROM sales GROUP BY 1"
        ))
        py = sa.monthly_trend(self.df)
        for month, revenue in zip(py["month"].astype(str), py["revenue"]):
            self.assertAlmostEqual(float(sql[month]), revenue, places=2, msg=month)

    def test_product_revenue_matches(self):
        sql = dict(self.sql(
            "SELECT p.product_name, SUM(s.total_amount) FROM sales s "
            "JOIN products p USING (product_id) GROUP BY 1"
        ))
        py = sa.product_performance(self.df)
        self.assertEqual(len(sql), len(py))
        for name, revenue in zip(py["product_name"], py["revenue"]):
            self.assertAlmostEqual(float(sql[name]), revenue, places=2, msg=name)

    def test_store_revenue_matches(self):
        sql = dict(self.sql("SELECT store_id, SUM(total_amount) FROM sales GROUP BY 1"))
        py = sa.store_performance(self.df)
        for store_id, revenue in zip(py["store_id"], py["revenue"]):
            self.assertAlmostEqual(float(sql[store_id]), revenue, places=2, msg=str(store_id))


if __name__ == "__main__":
    unittest.main()

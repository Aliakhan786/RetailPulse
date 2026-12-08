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


if __name__ == "__main__":
    unittest.main()

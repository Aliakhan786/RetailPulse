"""
Tests for src/forecasting.py (forecast evaluation is one of the spec's required tests).

Run from the project root:
    python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import forecasting as fc  # noqa: E402


def daily_sales(rows):
    """rows: (date, product_id, quantity)."""
    df = pd.DataFrame(rows, columns=["order_date", "product_id", "quantity"])
    df["order_date"] = pd.to_datetime(df["order_date"])
    return df


def weekly_frame(series_by_product, start="2022-01-03"):
    """Build a weekly table directly: {product_id: [units week 1, week 2, ...]}."""
    rows = []
    for pid, values in series_by_product.items():
        weeks = pd.date_range(start, periods=len(values), freq="7D")
        rows.append(pd.DataFrame({"product_id": pid, "week_start": weeks, "units": np.array(values, float)}))
    return pd.concat(rows, ignore_index=True)


class TestWeeklyDemand(unittest.TestCase):
    def setUp(self):
        # Data from Sat 1 Jan 2022 to Wed 26 Jan 2022.
        # Complete Monday-Sunday weeks: 3-9, 10-16, 17-23 Jan. 1-2 Jan and 24-26 Jan are partial.
        rows = [("2022-01-01", 1, 100),          # partial first week -> ignored
                ("2022-01-03", 1, 2), ("2022-01-09", 1, 3),   # week 3 Jan = 5
                ("2022-01-17", 1, 4),                          # week 17 Jan = 4 (week 10 Jan = 0)
                ("2022-01-26", 1, 100),          # partial last week -> ignored
                ("2022-01-12", 2, 7),            # product 2 launches Wed 12 Jan -> starts week 17 Jan
                ("2022-01-18", 2, 6)]
        self.w = fc.weekly_demand(daily_sales(rows))

    def test_only_complete_weeks(self):
        self.assertEqual(sorted(self.w["week_start"].dt.strftime("%Y-%m-%d").unique()),
                         ["2022-01-03", "2022-01-10", "2022-01-17"])

    def test_weekly_totals_and_zero_weeks(self):
        p1 = self.w[self.w["product_id"] == 1]
        p1 = p1.set_index(p1["week_start"].dt.strftime("%Y-%m-%d"))["units"]
        self.assertEqual(p1.to_dict(), {"2022-01-03": 5, "2022-01-10": 0, "2022-01-17": 4})

    def test_product_starts_at_first_full_week_on_sale(self):
        p2 = self.w[self.w["product_id"] == 2]
        self.assertEqual(list(p2["week_start"].dt.strftime("%Y-%m-%d")), ["2022-01-17"])  # no fake zeros before launch
        self.assertEqual(list(p2["units"]), [6])


class TestBaselineAndMetrics(unittest.TestCase):
    def test_moving_average_uses_previous_four_weeks(self):
        lags = fc.add_lags(weekly_frame({1: [10, 20, 30, 40, 50]}))
        last = lags.iloc[-1]                                  # week 5: lags are 40, 30, 20, 10
        self.assertEqual([last["lag_1"], last["lag_4"]], [40, 10])
        self.assertAlmostEqual(fc.moving_average_forecast(lags).iloc[-1], 25.0)

    def test_lags_do_not_cross_products(self):
        lags = fc.add_lags(weekly_frame({1: [1, 2], 2: [100, 200]}))
        self.assertTrue(pd.isna(lags[lags["product_id"] == 2]["lag_1"].iloc[0]))

    def test_mae_and_rmse(self):
        actual, pred = [10, 20, 30], [12, 18, 36]           # errors 2, 2, 6
        self.assertAlmostEqual(fc.mae(actual, pred), 10 / 3)
        self.assertAlmostEqual(fc.rmse(actual, pred), np.sqrt((4 + 4 + 36) / 3))

    def test_recursive_future_forecast(self):
        # Next week = mean(10, 20, 30, 40) = 25; the week after = mean(20, 30, 40, 25) = 28.75
        f = fc.forecast_future(weekly_frame({1: [10, 20, 30, 40]}), fc.BASELINE, horizon=2)
        self.assertEqual(list(f["predicted_quantity"]), [25.0, 28.75])
        self.assertEqual(list(f["forecast_date"].dt.strftime("%Y-%m-%d")), ["2022-01-31", "2022-02-07"])

    def test_products_with_too_little_history_are_not_forecast(self):
        f = fc.forecast_future(weekly_frame({1: [10, 20, 30]}), fc.BASELINE)
        self.assertTrue(f.empty)


class TestRegression(unittest.TestCase):
    def test_learns_a_known_relationship(self):
        # Each week equals the week before (a random walk), on very different product scales.
        rng = np.random.default_rng(0)
        series = {1: list(np.cumsum(rng.normal(0, 1, 60)) + 50), 2: list(np.cumsum(rng.normal(0, 10, 60)) + 500)}
        w = fc.add_lags(weekly_frame(series))
        series_df = w.copy()
        model = fc.ScaledLagRegression().fit(series_df)
        self.assertAlmostEqual(model.model.coef_[0], 1.0, delta=0.15)  # lag 1 dominates
        self.assertTrue(abs(model.model.coef_[1:]).max() < 0.25)

    def test_predictions_are_never_negative(self):
        w = fc.add_lags(weekly_frame({1: [10, 8, 6, 4, 2, 0, 0, 0, 0, 0, 0, 0]}))
        model = fc.ScaledLagRegression().fit(w)
        self.assertTrue((model.predict(w.dropna()) >= 0).all())


class TestNoDataLeakage(unittest.TestCase):
    def test_model_fit_ignores_the_evaluation_period(self):
        rng = np.random.default_rng(1)
        w = weekly_frame({p: list(rng.poisson(50 + 10 * p, 40)) for p in range(1, 4)})
        start = pd.Timestamp(np.sort(w["week_start"].unique())[-12])
        _, _, model_a = fc.evaluate(w, start, 12)

        changed = w.copy()
        changed.loc[changed["week_start"] >= start, "units"] *= 100     # wildly different "future"
        _, _, model_b = fc.evaluate(changed, start, 12)
        np.testing.assert_allclose(model_a.model.coef_, model_b.model.coef_)
        self.assertAlmostEqual(model_a.model.intercept_, model_b.model.intercept_)

    def test_prediction_for_a_week_uses_only_earlier_weeks(self):
        w = weekly_frame({1: [10.0] * 30})
        start = pd.Timestamp(np.sort(w["week_start"].unique())[-6])
        changed = w.copy()
        last = changed["week_start"].max()
        changed.loc[changed["week_start"] == last, "units"] = 9999      # change only the final week
        a, _, _ = fc.evaluate(w, start, 6)
        b, _, _ = fc.evaluate(changed, start, 6)
        before_last = a["week_start"] < last
        pd.testing.assert_series_equal(a.loc[before_last, fc.BASELINE], b.loc[before_last, fc.BASELINE])

    def test_periods_are_in_time_order(self):
        w = weekly_frame({1: list(range(40))})
        val_start, test_start = fc.period_starts(w)
        self.assertEqual((test_start - val_start).days, 7 * fc.VALIDATION_WEEKS)
        self.assertEqual((w["week_start"].max() - test_start).days, 7 * (fc.TEST_WEEKS - 1))


class TestDemandTrend(unittest.TestCase):
    def build(self, last_year, recent, previous=None, start="2022-01-03"):
        """70 weeks: weeks 0-11 filler, weeks 12-19 'last year' comparison, ..., last 8 'recent'."""
        n = 70
        units = [100.0] * n
        units[-8:] = [recent] * 8
        units[-16:-8] = [previous if previous is not None else recent] * 8
        ly_start = n - 8 - 52
        units[ly_start:ly_start + 8] = [last_year] * 8
        return weekly_frame({1: units}, start=start)

    def trend(self, w):
        return fc.demand_trend(w).iloc[0]

    def test_compares_with_same_weeks_last_year(self):
        # Recent 80 vs previous 100 looks like -20%, but vs last year (50) it is +60%.
        t = self.trend(self.build(last_year=50, recent=80, previous=100))
        self.assertAlmostEqual(t["change_vs_last_year_pct"], 60.0)
        self.assertAlmostEqual(t["change_vs_previous_weeks_pct"], -20.0)
        self.assertEqual(t["trend"], "Increasing")

    def test_thresholds(self):
        self.assertEqual(self.trend(self.build(100, 89))["trend"], "Decreasing")   # -11%
        self.assertEqual(self.trend(self.build(100, 90))["trend"], "Stable")       # exactly -10%
        self.assertEqual(self.trend(self.build(100, 110))["trend"], "Stable")      # exactly +10%

    def test_recent_launch_is_insufficient_history(self):
        w = self.build(100, 100)
        w = w[w["week_start"] >= w["week_start"].min() + pd.Timedelta(7 * 10, unit="D")]  # starts 2 weeks before LY window
        t = self.trend(w)
        self.assertEqual(t["trend"], "Insufficient history")
        self.assertIn("too recent", t["trend_basis"])

    def test_no_sales_last_year_is_insufficient_history(self):
        t = self.trend(self.build(last_year=0, recent=100))
        self.assertEqual(t["trend"], "Insufficient history")
        self.assertEqual(t["trend_basis"], "no sales in the same weeks last year")


if __name__ == "__main__":
    unittest.main()

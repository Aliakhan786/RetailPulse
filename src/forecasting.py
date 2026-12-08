"""
Phase 6 - Weekly demand forecasting per product (all stores combined).

Method
  1. Weekly units per product, Monday-Sunday, complete weeks only. A product's
     series starts at its first complete week on sale (no fake zeros before launch).
  2. Chronological split into three periods:
       training   : everything before the validation weeks
       validation : the 12 weeks before the test weeks - used to CHOOSE the model
       test       : the last 12 weeks - used only to REPORT accuracy on unseen data
     Each evaluation fits only on weeks before the period it scores, so no future data leaks in.
  3. Baseline: 4-week moving average  -> forecast(t) = mean(actual t-1 ... t-4)
  4. Model: scikit-learn LinearRegression on the last 4 weeks (lags 1-4), fitted
     on ALL products together. Each product's numbers are divided by its own
     average weekly demand in the training weeks, so big and small products are on
     the same scale; predictions are multiplied back afterwards.
  5. Evaluation: one-week-ahead forecasts for each test week, using only actuals
     known before that week (walk-forward). Scored with MAE and RMSE in units.
     A 1-week horizon matches the 7-day replenishment lead time.
  6. Model choice: the method with the lower MAE on the VALIDATION weeks. It is then
     used (refitted on all weeks if it is the regression) to forecast the next
     FORECAST_WEEKS weeks; each forecast week feeds the next.
  7. Demand trend: average of the last 8 weeks vs the SAME 8 weeks one year earlier
     (52 weeks back), so the seasonal summer dip is not mistaken for decline.
     more than +10% = Increasing, less than -10% = Decreasing, otherwise Stable.
     Products launched less than 8 weeks before last year's comparison weeks are
     "Insufficient history" (a launch ramp would look like huge growth).

Run from the project root:
    python src/forecasting.py              # evaluate, forecast, save CSVs
    python src/forecasting.py --update-db  # also write forecasts to PostgreSQL
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

N_LAGS = 4                # weeks of history used by both methods
TEST_WEEKS = 12           # final held-out weeks, used only to report accuracy
VALIDATION_WEEKS = 12     # weeks before the test period, used to choose the model
FORECAST_WEEKS = 4        # future weeks to forecast
TREND_WEEKS = 8           # compare the last 8 weeks with the same 8 weeks a year earlier
SEASON_WEEKS = 52         # one year back, in weeks (keeps the same weekdays)
TREND_THRESHOLD_PCT = 10  # change needed to call a trend Increasing / Decreasing

BASELINE = "moving_average_4w"
MODEL = "linear_regression_lags"


# --------------------------------------------------------------------------- #
# 1. Weekly demand
# --------------------------------------------------------------------------- #
def weekly_demand(sales: pd.DataFrame) -> pd.DataFrame:
    """Units per product per complete week. Columns: product_id, week_start, units.

    Only weeks fully inside the data period count. For each product, weeks start
    at its first full week on sale; weeks after that with no sales are 0.
    """
    first_day, last_day = sales["order_date"].min(), sales["order_date"].max()
    first_week = first_day + pd.Timedelta((7 - first_day.dayofweek) % 7, unit="D")   # first Monday on/after start
    last_week = last_day - pd.Timedelta((last_day.dayofweek + 1) % 7, unit="D")       # last Sunday on/before end
    last_week = last_week - pd.Timedelta(6, unit="D")                                 # its Monday
    weeks = pd.date_range(first_week, last_week, freq="7D")

    s = sales[(sales["order_date"] >= first_week) & (sales["order_date"] < last_week + pd.Timedelta(7, unit="D"))]
    s = s.assign(week_start=s["order_date"] - pd.to_timedelta(s["order_date"].dt.dayofweek, unit="D"))
    units = s.groupby(["product_id", "week_start"])["quantity"].sum()

    launch = sales.groupby("product_id")["order_date"].min()
    rows = []
    for pid, first_sale in launch.items():
        # First complete week on sale: the Monday on/after the first sale.
        start = first_sale + pd.Timedelta((7 - first_sale.dayofweek) % 7, unit="D")
        pw = weeks[weeks >= start]
        if len(pw) == 0:
            continue
        u = units.get(pid, pd.Series(dtype=float)).reindex(pw, fill_value=0)
        rows.append(pd.DataFrame({"product_id": pid, "week_start": pw, "units": u.values.astype(float)}))
    return pd.concat(rows, ignore_index=True)


# --------------------------------------------------------------------------- #
# 2. Features
# --------------------------------------------------------------------------- #
def add_lags(weekly: pd.DataFrame, n_lags: int = N_LAGS) -> pd.DataFrame:
    """Add lag_1 ... lag_n (units 1..n weeks earlier, same product)."""
    w = weekly.sort_values(["product_id", "week_start"]).copy()
    g = w.groupby("product_id")["units"]
    for k in range(1, n_lags + 1):
        w[f"lag_{k}"] = g.shift(k)
    return w


def lag_cols(n_lags: int = N_LAGS) -> list[str]:
    return [f"lag_{k}" for k in range(1, n_lags + 1)]


def moving_average_forecast(lags: pd.DataFrame, n_lags: int = N_LAGS) -> pd.Series:
    """Baseline: average of the previous n weeks."""
    return lags[lag_cols(n_lags)].mean(axis=1)


class ScaledLagRegression:
    """LinearRegression on lag features, with every product scaled by its own
    average weekly units in the training data (so one model fits all products)."""

    def __init__(self, n_lags: int = N_LAGS):
        self.n_lags = n_lags
        self.model = LinearRegression()
        self.scale: pd.Series | None = None

    def fit(self, train: pd.DataFrame) -> "ScaledLagRegression":
        self.scale = train.groupby("product_id")["units"].mean().replace(0, np.nan)
        rows = train.dropna(subset=lag_cols(self.n_lags))
        sc = rows["product_id"].map(self.scale)
        ok = sc.notna()
        X = rows.loc[ok, lag_cols(self.n_lags)].div(sc[ok], axis=0)
        y = rows.loc[ok, "units"] / sc[ok]
        self.model.fit(X.values, y.values)
        return self

    def predict(self, rows: pd.DataFrame) -> pd.Series:
        sc = rows["product_id"].map(self.scale)
        X = rows[lag_cols(self.n_lags)].div(sc, axis=0)
        pred = pd.Series(np.nan, index=rows.index)
        ok = sc.notna() & X.notna().all(axis=1)
        pred[ok] = self.model.predict(X[ok].values) * sc[ok]
        return pred.clip(lower=0)


# --------------------------------------------------------------------------- #
# 3. Evaluation on unseen weeks
# --------------------------------------------------------------------------- #
def period_starts(weekly: pd.DataFrame, test_weeks: int = TEST_WEEKS,
                  validation_weeks: int = VALIDATION_WEEKS) -> tuple[pd.Timestamp, pd.Timestamp]:
    """First validation week and first test week."""
    weeks = np.sort(weekly["week_start"].unique())
    return pd.Timestamp(weeks[-(test_weeks + validation_weeks)]), pd.Timestamp(weeks[-test_weeks])


def mae(actual, pred) -> float:
    return float(np.mean(np.abs(np.asarray(actual) - np.asarray(pred))))


def rmse(actual, pred) -> float:
    return float(np.sqrt(np.mean((np.asarray(actual) - np.asarray(pred)) ** 2)))


def evaluate(
    weekly: pd.DataFrame, period_start: pd.Timestamp, period_weeks: int, n_lags: int = N_LAGS
) -> tuple[pd.DataFrame, pd.DataFrame, ScaledLagRegression]:
    """Fit on weeks before `period_start`, then forecast each of the `period_weeks` weeks
    one week ahead with both methods.

    Returns (predictions, metrics_per_product, fitted_model). Only products with the full
    period and enough history for the lags are evaluated.
    """
    test_weeks = period_weeks
    data = add_lags(weekly, n_lags)
    period_end = period_start + pd.Timedelta(7 * period_weeks, unit="D")
    train = data[data["week_start"] < period_start]
    test = data[(data["week_start"] >= period_start) & (data["week_start"] < period_end)]

    # Evaluate only products whose whole test period has lag history and training data.
    full = test.groupby("product_id").apply(
        lambda g: len(g) == test_weeks and g[lag_cols(n_lags)].notna().all().all(), include_groups=False
    )
    trained = train.dropna(subset=lag_cols(n_lags)).groupby("product_id").size() >= n_lags
    eligible = full[full].index.intersection(trained[trained].index)
    test = test[test["product_id"].isin(eligible)].copy()

    model = ScaledLagRegression(n_lags).fit(train)
    test[BASELINE] = moving_average_forecast(test, n_lags)
    test[MODEL] = model.predict(test)

    per_product = test.groupby("product_id").apply(
        lambda g: pd.Series(
            {
                "test_weeks": len(g),
                "avg_weekly_units": g["units"].mean(),
                f"mae_{BASELINE}": mae(g["units"], g[BASELINE]),
                f"rmse_{BASELINE}": rmse(g["units"], g[BASELINE]),
                f"mae_{MODEL}": mae(g["units"], g[MODEL]),
                f"rmse_{MODEL}": rmse(g["units"], g[MODEL]),
            }
        ),
        include_groups=False,
    ).reset_index()
    predictions = test[["product_id", "week_start", "units", BASELINE, MODEL]]
    return predictions, per_product, model


def overall_metrics(predictions: pd.DataFrame) -> pd.DataFrame:
    """MAE and RMSE over every product-week in the test period, per method."""
    rows = []
    avg = predictions["units"].mean()
    for m in (BASELINE, MODEL):
        e_mae = mae(predictions["units"], predictions[m])
        rows.append(
            {
                "model": m,
                "mae_units": e_mae,
                "rmse_units": rmse(predictions["units"], predictions[m]),
                "mae_pct_of_avg_weekly_units": 100 * e_mae / avg,
                "product_weeks": len(predictions),
            }
        )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# 4. Future forecast
# --------------------------------------------------------------------------- #
def forecast_future(
    weekly: pd.DataFrame, method: str, horizon: int = FORECAST_WEEKS, n_lags: int = N_LAGS
) -> pd.DataFrame:
    """Forecast the next `horizon` weeks for every product with at least n_lags weeks of history.

    The regression is refitted on all available weeks first. Each forecast week uses
    the previous forecasts as its lags (recursive multi-step forecasting).
    """
    data = add_lags(weekly, n_lags)
    model = ScaledLagRegression(n_lags).fit(data) if method == MODEL else None

    history = {pid: list(g.sort_values("week_start")["units"]) for pid, g in weekly.groupby("product_id")}
    last_week = weekly["week_start"].max()
    out = []
    for pid, values in history.items():
        if len(values) < n_lags:
            continue  # too little history to forecast
        vals = list(values)
        for h in range(1, horizon + 1):
            lags = {f"lag_{k}": vals[-k] for k in range(1, n_lags + 1)}
            row = pd.DataFrame([{"product_id": pid, **lags}])
            if method == MODEL:
                pred = float(model.predict(row).iloc[0])
            else:
                pred = float(moving_average_forecast(row, n_lags).iloc[0])
            vals.append(pred)
            out.append(
                {
                    "product_id": pid,
                    "forecast_date": last_week + pd.Timedelta(7 * h, unit="D"),
                    "predicted_quantity": round(pred, 2),
                    "model_name": method,
                }
            )
    return pd.DataFrame(out)


# --------------------------------------------------------------------------- #
# 5. Demand trend
# --------------------------------------------------------------------------- #
def demand_trend(
    weekly: pd.DataFrame,
    weeks: int = TREND_WEEKS,
    season_weeks: int = SEASON_WEEKS,
    threshold_pct: float = TREND_THRESHOLD_PCT,
) -> pd.DataFrame:
    """Last `weeks` weeks vs the same weeks one year earlier, per product.

    Also reports the change vs the immediately preceding weeks for context only:
    that comparison mixes seasonality with real change, so it does not set the trend.
    """
    all_weeks = np.sort(weekly["week_start"].unique())
    recent = pd.DatetimeIndex(all_weeks[-weeks:])
    previous = pd.DatetimeIndex(all_weeks[-2 * weeks:-weeks])
    last_year = recent - pd.Timedelta(7 * season_weeks, unit="D")
    # The product must have been on sale for `weeks` weeks before last year's comparison
    # weeks, so a launch ramp is not mistaken for growth.
    required_start = last_year[0] - pd.Timedelta(7 * weeks, unit="D")

    rows = []
    for pid, g in weekly.groupby("product_id"):
        u = g.set_index("week_start")["units"]
        recent_avg = u.reindex(recent).mean()
        prev_avg = u.reindex(previous).mean()
        ly_avg = u.reindex(last_year).mean()
        if u.index.min() > required_start:
            note = f"on sale since {u.index.min().date()}: too recent for a same-weeks-last-year comparison"
        elif not u.reindex(last_year).notna().all() or not ly_avg > 0:
            note = "no sales in the same weeks last year"
        else:
            note = "last 8 weeks vs same 8 weeks last year"
        enough = note.startswith("last 8")
        yoy = 100 * (recent_avg - ly_avg) / ly_avg if enough else np.nan
        if not enough:
            trend = "Insufficient history"
        elif yoy > threshold_pct:
            trend = "Increasing"
        elif yoy < -threshold_pct:
            trend = "Decreasing"
        else:
            trend = "Stable"
        rows.append(
            {
                "product_id": pid,
                "recent_avg": recent_avg,
                "same_weeks_last_year_avg": ly_avg if enough else np.nan,
                "change_vs_last_year_pct": yoy,
                "previous_weeks_avg": prev_avg,
                "change_vs_previous_weeks_pct": 100 * (recent_avg - prev_avg) / prev_avg if prev_avg > 0 else np.nan,
                "trend": trend,
                "trend_basis": note,
            }
        )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# 6. Save to PostgreSQL
# --------------------------------------------------------------------------- #
def update_database(forecasts: pd.DataFrame) -> int:
    import psycopg2
    from psycopg2.extras import execute_values

    values = [
        (int(r.product_id), r.forecast_date.date(), float(r.predicted_quantity), r.model_name)
        for r in forecasts.itertuples(index=False)
    ]
    # The password is read by libpq from the user's own pgpass file.
    with psycopg2.connect(host="127.0.0.1", dbname="retailpulse_db", user="postgres") as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM forecasts")
        execute_values(
            cur, "INSERT INTO forecasts (product_id, forecast_date, predicted_quantity, model_name) VALUES %s", values
        )
        cur.execute("SELECT COUNT(*) FROM forecasts")
        written = cur.fetchone()[0]
    if written != len(values):
        raise RuntimeError(f"Expected {len(values)} forecast rows in PostgreSQL, found {written}")
    return written


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def load_sales(processed_dir: Path = PROCESSED_DIR) -> tuple[pd.DataFrame, pd.DataFrame]:
    sales = pd.read_csv(
        processed_dir / "sales_clean.csv",
        usecols=["order_date", "product_id", "quantity"],
        dtype={"product_id": "int16", "quantity": "int16"},
        parse_dates=["order_date"],
    )
    products = pd.read_csv(processed_dir / "products_clean.csv")
    return sales, products


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update-db", action="store_true", help="write forecasts to PostgreSQL")
    args = parser.parse_args()
    pd.set_option("display.width", 170)
    pd.set_option("display.max_columns", 20)

    sales, products = load_sales()
    names = products.set_index("product_id")["product_name"]
    weekly = weekly_demand(sales)
    val_start, test_start = period_starts(weekly)
    print(f"Weekly series: {weekly['week_start'].nunique()} complete weeks "
          f"({weekly['week_start'].min().date()} to {weekly['week_start'].max().date()}), {weekly['product_id'].nunique()} products")
    print(f"Training: before {val_start.date()} | Validation: {val_start.date()} (+{VALIDATION_WEEKS} weeks) "
          f"| Test: {test_start.date()} (+{TEST_WEEKS} weeks)")

    val_pred, _, _ = evaluate(weekly, val_start, VALIDATION_WEEKS)
    test_pred, per_product, model = evaluate(weekly, test_start, TEST_WEEKS)
    val_overall = overall_metrics(val_pred).assign(period="validation")
    test_overall = overall_metrics(test_pred).assign(period="test")
    overall = pd.concat([val_overall, test_overall], ignore_index=True)

    best = val_overall.sort_values("mae_units").iloc[0]["model"]
    overall["selected"] = overall["model"] == best
    excluded = sorted(set(names[weekly["product_id"].unique()]) - set(names[per_product["product_id"]]))
    print(f"\nProducts evaluated: {per_product['product_id'].nunique()} (excluded, too little history: {excluded})")
    print("\n=== Accuracy, one week ahead on unseen weeks ===")
    print(overall[["period", "model", "mae_units", "rmse_units", "mae_pct_of_avg_weekly_units", "product_weeks"]]
          .round(2).to_string(index=False))
    print("\nRegression coefficients (test fit, scaled lags 1-4):", np.round(model.model.coef_, 3),
          "intercept:", round(float(model.model.intercept_), 3))
    wins = (per_product[f"mae_{MODEL}"] < per_product[f"mae_{BASELINE}"]).sum()
    print(f"Test period: regression has lower MAE for {wins} of {len(per_product)} products")
    print(f"Chosen on VALIDATION MAE for future forecasts: {best}")

    future = forecast_future(weekly, best).assign(selected=True)
    other = MODEL if best == BASELINE else BASELINE
    future_other = forecast_future(weekly, other).assign(selected=False)
    future = pd.concat([future, future_other], ignore_index=True)
    trend = demand_trend(weekly)
    trend["product_name"] = trend["product_id"].map(names)

    per_product["product_name"] = per_product["product_id"].map(names)
    test_pred = test_pred.assign(product_name=test_pred["product_id"].map(names))
    future = future.assign(product_name=future["product_id"].map(names))

    test_pred.to_csv(PROCESSED_DIR / "forecast_test_predictions.csv", index=False, date_format="%Y-%m-%d")
    per_product.to_csv(PROCESSED_DIR / "forecast_metrics_by_product.csv", index=False)
    overall.to_csv(PROCESSED_DIR / "forecast_metrics_overall.csv", index=False)
    future.to_csv(PROCESSED_DIR / "forecast_future.csv", index=False, date_format="%Y-%m-%d")
    trend.to_csv(PROCESSED_DIR / "demand_trend.csv", index=False)
    weekly.assign(product_name=weekly["product_id"].map(names)).to_csv(
        PROCESSED_DIR / "weekly_demand.csv", index=False, date_format="%Y-%m-%d")

    print("\n=== Test-period accuracy per product (largest products) ===")
    cols = ["product_name", "avg_weekly_units", f"mae_{BASELINE}", f"mae_{MODEL}", f"rmse_{BASELINE}", f"rmse_{MODEL}"]
    print(per_product.sort_values("avg_weekly_units", ascending=False).head(10)[cols].round(1).to_string(index=False))

    print("\n=== Demand trend: last 8 weeks vs same 8 weeks last year ===")
    print(trend["trend"].value_counts().to_string())
    tc = ["product_name", "same_weeks_last_year_avg", "recent_avg", "change_vs_last_year_pct",
          "change_vs_previous_weeks_pct", "trend"]
    print(trend.sort_values("change_vs_last_year_pct", ascending=False)[tc].round(1).to_string(index=False))

    print(f"\n=== Next {FORECAST_WEEKS} weeks ({best}), top products ===")
    sel = future[future["selected"]]
    piv = sel.pivot_table(index="product_name", columns="forecast_date", values="predicted_quantity")
    piv.columns = [c.strftime("%Y-%m-%d") for c in piv.columns]
    print(piv.sort_values(piv.columns[0], ascending=False).head(10).round(0).to_string())

    if args.update_db:
        n = update_database(future)
        print(f"\nPostgreSQL: {n} forecast rows written to table forecasts.")


if __name__ == "__main__":
    main()

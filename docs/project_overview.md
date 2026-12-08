# Project overview: RetailPulse

## The business problem
A toy retail chain (50 stores in Mexico, 35 products) needs to know:
1. **How are sales doing?** Revenue, profit, best and worst products and stores, trends.
2. **Is the stock right?** Which store-product items will run out, which ones tie up cash, and how much to reorder.
3. **What will sell next?** A demand forecast that is honestly tested, not over-claimed.
4. **What should we do?** Clear actions, each with a reason and a priority.

## The solution in one picture

```
raw CSV (Maven Toys)
   │  src/data_cleaning.py      validate, clean, quality report
   ▼
data/processed/*.csv ───────────► PostgreSQL retailpulse_db (5 tables, constraints, SQL analysis)
   │                                        ▲  reorder levels and forecasts written back
   ├─ src/sales_analysis.py       KPIs, trends, rankings, margin analysis
   ├─ src/inventory_analysis.py   safety stock, reorder point, stockout risk ─┤
   ├─ src/forecasting.py          moving average vs regression, MAE/RMSE ─────┘
   ├─ src/recommendations.py      6 explainable business rules
   ▼
src/data_export.py ──► data/processed/powerbi/*.csv ──► Power BI (4 pages, 4 slicers)
```

Every number is checked in at least two places: Python vs PostgreSQL, and both vs Power BI. See [methodology.md §7](methodology.md).

## Key findings (Jan 2022 – Sep 2023)

| Area | Finding |
|---|---|
| Size | $14.44M revenue, $4.01M profit (27.8% margin), 829,262 orders, average order $17.42 |
| Growth | Jan–Sep 2023 revenue **+30.9%** vs Jan–Sep 2022 |
| Margin | Fell from **29.6% to 26.2%**, entirely because of **product mix**: high-margin Colorbuds is declining and low-margin Magic Sand is growing. Prices did not change. |
| Products | Lego Bricks earns the most revenue ($2.39M) but only a 12.5% margin. Colorbuds earns the most profit ($835K). |
| Categories | Electronics has the highest margin (44.6%); Toys is the biggest by revenue but has the lowest margin (21.2%) |
| Stores | Airport stores earn the most per store ($430K vs about $275–285K elsewhere) |
| Inventory | **984 of 1,593** store-product items are at or below their reorder point, 77 are out of stock and 377 are at High stockout risk. The suggested reorder is 38,738 units ($358.5K at cost). |
| Forecasting | A 4-week moving average forecasts next week's units within about **20%** (MAE). A scikit-learn regression did **not** reliably beat it, so the simpler method is used. |
| Trend | Against the same weeks last year: Jenga −87%, Colorbuds −49%; Nerf Gun +184%, Monopoly +138% |
| Actions | **91 recommendations, 32 High priority.** The most urgent is Playfoam, with 0.5 weeks of chain-wide stock against forecast demand. |

## What makes it trustworthy
- **Honest data:** Maven Analytics' public "Mexico Toy Sales" dataset, which is fictitious, and stated as such. No rows were invented. Missing fields, such as discounts and suppliers, are listed as limitations rather than simulated.
- **Reconciled:** totals match exactly between the raw files, pandas and PostgreSQL. Reorder points were recomputed independently in SQL, with 0 mismatches out of 1,593.
- **Tested:** 81 unit tests on hand-calculated examples, including tests that prove the forecasts do not use future data.
- **Explainable:** every recommendation shows the number behind it and the rule that produced it.

## Interview questions you should be able to answer

**1. Walk me through the project.**
Cleaned 829K sales rows and logged every issue in a quality report. Loaded them into PostgreSQL with constraints. Analysed sales with SQL and pandas, calculated reorder points from demand variability, compared a forecasting model against a baseline on unseen weeks, turned it all into rule-based recommendations, and built a 4-page Power BI dashboard whose numbers I validated against SQL and Python.

**2. How is the reorder point calculated?**
- Reorder point = average daily demand × lead time (7 days) + safety stock.
- Safety stock = 1.65 × standard deviation of daily demand × √lead time. The 1.65 is about a 95% service level.
- When stock falls to or below the reorder point, order enough to bring it up to the target: demand over lead time + review period (21 days), plus safety stock.

**3. Why did you choose the moving average over the ML model?**
I split the weeks by time: training, then validation, then test. I chose the method on the validation weeks, where the moving average had a lower error (MAE 80.9 vs 85.0 units). On the test weeks the regression was only slightly better, and it won for just 18 of 34 products. A model that doesn't reliably beat a simple baseline isn't worth its extra complexity.

**4. What is MAE vs RMSE?**
- **MAE** is the average size of the error, in units.
- **RMSE** squares the errors before averaging, so big misses count more. RMSE is always at least as large as MAE.

**5. How did you avoid data leakage?**
- Periods are split by time, never randomly.
- The model is fitted only on weeks before the period it is scored on, and each forecast uses only earlier weeks.
- A unit test changes the future data and checks that the fitted model stays identical.

**6. Why did profit margin fall?**
I split the change into a **mix effect** (which products sell more) and a **rate effect** (price or cost changes). Prices are fixed in this data, so the rate effect is 0 and the whole −3.35 points is mix: more sales of low-margin products like Magic Sand, and fewer of high-margin Colorbuds.

**7. Why compare the trend with last year instead of the last few weeks?**
The last 8 weeks are the summer dip. Against the previous 8 weeks, total demand looks −19%; against the same weeks last year it is +25%. Comparing with the same weeks last year removes the seasonal effect.

**8. How do you know the dashboard is right?**
- The same totals are calculated in pandas, in SQL and in DAX.
- `data_export.py` stops if Python and PostgreSQL disagree.
- I checked every card, plus filtered values such as Electronics revenue of $2,246,771, against a list of expected values before taking screenshots.

**9. What SQL techniques did you use?**
- JOINs and CTEs
- Window functions: `LAG` for month-on-month change, running `SUM`, `RANK`/`ROW_NUMBER` for top-N per group, `PARTITION BY` for shares
- `FILTER` for conditional aggregates
- Anti-joins for missing records
- `generate_series` to fill days with no sales when recomputing reorder points

**10. What would you improve with more data?**
- More years of history, to learn holiday seasonality.
- Promotion and price data, so the regression has useful features.
- Supplier lead times per product.
- Store-level forecasts.

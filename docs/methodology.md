# Methodology

This file explains *how* each part of the analysis was done and *why*. Formulas are listed in `business_rules.md`; known gaps are listed in `limitations.md`.

---

## 1. Data cleaning (Phase 2): `src/data_cleaning.py`

See `data/README.md` for the full list of checks and their results. Principles:
- **Raw files are never edited.** Every fix happens in code, so the pipeline is reproducible.
- **Nothing is removed silently.** Every check writes a row to `data/processed/data_quality_report.csv` with the number of rows affected and the action taken.
- **Business oddities are reported, not deleted.** Examples are products priced below cost and sales before a store's opening date.
- **Unknown is not zero.** Store-product pairs that sold but have no inventory record are kept as "stock unknown".

## 2. Database (Phase 3): `database/`

See `database_schema.md`. Revenue and profit are generated columns, and the load verifies every row against Python.

## 3. Sales analysis (Phase 4): `src/sales_analysis.py`

### Approach
- One function per business question, each taking a DataFrame and returning a table. This makes every result unit-testable on small hand-made data (`tests/test_sales.py`).
- All metrics go through a single helper (`summarise`), so revenue, profit, margin, orders and AOV are calculated the same way everywhere.
- The notebook (`notebooks/exploratory_analysis.ipynb`) only *visualises* these functions. It never recalculates metrics on its own.

### Time trends
- **Monthly and quarterly** totals use calendar periods. A test checks that a sale on 31 January stays in January and one on 1 February goes to February.
- **Month-over-month change** = (this month − last month) ÷ last month.
- **Year-over-year:** the data covers Jan 2022 to Sep 2023, so only **January to September** is compared. Comparing full-year 2022 with a 9-month 2023 would understate 2023 by about a quarter. The months are detected from the data (`comparable_months`), not hard-coded.

### Products, categories, stores
- Products are ranked by revenue and by profit separately, because a revenue leader can be a weak profit earner (Lego Bricks has a 12.5% margin).
- **Store location types** are compared by **revenue per store**, not just totals. Downtown has 29 of the 50 stores, so its total is large simply because it has more stores.

### Why did the margin fall? (product-mix analysis)
Each product has one fixed price and cost in this dataset. The overall margin is therefore a weighted average:

  overall margin = Σ (product revenue share × product margin)

The change between two periods is split per product into:
- **Mix effect** = Δ revenue share × (product margin − base-period overall margin)
- **Rate effect** = new revenue share × Δ product margin

The sum over all products equals the total change exactly (verified in a unit test).

A product sold in only one of the two periods (new or discontinued) is given the margin from the period it sold in. Its effect then counts as mix, not as a price change.

**Result (Jan–Sep 2022 vs 2023):** margin fell 3.35 points (29.55% → 26.20%). All of it is mix effect, and the rate effect is 0.00, as expected with fixed prices. The main drivers:
- **Colorbuds** (53% margin), with a steadily falling share: −2.68 pts
- **Magic Sand** (12.5% margin, launched July 2022), with a rising share: −2.12 pts

### Verification
- 12 unit tests of the analysis functions on hand-calculated examples. They cover KPIs, AOV with multi-line orders, month boundaries, year-over-year month matching, ranking and shares, per-store comparison, and margin effects adding up.
- 4 reconciliation tests compare Python with **PostgreSQL** on the real data: headline KPIs, all 21 months, all 35 products and all 50 stores. They are skipped automatically if the database is not available.

### Weekly pattern (input for forecasting)
- Friday and Saturday sell about 1.9× as much as Monday. Forecasting will therefore use **weekly** totals.
- Weeks run Monday to Sunday. **Incomplete weeks** at the start (27 Dec 2021, 2 days) and end (25 Sep 2023, 6 days) are excluded, because they would look like sales drops. That leaves 90 complete weeks.

---

## 4. Inventory intelligence (Phase 5): `src/inventory_analysis.py`

### Approach
- **Unit of analysis:** store-product pair. A product can be overstocked in one store and out of stock in another, so chain totals would hide both problems. Product-level summaries count stores in each condition.
- **Demand from recent sales:** the last 90 days, because recent demand predicts the next few weeks better than a 21-month average. For a product launched within the window (e.g. Playfoam, launched 17 Aug 2023), demand is measured from its first sale. Dividing by 90 days would halve its true rate.
- **Zero-sale days are included** in the average and the standard deviation, because a day with no sales is real information about demand.
- **Formulas, thresholds and classification order** are in `business_rules.md`. Every assumption sits in one `InventoryConfig` object, so a different lead time or service level is a one-line change.

### Outputs
- `data/processed/inventory_status.csv`: one row per store-product (1,634 rows: 1,593 with a stock record plus 41 "unknown")
- `data/processed/inventory_product_summary.csv`: one row per product
- `inventory.reorder_level` in PostgreSQL, written with `--update-db`

### Verification
- **21 unit tests** (`tests/test_inventory.py`) on hand-calculated cases. They cover zero-sale days, the window cut-off, new-product demand, the SS/ROP/target arithmetic, every risk and status boundary (stock exactly at ROP, cover just under lead time), velocity-not-revenue classification, unknown stock, priority ordering and turnover annualisation.
- **Hand check on real data:** Culiacan 1 / Animal Figures recomputed from a full daily series gives d = 5.067, σ = 13.385, SS = 59, ROP = 94, target = 165. This is identical to the module.
- **Independent SQL recalculation** (Q16 in `analysis_queries.sql`): PostgreSQL rebuilds daily demand with `generate_series`, then computes every reorder point and compares it with the value Python stored. **All 1,593 match, 0 mismatches.** The 984 items needing reorder match between SQL (Q18) and Python, category by category.

### Key findings (snapshot 30 Sep 2023)
- **984 of 1,593** store-product pairs are at or below their reorder point. **377 are High risk**: 77 are already out of stock, and 300 will run out before a 7-day order could arrive.
- **Playfoam** (launched Aug 2023) is the most urgent: out of stock in 13 stores, High risk in 38 of 49, and only 3.2 days of cover chain-wide. Demand for the new product outran stocking.
- **Dino Egg** and **Hot Wheels 5-Pack** follow, out of stock in 6 and 12 stores.
- **166 pairs hold stock that has not sold for 60+ days.** Examples are PlayDoh Playset at Zacatecas 1 (491 days) and Supersoaker Water Gun at Guanajuato 2 (38 units, 379 days).
- **Slowest-turning products:** Mini Basketball Hoop (5.9×/year, about 62 days of inventory), Supersoaker, PlayDoh Playset. **Fastest:** Playfoam (94×), Barrel O' Slime (67×), Action Figure (46×).
- Suggested replenishment is **38,738 units, about $358K at cost**, against $300K of stock currently held.

### Why safety stock is large for some items
Daily demand is very uneven: the median standard deviation is about 4× the average, with occasional single days of 50–77 units. The standard formula assumes roughly normal daily demand, so for these spiky items it asks for a large buffer. This is a known limitation of the textbook method and is recorded in `limitations.md`.

---

## 5. Demand forecasting (Phase 6): `src/forecasting.py`

### Approach
- **Weekly, chain-level demand per product.** Daily sales swing strongly by weekday (Fri/Sat about 1.9× Monday) and by store. Weekly totals per product give a stable series that matches the 7-day replenishment lead time.
- **Complete weeks only:** 90 weeks, from 3 Jan 2022 to 18 Sep 2023. A product's series starts at its first full week on sale, so there are no fake zeros before launch.
- **Two methods, as the spec asks:** a 4-week moving-average baseline, and a scikit-learn linear regression on the last 4 weeks. One regression is fitted across all products, after scaling each by its own training average.
- **No data leakage.** Periods are split by time, never randomly. The model is fitted only on weeks before the period it is scored on, and each forecast uses only earlier weeks. Unit tests prove this: changing the evaluation-period data leaves the fitted model identical.
- **Choosing vs reporting.** The method is chosen on the validation weeks (Apr–Jun 2023). Accuracy is reported on test weeks (Jul–Sep 2023) that played no part in any choice.

### Results (one week ahead, 34 products; Playfoam excluded because it launched in Aug 2023)

| Period | Method | MAE (units) | RMSE (units) | MAE % of avg weekly units |
|---|---|---:|---:|---:|
| Validation | **Moving average (4 weeks)** | **80.9** | **133.8** | **18.3%** |
| Validation | Linear regression | 85.0 | 145.1 | 19.2% |
| Test | Moving average (4 weeks) | 71.8 | 107.4 | 19.9% |
| Test | Linear regression | 69.7 | 100.0 | 19.3% |

**Conclusion:** the regression was worse on validation and only slightly better on test, where it won for just 18 of 34 products. It does **not reliably beat the baseline**, so the 4-week moving average is used for the future forecast and the recommendations. Both forecasts are stored in PostgreSQL (`forecasts.model_name`) for comparison.

**Why the regression struggles:** it learns that weekly demand drifts back towards each product's long-run average (coefficients 0.34, 0.24, 0.07, 0.08 on the last four weeks, plus an intercept of 0.28). For a declining product such as Colorbuds, that pulls forecasts above actual sales: its test MAE was 161.7 units vs 88.9 for the moving average.

**A design that was tried and rejected:** scaling each row by its own recent average instead of the training average was tested on the validation weeks. It made accuracy much worse (MAE 164), because the scaled inputs then always add up to the same value and the regression becomes unstable. It was not used.

### Demand trend results
Last 8 weeks vs the same 8 weeks a year earlier:
- **Increasing (11):** e.g. Nerf Gun +184%, Monopoly +138%, Mini Ping Pong Set +85%, Teddy Bear +81%
- **Decreasing (9):** Jenga −87%, Colorbuds −49%, Supersoaker −42%, PlayDoh Playset −41%, Action Figure −33%, Splash Balls −32%, Dart Gun −27%, PlayDoh Toolkit −26%, Mini Basketball Hoop −24%
- **Stable (7)** and **Insufficient history (8):** products launched mid-2022 or later, and Dino Egg, which had no sales in Aug–Sep 2022

### Verification
- **17 unit tests** (`tests/test_forecasting.py`):
  - complete-week handling, launch weeks and zero weeks
  - moving-average and lag arithmetic, lags not leaking across products
  - MAE and RMSE on hand-calculated errors
  - recursive future forecasts
  - the regression recovering a known pattern, predictions never negative
  - **no data leakage** (fit and predictions unchanged when future data changes), period ordering
  - trend thresholds at exactly ±10%, last-year comparison, both "insufficient history" cases
- Forecast totals in PostgreSQL match the CSV output (46,425 units for the moving average, 49,709 for the regression, over 4 weeks × 35 products).

---

## 6. Recommendation engine (Phase 7): `src/recommendations.py`
- **Rule-based on purpose.** Each recommendation can be traced to one rule and one number, so a manager can check it. The rules and thresholds are in `docs/business_rules.md`.
- **Inputs come from earlier phases:**
  - inventory status (Phase 5)
  - the demand trend and the forecast of the selected model (Phase 6)
  - profit and margin computed from sales
- **Tests** (`tests/test_recommendations.py`, 17 tests):
  - every rule fires, or stays silent, at its threshold
  - each priority level is assigned
  - edge cases: exactly 15% margin is not flagged; stores with 0 units are not "slow-moving"
  - the real output has every required field, unique IDs and correct priority order

## 7. Pipeline, Power BI export and validation (Phases 8–9)
- `src/data_export.py` runs cleaning → inventory → forecasting → recommendations, then writes 10 Power BI tables (star schema) to `data/processed/powerbi/`. The whole run takes about 35 seconds.
- **Three-way validation.** Every headline number is calculated three times, and the results must agree:

| Check | Python | PostgreSQL | Result |
|---|---|---|---|
| Revenue / profit / orders / units | pandas | `SUM`/`COUNT` | identical: 14,444,572.35 / 4,014,029.00 / 829,262 / 1,090,565 |
| Reorder points (1,593 rows) | `inventory_analysis.py` | Q16 recomputed from raw sales | 1,593 match, 0 mismatch |
| Items needing reorder | 984 | Q18: 984 | identical |
| Filtered totals (category, store, product, year) | `data_export.py` | Q20 | identical |
| Forecast totals | CSV | `forecasts` table | identical |

- `data_export.py` stops with an error if Python and PostgreSQL disagree.
- Power BI is the third check. `validation_totals.csv` and Step 6 of `powerbi/POWERBI_BUILD_GUIDE.md` list the values every card must show before screenshots are taken.
- **Tests:** 81 unit tests run with `python -m unittest discover -s tests`. The SQL reconciliation tests are skipped automatically if PostgreSQL is not running.

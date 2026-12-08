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

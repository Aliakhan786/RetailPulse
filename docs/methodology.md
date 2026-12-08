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

# Limitations and Assumptions

## Data

| # | Limitation | Effect on the analysis |
|---|---|---|
| 1 | The data is **fictitious** (Maven Toys, Maven Analytics). | Findings show the method working on realistic data. They are not facts about a real company. |
| 2 | **No discount data.** | The spec's question "are discounts hurting profit?" cannot be answered. No discount values were invented. |
| 3 | **One fixed price and cost per product.** | Margin changes can only come from product mix. Price or cost changes cannot be studied. |
| 4 | **21 months of history** (Jan 2022 to Sep 2023). | Year-over-year covers Jan–Sep only. There is only one December, so holiday seasonality cannot be confirmed as a repeating pattern. |
| 5 | **One product per order.** | Basket analysis (products bought together) is not possible. AOV mostly reflects product price. |
| 6 | **The data does not say why** a product's sales change. | Example: the Colorbuds decline is measured, but its cause (price, competition, ranging) is unknown. |
| 7 | **Currency is not stated.** | Values are reported with `$` exactly as in the files. |


## Inventory

| # | Limitation / assumption | Effect |
|---|---|---|
| 8 | **One undated stock snapshot**, assumed to be 2023-09-30 | No stock history: we cannot see how long items were out of stock, and turnover uses the snapshot in place of average inventory. |
| 9 | **Lead time, service level, review period and thresholds are assumptions** | Results change with them. See the sensitivity table in `business_rules.md`. |
| 10 | **No supplier data** | Lead time is the same for every product, and minimum order quantities and pack sizes are ignored. |
| 11 | **Very uneven daily demand** (std dev about 4× the mean) | The normal-distribution safety-stock formula gives large buffers for spiky items. A real system might use a different demand model. |
| 12 | **41 store-product pairs have no stock record** | Treated as unknown and excluded from reorder suggestions. They need data review, not a guess. |
| 13 | **Sales while out of stock are unobserved** | If an item was out of stock for part of the window, its demand is under-estimated. All 77 currently out-of-stock items sold within the last 10 days, so the effect is small here. |


## Forecasting

| # | Limitation | Effect |
|---|---|---|
| 14 | **About 1.7 years of weekly history** | Yearly seasonality (e.g. the December peak) cannot be learned from a single December. The 4-week forecast (late Sep to mid Oct 2023) does not include the holiday season. |
| 15 | **Typical error about 20% of weekly demand** | Forecasts give a sensible order of magnitude for replenishment, not exact quantities. No higher accuracy is claimed. |
| 16 | **Chain-level forecasts** | Store-level replenishment uses recent store demand (Phase 5), not these forecasts. |
| 17 | **Regression not reliably better than the baseline** | The simpler moving average is used. More features (prices, promotions, holidays) are not in the data. |
| 18 | **New products** (Playfoam, launched Aug 2023) | Too little history to evaluate. A moving-average forecast is still given once 4 weeks exist. |
| 19 | **Trend needs a full year of history** | 8 products are "Insufficient history" rather than given a misleading figure. |

## Recommendations and dashboard

| # | Limitation | Effect |
|---|---|---|
| 20 | **Thresholds are business judgement**, not learned from outcomes | They are documented and set in one place (`RuleConfig`), so a business can tune them. |
| 21 | **No supplier, discount or competitor data** | "Low profitability" can suggest checking price, cost and discounts, but it cannot say which one is the cause. |
| 22 | **Stockout risk is chain-level** (all store stock pooled) | It is a lower bound on risk; the store-level reorder list (rule 1) catches local shortages. |
| 23 | **Power BI reads exported CSVs** | The dashboard is refreshed by re-running `src/data_export.py`, not live from the database. |

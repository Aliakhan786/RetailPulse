# Business Rules and Formulas

Every metric used in Python, SQL and Power BI is defined here once. All three must use these exact definitions.

## Sales metrics

| Metric | Formula | Notes |
|---|---|---|
| Revenue | Σ quantity × unit_price | `sales.total_amount` (a PostgreSQL generated column) |
| Cost of goods sold | Σ quantity × unit_cost | |
| Profit | Revenue − Cost | `sales.profit` (a generated column) |
| Profit margin % | Profit ÷ Revenue × 100 | Always calculated from totals, never by averaging row margins |
| Orders | Count of distinct `order_id` | One Sale_ID = one order. In this dataset each order holds one product line. |
| Units sold | Σ quantity | |
| Average order value (AOV) | Revenue ÷ Orders | |
| Month-over-month change % | (Revenue this month − last month) ÷ last month × 100 | |
| Year-over-year change % | (Revenue year B − year A) ÷ year A × 100 | Only for months present in both years (Jan–Sep) |
| Revenue share % | Item revenue ÷ total revenue × 100 | |
| Revenue per store | Location-type revenue ÷ number of stores of that type | Fair comparison across types with different store counts |
| Margin mix effect | Δ revenue share × (product margin − base overall margin) | Per product. The sum over products = change in overall margin. |

**Why margin is calculated from totals:** averaging the margins of individual sales would give a $2.99 PlayDoh Can the same weight as a $39.99 Lego set. Profit ÷ Revenue weights each sale by its value.

## Inventory rules (`src/inventory_analysis.py`)

Calculated for every **store-product pair**, because stock is held, and runs out, at store level.

### Assumptions (`InventoryConfig`; none of these are in the dataset)

| Setting | Value | Meaning |
|---|---|---|
| Snapshot date | 2023-09-30 | The undated stock file is assumed to be taken on the last sales date |
| Demand window | 90 days | Recent period used to measure demand |
| Lead time | 7 days | Time from placing an order to receiving it |
| Review period | 14 days | Time between stock reviews |
| Service level | z = 1.65 | About a 95% chance of not running out during the lead time |
| Minimum history | 28 selling days | Fewer = "New (too little history)" |
| Fast-moving | >= 2.0 units/day | About 14 or more a week |
| Slow-moving | < 0.2 units/day | Fewer than about 1.4 a week |
| Not sold for a long period | 60+ days since last sale | With stock on the shelf |
| Excess stock | > 90 days of cover | Or stock with no demand at all |

### Formulas

| Metric | Formula | Notes |
|---|---|---|
| Selling days | Days in the window since the pair's first sale (max 90) | A product launched recently is not divided by days before it existed |
| Average daily demand (d) | Units sold in window ÷ selling days | Days without sales count as 0 |
| Demand std dev (σ) | Sample standard deviation of daily units over the same days | |
| Safety stock (SS) | z × σ × √(lead time) | Rounded up |
| Reorder point (ROP) | d × lead time + SS | Rounded up. Stored in `inventory.reorder_level`. |
| Target stock | d × (lead time + review period) + SS | Rounded up |
| Reorder needed | stock ≤ ROP and d > 0 | Standard reorder-point policy |
| Suggested reorder quantity | max(0, target stock − stock), only when reorder is needed | Ordering before the reorder point would only add holding cost |
| Days of cover | stock ÷ d | |
| Inventory turnover | annual COGS ÷ stock value at cost | Annual COGS = COGS in the last 365 days, scaled to a year if the product sold for less than that. Uses the single snapshot in place of average inventory (an approximation). |
| Days of inventory | 365 ÷ turnover | |

### Classifications

| Field | Rule (checked in this order) |
|---|---|
| **Stock status** | No inventory record → *Unknown*; stock = 0 → *Out of stock*; stock ≤ ROP → *Below reorder point*; no demand or cover > 90 days → *Excess stock*; otherwise *Healthy* |
| **Stockout risk** | No record → *Unknown*; no demand → *Low*; stock = 0 or cover < lead time → **High** (runs out before a new order can arrive); stock ≤ ROP → **Medium** (using safety stock); otherwise *Low* |
| **Movement class** | No sales in window → *Not selling*; < 28 selling days → *New*; d ≥ 2.0 → *Fast-moving*; d < 0.2 → *Slow-moving*; otherwise *Normal*. Based on **units per day, never revenue**: an expensive item that sells once a month is slow even if its revenue is high. |
| **Reorder priority** | Among items needing reorder: High risk first, then fewest days of cover, then the most revenue lost per day (d × price) |

### Why "unknown" is not "zero"
41 store-product pairs sold but have no inventory record, 24 of them Jenga. The data does not say whether their stock is zero or simply missing. They get no reorder suggestion and are listed for data review.

### Sensitivity to the assumptions

| Scenario | Items needing reorder | % of 1,593 | High risk | Units to order |
|---|---:|---:|---:|---:|
| **Base: lead 7 days, 95% service** | **984** | **61.8%** | **377** | **38,738** |
| Lead time 3 days | 689 | 43.3% | 173 | 21,961 |
| Lead time 14 days | 1,218 | 76.5% | 641 | 62,322 |
| Service 90% (z 1.28) | 894 | 56.1% | 377 | 32,990 |
| Service 99% (z 2.33) | 1,127 | 70.7% | 377 | 49,298 |
| No safety stock | 430 | 27.0% | 377 | 14,392 |

Even with no safety stock, 27% of items cannot cover a 7-day lead time, so the low-stock finding does not depend on the buffer chosen. High-risk counts depend only on the lead time.

## Forecasting rules (`src/forecasting.py`)

| Item | Rule |
|---|---|
| Demand series | Units per product per **complete** Monday–Sunday week, all stores combined. Starts at the product's first full week on sale; later weeks without sales = 0. |
| Baseline forecast | Next week = average of the previous 4 weeks |
| Regression forecast | scikit-learn `LinearRegression` on the previous 4 weeks. Each product is divided by its own average training-week demand so one model fits all products; predictions are scaled back and floored at 0. |
| Periods | Training: before 10 Apr 2023. **Validation:** 12 weeks from 10 Apr 2023 (chooses the method). **Test:** 12 weeks from 3 Jul 2023 (reports accuracy only). |
| Evaluation | One week ahead, walk-forward: each week is forecast using only weeks before it |
| MAE | mean(abs(actual − forecast)), in units per product-week |
| RMSE | sqrt(mean((actual − forecast)²)); penalises large misses more than MAE |
| MAE % | MAE ÷ average weekly units, for readability |
| Method selection | Lower MAE on the **validation** weeks |
| Future forecast | Next 4 weeks after the data (25 Sep to 16 Oct 2023) with the selected method; each forecast week feeds the next |
| Demand trend | Average of the last 8 weeks vs the **same 8 weeks one year earlier** (52 weeks back). > +10% Increasing, < −10% Decreasing, otherwise Stable. |
| Insufficient history | Product on sale for fewer than 8 weeks before last year's comparison weeks, or no sales in those weeks |

**Why the trend uses last year and not the previous 8 weeks:** the last 8 weeks are Aug–Sep, the seasonal summer dip. Against the previous 8 weeks, total demand looks −18.8%; against the same weeks last year it is +25.1%. The sequential change is still reported (`change_vs_previous_weeks_pct`) for context.
This replaces the "last 8 weeks vs previous 8 weeks" rule proposed in Phase 1, after the data showed that rule mistakes seasonality for decline.

## Recommendation rules (`src/recommendations.py`)

Every recommendation has: **product, problem, supporting metric, recommendation, reason, priority**.
There is one recommendation per product per rule. All text is filled in from the numbers; nothing is random or generated by AI.

| # | Rule | Fires when | High | Medium | Low |
|---|---|---|---|---|---|
| 1 | **Low stock alert** | At least one store is at or below its reorder point (or out of stock) | ≥ 30% of the product's stores at High stockout risk | ≥ 50% of stores need reorder | otherwise |
| 2 | **Stockout risk** | Forecast demand (selected model) exceeds the units held across all stores | demand in the next week (the 7-day lead time) > stock | demand in the next 3 weeks (lead time + 14-day review) > stock | – |
| 3 | **Slow-moving inventory** | Stock sits in ≥ 3 stores where the product sells < 0.2 units/day or has not sold in 90 days | stock value at cost ≥ $1,000 | ≥ $300 | otherwise |
| 4 | **Declining sales** | Demand trend = Decreasing (last 8 weeks vs the same weeks last year, below −10%) | ≤ −40% | ≤ −20% | otherwise |
| 5 | **High-performing product** | In the top 20% of products by profit in the last 90 days, with margin ≥ the business average (27.8%) and trend not Decreasing | out of stock or at High risk in any store | otherwise | – |
| 6 | **Low profitability** | Profit margin over the full period < 15% | ≥ 5% of total revenue | ≥ 1% | otherwise |

**Ordering:** High, then Medium, then Low. Within each priority: stockout risk, low stock, high performer, declining, low profit, slow-moving, then product name. IDs run R001… in that order.

**Why these thresholds:**
- 15% margin is roughly half the business average of 27.8%.
- 0.2 units a day and 90 days match the inventory movement classes from Phase 5.
- −20% and −40% split "noticeable" from "severe" declines.

All thresholds sit in one place (`RuleConfig`) and can be changed without touching the rules.

**Result (snapshot 30 Sep 2023):** 91 recommendations, 32 High priority.

| Rule | High | Medium | Low |
|---|---:|---:|---:|
| Stockout risk | 1 | 16 | 0 |
| Low stock alert | 10 | 12 | 13 |
| High-performing product | 4 | 0 | 0 |
| Declining sales | 4 | 5 | 0 |
| Low profitability | 3 | 2 | 0 |
| Slow-moving inventory | 10 | 10 | 1 |

**Example (R001, Playfoam, Stockout risk, High):**
- **Problem:** forecast demand over the 7-day lead time exceeds the stock held across all stores.
- **Supporting metric:** forecast 685 units vs 357 in stock (0.5 weeks of cover).
- **Action:** place a chain-level replenishment order now.

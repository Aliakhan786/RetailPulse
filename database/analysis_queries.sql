-- =============================================================================
-- RetailPulse - business analysis queries
--
-- Run all of them:
--   psql -h 127.0.0.1 -U postgres -d retailpulse_db -f database/analysis_queries.sql
--
-- Each query answers one business question. SQL techniques used are noted in
-- [brackets]: joins, aggregation, CTEs, window functions, FILTER, CASE.
--
-- Metric definitions (same as Python and Power BI):
--   Revenue          = SUM(quantity x unit_price)       -> sales.total_amount
--   Profit           = SUM(quantity x (price - cost))   -> sales.profit
--   Profit margin %  = Profit / Revenue x 100
--   Orders           = COUNT(DISTINCT order_id)  (one Sale_ID = one order)
--   Average order value (AOV) = Revenue / Orders
--
-- Note: the dataset has no discount column, so discount-impact questions cannot
-- be answered and are listed as a limitation.
-- =============================================================================

\pset footer off


-- =============================================================================
-- SECTION A - OVERALL PERFORMANCE
-- =============================================================================

\echo ''
\echo '=== Q1. Headline KPIs for the whole period ==='
-- [aggregation]
SELECT
    COUNT(DISTINCT order_id)                                   AS total_orders,
    SUM(quantity)                                              AS units_sold,
    SUM(total_amount)                                          AS revenue,
    SUM(profit)                                                AS profit,
    ROUND(100.0 * SUM(profit) / SUM(total_amount), 2)          AS profit_margin_pct,
    ROUND(SUM(total_amount) / COUNT(DISTINCT order_id), 2)     AS avg_order_value,
    MIN(order_date)                                            AS first_sale,
    MAX(order_date)                                            AS last_sale
FROM sales;


\echo ''
\echo '=== Q2. Monthly revenue and profit, with month-over-month change and running total ==='
-- Question: in which months do sales increase or decrease?
-- [CTE, window functions LAG and SUM OVER]
WITH monthly AS (
    SELECT
        DATE_TRUNC('month', order_date)::DATE  AS month,
        SUM(total_amount)                      AS revenue,
        SUM(profit)                            AS profit,
        COUNT(*)                               AS orders
    FROM sales
    GROUP BY 1
)
SELECT
    month,
    revenue,
    profit,
    orders,
    ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY month))
          / LAG(revenue) OVER (ORDER BY month), 1)        AS revenue_mom_change_pct,
    SUM(revenue) OVER (ORDER BY month)                    AS cumulative_revenue
FROM monthly
ORDER BY month;


\echo ''
\echo '=== Q3. Quarterly revenue and profit ==='
-- [aggregation]
SELECT
    EXTRACT(YEAR FROM order_date)::INT       AS year,
    EXTRACT(QUARTER FROM order_date)::INT    AS quarter,
    SUM(total_amount)                        AS revenue,
    SUM(profit)                              AS profit,
    ROUND(100.0 * SUM(profit) / SUM(total_amount), 2) AS profit_margin_pct
FROM sales
GROUP BY 1, 2
ORDER BY 1, 2;


\echo ''
\echo '=== Q4. Year-over-year comparison, January to September only ==='
-- 2023 data ends on 30 September, so only Jan-Sep can be compared fairly.
-- [CTE, FILTER, CASE]
WITH by_month AS (
    SELECT
        EXTRACT(MONTH FROM order_date)::INT                              AS month_no,
        SUM(total_amount) FILTER (WHERE EXTRACT(YEAR FROM order_date) = 2022) AS revenue_2022,
        SUM(total_amount) FILTER (WHERE EXTRACT(YEAR FROM order_date) = 2023) AS revenue_2023
    FROM sales
    WHERE EXTRACT(MONTH FROM order_date) BETWEEN 1 AND 9
    GROUP BY 1
)
SELECT
    TO_CHAR(TO_DATE(month_no::TEXT, 'MM'), 'Mon')                      AS month,
    revenue_2022,
    revenue_2023,
    ROUND(100.0 * (revenue_2023 - revenue_2022) / revenue_2022, 1)     AS yoy_change_pct
FROM by_month
UNION ALL
SELECT
    'Jan-Sep total',
    SUM(revenue_2022),
    SUM(revenue_2023),
    ROUND(100.0 * (SUM(revenue_2023) - SUM(revenue_2022)) / SUM(revenue_2022), 1)
FROM by_month;


-- =============================================================================
-- SECTION B - PRODUCTS AND CATEGORIES
-- =============================================================================

\echo ''
\echo '=== Q5. Top 10 products by revenue, with share of total revenue ==='
-- Question: which products generate the highest revenue?
-- [JOIN, CTE, window functions RANK and SUM OVER]
WITH product_sales AS (
    SELECT
        p.product_name,
        p.category,
        SUM(s.quantity)      AS units_sold,
        SUM(s.total_amount)  AS revenue,
        SUM(s.profit)        AS profit
    FROM sales s
    JOIN products p ON p.product_id = s.product_id
    GROUP BY p.product_name, p.category
)
SELECT *
FROM (
    SELECT
        RANK() OVER (ORDER BY revenue DESC)                        AS revenue_rank,
        product_name,
        category,
        units_sold,
        revenue,
        profit,
        ROUND(100.0 * profit / revenue, 1)                         AS margin_pct,
        ROUND(100.0 * revenue / SUM(revenue) OVER (), 2)           AS revenue_share_pct
    FROM product_sales
) ranked
WHERE revenue_rank <= 10
ORDER BY revenue_rank;


\echo ''
\echo '=== Q6. Bottom 5 products by revenue and by profit ==='
-- Question: which products perform worst?
-- [CTE, two RANK windows over the same data]
WITH product_sales AS (
    SELECT
        p.product_name,
        SUM(s.total_amount) AS revenue,
        SUM(s.profit)       AS profit
    FROM sales s
    JOIN products p ON p.product_id = s.product_id
    GROUP BY p.product_name
),
ranked AS (
    SELECT
        product_name,
        revenue,
        profit,
        RANK() OVER (ORDER BY revenue ASC) AS revenue_rank_from_bottom,
        RANK() OVER (ORDER BY profit  ASC) AS profit_rank_from_bottom
    FROM product_sales
)
SELECT *
FROM ranked
WHERE revenue_rank_from_bottom <= 5 OR profit_rank_from_bottom <= 5
ORDER BY revenue_rank_from_bottom;


\echo ''
\echo '=== Q7. Category revenue, profit and margin ==='
-- Question: which product categories are most profitable?
-- [JOIN, aggregation, window SUM OVER for share]
SELECT
    p.category,
    COUNT(DISTINCT p.product_id)                                    AS products,
    SUM(s.quantity)                                                 AS units_sold,
    SUM(s.total_amount)                                             AS revenue,
    SUM(s.profit)                                                   AS profit,
    ROUND(100.0 * SUM(s.profit) / SUM(s.total_amount), 1)           AS margin_pct,
    ROUND(100.0 * SUM(s.profit) / SUM(SUM(s.profit)) OVER (), 1)    AS profit_share_pct
FROM sales s
JOIN products p ON p.product_id = s.product_id
GROUP BY p.category
ORDER BY profit DESC;


\echo ''
\echo '=== Q8. Best-selling product in each category ==='
-- [CTE, ROW_NUMBER with PARTITION BY]
WITH product_sales AS (
    SELECT
        p.category,
        p.product_name,
        SUM(s.total_amount) AS revenue,
        ROW_NUMBER() OVER (PARTITION BY p.category ORDER BY SUM(s.total_amount) DESC) AS rn
    FROM sales s
    JOIN products p ON p.product_id = s.product_id
    GROUP BY p.category, p.product_name
)
SELECT category, product_name, revenue
FROM product_sales
WHERE rn = 1
ORDER BY revenue DESC;


-- =============================================================================
-- SECTION C - STORES
-- =============================================================================

\echo ''
\echo '=== Q9. Store performance: 5 best and 5 worst stores by revenue ==='
-- Question: which stores perform best and worst?
-- [JOIN, CTE, RANK in both directions]
WITH store_sales AS (
    SELECT
        st.store_name,
        st.city,
        st.location,
        SUM(s.total_amount)                              AS revenue,
        SUM(s.profit)                                    AS profit,
        ROUND(100.0 * SUM(s.profit) / SUM(s.total_amount), 1) AS margin_pct,
        COUNT(*)                                         AS orders
    FROM sales s
    JOIN stores st ON st.store_id = s.store_id
    GROUP BY st.store_name, st.city, st.location
),
ranked AS (
    SELECT *,
           RANK() OVER (ORDER BY revenue DESC) AS best_rank,
           RANK() OVER (ORDER BY revenue ASC)  AS worst_rank
    FROM store_sales
)
SELECT best_rank, store_name, city, location, revenue, profit, margin_pct, orders
FROM ranked
WHERE best_rank <= 5 OR worst_rank <= 5
ORDER BY best_rank;


\echo ''
\echo '=== Q10. Performance by store location type (average per store) ==='
-- Comparing totals alone would favour the type with most stores (Downtown has 29),
-- so revenue per store is shown as well.
-- [JOIN, aggregation]
SELECT
    st.location,
    COUNT(DISTINCT st.store_id)                                         AS stores,
    SUM(s.total_amount)                                                 AS revenue,
    ROUND(SUM(s.total_amount) / COUNT(DISTINCT st.store_id), 2)         AS revenue_per_store,
    ROUND(100.0 * SUM(s.profit) / SUM(s.total_amount), 1)               AS margin_pct
FROM sales s
JOIN stores st ON st.store_id = s.store_id
GROUP BY st.location
ORDER BY revenue_per_store DESC;


\echo ''
\echo '=== Q11. Category profit by store location type ==='
-- Which categories make the most profit in each kind of location?
-- [JOIN of three tables, CTE, RANK with PARTITION BY]
WITH cat_loc AS (
    SELECT
        st.location,
        p.category,
        SUM(s.profit) AS profit
    FROM sales s
    JOIN stores   st ON st.store_id  = s.store_id
    JOIN products p  ON p.product_id = s.product_id
    GROUP BY st.location, p.category
)
SELECT
    location,
    category,
    profit,
    RANK() OVER (PARTITION BY location ORDER BY profit DESC)         AS rank_in_location,
    ROUND(100.0 * profit / SUM(profit) OVER (PARTITION BY location), 1) AS share_of_location_pct
FROM cat_loc
ORDER BY location, rank_in_location;


-- =============================================================================
-- SECTION D - INVENTORY SNAPSHOT
-- (Reorder points and stockout risk are calculated in Phase 5.)
-- =============================================================================

\echo ''
\echo '=== Q12. Stock on hand and its value, by category ==='
-- [JOIN, aggregation]
SELECT
    p.category,
    SUM(i.available_stock)                          AS units_in_stock,
    SUM(i.available_stock * p.unit_cost)            AS stock_value_at_cost,
    SUM(i.available_stock * p.selling_price)        AS stock_value_at_retail,
    COUNT(*) FILTER (WHERE i.available_stock = 0)   AS out_of_stock_rows
FROM inventory i
JOIN products p ON p.product_id = i.product_id
GROUP BY p.category
ORDER BY stock_value_at_cost DESC;


\echo ''
\echo '=== Q13. Products out of stock in the most stores ==='
-- [JOIN, aggregation, FILTER]
SELECT
    p.product_name,
    COUNT(*) FILTER (WHERE i.available_stock = 0)  AS stores_out_of_stock,
    COUNT(*)                                       AS stores_with_record
FROM inventory i
JOIN products p ON p.product_id = i.product_id
GROUP BY p.product_name
HAVING COUNT(*) FILTER (WHERE i.available_stock = 0) > 0
ORDER BY stores_out_of_stock DESC, p.product_name;


\echo ''
\echo '=== Q14. Stock that has not sold for 60+ days before the snapshot ==='
-- Question: which products have not sold for a long period?
-- Days since last sale is measured from the snapshot date (last_updated).
-- [LEFT JOIN, CTE, date arithmetic]
WITH last_sale AS (
    SELECT store_id, product_id, MAX(order_date) AS last_sale_date
    FROM sales
    GROUP BY store_id, product_id
)
SELECT
    st.store_name,
    p.product_name,
    i.available_stock,
    ls.last_sale_date,
    i.last_updated - ls.last_sale_date   AS days_since_last_sale
FROM inventory i
JOIN products p      ON p.product_id = i.product_id
JOIN stores   st     ON st.store_id  = i.store_id
LEFT JOIN last_sale ls ON ls.store_id = i.store_id AND ls.product_id = i.product_id
WHERE i.available_stock > 0
  AND (ls.last_sale_date IS NULL OR i.last_updated - ls.last_sale_date >= 60)
ORDER BY days_since_last_sale DESC NULLS FIRST
LIMIT 20;


\echo ''
\echo '=== Q15. Data gap: products sold at a store but with no inventory record ==='
-- Their stock level is unknown (not assumed zero).
-- [anti-join with NOT EXISTS]
SELECT
    p.product_name,
    COUNT(DISTINCT s.store_id)  AS stores_without_record,
    MAX(s.order_date)           AS latest_sale
FROM sales s
JOIN products p ON p.product_id = s.product_id
WHERE NOT EXISTS (
    SELECT 1
    FROM inventory i
    WHERE i.store_id = s.store_id
      AND i.product_id = s.product_id
)
GROUP BY p.product_name
ORDER BY stores_without_record DESC;


-- =============================================================================
-- SECTION E - REORDER LEVELS AND STOCKOUT RISK
-- Requires: python src/inventory_analysis.py --update-db  (fills inventory.reorder_level)
-- Assumptions (same as src/inventory_analysis.py InventoryConfig):
--   demand window 90 days ending on the snapshot date, lead time 7 days, z = 1.65
-- =============================================================================

\echo ''
\echo '=== Q16. Independent SQL check of the reorder points calculated in Python ==='
-- Rebuilds daily demand in SQL (days without sales count as 0), then:
--   reorder point = CEIL(avg daily demand x lead time + z x std dev x SQRT(lead time))
-- and compares it with inventory.reorder_level written by Python. Expected mismatches: 0.
-- [CTEs, generate_series, LEFT JOIN, STDDEV_SAMP, GREATEST]
WITH params AS (
    SELECT MAX(order_date) AS snapshot, 90 AS window_days, 7 AS lead_time, 1.65 AS z
    FROM sales
),
pair_first_sale AS (
    SELECT store_id, product_id, MIN(order_date) AS first_sale
    FROM sales
    GROUP BY store_id, product_id
),
calendar AS (            -- one row per store-product per selling day in the window
    SELECT f.store_id, f.product_id, d::DATE AS day
    FROM pair_first_sale f
    CROSS JOIN params p
    CROSS JOIN LATERAL generate_series(
        GREATEST(f.first_sale, p.snapshot - (p.window_days - 1)), p.snapshot, INTERVAL '1 day') AS d
),
daily AS (
    SELECT c.store_id, c.product_id, c.day, COALESCE(SUM(s.quantity), 0) AS units
    FROM calendar c
    LEFT JOIN sales s
           ON s.store_id = c.store_id AND s.product_id = c.product_id AND s.order_date = c.day
    GROUP BY c.store_id, c.product_id, c.day
),
demand AS (
    SELECT store_id, product_id,
           AVG(units)                         AS avg_daily_demand,
           COALESCE(STDDEV_SAMP(units), 0)    AS demand_std
    FROM daily
    GROUP BY store_id, product_id
),
sql_rop AS (
    SELECT i.store_id, i.product_id, i.reorder_level AS python_reorder_point,
           CEIL(COALESCE(d.avg_daily_demand, 0) * p.lead_time
                + p.z * COALESCE(d.demand_std, 0) * SQRT(p.lead_time))::INT AS sql_reorder_point
    FROM inventory i
    CROSS JOIN params p
    LEFT JOIN demand d ON d.store_id = i.store_id AND d.product_id = i.product_id
)
SELECT COUNT(*)                                                         AS inventory_rows,
       COUNT(*) FILTER (WHERE python_reorder_point IS NULL)             AS reorder_level_missing,
       COUNT(*) FILTER (WHERE python_reorder_point = sql_reorder_point) AS matching,
       COUNT(*) FILTER (WHERE python_reorder_point <> sql_reorder_point) AS mismatching
FROM sql_rop;


\echo ''
\echo '=== Q17. Which products are below their reorder level? (count of stores per product) ==='
-- [JOIN, FILTER, HAVING]
SELECT
    p.product_name,
    COUNT(*) FILTER (WHERE i.available_stock = 0)                                  AS stores_out_of_stock,
    COUNT(*) FILTER (WHERE i.available_stock > 0 AND i.available_stock <= i.reorder_level) AS stores_below_reorder_level,
    COUNT(*)                                                                       AS stores_with_record
FROM inventory i
JOIN products p ON p.product_id = i.product_id
WHERE i.reorder_level > 0           -- a reorder level of 0 means no recent demand
GROUP BY p.product_name
HAVING COUNT(*) FILTER (WHERE i.available_stock <= i.reorder_level) > 0
ORDER BY COUNT(*) FILTER (WHERE i.available_stock <= i.reorder_level) DESC, p.product_name
LIMIT 15;


\echo ''
\echo '=== Q18. Reorder summary by category: stock value and items needing reorder ==='
-- [JOIN, aggregation, FILTER]
SELECT
    p.category,
    COUNT(*)                                                                   AS store_product_rows,
    COUNT(*) FILTER (WHERE i.reorder_level > 0 AND i.available_stock <= i.reorder_level) AS reorder_needed,
    ROUND(100.0 * COUNT(*) FILTER (WHERE i.reorder_level > 0 AND i.available_stock <= i.reorder_level)
          / COUNT(*), 1)                                                       AS reorder_needed_pct,
    SUM(i.available_stock * p.unit_cost)                                       AS stock_value_at_cost
FROM inventory i
JOIN products p ON p.product_id = i.product_id
GROUP BY p.category
ORDER BY reorder_needed_pct DESC;


-- =============================================================================
-- SECTION F. Forecasts and Power BI validation
-- =============================================================================

\echo ''
\echo '=== Q19. Forecast for the next 4 weeks vs the last 4 actual weeks (selected model) ==='
-- [CTE, JOIN, window-free comparison]  Expected forecast total: 46,425 units (moving_average_4w)
WITH last_4_weeks AS (
    SELECT product_id, SUM(quantity) AS units_last_4_weeks
    FROM sales
    WHERE order_date BETWEEN DATE '2023-08-28' AND DATE '2023-09-24'   -- last 4 complete Monday-Sunday weeks
    GROUP BY product_id
),
next_4_weeks AS (
    SELECT product_id, SUM(predicted_quantity) AS forecast_next_4_weeks
    FROM forecasts
    WHERE model_name = 'moving_average_4w'
    GROUP BY product_id
)
SELECT p.product_name,
       l.units_last_4_weeks,
       ROUND(n.forecast_next_4_weeks)                       AS forecast_next_4_weeks,
       SUM(i.available_stock)                               AS units_in_stock,
       ROUND(SUM(i.available_stock) / NULLIF(n.forecast_next_4_weeks / 4, 0), 1) AS weeks_of_cover
FROM next_4_weeks n
JOIN products p        ON p.product_id = n.product_id
LEFT JOIN last_4_weeks l ON l.product_id = n.product_id
LEFT JOIN inventory i  ON i.product_id = n.product_id
GROUP BY p.product_name, l.units_last_4_weeks, n.forecast_next_4_weeks
ORDER BY weeks_of_cover NULLS LAST
LIMIT 10;


\echo ''
\echo '=== Q20. Power BI cross-check: filtered totals the dashboard must reproduce ==='
-- [JOIN, FILTER]  Must equal Step 6 of powerbi/POWERBI_BUILD_GUIDE.md
SELECT
    SUM(s.total_amount) FILTER (WHERE p.category = 'Electronics')                       AS electronics_revenue,
    ROUND(100 * SUM(s.profit) FILTER (WHERE p.category = 'Electronics')
              / SUM(s.total_amount) FILTER (WHERE p.category = 'Electronics'), 1)        AS electronics_margin_pct,
    COUNT(DISTINCT s.order_id) FILTER (WHERE p.category = 'Electronics')                 AS electronics_orders,
    SUM(s.total_amount) FILTER (WHERE st.store_name = 'Maven Toys Ciudad de Mexico 2')   AS store_cdmx2_revenue,
    SUM(s.total_amount) FILTER (WHERE p.product_name = 'Lego Bricks')                    AS lego_revenue,
    SUM(s.total_amount) FILTER (WHERE s.order_date >= DATE '2023-01-01')                 AS revenue_2023,
    ROUND(100 * (SUM(s.total_amount) FILTER (WHERE s.order_date >= DATE '2023-01-01')
         / SUM(s.total_amount) FILTER (WHERE s.order_date BETWEEN DATE '2022-01-01' AND DATE '2022-09-30') - 1), 1)
                                                                                          AS revenue_yoy_pct
FROM sales s
JOIN products p ON p.product_id = s.product_id
JOIN stores st  ON st.store_id  = s.store_id;

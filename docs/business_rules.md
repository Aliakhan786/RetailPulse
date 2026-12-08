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

## Inventory, forecasting and recommendation rules

These will be added in Phases 5–7.

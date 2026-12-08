# Database Schema: `retailpulse_db` (PostgreSQL 18)

## Entity-relationship diagram

```mermaid
erDiagram
    products  ||--o{ sales     : "is sold in"
    stores    ||--o{ sales     : "records"
    products  ||--o{ inventory : "is stocked as"
    stores    ||--o{ inventory : "holds"
    products  ||--o{ forecasts : "has forecast"

    products {
        INTEGER product_id PK
        VARCHAR product_name "unique"
        VARCHAR category
        NUMERIC unit_cost "> 0"
        NUMERIC selling_price "> 0"
    }
    stores {
        INTEGER store_id PK
        VARCHAR store_name "unique"
        VARCHAR city
        VARCHAR location "Downtown / Commercial / Residential / Airport"
        DATE open_date
    }
    sales {
        INTEGER order_id PK
        DATE order_date
        INTEGER product_id FK
        INTEGER store_id FK
        INTEGER quantity "> 0"
        NUMERIC unit_price
        NUMERIC unit_cost
        NUMERIC total_amount "generated"
        NUMERIC profit "generated"
    }
    inventory {
        INTEGER inventory_id PK
        INTEGER product_id FK
        INTEGER store_id FK
        INTEGER available_stock ">= 0"
        INTEGER reorder_level "set in Phase 5"
        INTEGER lead_time_days "default 7"
        DATE last_updated
    }
    forecasts {
        INTEGER forecast_id PK
        INTEGER product_id FK
        DATE forecast_date
        NUMERIC predicted_quantity
        VARCHAR model_name
    }
```

## Tables

| Table | Rows | Grain (what one row means) |
|---|---:|---|
| `products` | 35 | One product |
| `stores` | 50 | One store |
| `sales` | 829,262 | One sale transaction: one product at one store on one day |
| `inventory` | 1,593 | Current stock of one product at one store |
| `forecasts` | filled in Phase 6 | Predicted units for one product in one week, from one model |

## Keys and constraints

| Constraint | Where | Why |
|---|---|---|
| Primary keys | every table | Each row can be identified uniquely |
| Foreign keys | `sales`, `inventory` and `forecasts` reference `products` / `stores` | A sale or stock row cannot point to a product or store that does not exist |
| `UNIQUE (store_id, product_id)` | `inventory` | Only one stock record per product per store |
| `UNIQUE (product_id, forecast_date, model_name)` | `forecasts` | No duplicate forecasts |
| `UNIQUE` names | `products.product_name`, `stores.store_name` | No duplicate master records |
| `CHECK quantity > 0`, `price > 0`, `cost > 0`, `stock >= 0` | `sales`, `products`, `inventory` | Invalid values are rejected by the database itself |
| `CHECK location IN (...)` | `stores` | Only the four known store types are allowed |

## Design decisions

1. **`total_amount` and `profit` are generated columns.**
   `total_amount = quantity x unit_price` and `profit = quantity x (unit_price - unit_cost)` are calculated by PostgreSQL. They can never be typed in by hand, so they can never disagree with quantity, price and cost.

2. **Price and cost are stored on each sale.**
   This copies `products.selling_price` / `unit_cost` deliberately. It keeps the value that applied *at the time of the sale*, so history stays correct if a product's price changes later. In this dataset every product has a single price, so the values are currently identical.

3. **No `discount` column.**
   The dataset contains no discount information. A column full of zeros would wrongly claim that no discounts were given, so it is left out (see `docs/limitations.md`).

4. **No supplier table.**
   The dataset has no supplier data, and inventing suppliers would be fabricated data.

5. **`inventory.reorder_level` is NULL after loading.**
   Reorder levels are not in the dataset. They are calculated from sales history in Phase 5 (`src/inventory_analysis.py`) and written back to this column.

6. **`inventory.last_updated` = 2023-09-30.**
   The dataset does not date its stock snapshot. It is assumed to be the last date in the sales data.

7. **Indexes.**
   `sales (order_date)`, `sales (product_id, order_date)`, `sales (store_id, order_date)` and `inventory (product_id)` support the most common filters: date ranges, per-product trends and per-store trends. PostgreSQL indexes primary keys and UNIQUE constraints automatically.

## Loading process (`database/load_data.sql`)

1. Everything runs in **one transaction**: either every table loads or nothing changes.
2. CSV files are copied into temporary staging tables with `\copy`.
3. Sales are inserted, and PostgreSQL computes `total_amount` and `profit`.
4. **Row-by-row check:** PostgreSQL's revenue and profit are compared with Python's for all 829,262 rows. If even one row differs, the load raises an error and rolls back.
5. A load summary prints the row counts and totals.

Load result (verified):

| Check | Expected (Python) | PostgreSQL |
|---|---:|---:|
| Rows: products / stores / sales / inventory | 35 / 50 / 829,262 / 1,593 | 35 / 50 / 829,262 / 1,593 |
| Units sold | 1,090,565 | 1,090,565 |
| Revenue | 14,444,572.35 | 14,444,572.35 |
| Profit | 4,014,029.00 | 4,014,029.00 |
| Rows where SQL and Python revenue or profit differ | 0 | 0 |

## Analysis queries (`database/analysis_queries.sql`)

| # | Business question | SQL techniques |
|---|---|---|
| Q1 | Headline KPIs (revenue, profit, margin, orders, units, AOV) | Aggregation |
| Q2 | Monthly trend, month-over-month change, running total | CTE, `LAG`, `SUM() OVER` |
| Q3 | Quarterly revenue and margin | Aggregation |
| Q4 | Year-over-year, Jan to Sep only (fair comparison) | CTE, `FILTER`, `UNION ALL` |
| Q5 | Top 10 products and their share of revenue | JOIN, CTE, `RANK`, `SUM() OVER ()` |
| Q6 | Bottom 5 products by revenue and by profit | CTE, two `RANK` windows |
| Q7 | Category revenue, profit, margin, profit share | JOIN, window share |
| Q8 | Best seller in each category | `ROW_NUMBER() OVER (PARTITION BY ...)` |
| Q9 | Best and worst 5 stores | JOIN, CTE, `RANK` in both directions |
| Q10 | Location type comparison (revenue per store) | JOIN, aggregation |
| Q11 | Category profit within each location type | 3-table JOIN, `RANK` / share by partition |
| Q12 | Stock units and value by category | JOIN, `FILTER` |
| Q13 | Products out of stock in the most stores | `FILTER`, `HAVING` |
| Q14 | Stock not sold for 60+ days | `LEFT JOIN`, CTE, date arithmetic |
| Q15 | Sold items with no inventory record (data gap) | Anti-join with `NOT EXISTS` |

Selected SQL results were cross-checked with an independent pandas calculation and matched: AOV 17.42, margin 27.79%, December 2022 revenue 877,203.69, Jan-Sep YoY +30.9%, top product Lego Bricks 2,388,882.63, category margins, and the best and worst stores.

## How to run

From the project root, with PostgreSQL running:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -f database/create_tables.sql
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -d retailpulse_db -f database/load_data.sql
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -d retailpulse_db -f database/analysis_queries.sql
```

The password is read from PostgreSQL's own password file (`%APPDATA%\postgresql\pgpass.conf`), which lives outside the project. No credentials are stored in this repository.

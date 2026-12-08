# Data

## Source and licence

| Item | Detail |
|---|---|
| Dataset | Mexico Toy Sales ("Maven Toys") |
| Publisher | Maven Analytics, Data Playground: https://mavenanalytics.io/data-playground/mexico-toy-sales |
| Licence | Public Domain (as stated on the dataset page) |
| Nature of data | **Fictitious.** Maven Analytics describes it as sales and inventory data for a *fictitious* chain of toy stores in Mexico. It is realistic practice data, **not** the real results of any company. |
| Period covered | 1 January 2022 to 30 September 2023 (638 days, 21 months) |
| Currency | Prices appear in the files with a `$` sign. The dataset does not state the currency, so this project reports values with `$` exactly as given. |

## Raw files (`data/raw/`)

The files are kept exactly as downloaded and are never edited by hand.

| File | Rows | Columns | Description |
|---|---:|---|---|
| `products.csv` | 35 | Product_ID, Product_Name, Product_Category, Product_Cost, Product_Price | Product master: one cost and one list price per product |
| `stores.csv` | 50 | Store_ID, Store_Name, Store_City, Store_Location, Store_Open_Date | 50 stores in 29 cities; location type is Downtown (29), Commercial (12), Residential (6) or Airport (3) |
| `sales.csv` | 829,262 | Sale_ID, Date, Store_ID, Product_ID, Units | One row per transaction line: one product, one store, one day |
| `inventory.csv` | 1,593 | Store_ID, Product_ID, Stock_On_Hand | Current stock of each product at each store (a single snapshot) |

Products by category: Toys 9, Art & Crafts 8, Games 8, Sports & Outdoors 7, Electronics 3.
Selling prices range from $2.99 to $39.99, and unit costs from $1.99 to $34.99.

## What the dataset does NOT contain

| Spec field | Status | How the project handles it |
|---|---|---|
| Discount | Not in dataset | Not invented. Discount analysis is out of scope and listed as a limitation. |
| Reorder level | Not in dataset | Calculated from sales history (see `docs/business_rules.md`) |
| Lead time | Not in dataset | Configurable assumption (default 7 days) |
| Supplier information | Not in dataset | Left out rather than invented |
| Stock history | Only one snapshot | The snapshot is assumed to be taken at the end of the sales period (2023-09-30). Inventory turnover is therefore an approximation. |
| Multi-product orders | Each Sale_ID holds one product | "Order" means one sale transaction (Sale_ID). Average Order Value = Revenue / number of Sale_IDs. |
| Price changes over time | One price per product | Every sale is valued at the product's list price |

## Cleaning steps (`src/data_cleaning.py`)

Every check is written to `data/processed/data_quality_report.csv` with the number of rows affected and the action taken, so nothing is removed silently.

| Check | Result on this dataset | Action |
|---|---:|---|
| Price strings such as `"$9.99 "` | all 35 products | Converted to numbers |
| Missing values (all tables) | 0 | Rows missing a required field would be dropped |
| Exact duplicate sales rows | 0 | Would be dropped |
| Sale_ID reused with different content | 0 | Later rows would be dropped |
| Unparseable dates (strict `YYYY-MM-DD`) | 0 | Would be dropped |
| Units zero, negative or not whole numbers | 0 | Would be dropped |
| Sales for unknown products or stores | 0 | Would be dropped |
| Sales before the store's opening date | 0 | Reported only |
| Products priced below cost | 0 | Reported only (a business finding, not an error) |
| City spelled `"Cuidad de Mexico"` | 4 stores | Corrected to `"Ciudad de Mexico"` |
| Negative stock | 0 | Would be dropped |
| Zero stock | 77 store-product rows | Kept: these are out of stock |
| Sold but no inventory record | 41 store-product pairs | Kept. Stock is treated as **unknown**, not zero. 24 of the 41 are Jenga (product 16). |
| Inventory record but never sold | 3 store-product pairs | Kept as dead-stock candidates |

The raw data turned out to be clean: no sales rows were removed. The checks stay in the pipeline so it remains safe if the data is refreshed.

## Processed files (`data/processed/`)

Created by running `python src/data_cleaning.py`. They are regenerated from the raw files and never edited by hand.

| File | Rows | Added or changed columns |
|---|---:|---|
| `products_clean.csv` | 35 | Columns renamed; `unit_cost` and `selling_price` stored as numbers |
| `stores_clean.csv` | 50 | Columns renamed; city typo corrected |
| `sales_clean.csv` | 829,262 | `unit_price`, `unit_cost`, `total_amount` (= quantity x unit_price), `total_cost` (= quantity x unit_cost), `profit` (= total_amount - total_cost) |
| `inventory_clean.csv` | 1,593 | Columns renamed |
| `data_quality_report.csv` | - | One row per check |

`sales_clean.csv` (about 43 MB) is not committed to Git. Run the cleaning script to recreate it.

## Reconciliation

Totals were recomputed independently from the raw files and match the cleaned data exactly:

| Measure | Raw (independent calculation) | Cleaned data |
|---|---:|---:|
| Units sold | 1,090,565 | 1,090,565 |
| Revenue | $14,444,572.35 | $14,444,572.35 |
| Profit | $4,014,029.00 | $4,014,029.00 |

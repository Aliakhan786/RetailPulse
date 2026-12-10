# Power BI build guide: RetailPulse.pbix

Follow these steps once, in **Power BI Desktop** (free, Windows), to build the 4-page dashboard.
Every number the dashboard shows has an expected value. Check it against the list in **Step 6** before you take screenshots.

> Before you start, run `python src/data_export.py` from the project root.
> It writes the 10 CSV files this guide uses to `data/processed/powerbi/`.

---

## Step 1: Load the data

1. Open Power BI Desktop and choose **Blank report**.
2. Go to **Home > Get data > Text/CSV**. Load each file from `data/processed/powerbi/` one at a time, clicking **Load** for each:
   - `fact_sales.csv`
   - `dim_date.csv`
   - `dim_product.csv`
   - `dim_store.csv`
   - `inventory_status.csv`
   - `forecast_weekly.csv`
   - `forecast_metrics.csv`
   - `demand_trend.csv`
   - `recommendations.csv`
3. Check the data types in the **Table view** (grid icon on the left):
   - `dim_date[date]`, `fact_sales[order_date]` and `forecast_weekly[week_start]` must be **Date**.
   - `revenue`, `cost`, `profit`, `unit_price` and `unit_cost` must be **Decimal number** (Format: Currency).
   - `reorder_needed`, `has_inventory_record`, `selected` and `not_sold_long_period` must be **True/False**.
4. Select the `dim_date` table, then **Table tools > Mark as date table > date**.
5. Sort the date columns: select `month_name`, then **Sort by column > month_number**. Do the same for `day_name` with **Sort by column > day_of_week**.

> **Why not connect Power BI straight to PostgreSQL?** You can (**Get data > PostgreSQL database**, server `127.0.0.1`, database `retailpulse_db`). The CSV route is used because the inventory metrics, forecasts and recommendations are calculated in Python, and the CSV files hold exactly those results. `data_export.py` checks that the headline totals in the CSVs equal the PostgreSQL totals.

## Step 2: Relationships (Model view)

Open the **Model view** (third icon on the left) and drag to create these relationships. Each one is **many-to-one (*:1)** with a **single** filter direction, flowing from the dimension to the fact table:

| From (many) | To (one) |
|---|---|
| `fact_sales[order_date]` | `dim_date[date]` |
| `fact_sales[product_id]` | `dim_product[product_id]` |
| `fact_sales[store_id]` | `dim_store[store_id]` |
| `inventory_status[product_id]` | `dim_product[product_id]` |
| `inventory_status[store_id]` | `dim_store[store_id]` |
| `forecast_weekly[product_id]` | `dim_product[product_id]` |
| `forecast_weekly[week_start]` | `dim_date[date]` |
| `demand_trend[product_id]` | `dim_product[product_id]` |
| `recommendations[product_id]` | `dim_product[product_id]` |

Delete any relationship Power BI created automatically that is not in this list. `forecast_metrics` stands alone and has no relationships.

> **Star schema:** one fact table (sales) surrounded by dimension tables (date, product, store). Because the slicers use the dimension tables, one slicer filters every page.

## Step 3: Measures and theme

1. Go to **Home > Enter data**, name the table `_Measures` and click **Load**.
2. Faster: open **TMDL view** (left bar), paste the whole of [`setup_script.tmdl`](setup_script.tmdl) and click **Apply**. It creates every measure with its format and all 9 relationships. (Or add each measure from [`measures.dax`](measures.dax) with **Modeling > New measure**.)
3. Format the measures:
   - `Profit Margin %`, `Revenue YoY %`, `Revenue MoM %`, `Revenue Share %` and `Test MAE % (Selected Model)`: **Percentage**, 1 decimal.
   - Money measures: **Currency**, 0 decimals.
4. Go to **View > Themes > Browse for themes** and choose [`RetailPulse_theme.json`](RetailPulse_theme.json).

## Step 4: Slicers (all 4 pages)

On page 1, build a slicer bar across the top:

| Slicer | Field | Style |
|---|---|---|
| Date | `dim_date[date]` | Between (date range) |
| Category | `dim_product[category]` | Dropdown |
| Store | `dim_store[store_name]` | Dropdown, with search |
| Product | `dim_product[product_name]` | Dropdown, with search |

Then sync the slicers so they apply to every page:
1. Select each slicer and go to **View > Sync slicers**.
2. Tick **both** boxes (sync and visible) for all 4 pages.

> **Snapshot note:** the date slicer filters sales and forecasts. Inventory is a snapshot taken on 30 Sep 2023, so the date slicer does not change it, but the Category, Store and Product slicers do. Add a small text box saying *"Inventory as of 30 Sep 2023"* on page 3.

## Step 5: The 4 pages

Use canvas size 16:9 (default) and keep 8–12 px gaps between visuals.

### Page 1: Executive Overview
| Visual | Fields |
|---|---|
| 6 KPI cards | `Total Revenue`, `Total Profit`, `Profit Margin %`, `Total Orders`, `Units Sold`, `Average Order Value` |
| Line chart: revenue trend | X `dim_date[month_start]`, Y `Total Revenue` |
| Bar chart: revenue by category | Y `dim_product[category]`, X `Total Revenue`, sorted descending |
| Bar chart: top 10 products | Y `dim_product[product_name]`, X `Total Revenue`; Filters pane > Top N = 10 by `Total Revenue` |
| Bar chart: store locations | Y `dim_store[location]`, X `Total Revenue` |
| 2 cards | `Items Needing Reorder`, `High Priority Recommendations` |

### Page 2: Sales Analytics
| Visual | Fields |
|---|---|
| Clustered column chart: year-over-year | X `dim_date[month_name]`, Y `Total Revenue`, Legend `dim_date[year]` |
| Matrix: product performance | Rows `product_name`; Values `Total Revenue`, `Total Profit`, `Profit Margin %`, `Units Sold`, `Revenue Share %` |
| Bar chart: top 10 stores | `dim_store[store_name]` by `Total Revenue` (Top N 10) |
| Bar chart: bottom 5 stores | Same, Top N = **Bottom** 5 |
| Bar chart: profit margin by category | `category`, `Profit Margin %` |
| Card | `Revenue YoY %`. Set the date slicer to 2023 to see Jan–Sep 2023 vs Jan–Sep 2022. |

### Page 3: Inventory Monitoring
| Visual | Fields |
|---|---|
| 5 KPI cards | `Units In Stock`, `Stock Value at Cost`, `Out of Stock Items`, `Items Needing Reorder`, `Slow-Moving Items` |
| Donut chart: stock status | Legend `inventory_status[stock_status]`, Values `Count of store_id` |
| Stacked bar: risk by category | Y `category`, X count of rows, Legend `stockout_risk` |
| Table: reorder list | `reorder_priority_rank`, `store_name`, `product_name`, `available_stock`, `reorder_point`, `days_of_cover`, `stockout_risk`, `suggested_reorder_qty`, `reorder_cost`. Filter: `reorder_needed` = True. Sort by `reorder_priority_rank` ascending. |
| Bar chart: slow-moving stock | `product_name` by `Stock Value at Cost`. Filter: `movement_class` is Slow-moving or Not selling. |

Conditional formatting: in the reorder table, colour the `stockout_risk` cells with the rules High = red, Medium = amber, Low = green. Text stays visible, so the meaning never depends on colour alone.

### Page 4: Forecasting & Recommendations
| Visual | Fields |
|---|---|
| Line chart: actual vs forecast | X `forecast_weekly[week_start]`, Y `Sum of units`, Legend `forecast_weekly[series]`. Add a note: *"Pick one product in the Product slicer"*. |
| Table: model accuracy | `forecast_metrics`: `period`, `model_label`, `mae_units`, `rmse_units`, `mae_pct_of_avg_weekly_units`, `selected` |
| Cards | `Test MAE % (Selected Model)`, `Products Increasing`, `Products Decreasing` |
| Bar chart: demand trend | `product_name` by `Sum of change_vs_last_year_pct`. Filter: `trend` is not "Insufficient history". |
| Table: recommendations | `recommendation_id`, `priority`, `rule`, `product_name`, `problem`, `supporting_metric`, `recommendation`, `reason`. Turn on word wrap and sort by `recommendation_id`. |
| Slicer | `recommendations[priority]` and `recommendations[rule]` (tile buttons) |

## Step 6: Validate before taking screenshots

With **all slicers cleared**, every card must show these values. They come from `data/processed/powerbi/validation_totals.csv`, which Python generates and checks against PostgreSQL.

| Measure | Expected |
|---|---:|
| Total Revenue | $14,444,572 |
| Total Profit | $4,014,029 |
| Profit Margin % | 27.8% |
| Total Orders | 829,262 |
| Units Sold | 1,090,565 |
| Average Order Value | $17.42 |
| Units In Stock | 29,742 |
| Stock Value at Cost | $300,210 |
| Out of Stock Items | 77 |
| Items Needing Reorder | 984 |
| High Risk Items | 377 |
| Slow-Moving Items | 287 |
| Units To Reorder | 38,738 |
| Recommendations | 91 |
| High Priority Recommendations | 32 |
| Test MAE % (Selected Model) | 19.9% |

**Filtered checks** (these prove the slicers and relationships work):

| Slicer setting | Measure | Expected |
|---|---|---:|
| Category = Electronics | Total Revenue | $2,246,771 |
| Category = Electronics | Profit Margin % | 44.6% |
| Category = Electronics | Total Orders | 99,025 |
| Category = Toys | Total Revenue | $5,093,241 |
| Store = Maven Toys Ciudad de Mexico 2 | Total Revenue | $554,553 |
| Product = Lego Bricks | Total Revenue | $2,388,883 |
| Date = 1 Jan 2023 – 30 Sep 2023 | Total Revenue | $6,962,074 |
| Date = 1 Jan 2023 – 30 Sep 2023 | Revenue YoY % | 30.9% |

The same numbers come from SQL. Run them with:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -d retailpulse_db -f database\analysis_queries.sql
```

If any card differs, check these first:
- a data type (a column loaded as text)
- a missing or wrong-direction relationship
- a slicer that is still set

**Never** "fix" a number by hand.

## Step 7: Save and take screenshots

1. Go to **File > Save as** and save the file as `powerbi/RetailPulse.pbix`.
2. Take one screenshot per page, with all slicers cleared, using **Win + Shift + S**. Save them to `powerbi/dashboard_screenshots/`:
   - `1_executive_overview.png`
   - `2_sales_analytics.png`
   - `3_inventory_monitoring.png`
   - `4_forecasting_recommendations.png`
3. Commit both the screenshots and the `.pbix` file.

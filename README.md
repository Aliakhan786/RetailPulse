# RetailPulse: Retail Business Intelligence & Inventory Optimization Platform

An end-to-end retail analytics project for a 50-store toy chain:
- **sales performance** analysis
- **inventory intelligence**: reorder points, stockout risk, slow movers
- **demand forecasting**, tested honestly against a baseline
- a **rule-based recommendation engine**
- a **4-page Power BI dashboard**

The dashboard's numbers are validated against both SQL and Python.

**Stack:** Python (pandas, NumPy, Matplotlib, scikit-learn) · PostgreSQL · Power BI

| | |
|---|---|
| Data | Maven Toys "Mexico Toy Sales" (Maven Analytics, public domain, **fictitious**): 829,262 sales, 35 products, 50 stores, Jan 2022 – Sep 2023 |
| Revenue / Profit | $14.44M / $4.01M (27.8% margin), +30.9% year over year (Jan–Sep) |
| Inventory | 984 of 1,593 store-product items at or below the reorder point; 77 out of stock |
| Forecast | 4-week moving average, about 20% MAE on unseen weeks (the regression did not beat it) |
| Actions | 91 explainable recommendations, 32 High priority |
| Quality | 81 unit tests; Python = PostgreSQL = Power BI on every headline number |
| Dashboard | 4-page Power BI report, 39 DAX measures, 4 slicers on every page |

## Dashboard

**Executive Overview**
![Executive Overview](powerbi/dashboard_screenshots/1_executive_overview.png)

**Sales Analytics**
![Sales Analytics](powerbi/dashboard_screenshots/2_sales_analytics.png)

**Inventory Monitoring**
![Inventory Monitoring](powerbi/dashboard_screenshots/3_inventory_monitoring.png)

**Forecasting & Recommendations**
![Forecasting & Recommendations](powerbi/dashboard_screenshots/4_forecasting_recommendations.png)

A 4-page Power BI report, saved as a Power BI Project ([powerbi/RetailPulse.pbip](powerbi/RetailPulse.pbip)), so every page, visual and DAX measure is readable text in this repository.

| Page | What it shows |
|---|---|
| **1. Executive Overview** | Revenue, profit, margin, orders, units and average order value; monthly revenue trend; revenue by category and store location; top 10 products; margin by category; reorder and priority-action alerts |
| **2. Sales Analytics** | Growth vs last year; 2022 vs 2023 by month; product performance matrix; top 10 and bottom 5 stores; revenue by city |
| **3. Inventory Monitoring** | Stock, stock value, out-of-stock, reorder and slow-moving counts; stock status; stockout risk by category; cash in slow-moving stock; reorder list ranked by urgency |
| **4. Forecasting & Recommendations** | Actual vs forecast weekly units; model accuracy table; demand trend vs last year; all 91 recommendations with problem, metric, action, reason and priority |

Every page has Date, Category, Store and Product slicers. All 39 DAX measures are in [powerbi/measures.dax](powerbi/measures.dax), and every card was checked against SQL and Python (see [Methodology](docs/methodology.md)).

## Modules
1. **Sales performance** ([src/sales_analysis.py](src/sales_analysis.py)): KPIs, monthly and quarterly trends, year-over-year growth, top and bottom products and stores, categories, store locations, and why the margin fell (mix vs rate).
2. **Inventory intelligence** ([src/inventory_analysis.py](src/inventory_analysis.py)): safety stock, reorder point, suggested order quantity, days of cover, stockout risk, fast/slow movers, inventory turnover.
3. **Demand forecasting** ([src/forecasting.py](src/forecasting.py)): weekly demand, a moving-average baseline vs scikit-learn linear regression, a time-ordered train/validation/test split, MAE and RMSE, demand trend vs last year.
4. **Recommendations** ([src/recommendations.py](src/recommendations.py)): 6 rules (low stock, stockout risk, slow-moving, declining, high performer, low profitability). Each recommendation gives the product, problem, supporting metric, action, reason and priority.

## Repository structure
```
data/            raw/ (source CSVs), processed/ (clean data and results), README.md (source and cleaning)
database/        create_tables.sql, load_data.sql, analysis_queries.sql (20 queries: joins, CTEs, window functions)
notebooks/       exploratory_analysis.ipynb (charts and findings)
src/             data_cleaning, sales_analysis, inventory_analysis, forecasting, recommendations, data_export
powerbi/         RetailPulse.pbip (+ .Report / .SemanticModel), measures.dax, theme, build guide, dashboard_screenshots/
tests/           test_sales, test_inventory, test_forecasting, test_recommendations
docs/            project_overview, database_schema, business_rules, methodology, limitations
```

## How to run (Windows)

**You need:** Python 3.12, PostgreSQL (tested on 18) and Power BI Desktop. Run every command from the project folder.

1. **Set up Python:**
   ```powershell
   python -m venv .venv
   ```
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. **Get the data:** download "Mexico Toy Sales" from the [Maven Analytics Data Playground](https://mavenanalytics.io/data-playground/mexico-toy-sales). Put `products.csv`, `stores.csv`, `sales.csv` and `inventory.csv` in `data/raw/`.
3. **Clean the data:**
   ```powershell
   .\.venv\Scripts\python.exe src\data_cleaning.py
   ```
4. **Create and load the database.** psql asks for your PostgreSQL password; it is never stored in this project.
   ```powershell
   & "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -f database\create_tables.sql
   ```
   ```powershell
   & "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -d retailpulse_db -f database\load_data.sql
   ```
5. **Run the whole pipeline.** This writes reorder levels and forecasts to PostgreSQL, exports the Power BI tables and cross-checks the totals.
   ```powershell
   .\.venv\Scripts\python.exe src\data_export.py --update-db
   ```
6. **Run the SQL analysis:**
   ```powershell
   & "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -U postgres -d retailpulse_db -f database\analysis_queries.sql
   ```
7. **Run the tests:**
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests
   ```
8. **Open the dashboard:** double-click `powerbi\RetailPulse.pbip` (Power BI Project) and click **Refresh**. If your project folder is not `C:\projects\RetailPulse`, change the `DataFolder` parameter (**Transform data > Edit parameters**).

> To skip typing the password, save it in your own `%APPDATA%\postgresql\pgpass.conf` (format `127.0.0.1:5432:*:postgres:YOUR_PASSWORD`). That file is outside the project and is listed in `.gitignore`.

## Documentation
- [Project overview and interview Q&A](docs/project_overview.md)
- [Database schema](docs/database_schema.md)
- [Business rules (every formula and threshold)](docs/business_rules.md)
- [Methodology and validation](docs/methodology.md)
- [Limitations](docs/limitations.md)
- [Data source and cleaning](data/README.md)

## Honest limitations (summary)
- The data is **fictitious** and has no discount, supplier or promotion fields.
- There is only about 1.7 years of history, so yearly seasonality cannot be learned.
- Forecast error is about 20%, and the regression did not beat the baseline.
- The inventory is a single snapshot taken on 30 Sep 2023.

The full list is in [docs/limitations.md](docs/limitations.md).

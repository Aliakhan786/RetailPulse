-- =============================================================================
-- RetailPulse - database and table creation
--
-- Run from the project root with psql:
--   psql -h 127.0.0.1 -U postgres -f database/create_tables.sql
--
-- The script can be re-run safely: it creates the database only if it does not
-- exist, then drops and re-creates the five tables.
-- =============================================================================

-- Stop at the first error instead of carrying on with a half-built schema.
\set ON_ERROR_STOP on

-- 1. Create the database if it does not exist yet.
--    (CREATE DATABASE has no IF NOT EXISTS, so build the statement and run it with \gexec.)
SELECT 'CREATE DATABASE retailpulse_db'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'retailpulse_db')
\gexec

\connect retailpulse_db

BEGIN;

DROP TABLE IF EXISTS forecasts, inventory, sales, stores, products CASCADE;

-- -----------------------------------------------------------------------------
-- products: one row per product. Cost and price are the dataset's list values.
-- -----------------------------------------------------------------------------
CREATE TABLE products (
    product_id     INTEGER       PRIMARY KEY,
    product_name   VARCHAR(100)  NOT NULL UNIQUE,
    category       VARCHAR(50)   NOT NULL,
    unit_cost      NUMERIC(10,2) NOT NULL CHECK (unit_cost > 0),
    selling_price  NUMERIC(10,2) NOT NULL CHECK (selling_price > 0)
);

-- -----------------------------------------------------------------------------
-- stores: one row per store. "location" is the store type in the dataset
-- (Downtown, Commercial, Residential, Airport).
-- -----------------------------------------------------------------------------
CREATE TABLE stores (
    store_id    INTEGER      PRIMARY KEY,
    store_name  VARCHAR(100) NOT NULL UNIQUE,
    city        VARCHAR(50)  NOT NULL,
    location    VARCHAR(20)  NOT NULL
                CHECK (location IN ('Downtown', 'Commercial', 'Residential', 'Airport')),
    open_date   DATE
);

-- -----------------------------------------------------------------------------
-- sales: one row per sale transaction (one product, one store, one day).
--
-- unit_price and unit_cost are stored on each sale because they are the values
-- that applied when the sale happened; product prices could change later.
-- total_amount and profit are GENERATED columns: PostgreSQL calculates them
-- from quantity, price and cost, so they can never disagree with those values.
--   total_amount = quantity x unit_price
--   profit       = quantity x (unit_price - unit_cost)
-- There is no discount column: the dataset contains no discount information.
-- -----------------------------------------------------------------------------
CREATE TABLE sales (
    order_id      INTEGER       PRIMARY KEY,
    order_date    DATE          NOT NULL,
    product_id    INTEGER       NOT NULL REFERENCES products (product_id),
    store_id      INTEGER       NOT NULL REFERENCES stores (store_id),
    quantity      INTEGER       NOT NULL CHECK (quantity > 0),
    unit_price    NUMERIC(10,2) NOT NULL CHECK (unit_price > 0),
    unit_cost     NUMERIC(10,2) NOT NULL CHECK (unit_cost > 0),
    total_amount  NUMERIC(12,2) GENERATED ALWAYS AS (quantity * unit_price) STORED,
    profit        NUMERIC(12,2) GENERATED ALWAYS AS (quantity * (unit_price - unit_cost)) STORED
);

-- Indexes for the most common filters and joins (date ranges, product and store lookups).
CREATE INDEX idx_sales_order_date        ON sales (order_date);
CREATE INDEX idx_sales_product_date      ON sales (product_id, order_date);
CREATE INDEX idx_sales_store_date        ON sales (store_id, order_date);

-- -----------------------------------------------------------------------------
-- inventory: current stock of a product at a store (one snapshot).
--
-- reorder_level  : calculated by src/inventory_analysis.py (Phase 5); NULL until then.
-- lead_time_days : assumption, default 7 days (not in the dataset).
-- last_updated   : date of the stock snapshot (assumed to be the last sales date).
-- -----------------------------------------------------------------------------
CREATE TABLE inventory (
    inventory_id     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id       INTEGER NOT NULL REFERENCES products (product_id),
    store_id         INTEGER NOT NULL REFERENCES stores (store_id),
    available_stock  INTEGER NOT NULL CHECK (available_stock >= 0),
    reorder_level    INTEGER          CHECK (reorder_level >= 0),
    lead_time_days   INTEGER NOT NULL DEFAULT 7 CHECK (lead_time_days > 0),
    last_updated     DATE    NOT NULL,
    CONSTRAINT uq_inventory_store_product UNIQUE (store_id, product_id)
);

CREATE INDEX idx_inventory_product ON inventory (product_id);

-- -----------------------------------------------------------------------------
-- forecasts: predicted weekly demand per product (all stores combined),
-- written by src/forecasting.py (Phase 6).
-- forecast_date is the first day (Monday) of the forecast week.
-- -----------------------------------------------------------------------------
CREATE TABLE forecasts (
    forecast_id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id          INTEGER       NOT NULL REFERENCES products (product_id),
    forecast_date       DATE          NOT NULL,
    predicted_quantity  NUMERIC(10,2) NOT NULL CHECK (predicted_quantity >= 0),
    model_name          VARCHAR(50)   NOT NULL,
    CONSTRAINT uq_forecast UNIQUE (product_id, forecast_date, model_name)
);

COMMIT;

\echo 'Tables created in retailpulse_db: products, stores, sales, inventory, forecasts'

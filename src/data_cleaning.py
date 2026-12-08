"""
Phase 2 - Data cleaning for the Maven Toys dataset.

Reads the four raw CSV files in data/raw/, checks data quality, fixes or removes
bad records, and writes clean CSV files plus a data-quality report to
data/processed/.

Every check is recorded in a QualityReport so that nothing is removed silently.

Run from the project root:
    python src/data_cleaning.py
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

RAW_FILES = {
    "products": "products.csv",
    "stores": "stores.csv",
    "sales": "sales.csv",
    "inventory": "inventory.csv",
}

# Columns we expect in each raw file (Maven Toys data dictionary).
EXPECTED_COLUMNS = {
    "products": ["Product_ID", "Product_Name", "Product_Category", "Product_Cost", "Product_Price"],
    "stores": ["Store_ID", "Store_Name", "Store_City", "Store_Location", "Store_Open_Date"],
    "sales": ["Sale_ID", "Date", "Store_ID", "Product_ID", "Units"],
    "inventory": ["Store_ID", "Product_ID", "Stock_On_Hand"],
}


# --------------------------------------------------------------------------- #
# Quality report
# --------------------------------------------------------------------------- #
@dataclass
class QualityReport:
    """Collects one row per check: table, check, rows affected, action taken."""

    rows: list[dict] = field(default_factory=list)

    def add(self, table: str, check: str, affected: int, action: str) -> None:
        self.rows.append(
            {"table": table, "check": check, "rows_affected": int(affected), "action": action}
        )

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows, columns=["table", "check", "rows_affected", "action"])


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def read_csv_any_encoding(path: Path) -> pd.DataFrame:
    """Read a CSV as text. Try UTF-8 first, then Latin-1 (common for Spanish names)."""
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(path, dtype=str, encoding=encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Could not decode {path}")


def load_raw(raw_dir: Path = RAW_DIR) -> dict[str, pd.DataFrame]:
    """Load every raw file as strings, so that we control all type conversion."""
    tables = {}
    for name, filename in RAW_FILES.items():
        path = raw_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"Missing raw file: {path}")
        df = read_csv_any_encoding(path)
        df.columns = [c.strip() for c in df.columns]
        missing = set(EXPECTED_COLUMNS[name]) - set(df.columns)
        if missing:
            raise ValueError(f"{filename} is missing columns: {sorted(missing)}")
        tables[name] = df[EXPECTED_COLUMNS[name]].copy()
    return tables


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def strip_text(df: pd.DataFrame) -> pd.DataFrame:
    """Trim spaces from every text column; empty strings become missing."""
    df = df.copy()
    for col in df.columns:
        df[col] = df[col].str.strip().replace("", pd.NA)
    return df


def parse_money(series: pd.Series) -> pd.Series:
    """Convert values like '$12.99 ' or '1,299.00' to float. Invalid -> NaN."""
    cleaned = series.astype("string").str.replace(r"[$,\s]", "", regex=True)
    return pd.to_numeric(cleaned, errors="coerce")


def drop_missing(df: pd.DataFrame, cols: list[str], table: str, report: QualityReport) -> pd.DataFrame:
    """Report missing values per column, then drop rows missing a required field."""
    for col in cols:
        report.add(table, f"missing {col}", df[col].isna().sum(), "rows dropped" if df[col].isna().any() else "none")
    return df.dropna(subset=cols)


# --------------------------------------------------------------------------- #
# Table cleaners (pure functions: DataFrame in, DataFrame out)
# --------------------------------------------------------------------------- #
def clean_products(raw: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    t = "products"
    df = strip_text(raw)
    report.add(t, "raw rows", len(df), "loaded")

    df["Product_ID"] = pd.to_numeric(df["Product_ID"], errors="coerce").astype("Int64")
    df["Product_Cost"] = parse_money(df["Product_Cost"])
    df["Product_Price"] = parse_money(df["Product_Price"])
    df = drop_missing(df, EXPECTED_COLUMNS[t], t, report)

    dupes = df.duplicated(subset="Product_ID")
    report.add(t, "duplicate Product_ID", dupes.sum(), "later duplicates dropped" if dupes.any() else "none")
    df = df[~dupes]

    bad_values = (df["Product_Cost"] <= 0) | (df["Product_Price"] <= 0)
    report.add(t, "cost or price <= 0", bad_values.sum(), "rows dropped" if bad_values.any() else "none")
    df = df[~bad_values]

    # Selling below cost is a business finding, not a data error: keep and report it.
    below_cost = df["Product_Price"] < df["Product_Cost"]
    report.add(t, "price below cost", below_cost.sum(), "kept (business finding)")

    df = df.rename(
        columns={
            "Product_ID": "product_id",
            "Product_Name": "product_name",
            "Product_Category": "category",
            "Product_Cost": "unit_cost",
            "Product_Price": "selling_price",
        }
    )
    report.add(t, "clean rows", len(df), "saved")
    return df.reset_index(drop=True)


def clean_stores(raw: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    t = "stores"
    df = strip_text(raw)
    report.add(t, "raw rows", len(df), "loaded")

    df["Store_ID"] = pd.to_numeric(df["Store_ID"], errors="coerce").astype("Int64")

    # Known spelling error in the raw file: "Cuidad de Mexico" (store names say "Ciudad").
    typo = df["Store_City"] == "Cuidad de Mexico"
    report.add(t, "city typo 'Cuidad de Mexico'", typo.sum(), "corrected to 'Ciudad de Mexico'" if typo.any() else "none")
    df.loc[typo, "Store_City"] = "Ciudad de Mexico"

    open_dates = pd.to_datetime(df["Store_Open_Date"], errors="coerce", format="%Y-%m-%d")
    bad_dates = open_dates.isna() & df["Store_Open_Date"].notna()
    report.add(t, "invalid Store_Open_Date", bad_dates.sum(), "set to missing (not required)")
    df["Store_Open_Date"] = open_dates

    df = drop_missing(df, ["Store_ID", "Store_Name"], t, report)

    dupes = df.duplicated(subset="Store_ID")
    report.add(t, "duplicate Store_ID", dupes.sum(), "later duplicates dropped" if dupes.any() else "none")
    df = df[~dupes]

    df = df.rename(
        columns={
            "Store_ID": "store_id",
            "Store_Name": "store_name",
            "Store_City": "city",
            "Store_Location": "location",
            "Store_Open_Date": "open_date",
        }
    )
    report.add(t, "clean rows", len(df), "saved")
    return df.reset_index(drop=True)


def clean_sales(
    raw: pd.DataFrame,
    products: pd.DataFrame,
    stores: pd.DataFrame,
    report: QualityReport,
) -> pd.DataFrame:
    """Clean transactions and add price, cost, revenue and profit columns.

    Revenue = Units x Product Price
    Cost    = Units x Product Cost
    Profit  = Revenue - Cost
    The dataset holds one list price per product, so that price is used for every sale.
    """
    t = "sales"
    df = strip_text(raw)
    report.add(t, "raw rows", len(df), "loaded")

    # 1. Exact duplicate rows (same sale recorded twice).
    exact_dupes = df.duplicated()
    report.add(t, "exact duplicate rows", exact_dupes.sum(), "dropped" if exact_dupes.any() else "none")
    df = df[~exact_dupes]

    # 2. Type conversion. Anything that cannot be parsed becomes missing.
    for col in ("Sale_ID", "Store_ID", "Product_ID", "Units"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    # Raw dates are ISO (YYYY-MM-DD). A strict format avoids day/month mix-ups.
    parsed_dates = pd.to_datetime(df["Date"], errors="coerce", format="%Y-%m-%d")
    invalid_dates = parsed_dates.isna() & df["Date"].notna()
    report.add(t, "invalid Date (unparseable)", invalid_dates.sum(), "rows dropped" if invalid_dates.any() else "none")
    df["Date"] = parsed_dates
    df = df[~invalid_dates]

    non_integer_units = df["Units"].notna() & (df["Units"] % 1 != 0)
    report.add(t, "non-integer Units", non_integer_units.sum(), "rows dropped" if non_integer_units.any() else "none")
    df = df[~non_integer_units]

    df = drop_missing(df, EXPECTED_COLUMNS[t], t, report)
    df = df.astype({"Sale_ID": "int64", "Store_ID": "int64", "Product_ID": "int64", "Units": "int64"})

    # 3. Same Sale_ID with different content: the ID must be unique.
    id_dupes = df.duplicated(subset="Sale_ID")
    report.add(t, "duplicate Sale_ID (different content)", id_dupes.sum(), "later duplicates dropped" if id_dupes.any() else "none")
    df = df[~id_dupes]

    # 4. Negative or zero quantities are not valid sales (no returns in this dataset).
    bad_units = df["Units"] <= 0
    report.add(t, "Units <= 0", bad_units.sum(), "rows dropped" if bad_units.any() else "none")
    df = df[~bad_units]

    # 5. Referential integrity.
    unknown_product = ~df["Product_ID"].isin(products["product_id"])
    report.add(t, "unknown Product_ID", unknown_product.sum(), "rows dropped" if unknown_product.any() else "none")
    unknown_store = ~df["Store_ID"].isin(stores["store_id"])
    report.add(t, "unknown Store_ID", unknown_store.sum(), "rows dropped" if unknown_store.any() else "none")
    df = df[~unknown_product & ~unknown_store]

    # 6. Sales dated before the store opened are suspicious: report, keep.
    open_dates = df["Store_ID"].map(stores.set_index("store_id")["open_date"])
    before_open = open_dates.notna() & (df["Date"] < open_dates)
    report.add(t, "sale before store open date", before_open.sum(), "kept (reported only)")

    df = df.rename(
        columns={
            "Sale_ID": "order_id",
            "Date": "order_date",
            "Store_ID": "store_id",
            "Product_ID": "product_id",
            "Units": "quantity",
        }
    )

    prices = products.set_index("product_id")
    df["unit_price"] = df["product_id"].map(prices["selling_price"])
    df["unit_cost"] = df["product_id"].map(prices["unit_cost"])
    df["total_amount"] = (df["quantity"] * df["unit_price"]).round(2)
    df["total_cost"] = (df["quantity"] * df["unit_cost"]).round(2)
    df["profit"] = (df["total_amount"] - df["total_cost"]).round(2)

    report.add(t, "clean rows", len(df), "saved")
    return df.sort_values(["order_date", "order_id"]).reset_index(drop=True)


def clean_inventory(
    raw: pd.DataFrame,
    products: pd.DataFrame,
    stores: pd.DataFrame,
    report: QualityReport,
) -> pd.DataFrame:
    t = "inventory"
    df = strip_text(raw)
    report.add(t, "raw rows", len(df), "loaded")

    for col in EXPECTED_COLUMNS[t]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = drop_missing(df, EXPECTED_COLUMNS[t], t, report)
    df = df.astype("int64")

    dupes = df.duplicated(subset=["Store_ID", "Product_ID"])
    report.add(t, "duplicate Store_ID + Product_ID", dupes.sum(), "later duplicates dropped" if dupes.any() else "none")
    df = df[~dupes]

    negative = df["Stock_On_Hand"] < 0
    report.add(t, "Stock_On_Hand < 0", negative.sum(), "rows dropped" if negative.any() else "none")
    df = df[~negative]

    unknown = ~df["Product_ID"].isin(products["product_id"]) | ~df["Store_ID"].isin(stores["store_id"])
    report.add(t, "unknown Product_ID or Store_ID", unknown.sum(), "rows dropped" if unknown.any() else "none")
    df = df[~unknown]

    report.add(t, "zero stock rows", (df["Stock_On_Hand"] == 0).sum(), "kept (out of stock)")

    df = df.rename(columns={"Store_ID": "store_id", "Product_ID": "product_id", "Stock_On_Hand": "available_stock"})
    report.add(t, "clean rows", len(df), "saved")
    return df.sort_values(["store_id", "product_id"]).reset_index(drop=True)


def check_coverage(sales: pd.DataFrame, inventory: pd.DataFrame, report: QualityReport) -> None:
    """Compare which store-product pairs appear in sales vs. inventory.

    Nothing is removed here. A pair that sold but has no inventory row has an
    UNKNOWN stock level (the dataset does not say it is zero), so the inventory
    analysis must flag it instead of treating it as out of stock.
    """
    keys = ["store_id", "product_id"]
    sold = sales[keys].drop_duplicates()
    merged = sold.merge(inventory[keys], on=keys, how="outer", indicator=True)
    report.add("inventory", "sold but no inventory record", (merged["_merge"] == "left_only").sum(),
               "kept; stock treated as unknown")
    report.add("inventory", "inventory record never sold", (merged["_merge"] == "right_only").sum(),
               "kept; dead-stock candidate")


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #
def run(raw_dir: Path = RAW_DIR, out_dir: Path = PROCESSED_DIR) -> dict[str, pd.DataFrame]:
    raw = load_raw(raw_dir)
    report = QualityReport()

    products = clean_products(raw["products"], report)
    stores = clean_stores(raw["stores"], report)
    sales = clean_sales(raw["sales"], products, stores, report)
    inventory = clean_inventory(raw["inventory"], products, stores, report)
    check_coverage(sales, inventory, report)

    out_dir.mkdir(parents=True, exist_ok=True)
    products.to_csv(out_dir / "products_clean.csv", index=False)
    stores.to_csv(out_dir / "stores_clean.csv", index=False, date_format="%Y-%m-%d")
    sales.to_csv(out_dir / "sales_clean.csv", index=False, date_format="%Y-%m-%d")
    inventory.to_csv(out_dir / "inventory_clean.csv", index=False)
    quality = report.to_frame()
    quality.to_csv(out_dir / "data_quality_report.csv", index=False)

    return {"products": products, "stores": stores, "sales": sales, "inventory": inventory, "quality": quality}


if __name__ == "__main__":
    result = run()
    pd.set_option("display.width", 140)
    print(result["quality"].to_string(index=False))
    s = result["sales"]
    print(f"\nSales period: {s['order_date'].min().date()} to {s['order_date'].max().date()}")
    print(f"Clean sales rows: {len(s):,}")

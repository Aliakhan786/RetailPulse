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

Inventory and forecasting limitations will be added in Phases 5–6.

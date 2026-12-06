"""
generate_sales_demo.py
======================
Builds a fake-but-realistic Egyptian sales dataset for testing DataPilot.

Because WE plant every problem, we know the exact "ground truth":
  - sales_demo.csv        -> the dirty dataset DataPilot will receive
  - planted_issues.json   -> the answer key (exact counts + the planted story)

Run it from anywhere:
    python data_generator/generate_sales_demo.py

Same SEED = same files every time (reproducible).
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------
# 1. SETTINGS (change these to reshape the dataset)
# ----------------------------------------------------------------------------
SEED = 42
OUT_DIR = Path(__file__).resolve().parent
CSV_PATH = OUT_DIR / "sales_demo.csv"
JSON_PATH = OUT_DIR / "planted_issues.json"

N_CUSTOMERS = 1800

# Orders generated per month BEFORE the March story is applied.
MONTH_ORDERS = {1: 800, 2: 820, 3: 760, 4: 850, 5: 880, 6: 860}

# --- The planted business story ---
TARGET_MARCH_DROP = 0.18           # March revenue ~18% below February
HOT_PRODUCT = "Laptop 15-inch"     # the product that "collapses" in March...
HOT_REGION = "Delta"               # ...in this region
HOT_BOOST = 6.0                    # makes this product+region a big seller, so its fall matters

# --- The planted data-quality problems ---
MISSING_AGE_RATE = 0.08
MISSING_DISCOUNT_RATE = 0.03
N_DUPLICATES = 100
N_PRICE_OUTLIERS = 8
N_NEGATIVE_QTY = 2
LOWERCASE_REGION_RATE = 0.06       # "cairo"
UPPERCASE_REGION_RATE = 0.03       # "CAIRO"

# ----------------------------------------------------------------------------
# 2. THE "WORLD": products, regions, discounts
# ----------------------------------------------------------------------------
# (product, category, normal price in EGP, how popular it is)
CATALOG = [
    ("Laptop 15-inch",     "Electronics",     22000, 0.05),
    ("Smartphone A15",     "Electronics",      7500, 0.09),
    ("Smart TV 43-inch",   "Electronics",     11500, 0.05),
    ("Tablet 10-inch",     "Electronics",      6200, 0.05),
    ("Wireless Earbuds",   "Electronics",      1250, 0.09),
    ("Washing Machine",    "Home Appliances", 14500, 0.03),
    ("Microwave Oven",     "Home Appliances",  4200, 0.05),
    ("Air Fryer",          "Home Appliances",  3100, 0.07),
    ("Electric Kettle",    "Home Appliances",   650, 0.08),
    ("Sneakers",           "Fashion",          1600, 0.10),
    ("Denim Jeans",        "Fashion",           850, 0.10),
    ("Cotton T-Shirt",     "Fashion",           320, 0.12),
    ("Perfume 100ml",      "Beauty",           1400, 0.06),
    ("Skincare Set",       "Beauty",            750, 0.06),
]

REGIONS = ["Cairo", "Alexandria", "Delta", "Upper Egypt", "Canal"]
REGION_WEIGHTS = [0.34, 0.18, 0.20, 0.17, 0.11]

DISCOUNT_VALUES = [0.0, 0.05, 0.10, 0.15, 0.20, 0.25]
DISCOUNT_PROBS = [0.45, 0.20, 0.15, 0.10, 0.07, 0.03]

EXPENSIVE_PRICE = 6000  # products at/above this price are "big ticket"

COLUMNS = [
    "order_id", "order_date", "customer_id", "customer_age", "product",
    "category", "region", "quantity", "unit_price", "discount", "revenue",
]


# ----------------------------------------------------------------------------
# 3. BUILD THE CLEAN DATASET
# ----------------------------------------------------------------------------
def build_customers(rng):
    """Every customer lives in one region and has ONE fixed age."""
    regions = rng.choice(REGIONS, size=N_CUSTOMERS, p=REGION_WEIGHTS)
    ages = np.clip(rng.normal(34, 11, N_CUSTOMERS).round(), 18, 70).astype(int)
    ids = [f"C{i:05d}" for i in range(1, N_CUSTOMERS + 1)]
    return pd.DataFrame({"customer_id": ids, "region": regions, "customer_age": ages})


def joint_probabilities():
    """Chance of each (product, region) pair. The hot pair gets boosted."""
    prod_w = np.array([c[3] for c in CATALOG], dtype=float)
    prod_w /= prod_w.sum()
    reg_w = np.array(REGION_WEIGHTS, dtype=float)
    reg_w /= reg_w.sum()
    joint = np.outer(prod_w, reg_w)
    p_idx = [c[0] for c in CATALOG].index(HOT_PRODUCT)
    r_idx = REGIONS.index(HOT_REGION)
    joint[p_idx, r_idx] *= HOT_BOOST
    return joint / joint.sum()


def make_quantities(rng, base_price, n):
    """Expensive items are bought one at a time; cheap items in small multiples."""
    if base_price >= EXPENSIVE_PRICE:
        return rng.choice([1, 2, 3], size=n, p=[0.85, 0.12, 0.03])
    return rng.choice([1, 2, 3, 4, 5], size=n, p=[0.45, 0.25, 0.15, 0.10, 0.05])


def generate_month(rng, month, n_orders, customers, joint):
    n_products, n_regions = joint.shape
    cell = rng.choice(joint.size, size=n_orders, p=joint.ravel())
    prod_idx, reg_idx = cell // n_regions, cell % n_regions

    # random day inside the month (2026 is not a leap year)
    days_in_month = pd.Period(f"2026-{month:02d}").days_in_month
    dates = pd.to_datetime(
        {"year": 2026, "month": month, "day": rng.integers(1, days_in_month + 1, n_orders)}
    )

    products, categories, regions = [], [], []
    quantities = np.zeros(n_orders, dtype=int)
    unit_prices = np.zeros(n_orders, dtype=float)
    for p, (name, category, base_price, _) in enumerate(CATALOG):
        mask = prod_idx == p
        k = int(mask.sum())
        if k == 0:
            continue
        quantities[mask] = make_quantities(rng, base_price, k)
        # real shelf prices wobble a little and end in 0 or 5
        unit_prices[mask] = np.round(base_price * rng.uniform(0.94, 1.06, k) / 5) * 5
    products = np.array([CATALOG[i][0] for i in prod_idx])
    categories = np.array([CATALOG[i][1] for i in prod_idx])
    regions = np.array([REGIONS[i] for i in reg_idx])

    # pick a customer who lives in the order's region
    customer_ids = np.empty(n_orders, dtype=object)
    for region in REGIONS:
        mask = regions == region
        pool = customers.loc[customers.region == region, "customer_id"].to_numpy()
        customer_ids[mask] = rng.choice(pool, size=int(mask.sum()))

    discounts = rng.choice(DISCOUNT_VALUES, size=n_orders, p=DISCOUNT_PROBS)

    return pd.DataFrame({
        "order_date": dates,
        "customer_id": customer_ids,
        "product": products,
        "category": categories,
        "region": regions,
        "quantity": quantities,
        "unit_price": unit_prices,
        "discount": discounts,
    })


def compute_revenue(df):
    return (df["quantity"] * df["unit_price"] * (1 - df["discount"])).round(2)


def apply_march_story(rng, df):
    """
    Remove just enough Laptop-in-Delta orders from March so that
    March revenue lands ~18% under February. Removing orders (not
    shrinking prices) is what makes March show FEWER ORDERS too.
    """
    month = df["order_date"].dt.month
    feb_rev = df.loc[month == 2, "revenue"].sum()
    target = feb_rev * (1 - TARGET_MARCH_DROP)
    mar_rev = df.loc[month == 3, "revenue"].sum()

    hot = df[(month == 3) & (df["product"] == HOT_PRODUCT) & (df["region"] == HOT_REGION)]
    hot_idx = rng.permutation(hot.index.to_numpy())
    # revenue left in March after removing the first 0, 1, 2, ... hot orders
    left = np.concatenate([[mar_rev], mar_rev - np.cumsum(df.loc[hot_idx, "revenue"].to_numpy())])

    if left[0] < target:
        raise RuntimeError("March is already below the target; lower HOT_BOOST or change SEED.")
    if left[-1] > target * 1.02:
        raise RuntimeError("Not enough hot orders to reach the target; raise HOT_BOOST.")

    k = int(np.argmin(np.abs(left - target)))  # how many hot orders to remove
    return df.drop(index=hot_idx[:k])


# ----------------------------------------------------------------------------
# 4. MEASURE THE STORY (the answer key for "Why did sales drop in March?")
# ----------------------------------------------------------------------------
def story_numbers(df):
    month = df["order_date"].dt.month
    feb, mar = df[month == 2], df[month == 3]
    feb_rev, mar_rev = float(feb["revenue"].sum()), float(mar["revenue"].sum())
    total_change = mar_rev - feb_rev

    def contribution(keys):
        change = mar.groupby(keys)["revenue"].sum().sub(
            feb.groupby(keys)["revenue"].sum(), fill_value=0
        )
        return change.sort_values()

    cells = contribution(["product", "region"])
    by_product = contribution("product")
    by_region = contribution("region")
    hot_change = float(cells[(HOT_PRODUCT, HOT_REGION)])

    hot_feb = int(((feb["product"] == HOT_PRODUCT) & (feb["region"] == HOT_REGION)).sum())
    hot_mar = int(((mar["product"] == HOT_PRODUCT) & (mar["region"] == HOT_REGION)).sum())

    return {
        "february_revenue_egp": round(feb_rev, 2),
        "march_revenue_egp": round(mar_rev, 2),
        "revenue_change_egp": round(total_change, 2),
        "revenue_change_pct": round(total_change / feb_rev * 100, 2),
        "february_orders": int(len(feb)),
        "march_orders": int(len(mar)),
        "orders_change_pct": round((len(mar) / len(feb) - 1) * 100, 2),
        "hot_cell_orders_feb": hot_feb,
        "hot_cell_orders_mar": hot_mar,
        "hot_cell_revenue_change_egp": round(hot_change, 2),
        "hot_cell_share_of_total_decline_pct": round(hot_change / total_change * 100, 1),
        "biggest_decliners_product_region": [
            {"product": p, "region": r, "revenue_change_egp": round(float(v), 2)}
            for (p, r), v in cells.head(5).items()
        ],
        "revenue_change_by_product_egp": {k: round(float(v), 2) for k, v in by_product.items()},
        "revenue_change_by_region_egp": {k: round(float(v), 2) for k, v in by_region.items()},
    }


# ----------------------------------------------------------------------------
# 5. PLANT THE DATA-QUALITY PROBLEMS
# ----------------------------------------------------------------------------
def plant_problems(rng, df):
    n = len(df)
    month = df["order_date"].dt.month
    touched = set()  # rows that already carry a planted problem
    log = {}

    # Money-distorting errors (price typos, returns) go in Jan/Apr/May/Jun ONLY,
    # so the Feb->Mar story stays measurable even in the dirty file.
    safe = df.index[month.isin([1, 4, 5, 6])]

    # --- 5a. extreme unit_price outliers: an "extra zero" typo on big-ticket items ---
    base_price = df["product"].map({c[0]: c[2] for c in CATALOG})
    candidates = safe[(base_price.loc[safe] >= EXPENSIVE_PRICE).to_numpy()]
    out_idx = rng.choice(candidates, size=N_PRICE_OUTLIERS, replace=False)
    outliers = []
    for i in out_idx:
        old = float(df.at[i, "unit_price"])
        new = float(round(old * rng.uniform(8, 15), -2))
        df.at[i, "unit_price"] = new
        outliers.append({
            "order_id": df.at[i, "order_id"], "product": df.at[i, "product"],
            "original_unit_price": old, "planted_unit_price": new,
        })
    touched.update(out_idx)
    log["extreme_unit_price_outliers"] = {"count": len(outliers), "rows": outliers}

    # --- 5b. negative quantities ---
    neg_pool = [i for i in safe if i not in touched]
    neg_idx = rng.choice(neg_pool, size=N_NEGATIVE_QTY, replace=False)
    for i in neg_idx:
        df.at[i, "quantity"] = -int(rng.integers(1, 3))
    touched.update(neg_idx)
    log["negative_quantities"] = {
        "count": int(N_NEGATIVE_QTY),
        "order_ids": [df.at[i, "order_id"] for i in neg_idx],
    }

    # Recompute revenue for the edited rows, using the REAL discount (still present now).
    df["revenue"] = compute_revenue(df)

    # --- 5c. missing customer_age and discount (exact counts) ---
    n_age = round(n * MISSING_AGE_RATE)
    n_disc = round(n * MISSING_DISCOUNT_RATE)
    age_idx = rng.choice(df.index.to_numpy(), size=n_age, replace=False)
    disc_idx = rng.choice(df.index.to_numpy(), size=n_disc, replace=False)
    df["customer_age"] = df["customer_age"].astype("Int64")
    df.loc[age_idx, "customer_age"] = pd.NA
    df.loc[disc_idx, "discount"] = np.nan
    touched.update(age_idx)
    touched.update(disc_idx)
    log["missing_customer_age"] = {"count": int(n_age)}
    log["missing_discount"] = {
        "count": int(n_disc),
        "note": "revenue was calculated with the real discount BEFORE it was blanked, "
                "so revenue in these rows is still correct.",
    }

    # --- 5d. inconsistent region text ---
    n_lower = round(n * LOWERCASE_REGION_RATE)
    n_upper = round(n * UPPERCASE_REGION_RATE)
    shuffled = rng.permutation(df.index.to_numpy())
    lower_idx, upper_idx = shuffled[:n_lower], shuffled[n_lower:n_lower + n_upper]
    df.loc[lower_idx, "region"] = df.loc[lower_idx, "region"].str.lower()
    df.loc[upper_idx, "region"] = df.loc[upper_idx, "region"].str.upper()
    touched.update(lower_idx)
    touched.update(upper_idx)
    variants = {r: df["region"][df["region"].str.lower() == r.lower()].value_counts().to_dict()
                for r in REGIONS}
    log["inconsistent_region_text"] = {
        "rows_lowercase": int(n_lower),
        "rows_uppercase": int(n_upper),
        "all_variants_in_file": variants,
    }

    return df, touched, log


def add_exact_duplicates(rng, df, touched):
    """
    Copy 100 otherwise-clean rows so duplicate and other counts never overlap.
    Like the other money-distorting errors, duplicates only come from
    Jan/Apr/May/Jun, so Feb and Mar revenue is identical before and after cleaning.
    """
    safe_months = df["order_date"].dt.month.isin([1, 4, 5, 6])
    clean_rows = [i for i in df.index[safe_months] if i not in touched]
    pick = rng.choice(clean_rows, size=N_DUPLICATES, replace=False)
    df = pd.concat([df, df.loc[pick]], ignore_index=False)
    return df


# ----------------------------------------------------------------------------
# 6. MAIN
# ----------------------------------------------------------------------------
def main():
    rng = np.random.default_rng(SEED)

    customers = build_customers(rng)
    joint = joint_probabilities()

    months = [generate_month(rng, m, n, customers, joint) for m, n in MONTH_ORDERS.items()]
    df = pd.concat(months, ignore_index=True)

    # join the customer's fixed age, then calculate revenue
    df = df.merge(customers[["customer_id", "customer_age"]], on="customer_id", how="left")
    df["revenue"] = compute_revenue(df)

    # the planted story (done on clean data so the numbers are exact)
    df = apply_march_story(rng, df)
    df = df.sort_values(["order_date", "customer_id"], kind="stable").reset_index(drop=True)
    df.insert(0, "order_id", [f"ORD-{i:06d}" for i in range(1, len(df) + 1)])
    clean_story = story_numbers(df)

    # planted problems
    df, touched, problems = plant_problems(rng, df)
    df = add_exact_duplicates(rng, df, touched)
    df = df.sort_values(["order_date", "order_id"], kind="stable").reset_index(drop=True)
    df = df[COLUMNS]

    # what the story looks like inside the DIRTY file (should match the cleaned numbers)
    dirty_story = story_numbers(df.assign(region=df["region"].str.title()))

    problems["exact_duplicate_rows"] = {
        "count": int(df.duplicated().sum()),
        "note": "number of EXTRA copies; drop_duplicates() removes exactly this many rows.",
    }
    for key in ("missing_customer_age", "missing_discount"):
        col = "customer_age" if key == "missing_customer_age" else "discount"
        problems[key]["count_verified_in_file"] = int(df[col].isna().sum())
        problems[key]["pct_of_file"] = round(df[col].isna().mean() * 100, 2)

    answer_key = {
        "generator": {
            "seed": SEED,
            "rows_in_file": int(len(df)),
            "rows_after_removing_duplicates": int(len(df) - problems["exact_duplicate_rows"]["count"]),
            "period": "2026-01-01 to 2026-06-30",
            "currency": "EGP",
            "columns": COLUMNS,
        },
        "planted_problems": problems,
        "planted_story": {
            "summary": (
                f"March revenue is about {TARGET_MARCH_DROP:.0%} below February, with fewer orders. "
                f"The decline is driven mainly by '{HOT_PRODUCT}' in the '{HOT_REGION}' region."
            ),
            "driver_product": HOT_PRODUCT,
            "driver_region": HOT_REGION,
            "after_cleaning_expected": clean_story,
            "raw_csv_as_is": {
                "february_revenue_egp": dirty_story["february_revenue_egp"],
                "march_revenue_egp": dirty_story["march_revenue_egp"],
                "revenue_change_pct": dirty_story["revenue_change_pct"],
                "note": "identical to the cleaned numbers on purpose: duplicates, price outliers "
                        "and negative quantities were all kept out of Feb and Mar.",
            },
        },
    }

    df.to_csv(CSV_PATH, index=False)
    JSON_PATH.write_text(json.dumps(answer_key, indent=2, ensure_ascii=False), encoding="utf-8")

    s = clean_story
    print(f"Wrote {CSV_PATH.name}: {len(df)} rows")
    print(f"Wrote {JSON_PATH.name}")
    print(f"Feb revenue: {s['february_revenue_egp']:,.0f} EGP | Mar revenue: {s['march_revenue_egp']:,.0f} EGP "
          f"| change: {s['revenue_change_pct']}%")
    print(f"Orders Feb -> Mar: {s['february_orders']} -> {s['march_orders']} ({s['orders_change_pct']}%)")
    print(f"{HOT_PRODUCT} in {HOT_REGION}: {s['hot_cell_orders_feb']} -> {s['hot_cell_orders_mar']} orders, "
          f"{s['hot_cell_share_of_total_decline_pct']}% of the total decline")


if __name__ == "__main__":
    main()
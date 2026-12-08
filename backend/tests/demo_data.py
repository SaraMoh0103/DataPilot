"""A small, cleaned sales dataset with a planted story: March revenue is about 18% below February,
almost entirely because Smartphone orders in the Delta region collapsed. Fixed seed, so it never changes."""
import datetime as dt

import numpy as np
import polars as pl

PRODUCTS = {"Smartphone": ("Electronics", 14000), "Laptop": ("Electronics", 22000), "Tablet": ("Electronics", 9000),
            "Headphones": ("Accessories", 1500), "Smartwatch": ("Accessories", 4000), "Charger": ("Accessories", 400),
            "Keyboard": ("Accessories", 800), "Monitor": ("Electronics", 6500)}
REGIONS = ["Cairo", "Alexandria", "Delta", "Upper Egypt", "Canal"]
PLANT = ("Smartphone", "Delta")
MONTHS = [(1, 31), (2, 28), (3, 31), (4, 30), (5, 31), (6, 30)]


def build_demo_frame() -> pl.DataFrame:
    rng = np.random.default_rng(42)
    pp = np.array([.16, .10, .10, .15, .10, .17, .12, .10])
    pr = np.array([.32, .22, .20, .14, .12])
    combos = [(p, r) for p in PRODUCTS for r in REGIONS]
    weights = np.array([pp[i] * pr[j] for i in range(len(PRODUCTS)) for j in range(len(REGIONS))])
    k = combos.index(PLANT)
    weights[k] = 0.0
    weights = weights / weights.sum() * 0.83
    weights[k] = 0.17

    rows, n = [], 0
    for m, days in MONTHS:
        for _ in range(830):
            p, r = combos[rng.choice(len(combos), p=weights)]
            if m == 3 and (p, r) == PLANT and rng.random() < 0.36:
                continue
            n += 1
            qty = int(rng.integers(1, 5))
            price = PRODUCTS[p][1] * float(rng.uniform(0.95, 1.05))
            disc = float(rng.choice([0, 0.05, 0.10, 0.15, 0.20], p=[.4, .25, .2, .1, .05]))
            rows.append({
                "order_id": f"ORD-{n:05d}", "order_date": dt.datetime(2026, m, int(rng.integers(1, days + 1))),
                "customer_id": f"C{int(rng.integers(1, 700)):04d}", "customer_age": int(rng.integers(18, 70)),
                "product": p, "category": PRODUCTS[p][0], "region": r, "quantity": qty,
                "unit_price": round(price, 2), "discount": disc, "revenue": round(qty * price * (1 - disc), 2),
            })
    return pl.DataFrame(rows)
"""Deterministic, clearly synthetic fixtures. No connection to Lenskart services."""
from __future__ import annotations

import random
from datetime import datetime

from .db import transaction
from .policy import IST, band, local_time

DEMO_TIME = datetime(2026, 12, 19, 11, 0, tzinfo=IST)
QUERY = ("Black rectangle frames for a wide face, under Rs 2,000, "
         "blue-cut lenses, delivered to Pune by Friday.")
PROFILE = {
    "width_mm": 139, "face_shape": "oval", "member": False, "lens_kind": "single_vision",
    "rx": {"right": {"sph": -2, "cyl": -1, "axis": 90},
           "left": {"sph": -1.5, "cyl": 0, "axis": None},
           "pd_mm": 63, "astigmatism": True},
}
CITIES = ("pune", "mumbai", "delhi", "bengaluru", "hyderabad", "chennai", "kolkata")


def seed_catalog(conn, n=10_000):
    """Insert n fictional SKUs, including one stable demo option."""
    if not 1 <= n <= 100_000 or conn.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        raise ValueError("Choose 1–100,000 SKUs in an empty database.")
    rng = random.Random(404)

    def rows():
        yield ("DEMO00000", "Demo black rectangle", "vista", "rectangle", "full rim", "acetate",
               "black", "wide", 139, 16, 55, 146, 95_000, 200_000, None, None, "eyeframe")
        for i in range(1, n):
            width = rng.randint(126, 150)
            bridge = rng.randint(14, 21)
            lens = min(rng.randint(47, 56), (width - bridge - 6) // 2)
            price = rng.randrange(10, 101) * 5_000
            yield (f"DEMO{i:05}", f"Demo frame {i}", rng.choice(("air", "vista", "oakley")),
                   rng.choice(("rectangle", "square", "round", "oval", "cat eye", "aviator")),
                   rng.choice(("full rim", "half rim", "rimless")),
                   rng.choice(("metal", "acetate", "tr90", "titanium")),
                   rng.choice(("black", "blue", "brown", "red", "gold", "green", "grey")),
                   band(width), width, bridge, lens, rng.randint(132, 150), price, price + 45_000,
                   None, None, "sunglasses" if i % 8 == 0 else "eyeframe")

    with transaction(conn):
        conn.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows())
        conn.execute("INSERT INTO metadata VALUES ('catalog','synthetic')")


def seed_live(conn, now):
    """Seed stock and lab capabilities for an empty simulation only."""
    stamp = int(local_time(now).timestamp())
    with transaction(conn):
        if any(conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
               for table in ("capabilities", "routes", "stock", "holds")):
            raise ValueError("Refusing to overwrite an existing inventory or lens feed.")
        products = conn.execute("SELECT product_id,classification,rim FROM products ORDER BY product_id").fetchall()
        if not products:
            raise ValueError("No products loaded.")
        routes = []
        for i, city in enumerate(CITIES):
            routes.extend([("WH-01", city, 3 + (i % 2), 0, stamp),
                           ("STORE-" + city.upper(), city, 1, 4_900, stamp)])
        slots, caps = [], []
        for i, (sku, kind, rim) in enumerate(products, 1):
            # A warehouse plus one store per SKU. Zero stock is explicit.
            slots.append((sku, "WH-01", i % 6, stamp))
            node = "STORE-" + CITIES[(i - 1) % len(CITIES)].upper()
            slots.append((sku, node, i % 3, stamp))
            # Simulated sunglasses are restricted to uncoated plano.
            optical = kind == "eyeframe"
            # Fixture for a lab with lower limits on its rimless mounts. Use
            # actual SKU capability records instead of this rule in production.
            max_power = 4 if rim == "rimless" or i % 5 == 0 else 6
            caps.append((sku, 1, int(optical and i % 13 != 0), int(optical and i % 11 != 0),
                         max_power, 2, 10))
        conn.executemany("INSERT INTO routes VALUES (?,?,?,?,?)", routes)
        conn.executemany("INSERT INTO stock VALUES (?,?,?,?)", slots)
        conn.executemany("INSERT INTO capabilities VALUES (?,?,?,?,?,?,?)", caps)
        conn.execute("INSERT INTO metadata VALUES ('simulation_epoch',?)", (str(stamp),))
        conn.execute("ANALYZE")
    return {"stock_rows": len(slots), "routes": len(routes), "capabilities": len(caps),
            "simulated_at": local_time(now).isoformat()}

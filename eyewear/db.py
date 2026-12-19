"""SQLite read model. Stock is physical on-hand before this service's active holds."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
 product_id TEXT PRIMARY KEY CHECK(length(product_id)>0), name TEXT NOT NULL,
 brand TEXT NOT NULL, shape TEXT NOT NULL, rim TEXT NOT NULL, material TEXT NOT NULL,
 colour TEXT, size TEXT, width_mm REAL CHECK(width_mm>0), bridge_mm REAL CHECK(bridge_mm>0),
 lens_mm REAL CHECK(lens_mm>0), temple_mm REAL CHECK(temple_mm>0),
 price_paise INTEGER NOT NULL CHECK(price_paise>0), market_paise INTEGER,
 image_url TEXT, side_image_url TEXT, classification TEXT NOT NULL DEFAULT 'eyeframe'
) STRICT;
CREATE INDEX IF NOT EXISTS ix_width ON products(classification,size,width_mm);
CREATE INDEX IF NOT EXISTS ix_style ON products(classification,colour,shape,size,width_mm);
CREATE INDEX IF NOT EXISTS ix_brand ON products(brand,size,width_mm);
CREATE TABLE IF NOT EXISTS capabilities (
 product_id TEXT PRIMARY KEY REFERENCES products, plano INTEGER NOT NULL CHECK(plano IN (0,1)),
 single_vision INTEGER NOT NULL CHECK(single_vision IN (0,1)),
 blue_cut INTEGER NOT NULL CHECK(blue_cut IN (0,1)),
 max_power REAL NOT NULL CHECK(max_power>=0), max_cyl REAL NOT NULL CHECK(max_cyl>=0),
 max_pd_delta REAL NOT NULL CHECK(max_pd_delta>=0)
) STRICT;
CREATE TABLE IF NOT EXISTS stock (
 product_id TEXT NOT NULL REFERENCES products, node TEXT NOT NULL,
 qty INTEGER NOT NULL CHECK(qty>=0), asof INTEGER NOT NULL, PRIMARY KEY(product_id,node)
) STRICT;
CREATE TABLE IF NOT EXISTS routes (
 node TEXT NOT NULL, city TEXT NOT NULL, days INTEGER NOT NULL CHECK(days BETWEEN 0 AND 365),
 fee_paise INTEGER NOT NULL CHECK(fee_paise>=0), asof INTEGER NOT NULL, PRIMARY KEY(node,city)
) STRICT;
CREATE INDEX IF NOT EXISTS ix_city ON routes(city,node);
CREATE TABLE IF NOT EXISTS holds (
 request_key TEXT PRIMARY KEY, product_id TEXT NOT NULL, node TEXT NOT NULL,
 expires INTEGER NOT NULL, receipt TEXT NOT NULL,
 FOREIGN KEY(product_id,node) REFERENCES stock(product_id,node)
) STRICT;
CREATE INDEX IF NOT EXISTS ix_held ON holds(product_id,node,expires);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT;
"""


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def transaction(conn, *, write=False):
    """Own a snapshot unless an enclosing test or ingestion transaction owns it."""
    owned = not conn.in_transaction
    if write and not owned:
        raise RuntimeError("A reservation requires its own write transaction.")
    if owned:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        if owned:
            conn.commit()
    except BaseException:
        if owned:
            conn.rollback()
        raise

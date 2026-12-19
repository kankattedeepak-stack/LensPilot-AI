"""Import an ODIN-like purchase CSV as a conservative catalog snapshot.

Only product columns enter the shopping database. export_history is an explicit
offline operation, independent of shopping, stock, membership and Rx authority.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from collections import defaultdict
from urllib.parse import urlsplit

# Canonical field order is the order of values bound to the INSERT statement.
_HEADERS = {
    "product_id": "product id|sku|sku id",
    "name": "product name|frame name",
    "brand": "brand|brand name|product brand",
    "shape": "shape|frame shape",
    "rim": "rim|rim type|frame type|type",
    "material": "material|frame material",
    "colour": "colour|color|frame colour|frame color",
    "size": "size|frame size",
    "width_mm": "catalog frame width mm|frame|frame mm|frame width|frame width mm|width mm",
    "bridge_mm": "catalog bridge mm|bridge|bridge mm|bridge width|bridge width mm",
    "lens_mm": "catalog lens width mm|lens|lens mm|lens width|lens width mm",
    "temple_mm": "catalog temple length mm|temple|temple mm|temple length|temple length mm",
    "price_inr": "lenskart price|lenskart price inr|lenskart price rs|price inr",
    "market_inr": "market price|market price inr|market price rs|market inr|mrp",
    "image_url": "image url|front image url",
    "side_image_url": "side image url|image url side",
    "classification": "classification|product classification",
}
_OPTIONAL = {"market_inr", "image_url", "side_image_url"}
_VERIFY = {"width_mm", "bridge_mm", "lens_mm", "temple_mm", "size", "colour"}
_VERIFY_AT = [i for i, field in enumerate(_HEADERS) if field in _VERIFY]
_MISSING = {"", "-", "null", "na", "n/a", "nan", "none"}
_GROUPS = {
    "shape": {
        "rectangle": "rectangular", "round": "circular", "square": "",
        "oval": "", "aviator": "aviators", "cat eye": "cateye",
        "geometric": "", "clubmaster": "club master",
    },
    "rim": {
        "full rim": "full|fullrim|full rimmed", "half rim": "half|halfrim|semi rimless",
        "rimless": "rim less",
    },
    "size": {
        "extra narrow": "xs|x small|extra small|x narrow", "narrow": "s|small",
        "medium": "m|regular", "wide": "l|large", "extra wide": "xl|x large|extra large|x wide",
    },
    "classification": {"eyeframe": "eyeframes|eyeglasses", "sunglasses": "sunglass"},
}
_LABELS = {
    field: {v: k for k, aliases in groups.items() for v in [k, *aliases.split("|")] if v}
    for field, groups in _GROUPS.items()
}
_RUPEES = re.compile(
    r"(?:(?:inr|rs\.?|₹)\s*)?(\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?:\.(\d{1,2}))?",
    re.ASCII | re.I,
)


def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _header(reader):
    names = next(reader, [])
    if not names or any(not n.strip() for n in names) or len(names) != len(set(names)):
        raise ValueError("Missing, blank or duplicate CSV header")
    return names


def _resolve(names, mapping):
    if not isinstance(mapping, dict) or mapping.keys() - _HEADERS.keys():
        raise ValueError("Mapping must be a JSON object keyed by canonical product fields")
    positions = {}
    for field, aliases in _HEADERS.items():
        matches = ([i for i, h in enumerate(names) if h == mapping[field]]
                   if field in mapping else
                   [i for i, h in enumerate(names) if _key(h) in aliases.split("|")])
        if not matches and field in _OPTIONAL and field not in mapping:
            continue
        if len(matches) != 1 or matches[0] in positions.values():
            raise ValueError(f"Missing, ambiguous or reused header for {field}. Supply an exact mapping.")
        positions[field] = matches[0]
    return positions


def _value(field, raw):
    text = raw.strip()
    # An empty measurement is retained as unknown for discovery, never zero.
    if not text and field in _VERIFY:
        return None
    if text.lower() in _MISSING:
        if field in _OPTIONAL:
            return None
        raise ValueError(f"Missing {field}")
    if any(ord(c) < 32 for c in text):
        raise ValueError(f"Invalid {field}")
    if field.endswith("_inr"):
        amount = _RUPEES.fullmatch(text)
        if not amount or len(text) > 24:
            raise ValueError(f"Invalid {field}")
        paise = int(amount[1].replace(",", "") + (amount[2] or "").ljust(2, "0"))
        if not 0 < paise <= 99_999_999_999:
            raise ValueError(f"Invalid {field}")
        return paise
    if field.endswith("_mm"):
        measure = re.fullmatch(r"(\d{1,3}(?:\.\d{1,3})?)\s*(?:mm)?", text, re.ASCII | re.I)
        if not measure or float(measure[1]) <= 0:
            raise ValueError(f"Invalid {field}")
        return float(measure[1])
    if field.endswith("_url"):
        try:
            parsed = urlsplit(text)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or " " in parsed.netloc:
                raise ValueError
        except ValueError:
            raise ValueError(f"Invalid {field}") from None
        return text.replace(" ", "%20")
    if field in _LABELS:
        key = re.sub(r"[\s_-]+", " ", text.lower())
        if key not in _LABELS[field]:
            raise ValueError(f"Unsupported {field}")
        return _LABELS[field][key]
    if field in {"product_id", "name"}:
        return text
    label = " ".join(text.lower().split())
    if field == "colour" and label == "gray":
        return "grey"
    if field == "brand":
        label = label.removesuffix(" online")
        if label == "ray ban":
            return "ray-ban"
    return label


def load_csv(conn: sqlite3.Connection, path, mapping=None) -> dict[str, int]:
    """Load only unambiguous SKUs. A single bad row excludes that entire SKU."""
    if conn.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        raise ValueError("Products must be empty. Import into a fresh database.")
    products, errors = {}, {}
    rows_by_sku = defaultdict(list)
    count = 0
    with open(path, encoding="utf-8-sig", newline="") as src:
        reader = csv.reader(src, strict=True)
        headers = _header(reader)
        indices = _resolve(headers, {} if mapping is None else mapping)
        for count, row in enumerate(reader, 1):
            sku = None
            try:
                pos = indices["product_id"]
                sku = _value("product_id", row[pos] if len(row) > pos else "")
                if len(row) != len(headers):
                    raise ValueError("Wrong CSV column count")
                if sku in errors:
                    continue
                values = tuple(_value(k, row[indices[k]]) if k in indices else None for k in _HEADERS)
                if products.setdefault(sku, values) != values:
                    raise ValueError("Conflicting catalog values for this SKU")
            except ValueError as exc:
                errors.setdefault(sku, str(exc))
                products.pop(sku, None)
            finally:
                rows_by_sku[sku].append(count + 1)

    rejects = [(i, sku, reason) for sku, reason in errors.items() for i in rows_by_sku[sku]]
    incomplete = [sku for sku, row in products.items() if any(row[j] is None for j in _VERIFY_AT)]
    conn.execute("SAVEPOINT odin_import")
    try:
        if conn.execute("SELECT 1 FROM products LIMIT 1").fetchone():
            raise ValueError("Products changed during import")
        conn.execute("""CREATE TABLE IF NOT EXISTS ingest_rejects(
            row_num INTEGER NOT NULL, product_id TEXT, reason TEXT NOT NULL)""")
        conn.executemany("INSERT INTO ingest_rejects VALUES (?,?,?)", rejects)
        conn.executemany("""INSERT INTO products (
            product_id, name, brand, shape, rim, material, colour, size, width_mm,
            bridge_mm, lens_mm, temple_mm, price_paise, market_paise, image_url, side_image_url,
            classification
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", products.values())
    except BaseException:
        conn.execute("ROLLBACK TO odin_import")
        raise
    finally:
        conn.execute("RELEASE odin_import")
    return {
        "rows": count, "products": len(products), "duplicates": count - len(products) - len(rejects),
        "rejected_rows": len(rejects), "rejected_skus": len(errors.keys() - {None}),
        "incomplete_products": len(incomplete), "incomplete_rows": sum(len(rows_by_sku[k]) for k in incomplete),
    }


def export_history(path, destination) -> int:
    """Opt-in raw JSONL archive for authorized offline analysis. Never used by load_csv."""
    with open(path, encoding="utf-8-sig", newline="") as src:
        reader = csv.reader(src, strict=True)
        names = _header(reader)
        count = 0
        with open(destination, "x", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            try:
                for count, row in enumerate(reader, 1):
                    record = dict(zip(names, row, strict=True))
                    out.write(json.dumps(record, ensure_ascii=False) + "\n")
            except BaseException:
                out.close()
                os.unlink(destination)
                raise
    return count

"""Atomic deltas for stock and delivery projections supplied by a trusted integration."""
from __future__ import annotations

from .db import transaction
from .policy import local_time


def update_live(conn, *, stock=(), routes=(), now=None):
    """Apply absolute snapshots for the supplied keys only, in one write.

    Use explicit zero quantities to remove available stock. A missing route
    ages out unless the service removes it explicitly. The source's integer
    timestamp, never the arrival time, controls freshness. This adapter
    models source feeds, not merchant reservation or payment authority.
    """
    changed = 0
    with transaction(conn, write=True):
        clock = int(local_time(now).timestamp())
        for table, records in (("stock", stock), ("routes", routes)):
            is_stock = table == "stock"
            keys = ("product_id", "node") if is_stock else ("node", "city")
            fields = keys + (("qty",) if is_stock else ("days", "fee_paise")) + ("asof",)
            for record in records:
                if not isinstance(record, dict) or set(record) != set(fields):
                    raise ValueError(f"Expected {table} fields {fields}.")
                if any(not isinstance(record[k], str) or not record[k].strip() for k in keys):
                    raise ValueError(f"Invalid {table} identifier.")
                if not is_stock and record["city"] != record["city"].strip().lower():
                    raise ValueError("Use the normalized destination city.")
                if any(type(record[k]) is not int or record[k] < 0 for k in fields[2:]):
                    raise ValueError(f"Invalid {table} measurement.")
                if record["asof"] > clock:
                    raise ValueError("Future-dated feed event.")
                current = conn.execute(f"SELECT * FROM {table} WHERE {keys[0]}=? AND {keys[1]}=?",
                                       tuple(record[k] for k in keys)).fetchone()
                if current and current["asof"] >= record["asof"]:
                    if current["asof"] == record["asof"] and dict(current) != record:
                        raise ValueError("Conflicting update at identical source timestamp.")
                    continue
                # All identifiers are fixed above, and customer values are bound parameters.
                names = ",".join(fields)
                params = ",".join(":" + k for k in fields)
                changes = ",".join(f"{k}=excluded.{k}" for k in fields[2:])
                conn.execute(f"INSERT INTO {table} ({names}) VALUES ({params}) "
                             f"ON CONFLICT({','.join(keys)}) DO UPDATE SET {changes}", record)
                changed += 1
    return changed

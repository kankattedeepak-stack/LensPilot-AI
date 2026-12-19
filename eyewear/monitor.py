"""Event-triggered sentinel. Exercise the deployed code on an isolated synthetic inventory."""
from __future__ import annotations

from collections import Counter
from contextlib import closing

from .db import connect
from .engine import reserve, shop
from .simulate import DEMO_TIME, PROFILE, QUERY, seed_catalog, seed_live

CATEGORIES = ("fit", "pricing", "stock", "delivery", "understanding", "other")


def probe(category):
    """A small fixed regression for each category. No shopper input reaches the replay."""
    if category not in CATEGORIES:
        raise ValueError("Invalid probe")
    with closing(connect()) as db:
        seed_catalog(db, n=1)
        seed_live(db, DEMO_TIME)
        db.execute("UPDATE stock SET qty=(node='WH-01')")
        def run(text):
            return shop(db, text, PROFILE, now=DEMO_TIME)

        baseline = run(QUERY)
        if (baseline.get("status") != "cart" or baseline["cart"]["pricing"]["total_paise"] != 165_000
                or baseline["cart"]["delivery_date"] != "2026-12-24"):
            return False
        if category == "fit":
            db.execute("UPDATE products SET width_mm=144, size='extra wide'")
            return run(QUERY)["status"] == "no_match"
        if category == "pricing":
            return (run(QUERY.replace("2,000", "1,650"))["status"] == "no_match"
                    and run(QUERY.replace("under Rs 2,000", "up to Rs 1,650"))["status"] == "cart")
        if category == "delivery":
            return run(QUERY.replace("Friday", "Wednesday"))["status"] == "no_match"
        if category == "understanding":
            return run(QUERY + " also narrow")["status"] == "clarify"
        if category == "stock":
            db.execute("UPDATE stock SET qty=0")
            return reserve(db, QUERY, PROFILE, baseline, "test", now=DEMO_TIME)["status"] == "rejected"
        return (reserve(db, QUERY, PROFILE, baseline, "first", now=DEMO_TIME)["status"] == "held"
                and run(QUERY)["status"] == "no_match")


class Sentinel:
    """Synchronous local worker. Keep failed probes latched until a clean server restart."""
    def __init__(self, stamp):
        self.failures = set()
        self.runs = Counter()
        self.last = stamp
        self.scan(stamp)

    def check(self, category):
        self.runs[category] += 1
        try:
            passed = probe(category)
        except Exception:
            passed = False
        if not passed:
            self.failures.add(category)
        return passed

    def scan(self, stamp):
        self.last = stamp
        for category in CATEGORIES:
            self.check(category)

    def state(self):
        return {"runs": sum(self.runs.values()), "failures": sorted(self.failures),
                "holds_enabled": not self.failures}

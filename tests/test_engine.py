"""Integration, tampering, reservation, privacy and regression checks."""
from __future__ import annotations

import copy
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from eyewear.customer import history_draft
from eyewear.db import connect
from eyewear.engine import reserve, shop
from eyewear.ingest import load_csv
from eyewear.feeds import update_live
from eyewear.policy import band
from eyewear.response import suggest_rephrase
from eyewear.simulate import DEMO_TIME as NOW, PROFILE, QUERY, seed_catalog, seed_live

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def one_unit(conn):
    seed_catalog(conn, n=1)
    seed_live(conn, NOW)
    conn.execute("UPDATE stock SET qty=(node='WH-01')")


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        one_unit(self.db)

    def quote(self, query=QUERY, profile=PROFILE, when=NOW):
        return shop(self.db, query, profile, now=when)

    def test_bundled_catalog_demo(self):
        with closing(connect()) as conn:
            stats = load_csv(conn, EXAMPLES / "demo_catalog.csv")
            self.assertEqual((stats["products"], stats["incomplete_products"]), (10000, 0))
            rows = conn.execute("""SELECT size,width_mm FROM products WHERE width_mm IS NOT NULL
                                AND lens_mm IS NOT NULL AND bridge_mm IS NOT NULL
                                AND temple_mm IS NOT NULL AND colour IS NOT NULL AND size IS NOT NULL""")
            self.assertEqual(sum(band(r[1]) == r[0] for r in rows), 10000)
            self.assertEqual(shop(conn, QUERY, PROFILE, now=NOW)["status"], "no_match")
            seed_live(conn, NOW)
            cart = shop(conn, QUERY, PROFILE, now=NOW)["cart"]
            self.assertEqual(cart["product_id"], "DEMO00000")
            self.assertEqual(cart["pricing"]["total_paise"], 165_000)
            self.assertEqual(cart["delivery_date"], "2026-12-24")
            self.assertNotIn("pd_mm", json.dumps(cart))

    def test_profile_restrictions(self):
        self.assertEqual(self.quote(profile={})["status"], "clarify")
        draft = history_draft(EXAMPLES / "odin_sample.csv", "C001", NOW.date())
        draft["width_mm"] = 139
        self.assertEqual(self.quote(profile=draft)["status"], "clarify")
        for bad in [{"member": "True"}, {"width_mm": float("nan")}, {"prism": 2},
                    {"rx": dict(PROFILE["rx"], add=1)}, {"fit_ranges": {"bridge_mm": [23, 15]}}]:
            with self.subTest(bad=bad):
                self.assertEqual(self.quote(profile={**PROFILE, **bad})["status"], "clarify")
        wide = self.quote(profile=dict(PROFILE, fit_ranges={"width_mm": [138, 140], "bridge_mm": [16, 18]}))
        self.assertEqual(wide["status"], "cart")
        narrow = self.quote(profile=dict(PROFILE, fit_ranges={"bridge_mm": [13, 15]}))
        self.assertEqual(narrow["status"], "no_match")
        self.assertEqual(self.quote(QUERY + " Frame width 140 mm.")["status"], "no_match")

    def test_missing_and_inconsistent_facts(self):
        for statement in [
            "UPDATE products SET bridge_mm=NULL", "UPDATE products SET colour=NULL",
            "UPDATE products SET width_mm=142", "UPDATE capabilities SET single_vision=0",
            "UPDATE routes SET fee_paise=40000", "UPDATE stock SET qty=0",
            "UPDATE capabilities SET max_pd_delta=5", "UPDATE stock SET node='unrouted' WHERE qty>0",
        ]:
            with self.subTest(statement=statement):
                self.db.execute("SAVEPOINT mutation")
                self.db.execute(statement)
                self.assertEqual(self.quote()["status"], "no_match")
                self.db.execute("ROLLBACK TO mutation")
                self.db.execute("RELEASE mutation")

    def test_discount_crosses_sticker_price_order(self):
        self.db.execute("UPDATE products SET price_paise=149999")
        self.db.execute("""INSERT INTO products SELECT 'BETTER',name,brand,shape,rim,material,colour,size,
                       width_mm,bridge_mm,lens_mm,temple_mm,150000,market_paise,image_url,side_image_url,
                       classification FROM products""")
        self.db.execute("INSERT INTO stock SELECT 'BETTER',node,qty,asof FROM stock")
        self.db.execute("INSERT INTO capabilities VALUES ('BETTER',1,1,1,6,2,10)")
        answer = self.quote("Black frames in Pune up to Rs 1,700")
        self.assertEqual(answer["cart"]["product_id"], "BETTER")
        self.assertEqual(answer["cart"]["pricing"]["total_paise"], 170000)

    def test_stale_and_cutoff(self):
        self.assertEqual(self.quote(when=NOW + timedelta(seconds=301))["status"], "no_match")
        self.assertEqual(self.quote(when=NOW - timedelta(seconds=1))["status"], "no_match")
        self.assertEqual(self.quote(when=NOW + timedelta(seconds=300))["status"], "cart")
        when = NOW.replace(hour=13, minute=59, second=58)
        for table in ("routes", "stock"):
            self.db.execute(f"UPDATE {table} SET asof=?", (int(when.timestamp()),))
        q = self.quote(when=when)
        self.assertTrue(q["expires_at"].endswith("14:00:00+05:30"))
        self.assertEqual(reserve(self.db, QUERY, PROFILE, q, "x", now=when+timedelta(seconds=2))["status"],
                         "rejected")

    def test_live_deltas_are_atomic_monotonic_and_affect_reservations(self):
        q = self.quote()
        later = NOW + timedelta(seconds=3)
        sold = dict(node="WH-01", product_id="DEMO00000", qty=0, asof=int(later.timestamp()))
        route = dict(node="WH-01", city="pune", days=2, fee_paise=0, asof=int(later.timestamp()))
        with self.assertRaises(ValueError):
            update_live(self.db, stock=[sold], routes=[dict(route, days=-1)], now=later)
        self.assertEqual(self.quote(when=later)["status"], "cart")
        self.assertEqual(update_live(self.db, stock=[sold], routes=[route], now=later), 2)
        self.assertEqual(update_live(self.db, stock=[sold], routes=[route], now=later), 0)
        self.assertEqual(update_live(self.db, stock=[dict(sold, qty=1, asof=int(NOW.timestamp()))],
                                    now=later), 0)
        with self.assertRaises(ValueError):
            update_live(self.db, stock=[dict(sold, qty=2)], now=later)
        self.assertEqual(self.quote(when=later)["status"], "no_match")
        self.assertEqual(reserve(self.db, QUERY, PROFILE, q, "k", now=later)["status"], "rejected")

    def test_tampering_or_changed_offer_blocks_hold(self):
        q = self.quote()
        altered = copy.deepcopy(q)
        altered["cart"]["pricing"]["total_paise"] = 1
        self.assertEqual(reserve(self.db, QUERY, PROFILE, altered, "x", now=NOW)["status"], "rejected")
        self.db.execute("UPDATE products SET price_paise=price_paise+1")
        self.assertEqual(reserve(self.db, QUERY, PROFILE, q, "y", now=NOW)["status"], "rejected")
        self.assertEqual(self.db.execute("SELECT count(*) FROM holds").fetchone()[0], 0)

    def test_intent_and_profile_are_bound_even_for_idempotent_retries(self):
        q = self.quote()
        alternate = copy.deepcopy(PROFILE)
        alternate["rx"]["right"]["sph"] = -0.25
        self.assertEqual(reserve(self.db, QUERY, alternate, q, "k", now=NOW)["status"], "rejected")
        self.assertEqual(reserve(self.db, QUERY, PROFILE, q, "k", now=NOW)["status"], "held")
        self.assertEqual(reserve(self.db, "Blue frames", PROFILE, q, "k", now=NOW)["status"], "rejected")
        self.assertEqual(reserve(self.db, QUERY, alternate, q, "k", now=NOW)["status"], "rejected")

    def test_exact_date_and_category(self):
        self.assertEqual(self.quote("Black frames in Pune by Friday")["status"], "cart")
        self.assertEqual(self.quote("Black frames in Pune on Friday")["status"], "no_match")
        self.assertEqual(self.quote("Black frames in Pune in 4 days")["status"], "cart")
        self.assertEqual(self.quote("Black frames in Pune in 5 days")["status"], "no_match")
        self.assertEqual(self.quote("Black frames in Pune within 5 days")["status"], "cart")
        self.db.execute("UPDATE products SET width_mm=144, size='extra wide'")
        extra = dict(PROFILE, width_mm=144)
        self.assertEqual(self.quote("Black frames size wide in Pune", extra)["status"], "clarify")

    def test_scope_ambiguities(self):
        for text in ("Glasses with lens colour blue", "glasses with lenses in blue",
                     "glasses with lens material acetate", "I want acetate lenses",
                     "I need a pair of black frames and a pair of black frames"):
            with self.subTest(text=text):
                self.assertEqual(self.quote(text + " in Pune")["status"], "clarify")

    def test_retry_and_expiry(self):
        q = self.quote()
        first = reserve(self.db, QUERY, PROFILE, q, "x", now=NOW)
        self.assertEqual(first["status"], "held")
        self.assertEqual(self.quote()["status"], "no_match")
        self.assertEqual(first, reserve(self.db, QUERY, PROFILE, q, "x", now=NOW))
        self.assertEqual(reserve(self.db, QUERY, PROFILE, q, "y", now=NOW)["status"], "rejected")
        later = NOW + timedelta(seconds=120)
        self.assertEqual(self.quote(when=later)["status"], "cart")
        self.assertEqual(reserve(self.db, QUERY, PROFILE, q, "x", now=later)["status"], "rejected")

    def test_two_buyers_one_unit(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "race.sqlite"
            with closing(connect(db_path)) as db:
                one_unit(db)
                common_quote = shop(db, QUERY, PROFILE, now=NOW)
            barrier = threading.Barrier(2)

            def compete(key):
                with closing(connect(db_path)) as db:
                    barrier.wait(timeout=5)
                    return reserve(db, QUERY, PROFILE, common_quote, key, now=NOW)["status"]

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sorted(pool.map(compete, ("buyer1", "buyer2"))), ["held", "rejected"])

    def test_optional_model_is_never_authoritative(self):
        text = "I fancy black frames under Rs 2000 delivered to Pune"
        self.assertEqual(self.quote(text)["status"], "clarify")
        def backend(message):
            self.assertNotIn("profile", message)
            return json.dumps({"request": "black frames under Rs 2000 in Pune"})
        result = suggest_rephrase(text, NOW.date(), backend)
        self.assertEqual(result["status"], "clarify")
        self.assertTrue(result["requires_confirmation"])
        self.assertIsNone(suggest_rephrase(text, NOW.date(), lambda m: '{"request":"Black frames"}'))
        self.assertIsNone(suggest_rephrase(text, NOW.date(), lambda m: 'not JSON'))
        self.assertIsNone(suggest_rephrase(QUERY, NOW.date(), lambda m: self.fail("unnecessary model")))


if __name__ == "__main__":
    unittest.main()

"""Executable two-pair cases with an independent small-catalog oracle."""
from copy import deepcopy
from datetime import timedelta
from itertools import product
from random import Random
import sqlite3
import unittest
from unittest.mock import patch

from eyewear.bundles import quote_bundle, reserve_bundle
from eyewear.db import connect
from eyewear.simulate import DEMO_TIME as NOW, PROFILE, seed_catalog, seed_live


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        seed_catalog(self.db, 1)
        self.db.execute("DELETE FROM products")
        self.rows = [("A", "black", 100000), ("B", "blue", 110000),
                     ("C", "black", 160000), ("D", "blue", 170000)]
        self.db.executemany("""INSERT INTO products VALUES
            (?, 'Sample', 'air', 'rectangle', 'full rim', 'metal', ?, 'wide',
             139, 16, 55, 146, ?, 250000, NULL, NULL, 'eyeframe')""", self.rows)
        seed_live(self.db, NOW)
        self.db.execute("UPDATE stock SET qty = (node='WH-01')")
        self.profile = dict(PROFILE, member=True, city="Pune")
        self.promo = {"C", "D"}

    def quote(self, budget=230000, first="black", second="blue", *, skus=None, profile=None):
        return quote_bundle(self.db, first, second, self.profile if profile is None else profile,
                            budget, now=NOW, bogo_skus=self.promo if skus is None else skus)

    def hold(self, quote, key="t", when=NOW):
        return reserve_bundle(self.db, "black", "blue", self.profile, 230000, quote,
                              key, now=when, bogo_skus=self.promo)

    def hold_count(self):
        return self.db.execute("SELECT count(*) FROM holds").fetchone()[0]

    def test_only_eligible_pair_fits_after_discount(self):
        q = self.quote()
        self.assertEqual([x["product_id"] for x in q["items"]], ["C", "D"])
        self.assertEqual(q["pricing"], {"subtotal_paise": 390000, "discount_paise": 160000,
                                        "offer": "bogo", "total_paise": 230000})
        self.assertTrue(all(not x["pricing"]["discount_paise"] for x in q["items"]))
        self.assertEqual(self.quote(229999), {"status": "no_match", "reason": "budget"})
        self.assertEqual(self.quote(skus={"D"})["status"], "no_match")
        plain = self.quote(270000, skus=())
        self.assertEqual([x["product_id"] for x in plain["items"]], ["A", "B"])
        self.assertEqual(plain["pricing"]["total_paise"], 270000)
        self.assertIsNone(plain["pricing"]["offer"])
        self.assertEqual(self.hold_count(), 0)

    def test_waiver_does_not_remove_coatings_or_shipping(self):
        stamp = int(NOW.timestamp())
        self.db.executemany("INSERT INTO stock VALUES (?, 'STORE-PUNE', 1, ?)",
                            [(sku, stamp) for sku in ("C", "D")])
        args = ("blue within 2 days", "black blue-cut within 3 days")
        result = self.quote(279800, *args)
        self.assertEqual([x["node"] for x in result["items"]], ["STORE-PUNE"] * 2)
        self.assertEqual(result["pricing"]["total_paise"], 170000 + 60000 + 40000 + 9800)
        self.assertEqual(self.quote(279799, *args)["status"], "no_match")
        self.assertEqual(self.quote(999999, args[0], "black blue-cut within 2 days")["reason"],
                         "availability")

    def test_one_sku_cannot_fill_both_slots(self):
        self.db.execute("UPDATE stock SET qty=8 WHERE product_id='C'")
        self.db.execute("UPDATE stock SET qty=0 WHERE product_id='A'")
        self.assertEqual(self.quote(999999, "black", "black"),
                         {"status": "no_match", "reason": "distinct_skus"})

    def test_invalid_second_item_blocks_entire_result(self):
        for change in ("UPDATE products SET bridge_mm=30 WHERE colour='blue'",
                       "UPDATE stock SET qty=0 WHERE product_id IN ('B','D')",
                       "UPDATE capabilities SET max_power=1 WHERE product_id IN ('B','D')",
                       "UPDATE products SET width_mm=135 WHERE colour='blue'"):
            with self.subTest(change=change):
                self.db.execute("SAVEPOINT test")
                self.db.execute(change)
                self.assertEqual(self.quote(999999), {"status": "no_match", "reason": "availability"})
                self.db.execute("ROLLBACK TO test")
                self.db.execute("RELEASE test")

    def test_one_wearer_one_city_one_cap(self):
        for text in ("black under 1000", "black in Mumbai", "two black pairs",
                     "black use my Gold membership", "black zero power", "black no offers"):
            with self.subTest(text=text):
                self.assertEqual(self.quote(first=text)["status"], "clarify")
        for cap in (0, -1, True, 230000.0, "230000"):
            self.assertEqual(self.quote(cap)["status"], "clarify")
        self.assertEqual(self.quote(profile=PROFILE)["status"], "clarify")
        with self.assertRaises(ValueError):
            self.quote(skus="CD")

    def test_independent_recheck_rejects_bad_pricing_or_missing_check(self):
        with patch("eyewear.bundles.review", return_value={"pricing": True}):
            self.assertEqual(self.quote()["reason"], "review_failed")
        with patch("eyewear.bundles._pricing", return_value={
                "total_paise": 1, "discount_paise": 389999, "subtotal_paise": 390000, "offer": "bogo"}):
            self.assertEqual(self.quote()["reason"], "review_failed")

    def test_hold_retry_contention_and_expiry(self):
        q = self.quote()
        first = self.hold(q)
        self.assertEqual(first["status"], "held")
        self.assertEqual(self.hold(q), first)
        self.assertEqual(self.hold_count(), 2)
        self.assertEqual(self.hold(q, "another")["status"], "rejected")
        self.assertEqual(self.hold(q, when=NOW + timedelta(seconds=120))["status"], "rejected")

    def test_no_partial_hold_on_stock_or_offer_change_or_tampering(self):
        q = self.quote()
        tampered = deepcopy(q)
        tampered["pricing"]["total_paise"] = 1
        self.assertEqual(self.hold(tampered)["status"], "rejected")
        self.promo.remove("D")
        self.assertEqual(self.hold(q)["status"], "rejected")
        self.promo.add("D")
        self.db.execute("UPDATE stock SET qty=0 WHERE product_id='D'")
        self.assertEqual(self.hold(q)["status"], "rejected")
        self.assertEqual(self.hold_count(), 0)

    def test_failure_at_second_insert_rolls_back_first(self):
        quote = self.quote()
        self.db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON holds WHEN NEW.product_id='D'
                           BEGIN SELECT RAISE(ABORT,'Simulated second hold failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.hold(quote)
        self.assertEqual(self.hold_count(), 0)

    def test_optimizer_matches_exhaustive_price_oracle(self):
        # Vary price, tied frame costs, route fees, overlapping candidate sets,
        # promo lists and stock. Compute the answer without using engine math.
        rng = Random(417)
        for case in range(100):
            eligible = {sku for sku, _, _ in self.rows if rng.random() < 0.65}
            left, right = rng.choices(("black", "blue", "rectangle"), k=2)
            facts = {}
            for sku, colour, _ in self.rows:
                frame = rng.randrange(8, 18) * 10000
                self.db.execute("UPDATE products SET price_paise=? WHERE product_id=?", (frame, sku))
                self.db.execute("DELETE FROM stock WHERE product_id=?", (sku,))
                node = rng.choice(("STORE-PUNE", "WH-01", None))
                if node:
                    self.db.execute("INSERT INTO stock VALUES (?, ?, 1, ?)", (sku, node, int(NOW.timestamp())))
                    facts[sku] = (colour, frame, 4900 if node == "STORE-PUNE" else 0)
            costs = []
            for a, b in product(facts, repeat=2):
                if a == b or left not in (facts[a][0], "rectangle") or right not in (facts[b][0], "rectangle"):
                    continue
                x, y = facts[a][1], facts[b][1]
                frames = max(x, y) if a in eligible and b in eligible else x + y
                costs.append(frames + 60000 + facts[a][2] + facts[b][2])
            q = self.quote(999999, left, right, skus=eligible)
            with self.subTest(case=case):
                if costs:
                    self.assertEqual(q["pricing"]["total_paise"], min(costs))
                    self.assertEqual(self.quote(min(costs)-1, left, right, skus=eligible)["reason"], "budget")
                else:
                    self.assertEqual(q["status"], "no_match")


if __name__ == "__main__":
    unittest.main()

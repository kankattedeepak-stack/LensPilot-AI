"""Boundary and requote tests for the synthetic lab's SKU-specific mount limits."""
import unittest

from eyewear.db import connect
from eyewear.engine import build_query, reserve, shop
from eyewear.intent import parse
from eyewear.policy import resolve, verify
from eyewear.reviewer import review
from eyewear.simulate import DEMO_TIME as NOW, PROFILE, QUERY, seed_catalog, seed_live


def profile(sph, cyl, side="right"):
    eye = {"sph": sph, "cyl": cyl, "axis": 90}
    return dict(PROFILE, rx={**PROFILE["rx"], side: eye, "astigmatism": True})


class LabEdgeTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        # Same fit and delivery, with a cheaper rimless alternative.
        seed_catalog(self.db, 1)
        self.db.execute("""
            INSERT INTO products SELECT 'RIMLESS',name,brand,shape,'rimless',material,
                colour,size,width_mm,bridge_mm,lens_mm,temple_mm,80000,market_paise,
                image_url,side_image_url,classification FROM products
        """)
        seed_live(self.db, NOW)

    def request(self, customer):
        req, errors = resolve(parse(QUERY, NOW.date()), customer)
        self.assertFalse(errors)
        return req

    def test_cheaper_mount_must_fit_both_eyes(self):
        for side in ("left", "right"):
            for sph, cyl in ((-5, -1), (5, 1)):
                with self.subTest(side=side, sph=sph):
                    customer = profile(sph, cyl, side)
                    choice = shop(self.db, QUERY, customer, now=NOW)
                    self.assertEqual(choice["cart"]["rim"], "full rim")
                    pinned = shop(self.db, QUERY, customer, now=NOW, product_id="RIMLESS")
                    self.assertEqual((pinned["status"], pinned["reason"]), ("no_match", "lens"))
                    self.assertNotIn("cart", pinned)

    def test_both_verifiers_check_sphere_and_combined_power_at_boundary(self):
        proposal = shop(self.db, QUERY, profile(-3, -1), now=NOW)["cart"]
        self.assertEqual(proposal["product_id"], "RIMLESS")
        for sph, cyl, allowed in ((-3, -1, True), (-3, -1.25, False), (-4.25, 1, False),
                                  (4, -1, True), (3, 1.25, False), (4.25, -1, False)):
            with self.subTest(sph=sph, cyl=cyl):
                req = self.request(profile(sph, cyl))
                req["_selected_sku"] = "RIMLESS"
                row = self.db.execute(*build_query(req, NOW)).fetchone()
                candidate, reason = verify(row, req, NOW)
                self.assertEqual(reason, None if allowed else "lens")
                self.assertEqual(candidate, proposal if allowed else None)
                self.assertIs(review(self.db, req, proposal, NOW)["lens"], allowed)

    def test_reduced_or_withdrawn_capability_invalidates_quote_before_hold(self):
        customer = profile(-5, -1)
        quote = shop(self.db, QUERY, customer, now=NOW)
        self.assertEqual(quote["cart"]["rim"], "full rim")
        for sql in ("UPDATE capabilities SET max_power=4", "DELETE FROM capabilities"):
            with self.subTest(sql=sql):
                self.db.execute(sql + " WHERE product_id='DEMO00000'")
                self.assertFalse(review(self.db, self.request(customer), quote["cart"], NOW)["lens"])
                self.assertEqual(shop(self.db, QUERY, customer, now=NOW)["status"], "no_match")
                result = reserve(self.db, QUERY, customer, quote, "test-buyer", now=NOW)
                self.assertEqual(result["status"], "rejected")
                self.assertEqual(self.db.execute("SELECT count(*) FROM holds").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()

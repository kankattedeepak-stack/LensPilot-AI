"""Independent expectations for five-way comparisons and pinned quote parity."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from eyewear.db import connect
from eyewear.engine import shop
from eyewear.ingest import load_csv
from eyewear.reviewer import review
from eyewear.shortlist import shortlist
from eyewear.simulate import DEMO_TIME, PROFILE, seed_live

CATALOG = Path(__file__).with_name("demo_chat.csv")
SUN = "Sunglasses up to Rs 2000 within 5 days"
PERSON = {"width_mm": 136, "face_shape": "oval", "lens_kind": "plano", "city": "pune"}
SILVER = "FIC-02"
BLACK = "FIC-01"


class ShortlistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = connect()
        cls.addClassCleanup(cls.db.close)
        load_csv(cls.db, CATALOG)
        seed_live(cls.db, DEMO_TIME)

    def setUp(self):
        self.db.execute("SAVEPOINT one_case")
        self.addCleanup(self.db.execute, "RELEASE one_case")
        self.addCleanup(self.db.execute, "ROLLBACK TO one_case")

    def search(self, text=SUN, profile=PERSON, **options):
        return shortlist(self.db, text, profile, now=DEMO_TIME, **options)

    def test_five_distinct_frames_and_all_verified_pinned_prices(self):
        initial = self.db.total_changes
        shopper = deepcopy(PERSON)
        result = self.search(profile=shopper)
        self.assertEqual(result["status"], "matches")
        self.assertEqual(result["count"], 6)
        cards = result["matches"]
        self.assertEqual(len(cards), 5)
        self.assertEqual(len({i["cart"]["product_id"] for i in cards}), 5)
        self.assertEqual(cards[0]["cart"]["product_id"], SILVER)
        self.assertEqual(cards[0]["points"], dict(fit=50, price=23, delivery=8))
        self.assertEqual([i["score"] for i in cards], [81, 76, 76, 71, 55])
        self.assertIn("Exact width match", cards[0]["why"])
        self.assertIn("₹500", cards[0]["why"])
        self.assertIn("2 days to spare", cards[0]["why"])
        for card in cards:
            cart = card["cart"]
            self.assertEqual(cart["classification"], "sunglasses")
            self.assertEqual(cart["city"], "pune")
            self.assertLessEqual(cart["eta_days"], 5)
            self.assertLessEqual(cart["pricing"]["total_paise"], 200000)
            self.assertEqual(card["score"], sum(card["points"].values()))
            self.assertEqual(set(card), {"cart", "score", "points", "why"})
            pinned = shop(self.db, SUN, shopper, product_id=cart["product_id"], now=DEMO_TIME)
            self.assertEqual(cart, pinned["cart"])
        self.assertEqual(result, self.search())
        self.assertEqual(shopper, PERSON)
        self.assertEqual(self.db.total_changes, initial)

    def test_duplicate_routes_never_fill_spare_slots(self):
        result = self.search(limit=20)
        cards = [i["cart"] for i in result["matches"]]
        self.assertEqual(len(cards), 6)
        self.assertEqual([c["node"] for c in cards if c["product_id"] == BLACK], ["WH-01"])
        urgent = self.search("Sunglasses up to Rs 2000 within 1 day")
        self.assertEqual(urgent["count"], 1)
        best = urgent["matches"][0]
        self.assertEqual(best["cart"]["product_id"], BLACK)
        self.assertEqual(best["cart"]["node"], "STORE-PUNE")
        self.assertEqual(best["cart"]["pricing"]["total_paise"], 54900)
        self.assertEqual(best["points"]["delivery"], 0)
        self.assertEqual(self.search("Sunglasses under Rs 549 within 1 day")["status"], "no_match")

    def test_no_padding_when_too_few_or_unavailable(self):
        wide = self.search(profile=dict(PERSON, width_mm=139))
        self.assertEqual(len(wide["matches"]), 2)
        self.assertEqual(wide["count"], 2)
        self.assertTrue(all(i["cart"]["fit"]["size"] == "wide" for i in wide["matches"]))
        self.db.execute("UPDATE stock SET qty=0")
        none = self.search()
        self.assertEqual(none["status"], "no_match")
        self.assertEqual(none["reason"], "availability")
        self.assertNotIn("matches", none)

    def test_keep_measured_limits_and_prescription(self):
        no_power = self.search(profile=dict(PROFILE, city="pune"))
        self.assertEqual((no_power["status"], no_power["reason"]), ("no_match", "lens"))
        self.assertEqual(self.search(profile=dict(PERSON, width_mm=None))["status"], "clarify")
        self.assertEqual(self.search("Sunglasses wide face")["status"], "clarify")
        self.assertEqual(self.search("Sunglasses blue-cut")["reason"], "lens")
        self.assertEqual(self.search("Sunglasses under 500")["reason"], "budget")
        self.assertEqual(self.search("Sunglasses up to 500")["count"], 3)

    def test_eyeglasses_support_coating_and_member_eligibility(self):
        text = "Eyeglasses blue-cut in Pune up to Rs 2000 within 7 days"
        profile = dict(PROFILE, member=True)
        result = self.search(text, profile)
        self.assertEqual(len(result["matches"]), 5)
        for card in result["matches"]:
            c = card["cart"]
            self.assertTrue(c["blue_cut"])
            self.assertTrue(c["rx_checked"])
            self.assertEqual(c["pricing"]["offer"], "member10")
            self.assertLessEqual(c["pricing"]["total_paise"], 200000)
            self.assertEqual(c, shop(self.db, text, profile, now=DEMO_TIME, product_id=c["product_id"])["cart"])

    def test_exact_date_same_day_and_uncapped_reference(self):
        plain = self.search("Sunglasses")
        self.assertEqual(plain["matches"][0]["points"], {"fit":50, "price":27, "delivery":11})
        exact = self.search("Sunglasses in 3 days")
        self.assertTrue(all(i["points"]["delivery"] == 20 for i in exact["matches"]))
        self.db.execute("UPDATE routes SET days=0")
        today = self.search("Sunglasses by today")
        self.assertTrue(all(i["points"]["delivery"] == 20 for i in today["matches"]))

    def test_review_every_distinct_frame_and_backfill_failed_candidate(self):
        def incomplete(conn, req, cart, now):
            checks = review(conn, req, cart, now)
            if cart["product_id"] == SILVER:
                checks.pop("budget")
            return checks
        with patch("eyewear.shortlist.review", side_effect=incomplete) as reviewer:
            result = self.search()
        self.assertEqual(reviewer.call_count, 6)
        self.assertEqual(result["count"], 5)
        self.assertEqual(len(result["matches"]), 5)
        self.assertNotIn(SILVER, [i["cart"]["product_id"] for i in result["matches"]])
        with patch("eyewear.shortlist.review", return_value={"stock": True}):
            blocked = self.search()
        self.assertEqual(blocked["reason"], "review_failed")
        self.assertNotIn("matches", blocked)

    def test_recheck_before_choice_when_stock_changes(self):
        first = self.search()["matches"][0]["cart"]
        self.db.execute("UPDATE stock SET qty=0 WHERE product_id=?", (first["product_id"],))
        pinned = shop(self.db, SUN, PERSON, now=DEMO_TIME, product_id=first["product_id"])
        self.assertEqual(pinned["status"], "no_match")
        self.assertNotIn(first["product_id"], [i["cart"]["product_id"] for i in self.search()["matches"]])

    def test_limit_changes_display_count_only(self):
        result = self.search(limit=1)
        self.assertEqual(result["count"], 6)
        self.assertEqual([i["cart"]["product_id"] for i in result["matches"]], [SILVER])
        for invalid in (False, 0, -2, 2.5):
            with self.assertRaises(ValueError):
                self.search(limit=invalid)


if __name__ == "__main__":
    unittest.main()

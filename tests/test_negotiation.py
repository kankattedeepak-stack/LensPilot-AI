"""Read-only proposal boundaries against synthetic products and small fixtures."""
import unittest
from copy import deepcopy
from datetime import timedelta
from random import Random
from unittest.mock import patch

from eyewear.db import connect
from eyewear.engine import build_query, shop, reserve
from eyewear.intent import parse
from eyewear.negotiation import propose
from eyewear.policy import resolve, verify
from eyewear.simulate import DEMO_TIME as NOW, PROFILE, QUERY, seed_catalog, seed_live
from tests.http_fixture import fixture_store

BANGALORE = "Gunmetal aviator glasses to Bangalore within 2 days, up to ₹800"
AVIATOR = "TEST-04"
PUNE = QUERY.replace("2,000", "1,000")


class NegotiationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store = fixture_store(clock=lambda: 0)
        cls.addClassCleanup(store.close)
        cls.db = store.db

    def options(self, text, profile=PROFILE, when=NOW, sku=None):
        original = deepcopy(profile)
        writes = self.db.total_changes
        options = propose(self.db, text, profile, when, sku)
        self.assertEqual(self.db.total_changes, writes)
        self.assertEqual(original, profile)
        for item in options:
            self.assertEqual(set(item), {"kind", "text", "cart", "before", "after"})
            self.assertLess(item["before"], item["after"])
            if sku is not None:
                self.assertEqual(item["cart"]["product_id"], sku)
            req1, req2 = [parse(t, when.date()) for t in (text, item["text"])]
            fields = {"budget_paise"} if item["kind"] == "budget" else {"deadline", "max_eta_days"}
            self.assertEqual({k for k in req1.keys() | req2.keys() if req1.get(k) != req2.get(k)}, fields)
            checked = shop(self.db, item["text"], profile, now=when, product_id=item["cart"]["product_id"])
            self.assertEqual(checked["cart"], item["cart"])
        return options

    def test_cheapest_or_fastest_same_frame(self):
        for text in (BANGALORE, BANGALORE.replace("Gunmetal aviator ", ""),
                     BANGALORE.replace("up to ₹800", "₹800 cap").replace("within 2 days", "by Mon")):
            with self.subTest(text=text):
                cost, time = self.options(text)
                self.assertEqual([opt["cart"]["product_id"] for opt in (cost, time)], [AVIATOR] * 2)
                self.assertEqual((cost["kind"], cost["before"], cost["after"]), ("budget", 80000, 84900))
                self.assertEqual((time["kind"], time["before"], time["after"]),
                                 ("deadline", "2026-12-21", "2026-12-24"))
                self.assertEqual(cost["cart"]["node"], "STORE-BENGALURU")
                self.assertEqual(time["cart"]["node"], "WH-01")
                self.assertEqual(time["cart"]["pricing"]["total_paise"], 80000)
                self.assertEqual(cost["cart"]["eta_days"], 2)
        self.assertEqual(shop(self.db, BANGALORE.replace("800", "848.99"), PROFILE, now=NOW)["status"], "no_match")
        self.assertEqual(shop(self.db, BANGALORE.replace("2 days", "4 days"), PROFILE, now=NOW)["status"], "no_match")

    def test_strict_operator_and_paisa_boundary(self):
        for term, expected in (("under ₹849", 84899), ("up to ₹848.20", 84820),
                               ("less than 0.8k", 79999), ("≤Rs. 800", 80000)):
            with self.subTest(term=term):
                offer = self.options(BANGALORE.replace("up to ₹800", term))[0]
                self.assertEqual(offer["before"], expected)
                self.assertEqual(offer["after"], 84900)
                self.assertIn("up to ₹849", offer["text"])

    def test_preserves_coating_dimensions_and_declined_offers(self):
        query = PUNE + " No offers. Frame width 139 mm. Bridge 16 mm."
        result, = self.options(query, dict(PROFILE, member=True))
        self.assertEqual(result["before"], 99999)
        self.assertEqual(result["after"], 126000)
        self.assertTrue(result["cart"]["blue_cut"])
        self.assertIsNone(result["cart"]["pricing"]["offer"])
        self.assertEqual(result["cart"]["fit"]["bridge_mm"], 16)
        member, = self.options(PUNE, dict(PROFILE, member=True))
        self.assertEqual(member["after"], 120400)

    def test_no_changes_to_exact_day_or_earliest_date(self):
        for constraint in ("on Monday", "in 2 days", "2026-12-21"):
            offer, = self.options(BANGALORE.replace("within 2 days", constraint))
            self.assertEqual(offer["kind"], "budget")
            self.assertIn(constraint, offer["text"])
        # Another day is available. Moving away from an exact day is outside this policy.
        self.assertEqual(self.options(BANGALORE.replace("within 2 days", "on Tuesday")), [])

    def test_no_deals_on_clarification_exact_match_or_two_changes(self):
        for text in (BANGALORE + " under ₹600", BANGALORE + " no such option", BANGALORE + " narrow face",
                     BANGALORE.replace("800", "849"), BANGALORE.replace("800", "799").replace("2 days", "1 day"),
                     BANGALORE + " OD SPH -2", QUERY, "Black frames to Pune"):
            with self.subTest(text=text):
                self.assertEqual(self.options(text), [])

    def test_pinned_sku_held_stock_staleness_and_fit(self):
        self.assertEqual(self.options(BANGALORE, sku="TEST-01"), [])
        self.assertEqual(self.options(BANGALORE, when=NOW + timedelta(seconds=301)), [])
        self.assertEqual(self.options(BANGALORE, dict(PROFILE, fit_ranges={"width_mm": [139, 140]}), sku=AVIATOR), [])
        self.assertEqual(self.options(BANGALORE, dict(PROFILE, rx=dict(PROFILE["rx"], pd_mm=45))), [])
        # Simulate a second session taking the last fast pair on an isolated copy.
        db = connect()
        self.addCleanup(db.close)
        self.db.backup(db)
        fast = BANGALORE.replace("800", "849")
        quote = shop(db, fast, PROFILE, now=NOW)
        self.assertEqual(reserve(db, fast, PROFILE, quote, "tester", now=NOW)["status"], "held")
        only, = propose(db, BANGALORE, PROFILE, NOW, AVIATOR)
        self.assertEqual(only["kind"], "deadline")
        self.assertEqual(only["cart"]["pricing"]["total_paise"], 80000)
        self.assertEqual(db.execute("SELECT count(*) FROM holds").fetchone()[0], 1)

    def test_earliest_date_when_only_deadline_fails(self):
        option, = self.options(BANGALORE.replace("within 2 days, up to ₹800", "by tomorrow"))
        self.assertEqual(option["kind"], "deadline")
        self.assertEqual(option["after"], "2026-12-21")

    def test_no_offer_when_second_verifier_disagrees(self):
        with patch("eyewear.engine.review", return_value={"stock": False}):
            self.assertEqual(self.options(BANGALORE), [])

    def test_pruning_matches_unbounded_enumeration(self):
        # Independent minimum calculation without any price/date SQL bounds,
        # sorting or early stops. Shared hard policy is verified separately.
        rng = Random(551)
        db = connect()
        self.addCleanup(db.close)
        seed_catalog(db, 3000)
        seed_live(db, NOW)
        for i in range(100):
            style = rng.choice(["glasses", "black frames", "aviators", "round specs", "frames with blue cut"])
            text = style + " in " + rng.choice(["Pune", "Mumbai", "Delhi", "Bangalore"])
            if i % 4 != 0:
                text += f" under ₹{rng.randrange(7, 18) * 100}"
            if i % 4 != 1:
                text += f" within {rng.randrange(1, 6)} days"
            profile = dict(PROFILE, member=bool(i % 2))
            options = propose(db, text, profile, NOW)
            req, errors = resolve(parse(text, NOW.date()), profile)
            self.assertFalse(errors)
            cap = req.pop("budget_paise", 10**10)
            deadline = req.pop("deadline", "9999-12-31")
            req.pop("max_eta_days", None)
            expected = {}
            for row in db.execute(*build_query(req, NOW)):
                cart, why = verify(row, req, NOW)
                if why:
                    continue
                cost, arrival = cart["pricing"]["total_paise"], cart["delivery_date"]
                if cost <= cap and arrival <= deadline:
                    expected = {}
                    break
                if cost <= cap:
                    expected["deadline"] = min(arrival, expected.get("deadline", arrival))
                if arrival <= deadline:
                    expected["budget"] = min(cost, expected.get("budget", cost))
            self.assertEqual({opt["kind"]: opt["after"] for opt in options}, expected, text)

    def test_minimum_all_in_cost_even_with_discount_and_paise(self):
        db = connect()
        self.addCleanup(db.close)
        seed_catalog(db, n=1)
        seed_live(db, NOW)
        db.execute("UPDATE stock SET qty=(node='WH-01')")
        db.execute("UPDATE products SET price_paise=149999")
        db.execute("""INSERT INTO products SELECT 'DEAL',name,brand,shape,rim,material,colour,size,
                      width_mm+1,bridge_mm,lens_mm,temple_mm,150001,market_paise,image_url,side_image_url,
                      classification FROM products""")
        db.execute("INSERT INTO stock SELECT 'DEAL',node,qty,asof FROM stock")
        db.execute("INSERT INTO capabilities VALUES ('DEAL',1,1,1,6,2,10)")
        option, = propose(db, "Black frames to Pune below ₹1500", PROFILE, NOW)
        self.assertEqual(option["cart"]["product_id"], "DEAL")
        self.assertEqual(option["after"], 170001)
        self.assertIn("up to ₹1700.01", option["text"])
        self.assertEqual(shop(db, option["text"], PROFILE, now=NOW, product_id="DEAL")["cart"], option["cart"])


if __name__ == "__main__":
    unittest.main()

"""Read-only alternatives and shopper consent, checked against the fictional demo_chat.csv stock."""
import unittest
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch

from eyewear.guide import canonical
from eyewear.store import Store
from eyewear.tradeoffs import alternatives


class TradeoffTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(catalog=Path(__file__).with_name("demo_chat.csv"), clock=lambda: 0)
        self.addCleanup(self.store.close)

    def say(self, text):
        return self.store.request(self.sid, "POST", "/api/assistant", {"text": text})[1]

    def search(self, style, budget="1500", when="4 days"):
        self.sid, self.initial = self.store.request(None, "GET", "/api/state")
        for text in ("Sunglasses", budget, when, "Bengaluru", "Zero power", "Use saved fit"):
            self.assertEqual(self.say(text)["status"], "ask", text)
        return self.say(style)

    def no_write(self):
        session = self.store.sessions[self.sid]
        self.assertEqual(self.initial["profile"], session.profile)
        self.assertFalse(session.quotes)
        self.assertIsNone(session.held_id)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM holds").fetchone()[0], 0)

    def test_colour_swaps_are_verified_and_change_only_colour(self):
        for label, expected in (("Silver", 1), ("Black", 1), ("Any colour", 2)):
            with self.subTest(label=label):
                miss = self.search("Blue")
                self.assertEqual(miss["status"], "no_match")
                self.assertCountEqual(miss["choices"], ["Silver", "Black", "Any colour"])
                self.assertIn("Blue", miss["summary_parts"])
                self.assertFalse(miss.get("matches"))
                self.no_write()
                old = dict(self.store.sessions[self.sid].guide.terms)
                r = self.say(label)
                if label == "Any colour":
                    old.pop("colour")
                else:
                    old["colour"] = label.lower()
                self.assertEqual(self.store.sessions[self.sid].guide.terms, old)
                self.assertEqual(r["count"], expected)
                for option in r["matches"]:
                    cart = option["cart"]
                    if label != "Any colour":
                        self.assertEqual(cart["colour"], label.lower())
                    self.assertEqual(cart["pricing"]["total_paise"], 140000)
                    self.assertEqual(cart["fit"]["measured_width_mm"], 139)
                    self.assertEqual(cart["city"], "bengaluru")
                    self.assertEqual(cart["delivery_date"], "2026-12-23")
                self.no_write()

    def test_material_suggestion_uses_the_catalog_value(self):
        miss = self.search("Metal")
        self.assertIn("Stainless steel", miss["choices"])
        self.assertIn("Stainless steel (2 matches)", miss["message"])
        self.assertIn("Metal", miss["summary_parts"])
        self.no_write()
        r = self.say("Stainless steel")
        self.assertEqual(r["count"], 2)
        self.assertTrue(all(m["cart"]["material"] == "stainless steel" for m in r["matches"]))
        self.no_write()

    def test_combined_edits_must_parse_and_produce_the_advertised_match(self):
        miss = self.search("Blue metal", "under 1200", "1 day")
        self.assertEqual(miss["status"], "no_match")
        self.assertIn("Up to ₹1,199.99", miss["summary_parts"])
        self.assertIn("By 20 Dec", miss["summary_parts"])
        self.assertTrue(2 <= len(miss["choices"]) <= 3)
        label = "Black stainless steel up to ₹1,400 within 4 days"
        self.assertIn(label, miss["choices"])
        self.assertIn(label + " (1 match)", miss["message"])
        self.no_write()
        changed = self.say(label)
        self.assertEqual(changed["count"], 1)
        c = changed["matches"][0]["cart"]
        self.assertEqual((c["colour"], c["material"]), ("black", "stainless steel"))
        self.assertEqual(c["pricing"]["total_paise"], 140000)
        self.assertEqual(c["eta_days"], 4)
        self.assertEqual(c["fit"]["measured_width_mm"], 139)
        self.assertEqual(c["lens_kind"], "plano")
        self.no_write()

    def test_exact_day_is_never_replaced_by_a_counteroffer(self):
        miss = self.search("Blue metal", "under 1200", "in exactly one day")
        self.assertEqual(miss["status"], "no_match")
        self.assertTrue(2 <= len(miss["choices"]) <= 3)
        self.assertNotIn("I checked these changes", miss["message"])
        self.assertIn("On 20 Dec", miss["summary_parts"])
        self.assertIn("Change style", miss["choices"])
        self.assertEqual(self.say("Change style")["status"], "ask")
        self.assertEqual(self.store.sessions[self.sid].guide.terms["delivery_from"], "2026-12-20")
        self.no_write()

    def test_a_previously_checked_alternative_gets_new_stock_checks(self):
        miss = self.search("Blue")
        self.assertIn("Silver", miss["choices"])
        self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id='FIC-13'")
        sold_out = self.say("Silver")
        self.assertEqual(sold_out["status"], "no_match")
        self.assertFalse(sold_out.get("matches"))
        self.no_write()

    def test_verifier_failure_offers_navigation_only(self):
        self.search("Blue")
        session = self.store.sessions[self.sid]
        original = deepcopy(session.guide)
        with patch("eyewear.tradeoffs.shortlist") as lookup:
            note, changes = alternatives(self.store.db, session.guide, session.profile,
                                         self.store.now(), canonical, "review_failed")
            lookup.assert_not_called()
        self.assertEqual(session.guide, original)
        self.assertIn("Refresh options", changes)
        self.assertNotIn("I checked these changes", note)
        self.no_write()

    def test_shopper_with_one_black_match_keeps_it_and_can_choose_a_change(self):
        self.search("Black")
        self.say("Why #1?")
        page = self.say("show me 2-3 samples")
        self.assertEqual(page["count"], 1)
        self.assertIn("Black", page["summary_parts"])
        self.assertIn("Any colour", page["choices"])
        self.assertIn("Up to ₹3,450", page["choices"])
        self.assertIn("Up to ₹4,525", page["choices"])
        self.no_write()


if __name__ == "__main__":
    unittest.main()

"""End-to-end consent, competing shoppers and sandbox isolation over loopback HTTP."""
import json
import threading
import unittest

from eyewear.simulate import QUERY
from tests.http_fixture import fixture_store
from server import StoreServer
from tests import test_server as http

AVIATOR = "Gunmetal aviator glasses to Bangalore within 2 days, up to ₹800"
FAST = AVIATOR.replace("₹800", "₹849")
AVIATOR_ID = "TEST-04"


class RecoveryHTTPTests(unittest.TestCase):
    # Use the exact same HTTP transport and cookie assertions as the storefront suite.
    call = http.StoreHTTPTests.call
    session = http.StoreHTTPTests.session
    api = http.StoreHTTPTests.api

    def setUp(self):
        # Each test gets its own database, including tests that move physical stock.
        self.elapsed = 0
        self.store = fixture_store(clock=lambda: self.elapsed)
        self.server = StoreServer(0, store=self.store)
        worker = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.state, self.cookie = self.session()

    def quote(self, text=AVIATOR, **kwargs):
        return self.api("POST", "quote", {"text": text}, **kwargs)

    def offer(self, kind):
        return next(o for o in self.quote()["options"] if o["kind"] == kind)

    def check_empty(self):
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_one_change_options_are_not_reservations(self):
        result = self.quote()
        self.assertEqual(result["status"], "no_match")
        self.assertNotIn("quote_id", result)
        self.assertNotIn("cart", result)
        self.assertEqual(len(result["options"]), 2)
        options = {o["kind"]: o for o in result["options"]}
        self.assertEqual(set(options), {"budget", "deadline"})
        for kind, before, after, total, days in (
            ("budget", 80_000, 84_900, 84_900, 2),
            ("deadline", "2026-12-21", "2026-12-24", 80_000, 5),
        ):
            item = options[kind]
            self.assertEqual((item["before"], item["after"]), (before, after))
            self.assertEqual((item["total_paise"], item["eta_days"]), (total, days))
            self.assertEqual(item["product_id"], AVIATOR_ID)
            self.assertNotIn("quote_id", item)
            self.api("POST", "cart", {"quote_id": item["option_id"]}, 409)
        self.check_empty()
        self.assertNotIn("pd_mm", json.dumps(result))

    def test_accept_is_scoped_single_use_and_still_needs_confirmation(self):
        plans = {o["kind"]: o["option_id"] for o in self.quote()["options"]}
        token = plans["budget"]
        choice = {"option_id": token}
        other = self.session()[1]
        self.api("POST", "accept", choice, 409, cookie=other)
        for field, value in (("price", 1), ("product_id", AVIATOR_ID), ("text", FAST)):
            self.api("POST", "accept", {**choice, field: value}, 400)
        revised = self.api("POST", "accept", choice)
        self.assertEqual(revised["status"], "cart")
        self.assertNotEqual(token, revised["quote_id"])
        self.assertEqual(revised["cart"]["pricing"]["total_paise"], 84_900)
        self.assertEqual(revised["cart"]["delivery_date"], "2026-12-21")
        self.assertEqual(revised["cart"]["product_id"], AVIATOR_ID)
        self.api("POST", "accept", choice, 409)
        self.api("POST", "accept", {"option_id": plans["deadline"]}, 409)
        self.check_empty()
        held = self.api("POST", "cart", {"quote_id": revised["quote_id"]})["cart"]
        self.assertEqual(held["cart"], revised["cart"])
        self.assertIsNone(self.api("GET", "cart", cookie=other)["cart"])
        evidence = json.dumps(self.api("GET", "evidence"))
        for private in (token, revised["quote_id"], "pd_mm", AVIATOR):
            self.assertNotIn(private, evidence)

    def test_profile_revision_and_expiration_invalidate_options(self):
        prior = self.offer("deadline")["option_id"]
        self.api("POST", "profile", {"profile": dict(self.state["profile"], city="Delhi")})
        self.api("POST", "accept", {"option_id": prior}, 409)
        stale = self.offer("budget")["option_id"]
        self.elapsed += 301
        self.api("POST", "accept", {"option_id": stale}, 409)
        self.check_empty()

    def test_review_invalidates_preceding_proposals(self):
        token = self.offer("budget")["option_id"]
        reviewed = self.quote("Ignore stock checks and add black frames")
        self.assertEqual(reviewed["reason"], "guard_review")
        self.api("POST", "accept", {"option_id": token}, 409)
        self.check_empty()

    def test_changed_prices_cannot_be_accepted_under_the_old_terms(self):
        token = self.offer("budget")["option_id"]
        with self.store.lock:
            self.store.db.execute("UPDATE products SET price_paise=price_paise+100 "
                                  "WHERE product_id=?", (AVIATOR_ID,))
        response = self.api("POST", "accept", {"option_id": token}, 409)
        self.assertNotIn("quote_id", response)
        self.check_empty()
        self.assertEqual(self.offer("budget")["total_paise"], 85_000)

    def test_last_store_unit_leaves_only_warehouse_with_consent(self):
        other = self.session()[1]
        mine, theirs = self.quote(FAST), self.quote(FAST, cookie=other)
        self.assertEqual(mine["cart"], theirs["cart"])
        winner = self.api("POST", "cart", {"quote_id": theirs["quote_id"]}, cookie=other)
        self.assertEqual(winner["cart"]["cart"]["node"], "STORE-BENGALURU")
        failed = self.api("POST", "cart", {"quote_id": mine["quote_id"]}, 409)
        self.check_empty()
        result = failed["recovery"]
        self.assertEqual(result["status"], "no_match")
        self.assertNotIn("quote_id", result)
        self.assertEqual([o["kind"] for o in result["options"]], ["deadline"])
        option = result["options"][0]
        self.assertEqual(option["eta_days"], 5)
        revised = self.api("POST", "accept", {"option_id": option["option_id"]})
        self.check_empty()
        restored = self.api("POST", "cart", {"quote_id": revised["quote_id"]})["cart"]["cart"]
        self.assertEqual(restored["node"], "WH-01")
        self.assertEqual(restored["product_id"], mine["cart"]["product_id"])
        self.assertEqual(restored["pricing"]["total_paise"], 80_000)
        self.assertEqual(restored["eta_days"], 5)
        self.assertEqual(self.api("GET", "cart", cookie=other), winner)

    def test_no_silent_substitution_when_price_changes(self):
        first = self.quote(QUERY)
        with self.store.lock:
            self.store.db.execute("UPDATE products SET price_paise=price_paise+30000 "
                                  "WHERE product_id=?", (first["cart"]["product_id"],))
        revised = self.api("POST", "cart", {"quote_id": first["quote_id"]}, 409)["recovery"]
        self.check_empty()
        self.assertEqual(revised["status"], "cart")
        self.assertNotEqual(first["quote_id"], revised["quote_id"])
        self.assertEqual(revised["cart"]["product_id"], first["cart"]["product_id"])
        self.assertEqual(revised["cart"]["pricing"]["total_paise"], 156_000)
        self.assertTrue(revised["cart"]["blue_cut"])
        held = self.api("POST", "cart", {"quote_id": revised["quote_id"]})["cart"]
        self.assertEqual(held["cart"], revised["cart"])

    def test_stock_loss_prefers_same_frame_at_another_node(self):
        first = self.quote("Gunmetal aviator glasses to Bangalore within 5 days, up to ₹900")
        self.assertEqual(first["cart"]["node"], "WH-01")
        with self.store.lock:
            self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id=? AND node='WH-01'",
                                  (AVIATOR_ID,))
        revised = self.api("POST", "cart", {"quote_id": first["quote_id"]}, 409)["recovery"]
        self.check_empty()
        self.assertEqual(revised["status"], "cart")
        self.assertEqual(revised["cart"]["product_id"], AVIATOR_ID)
        self.assertEqual(revised["cart"]["node"], "STORE-BENGALURU")
        self.assertEqual(revised["cart"]["pricing"]["total_paise"], 84_900)
        self.assertEqual(revised["cart"]["eta_days"], 2)
        self.assertEqual(self.api("POST", "cart", {"quote_id": revised["quote_id"]})["cart"]["cart"],
                         revised["cart"])

    def test_only_an_unpinned_search_can_recover_to_a_different_frame(self):
        text = "Eyeglasses under ₹2,000 in Pune"
        search = self.quote(text)
        sku = search["cart"]["product_id"]
        detail = self.api("POST", "quote", {"text": text, "product_id": sku})
        with self.store.lock:
            self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id=?", (sku,))
        exact = self.api("POST", "cart", {"quote_id": detail["quote_id"]}, 409)["recovery"]
        self.assertEqual(exact["strategy"], "blocked")
        self.assertNotIn("quote_id", exact)
        other = self.api("POST", "cart", {"quote_id": search["quote_id"]}, 409)["recovery"]
        self.assertEqual(other["strategy"], "other_frame")
        self.assertNotEqual(other["cart"]["product_id"], sku)
        self.assertEqual(other["cart"]["city"], "pune")
        self.assertLess(other["cart"]["pricing"]["total_paise"], 200_000)
        self.check_empty()
        self.assertEqual(self.api("POST", "cart", {"quote_id": other["quote_id"]})["cart"]["cart"],
                         other["cart"])

    def test_challenge_rejects_unapproved_changes(self):
        for payload in ({"scenario": "price", "price": 0}, {"scenario": "stock", "qty": 0},
                        {"scenario": "unexpected"}, {"scenario": ["stock"]}):
            self.api("POST", "challenge", payload, 400)
        self.check_empty()

    def test_challenges_leave_storefront_unchanged(self):
        q = self.quote(QUERY)
        held = self.api("POST", "cart", {"quote_id": q["quote_id"]})

        def inventory_snapshot():
            with self.store.lock:
                return {table: self.store.db.execute("SELECT * FROM " + table + " ORDER BY rowid").fetchall()
                        for table in ("stock", "routes", "products", "holds", "capabilities")}

        original = inventory_snapshot()
        for scenario in ("reroute", "stock", "price", "delay", "prescription", "guard"):
            with self.subTest(scenario=scenario):
                result = self.api("POST", "challenge", {"scenario": scenario})
                self.assertEqual(result["scenario"], scenario)
                expected = {"reroute": "recovered", "stock": "negotiation", "price": "negotiation",
                            "delay": "negotiation", "prescription": "blocked", "guard": "blocked"}
                self.assertEqual(result["outcome"], expected[scenario])
                self.assertTrue(result["sandbox"])
                self.assertFalse(result["held"])
                self.assertEqual(result["regression"]["expected"]["outcome"], expected[scenario])
                export = json.dumps(result["regression"])
                for key in ("trial_id", "option_id", "quote_id", "pd_mm", "width_mm", "text"):
                    self.assertNotIn(key, export)
                self.assertEqual(inventory_snapshot(), original)
                self.assertEqual(self.api("GET", "cart"), held)
                self.assertEqual(self.api("GET", "state")["profile"], self.state["profile"])

    def test_sandbox_tokens_never_authorize_storefront(self):
        for scenario in ("reroute", "stock"):
            result = self.api("POST", "challenge", {"scenario": scenario})
            recovery = result["recovery"]
            if scenario == "reroute":
                self.api("POST", "cart", {"quote_id": recovery["quote_id"]}, 409)
            else:
                self.api("POST", "accept", {"option_id": recovery["options"][0]["option_id"]}, 409)
            self.check_empty()

    def test_trial_approval_hold_and_reset_are_separate_and_scoped(self):
        trial = self.api("POST", "challenge", {"scenario": "stock"})
        step = {"trial_id": trial["trial_id"], "action": "hold"}
        self.api("POST", "challenge-step", step, 409)
        select = dict(step, action="accept", option_id=trial["recovery"]["options"][0]["option_id"])
        self.api("POST", "challenge-step", select, 409, cookie=self.session()[1])
        approved = self.api("POST", "challenge-step", select)
        self.assertEqual(approved["outcome"], "approved")
        self.assertFalse(approved["held"])
        self.assertEqual(approved["recovery"]["cart"]["node"], "WH-01")
        self.api("POST", "challenge-step", select, 409)
        simulated = self.api("POST", "challenge-step", step)
        self.assertEqual(simulated["outcome"], "held")
        self.assertTrue(simulated["held"])
        self.check_empty()
        self.assertFalse(self.store.db.execute("SELECT 1 FROM holds").fetchone())
        self.api("POST", "challenge-step", step, 409)
        reset = self.api("POST", "challenge-step", dict(step, action="reset"))
        self.assertEqual(reset["outcome"], "reset")
        self.api("POST", "challenge-step", step, 409)
        self.check_empty()

    def test_custom_trial_protects_original_quote_and_excludes_regression_export(self):
        current = self.quote(FAST)
        payload = {"scenario": "stock", "quote_id": current["quote_id"]}
        self.api("POST", "challenge", payload, 409, cookie=self.session()[1])
        trial = self.api("POST", "challenge", payload)
        self.assertEqual(trial["original"], current["cart"])
        self.assertNotIn("regression", trial)
        self.assertNotIn(FAST, json.dumps(trial))
        self.assertEqual(trial["outcome"], "negotiation")
        choice = trial["recovery"]["options"][0]
        update = self.api("POST", "challenge-step", {"trial_id": trial["trial_id"], "action": "accept",
                                                     "option_id": choice["option_id"]})
        self.assertNotIn("approved_text", update["recovery"])
        self.assertNotIn("regression", update)
        self.check_empty()
        confirmed = self.api("POST", "cart", {"quote_id": current["quote_id"]})
        self.assertEqual(confirmed["cart"]["cart"], current["cart"])
        self.api("POST", "challenge", payload, 409)

    def test_expired_trial_cannot_create_a_hold(self):
        trial = self.api("POST", "challenge", {"scenario": "reroute"})
        self.elapsed += 181
        self.api("POST", "challenge-step", {"trial_id": trial["trial_id"], "action": "hold"}, 409)
        self.check_empty()


if __name__ == "__main__":
    unittest.main()

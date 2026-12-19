"""Acceptance checks for the customer's conversation through real loopback HTTP.

The hard-coded expected SKUs and prices below describe the fictional demo_chat.csv inventory
at its starting time. Do not derive the expectations from the recommendation
or pricing functions under test.
"""
import unittest

from tests import test_guided_http as flow

SILVER = "FIC-13"
BLACK = "FIC-10"
BLACK_PREMIUM = {"FIC-14", "FIC-15"}
OPENING = "hi, can you help me find sunglasses?"
POLAR = "what's the difference between polarized and UV400?"


class ConversationHTTPTests(unittest.TestCase):
    # Reuse the HTTP client and isolated server lifecycle without inheriting
    # any tests from the original guided shopping suite.
    setUp = flow.GuidedShoppingHTTPTests.setUp
    call = flow.GuidedShoppingHTTPTests.call
    session = flow.GuidedShoppingHTTPTests.session
    api = flow.GuidedShoppingHTTPTests.api
    say = flow.GuidedShoppingHTTPTests.say
    expect_question = flow.GuidedShoppingHTTPTests.expect_question

    def shop(self, *, style="Any style", budget=1500, eyes=False):
        for text, step in (
            ("I want eyeglasses" if eyes else OPENING, "budget"),
            (str(budget), "eta"), ("6 days" if eyes else "4 days", "city"),
            ("Pune" if eyes else "Bengaluru", "lens"),
            ("Zero power", "fit"), ("Use saved fit", "style")
        ):
            self.expect_question(self.say(text), step)
        return self.say(style)

    def turn(self, text, status, intent):
        r = self.say(text)
        self.assertEqual(r["status"], status, (text, r.get("message")))
        self.assertEqual(r["intent"], intent, text)
        self.assertTrue(r["message"].strip())
        return r

    def samples(self, text, expected, cap=150000):
        r = self.turn(text, "matches", "SHOW_OPTIONS")
        self.assertNotIn("quote_id", r)
        self.assertFalse(r.get("sample"))
        cards = [m["cart"] for m in r["matches"]]
        self.assertEqual(len(cards), len(expected))
        self.assertEqual({c["product_id"] for c in cards}, expected)
        for c in cards:
            self.assertEqual(c["classification"], "sunglasses")
            self.assertEqual(c["fit"]["measured_width_mm"], 139)
            self.assertEqual(c["fit"]["face_shape"], "oval")
            self.assertEqual(c["lens_kind"], "plano")
            self.assertFalse(c["blue_cut"])
            self.assertEqual(c["city"], "bengaluru")
            self.assertLessEqual(c["eta_days"], 4)
            self.assertLessEqual(c["delivery_date"], "2026-12-23")
            self.assertLessEqual(c["pricing"]["total_paise"], cap)
        self.assertIsNone(self.api("GET", "cart")["cart"])
        return r

    def expect_held(self, text, expected_sku, expected_paise):
        result = self.turn(text, "held", "CART_ACTION")
        held = self.api("GET", "cart")["cart"]
        self.assertEqual(result["cart"], held["cart"])
        self.assertEqual(held["cart"]["product_id"], expected_sku)
        self.assertEqual(held["cart"]["pricing"]["total_paise"], expected_paise)
        self.assertGreater(held["seconds_left"], 0)
        self.assertNotIn("payment_id", result)
        self.assertNotIn("order_id", result)
        self.assertNotIn("binding", result)
        return held["cart"]

    def test_complete_customer_conversation(self):
        first = self.shop()
        self.assertEqual(len(first["matches"]), 2)
        sample = self.samples("show me 2-3 samples", {SILVER, BLACK})
        self.assertEqual(sample["summary_parts"], first["summary_parts"])
        why = self.turn("why #1?", "answer", "COMPARE_OR_EXPLAIN")
        self.assertIn("#1", why["message"])
        compare = self.turn("compare #1 and #2", "answer", "COMPARE_OR_EXPLAIN")
        for label in ("#1", "#2"):
            self.assertIn(label, compare["message"])
        none = self.turn("make it under ₹1,200", "no_match", "REFINE_CONSTRAINTS")
        self.assertFalse(none.get("matches"))
        self.assertNotIn("quote_id", none)
        self.assertIn("Up to ₹1,199.99", none["summary_parts"])
        advice = self.turn(POLAR, "answer", "GENERAL_QA_AND_CHITCHAT")
        self.assertIn("Filter by polarized", advice["choices"])
        self.assertIn("glare", advice["message"].lower())
        self.assertIn("UV400", advice["message"])
        self.assertEqual(advice["summary_parts"], none["summary_parts"])
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_screenshot_keeps_black_fit_budget_and_deadline_after_why(self):
        first = self.shop(style="Black")
        self.assertEqual(len(first["matches"]), 1)
        self.say("Why #1?")
        for request in ("show me 2-3 samples", "can I see a few photos?", "sample"):
            sample = self.samples(request, {BLACK})
            self.assertEqual(sample["summary_parts"], first["summary_parts"])
            c = sample["matches"][0]["cart"]
            self.assertEqual((c["colour"], c["shape"], c["fit"]["width_mm"]), ("black", "round", 140))
            self.assertEqual(c["pricing"]["total_paise"], 140000)
        self.assertEqual(self.api("GET", "state")["profile"], self.state["profile"])

    def test_three_black_frames_require_an_explicit_budget_raise(self):
        self.shop(style="Black")
        self.samples("show me 2–3 samples", {BLACK})
        self.say("change budget")
        self.say("5000")
        wider = self.samples("can I see two or three examples?", {BLACK} | BLACK_PREMIUM, 500000)
        totals = sorted(m["cart"]["pricing"]["total_paise"] for m in wider["matches"])
        self.assertEqual(totals, [140000, 345000, 452500])
        self.assertTrue(all(m["cart"]["colour"] == "black" for m in wider["matches"]))

    def test_count_limits_a_larger_verified_list_and_more_avoids_repeats(self):
        self.shop(budget=5000)
        page = self.turn("show me a couple of samples", "matches", "SHOW_OPTIONS")
        ids = {m["cart"]["product_id"] for m in page["matches"]}
        self.assertEqual(ids, {SILVER, BLACK})
        next_page = self.samples("give me 2 more examples", BLACK_PREMIUM, 500000)
        self.assertNotEqual(page["list_id"], next_page["list_id"])
        self.say("add #1 to cart", list_id=page["list_id"], expected=409)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_no_frames_before_required_details_are_confirmed(self):
        self.say(OPENING)
        missing = self.say("show me 2–3 samples")
        self.assertEqual(missing["step"], "budget")
        self.assertFalse(missing.get("matches"))
        self.assertFalse(missing.get("cart"))
        self.assertNotIn("quote_id", missing)
        self.expect_question(self.say("1500"), "eta")
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_recent_reference_and_yes_to_advice_filter_only(self):
        self.shop()
        self.turn("why #2?", "answer", "COMPARE_OR_EXPLAIN")
        answer = self.turn("when will it arrive?", "answer", "COMPARE_OR_EXPLAIN")
        self.assertIn("#2", answer["message"])
        self.turn(POLAR, "answer", "GENERAL_QA_AND_CHITCHAT")
        filtered = self.say("yes please")
        self.assertEqual(filtered["status"], "matches")
        self.assertEqual([m["cart"]["product_id"] for m in filtered["matches"]], [BLACK])
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_holds_are_scoped_to_the_issuing_session(self):
        first = self.shop()
        _, other = self.session()
        self.say("add #1 to cart", cookie=other, list_id=first["list_id"], expected=409)
        self.assertIsNone(self.api("GET", "cart", cookie=other)["cart"])
        self.expect_held("add #1 to cart", first["matches"][0]["cart"]["product_id"], 140000)
        self.assertIsNone(self.api("GET", "cart", cookie=other)["cart"])
        self.assertIsNone(self.api("DELETE", "cart")["cart"])

    def test_buy_means_a_temporary_hold_at_the_lowest_full_price(self):
        self.shop(style="Black", budget=5000)
        self.expect_held("buy the cheapest one", BLACK, 140000)

    def test_pinned_blue_cut_recalculates_the_chosen_frame(self):
        page = self.shop(eyes=True)
        second = page["matches"][1]["cart"]
        self.assertEqual(second["pricing"]["total_paise"], 50000)
        self.assertFalse(second["blue_cut"])
        cart = self.expect_held("select #2 with blue-cut lenses", second["product_id"], 90000)
        self.assertTrue(cart["blue_cut"])
        self.assertEqual(cart["pricing"]["blue_cut_paise"], 40000)
        self.assertEqual(cart["eta_days"], second["eta_days"] + 1)
        self.assertEqual(self.api("GET", "state")["profile"], self.state["profile"])

    def test_sunglasses_cannot_be_held_with_an_unsupported_coating(self):
        self.shop()
        r = self.say("select #2 with blue-cut lenses")
        self.assertNotEqual(r["status"], "held")
        self.assertNotIn("quote_id", r)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_pinned_coating_increase_above_cap_never_holds(self):
        self.shop(eyes=True, budget=800)
        r = self.say("select #2 with blue-cut lenses")
        self.assertNotEqual(r["status"], "held")
        self.assertNotIn("quote_id", r)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_sold_out_pinned_frame_never_substitutes_another_in_cart(self):
        page = self.shop()
        sku = page["matches"][0]["cart"]["product_id"]
        with self.store.lock:
            self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id=?", (sku,))
        r = self.say("add #1 to cart")
        self.assertNotEqual(r["status"], "held")
        self.assertIsNone(self.api("GET", "cart")["cart"])


if __name__ == "__main__":
    unittest.main()

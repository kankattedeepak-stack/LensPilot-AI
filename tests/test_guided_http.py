"""Exercise conversational shopping, comparison and reservation over real loopback HTTP."""
import json
import threading
import unittest
from pathlib import Path

from eyewear.store import Store
from server import StoreServer
from tests import test_server as http


class GuidedShoppingHTTPTests(unittest.TestCase):
    call = http.StoreHTTPTests.call
    session = http.StoreHTTPTests.session
    api = http.StoreHTTPTests.api

    def setUp(self):
        self.store = Store(catalog=Path(__file__).with_name("demo_chat.csv"), clock=lambda: 0.0)
        self.server = StoreServer(0, store=self.store)
        worker = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.state, self.cookie = self.session()

    def say(self, text, *, cookie=None, expected=200, **fields):
        return self.api("POST", "assistant", {"text": text, **fields}, expected, cookie=cookie or self.cookie)

    def expect_question(self, reply, step):
        self.assertEqual(reply["status"], "ask", reply)
        self.assertEqual(reply["step"], step, reply)
        self.assertTrue(reply["message"].strip())
        self.assertTrue(reply["choices"])
        self.assertNotIn("quote_id", reply)
        self.assertNotIn("matches", reply)

    def browse(self, *, fit="demo fit", budget="2000", eta="5 days", cookie=None):
        for text, step in (("I want sunglasses", "budget"), (budget, "eta"),
                           (eta, "city"), ("Pune", "lens"),
                           ("zero power", "fit"), (fit, "style")):
            reply = self.say(text, cookie=cookie)
            self.expect_question(reply, step)
        return self.say("any style", cookie=cookie)

    def test_simple_chat_to_five_options_then_compare_and_hold_the_second(self):
        result = self.browse()
        self.assertEqual(result["status"], "matches")
        self.assertEqual(result["count"], 6)
        self.assertEqual(len(result["list_id"]), 32)
        cards = result["matches"]
        self.assertEqual(len(cards), 5)
        self.assertEqual(len({entry["cart"]["product_id"] for entry in cards}), 5)
        self.assertEqual([entry["score"] for entry in cards], [81, 76, 76, 71, 55])
        for entry in cards:
            cart = entry["cart"]
            self.assertEqual(entry["score"], sum(entry["points"].values()))
            self.assertTrue(entry["why"])
            self.assertEqual(cart["classification"], "sunglasses")
            self.assertEqual(cart["lens_kind"], "plano")
            self.assertEqual(cart["fit"]["measured_width_mm"], 136)
            self.assertEqual(cart["city"], "pune")
            self.assertLessEqual(cart["pricing"]["total_paise"], 200000)
            self.assertLessEqual(cart["eta_days"], 5)
        for private in ("quote_id", "binding", "pd_mm"):
            self.assertNotIn(private, json.dumps(result))
        self.api("POST", "cart", {"quote_id": result["list_id"]}, 409)
        compare = self.say("compare 1 and 2")
        self.assertEqual(compare["status"], "answer")
        self.assertIn("81%", compare["message"])
        self.assertIn("76%", compare["message"])
        self.assertNotIn("quote_id", compare)
        selected = self.say("select 2")
        self.assertEqual(selected["status"], "cart")
        self.assertEqual(selected["cart"], cards[1]["cart"])
        self.assertNotIn("binding", selected)
        self.assertIsNone(self.api("GET", "cart")["cart"])
        held = self.api("POST", "cart", {"quote_id": selected["quote_id"]})
        self.assertEqual(held["cart"]["cart"], cards[1]["cart"])
        self.assertTrue(held["cart"]["sample"])
        self.assertEqual(self.api("GET", "cart"), held)
        self.assertEqual(self.api("GET", "state")["profile"], self.state["profile"])
        self.assertIsNone(self.api("DELETE", "cart")["cart"])
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_several_answers_in_one_turn_skip_redundant_questions(self):
        self.expect_question(self.say("I want sunglasses"), "budget")
        self.expect_question(self.say("2k, five days in Pune"), "lens")
        self.expect_question(self.say("zero power"), "fit")
        self.expect_question(self.say("demo fit"), "style")
        result = self.say("no preference")
        self.assertEqual(result["status"], "matches")
        self.assertEqual(len(result["matches"]), 5)
        self.assertTrue(all(entry["cart"]["city"] == "pune" for entry in result["matches"]))
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_saved_fit_does_not_silently_widen_or_switch_to_demo_fit(self):
        result = self.browse(fit="use my fit")
        self.assertEqual(result["status"], "matches")
        self.assertEqual(result["count"], 2)
        self.assertEqual(len(result["matches"]), 2)
        for entry in result["matches"]:
            self.assertEqual(entry["cart"]["fit"]["measured_width_mm"], 139)
            self.assertEqual(entry["cart"]["fit"]["size"], "wide")
        self.assertIsNone(self.api("GET", "cart")["cart"])
        self.assertEqual(self.api("GET", "state")["profile"], self.state["profile"])

    def test_yes_at_plain_sunglasses_lens_question_accepts_zero_power_for_this_search(self):
        self.expect_question(self.say("I want sunglasses up to 2k in 5 days in Pune"), "lens")
        self.expect_question(self.say("yes"), "fit")
        self.expect_question(self.say("use my fit"), "style")
        result = self.say("any style")
        self.assertEqual(result["status"], "matches")
        self.assertTrue(all(m["cart"]["lens_kind"] == "plano" for m in result["matches"]))
        self.assertEqual(self.api("GET", "state")["profile"], self.state["profile"])

    def test_typing_unavailable_sample_shortcut_cannot_replace_prescription(self):
        first = self.say("I want prescription sunglasses up to 2k in 5 days")
        self.expect_question(first, "city")
        self.assertNotIn("Try sample shopper", first["choices"])
        blocked = self.say("Try sample shopper")
        self.assertEqual(blocked["status"], "ask")
        self.assertIn("Single vision", blocked["summary_parts"])
        self.assertNotIn("Zero power", blocked["summary_parts"])
        self.assertFalse(blocked.get("sample"))
        self.assertNotIn("quote_id", blocked)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_no_match_for_impossible_strict_budget(self):
        result = self.browse(budget="under Rs 500")
        self.assertEqual(result["status"], "no_match")
        self.assertTrue(result["message"])
        self.assertFalse(result.get("matches"))
        self.assertNotIn("quote_id", result)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_budget_edit_keeps_the_other_answers_and_revokes_the_previous_quote(self):
        self.expect_question(self.say("Show me shades up to Rs 2000 in 5 days"), "city")
        self.expect_question(self.say("Try sample shopper"), "style")
        cards = self.say("any style")
        self.assertEqual(len(cards["matches"]), 5)
        first = self.say("select 1")
        self.expect_question(self.say("change budget"), "budget")
        revised = self.say("1500")
        self.assertEqual(revised["status"], "matches")
        self.assertEqual(len(revised["matches"]), 4)
        for entry in revised["matches"]:
            cart = entry["cart"]
            self.assertLessEqual(cart["pricing"]["total_paise"], 150000)
            self.assertEqual(cart["classification"], "sunglasses")
            self.assertEqual(cart["fit"]["measured_width_mm"], 136)
            self.assertLessEqual(cart["eta_days"], 5)
        self.api("POST", "cart", {"quote_id": first["quote_id"]}, 409)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_new_search_forgets_previous_constraints_and_invalidates_old_card_buttons(self):
        result = self.browse()
        self.expect_question(self.say("I want sunglasses", restart=True), "budget")
        self.expect_question(self.say("1500"), "eta")
        self.say("select 1", list_id=result["list_id"], expected=409)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_list_and_quote_belong_to_the_issuing_session(self):
        first = self.browse()
        _, other = self.session()
        second = self.browse(cookie=other)
        self.assertNotEqual(first["list_id"], second["list_id"])
        self.say("select 1", cookie=other, list_id=first["list_id"], expected=409)
        q = self.say("select 1", list_id=first["list_id"])
        self.assertEqual(q["cart"], first["matches"][0]["cart"])
        self.api("POST", "cart", {"quote_id": q["quote_id"]}, 409, cookie=other)
        self.assertIsNone(self.api("GET", "cart", cookie=other)["cart"])
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_profile_change_invalidates_previously_selected_quote(self):
        results = self.browse()
        q = self.say("select 1", list_id=results["list_id"])
        self.api("POST", "profile", {"profile": dict(self.state["profile"], city="Delhi")})
        self.api("POST", "cart", {"quote_id": q["quote_id"]}, 409)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_stock_loss_between_suggestions_and_selection_refreshes_the_list(self):
        prior = self.browse()
        sold_out = prior["matches"][0]["cart"]["product_id"]
        with self.store.lock:
            self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id=?", (sold_out,))
        latest = self.say("select 1", list_id=prior["list_id"])
        self.assertEqual(latest["status"], "matches")
        self.assertNotEqual(latest["list_id"], prior["list_id"])
        self.assertNotIn(sold_out, {entry["cart"]["product_id"] for entry in latest["matches"]})
        self.assertNotIn("quote_id", latest)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_stock_loss_after_choosing_never_creates_a_hold(self):
        self.browse()
        quote = self.say("select 1")
        self.assertEqual(quote["status"], "cart")
        with self.store.lock:
            self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id=?", (quote["cart"]["product_id"],))
        self.api("POST", "cart", {"quote_id": quote["quote_id"]}, 409)
        self.assertIsNone(self.api("GET", "cart")["cart"])
        with self.store.lock:
            self.assertEqual(self.store.db.execute("SELECT count(*) FROM holds").fetchone()[0], 0)

    def test_only_scoped_human_input_is_allowed(self):
        for key, bad in (("total_paise", 1), ("score", 100), ("product_id", "sku"),
                         ("member", True), ("profile", self.state["profile"]),
                         ("restart", "yes"), ("list_id", 1)):
            with self.subTest(key=key):
                self.say("I want sunglasses", **{key: bad}, expected=400)
        self.say(" ", expected=400)
        self.say("x" * 1025, expected=400)
        self.assertIsNone(self.api("GET", "cart")["cart"])


    def test_sample_walkthrough_and_next_page_are_distinct(self):
        self.expect_question(self.say("Hi, I want a pair of sun glasses!"), "budget")
        self.expect_question(self.say("₹2,000"), "eta")
        self.expect_question(self.say("5"), "city")
        self.expect_question(self.say("Try sample shopper"), "style")
        first = self.say("No preference")
        self.assertIn("Show more",first["choices"])
        self.assertIn("Change budget",first["edits"])
        second = self.say("show more")
        self.assertEqual(len(second["matches"]),1)
        self.assertNotIn("Show more",second["choices"])
        frames = {m["cart"]["product_id"] for m in first["matches"] + second["matches"]}
        self.assertEqual(len(frames),6)
        self.say("show 2",list_id=first["list_id"],expected=409)
        reset = self.say("Back to top picks")
        self.assertEqual(first["matches"],reset["matches"])

    def test_changed_fit_must_be_confirmed_and_prior_limit_survives(self):
        result = self.say("sunglasses for narrow face up to 2000 in Pune in 5 days")
        self.expect_question(result,"fit")
        self.assertIn("Up to ₹2,000",result["summary_parts"])
        self.expect_question(self.say("yes"),"fit")
        self.expect_question(self.say("use saved fit"),"lens")
        self.expect_question(self.say("zero power"),"style")
        result=self.say("no")
        self.assertEqual(result["count"],2)
        for option in result["matches"]:
            c = option["cart"]
            self.assertEqual(c["fit"]["measured_width_mm"],139)
            self.assertEqual(c["city"],"pune")
            self.assertLessEqual(c["eta_days"],5)
            self.assertLessEqual(c["pricing"]["total_paise"],200000)

    def test_coding_prompt_keeps_cap_coating_is_optional_and_alternative_requires_consent(self):
        self.expect_question(self.say("Glasses for long coding hours, nothing too flashy under Rs 500"), "eta")
        self.expect_question(self.say("No deadline"),"city")
        lenses=self.say("pune")
        self.assertIn("screen use",lenses["message"])
        self.expect_question(self.say("use my lenses"),"fit")
        style=self.say("use my fit")
        self.assertIn("subtle",style["message"])
        result=self.say("black rectangle")
        self.assertEqual(result["status"],"no_match")
        self.assertIn("Up to ₹499.99",result["summary_parts"])
        self.assertIn("Up to ₹800",result["choices"])
        self.assertNotIn("quote_id",result)
        self.assertIsNone(self.api("GET","cart")["cart"])
        approved=self.say("Up to ₹800")
        self.assertEqual(approved["status"],"matches")
        for m in approved["matches"]:
            self.assertFalse(m["cart"]["blue_cut"])
            self.assertEqual(m["cart"]["pricing"]["total_paise"],80000)
        self.assertIsNone(self.api("GET","cart")["cart"])

    def test_complete_request_coating_and_strict_cap(self):
        self.expect_question(self.say("Black rectangle frames for a wide face, under Rs 2,000, blue-cut lenses, delivered to Pune by Friday."),"lens")
        self.expect_question(self.say("Use my lenses"),"fit")
        matches=self.say("yes")
        self.assertEqual(matches["count"],1)
        self.assertEqual(matches["matches"][0]["cart"]["pricing"]["total_paise"],120000)
        self.assertEqual(self.say("under 1200")["status"],"no_match")
        revised=self.say("can I change my budget to 1200?")
        self.assertTrue(revised["matches"][0]["cart"]["blue_cut"])

    def test_category_change_never_drops_the_coating(self):
        self.say("I want blue-cut glasses up to 2k in Pune in five days")
        blocked = self.say("sunglasses")
        self.expect_question(blocked,"lens")
        self.assertIn("Blue-cut", blocked["summary_parts"])
        self.expect_question(self.say("yes"),"lens")
        self.expect_question(self.say("Zero power without blue-cut"),"fit")
        self.expect_question(self.say("demo fit"),"style")
        found=self.say("any style")
        self.assertTrue(all(not m["cart"]["blue_cut"] for m in found["matches"]))

    def test_uncertain_budget_needs_explicit_decision(self):
        self.expect_question(self.say("I want shades"),"budget")
        result = self.say("not sure")
        self.expect_question(result,"budget")
        self.assertNotIn("Open budget",result["summary_parts"])
        self.expect_question(self.say("no budget limit"),"eta")
        self.expect_question(self.say("I don't know"),"eta")
        self.expect_question(self.say("No deadline"),"city")

    def test_faq_does_not_reset_question_and_selected_pronouns_reference_right_card(self):
        self.expect_question(self.say("can you show me sunglasses?"),"budget")
        faq=self.say("how much does blue-cut cost?")
        self.assertEqual(faq["status"],"answer")
        self.assertIn("₹2,000",faq["choices"])
        self.expect_question(self.say("2k in 5 days"),"city")
        self.expect_question(self.say("try sample shopper"),"style")
        self.say("no thanks")
        pick=self.say("I like the second one")
        self.assertEqual(pick["selected_index"],2)
        self.assertIn("#2",self.say("when will it arrive?")["message"])
        self.assertIn("#2",self.say("how much does it cost?")["message"])
        self.assertIn("#2",self.say("why this one?")["message"])
        self.assertIsNone(self.api("GET","cart")["cart"])

    def test_guided_quote_feedback_reaches_the_probe(self):
        self.browse()
        quote=self.say("show 1")
        r=self.api("POST","feedback",dict(event_id=quote["event_id"],rating="issue",category="pricing"))
        self.assertIs(r["feedback"]["probe"], True)

    def test_profile_save_keeps_budget_and_clears_old_results(self):
        found = self.browse()
        self.api("POST","profile",{"profile":dict(self.state["profile"],width_mm=136)})
        self.say("show 1",list_id=found["list_id"],expected=409)
        current=self.say("use saved fit")
        self.assertEqual(current["count"],6)
        self.assertFalse(current["sample"])
        self.assertIn("Up to ₹2,000",current["summary_parts"])

    def test_casual_revision_and_specific_style(self):
        self.browse()
        revised = self.say("Can I change my budget to 1000?")
        self.assertTrue(all(m["cart"]["pricing"]["total_paise"]<=100000 for m in revised["matches"]))
        black = self.say("Do you have black ones?")
        self.assertTrue(all(m["cart"]["colour"]=="black" for m in black["matches"]))
        self.assertTrue(all(m["cart"]["classification"]=="sunglasses" for m in black["matches"]))


if __name__ == "__main__":
    unittest.main()

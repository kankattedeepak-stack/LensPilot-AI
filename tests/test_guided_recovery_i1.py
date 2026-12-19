"""Live /api/assistant and /api/cart changes between quote, approval and hold."""
import unittest
from tests import test_guided_http as flow


class GuidedRecoveryTests(unittest.TestCase):
    setUp=flow.GuidedShoppingHTTPTests.setUp
    call=flow.GuidedShoppingHTTPTests.call
    session=flow.GuidedShoppingHTTPTests.session
    api=flow.GuidedShoppingHTTPTests.api
    say=flow.GuidedShoppingHTTPTests.say

    def browse(self, days=2):
        page=self.say(f"Gunmetal aviator eyeglasses to Bengaluru within {days} days, up to ₹849, single vision, use my saved fit")
        self.assertEqual(page["status"],"matches",page.get("message"))
        return page

    def quote(self, days=2):
        page=self.browse(days)
        return self.say("Show #1",list_id=page["list_id"])

    def deplete(self,cart):
        with self.store.lock:
            self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id=? AND node=?",
                                  (cart["product_id"],cart["node"]))

    def stale(self,q):
        self.deplete(q["cart"])
        e=self.api("POST","cart",{"quote_id":q["quote_id"]},409)
        self.assertIsNone(self.api("GET","cart")["cart"])
        r=e["recovery"]
        self.assertEqual(r["old_cart"],q["cart"])
        self.assertTrue(r["guided"])
        return r

    def test_stale_guided_quote_deadline_requires_consent(self):
        orig=self.quote()
        r=self.stale(orig)
        self.assertEqual(r["strategy"],"choice")
        self.assertNotIn("quote_id",r)
        self.assertIn("By 21 Dec",r["summary_parts"])
        o,=r["options"]
        self.assertEqual((o["node"],o["eta_days"],o["total_paise"]),("WH-01",5,80000))
        inp={"option_id":o["option_id"]}
        self.api("POST","accept",inp,409,cookie=self.session()[1])
        fresh=self.api("POST","accept",inp)
        self.assertTrue(fresh["guided"])
        self.assertFalse(fresh["reserved"])
        self.assertNotEqual(fresh["list_id"],orig["list_id"])
        self.assertIn("By 24 Dec",fresh["summary_parts"])
        self.assertEqual(fresh["cart"]["product_id"],orig["cart"]["product_id"])
        self.assertEqual(fresh["cart"]["lens_kind"],"single_vision")
        self.assertIsNone(self.api("GET","cart")["cart"])
        self.api("POST","accept",inp,409)
        held=self.api("POST","cart",{"quote_id":fresh["quote_id"]})
        self.assertEqual(held["cart"]["cart"],fresh["cart"])

    def test_typed_add_on_stale_card_offers_same_change(self):
        page=self.browse()
        self.deplete(page["matches"][0]["cart"])
        result=self.say("add #1 to cart",list_id=page["list_id"])
        self.assertEqual(result["status"],"recovery")
        self.assertEqual(result["recovery"]["options"][0]["eta_days"],5)
        self.assertIsNone(self.api("GET","cart")["cart"])

    def test_new_route_without_changed_terms_needs_a_new_hold(self):
        orig=self.quote(days=5)
        self.assertEqual(orig["cart"]["node"],"WH-01")
        r=self.stale(orig)
        self.assertEqual(r["strategy"],"same_frame")
        self.assertEqual(r["cart"]["node"],"STORE-BENGALURU")
        self.assertEqual(r["summary_parts"],orig["summary_parts"])
        self.assertNotEqual(r["quote_id"],orig["quote_id"])
        self.api("POST","cart",{"quote_id":orig["quote_id"]},409)
        self.assertEqual(self.api("POST","cart",{"quote_id":r["quote_id"]})["cart"]["cart"],r["cart"])

    def test_change_before_approval_must_block(self):
        q=self.quote()
        option=self.stale(q)["options"][0]
        self.deplete(option)
        self.api("POST","accept",{"option_id":option["option_id"]},409)
        self.assertIsNone(self.api("GET","cart")["cart"])

    def test_demo_profile_is_preserved_on_price_change(self):
        for text in ("I want sunglasses","2000","5 days","Pune","zero power","Demo fit","Any style"):
            self.say(text)
        q=self.say("Show #1")
        with self.store.lock:
            self.store.db.execute("UPDATE products SET price_paise=price_paise+1000 WHERE product_id=?",
                                  (q["cart"]["product_id"],))
        r=self.api("POST","cart",{"quote_id":q["quote_id"]},409)["recovery"]
        self.assertTrue(r["sample"])
        self.assertEqual(r["cart"]["fit"]["measured_width_mm"],136)
        self.assertEqual(r["cart"]["lens_kind"],"plano")
        self.assertEqual(r["cart"]["product_id"],q["cart"]["product_id"])
        self.assertEqual(self.api("GET","state")["profile"],self.state["profile"])

    def test_no_stock_anywhere_blocks_even_when_other_frames_exist(self):
        q=self.quote()
        with self.store.lock:
            self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id=?", (q["cart"]["product_id"],))
        r=self.stale(q)
        self.assertEqual(r["strategy"],"blocked")
        self.assertFalse(r.get("options"))
        self.assertNotIn("quote_id",r)
        self.assertNotIn("cart",r)
        self.assertEqual(r["summary_parts"],q["summary_parts"])
        self.api("POST","cart",{"quote_id":q["quote_id"]},409)
        self.say("add #1 to cart",list_id=q["list_id"],expected=409)
        self.assertIsNone(self.api("GET","cart")["cart"])

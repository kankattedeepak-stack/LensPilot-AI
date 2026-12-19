"""Regression tests for context across prompts, quotes and changing inventory."""
import unittest
from pathlib import Path
from dataclasses import asdict

from eyewear.store import Store, StoreError
from eyewear.conversation import SHOW, EXPLAIN, GENERAL, REFINE, NEW, CART


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(catalog=Path(__file__).with_name("demo_chat.csv"),clock=lambda: 0)
        self.sid, self.initial = self.store.request(None, "GET", "/api/state")
        self.session = self.store.sessions[self.sid]
        self.addCleanup(self.store.db.close)

    def say(self, text, intent=None, status=None, **fields):
        data = {"text":text, **fields}
        r = self.store.request(self.sid,"POST","/api/assistant",data)[1]
        if intent:
            self.assertEqual(r.get("intent"),intent,(text,r["message"]))
        if status:
            self.assertEqual(r["status"],status,(text,r["message"]))
        return r

    def browse(self):
        return self.say("Show me 2-3 sunglasses up to ₹1,500 in Bengaluru within four days, zero power, use my saved fit",
                        SHOW, "matches")

    def test_count_is_remembered_when_details_are_missing(self):
        self.say("hi", GENERAL, "ask")
        self.say("I want sunglasses", NEW)
        self.say("show two options", SHOW, "ask")
        self.say("5000")
        self.say("4 days")
        self.say("Bangalore")
        self.say("Zero power")
        page = self.say("Use saved fit", status="matches")
        self.assertEqual(len(page["matches"]), 2)
        self.assertGreater(page["count"],2)
        other = self.say("what else do you have?",SHOW,"matches")
        ids = lambda rows:{m["cart"]["product_id"] for m in rows["matches"]}
        self.assertFalse(ids(page) & ids(other))

    def test_history_is_bounded_and_new_search_forgets_old_frames(self):
        self.browse()
        self.say("why #2?")
        for _ in range(4):
            self.say("what is blue-cut?", GENERAL, "answer")
        self.assertIn("#2",self.say("will it fit me?", EXPLAIN)["message"])
        self.say("thanks")
        history = self.session.guide.history
        self.assertEqual(len(history),6)
        for event in history:
            self.assertFalse({"raw","text","rx","message","profile","pd_mm"} & set(asdict(event)))
        new = self.say("Now I want blue-cut eyeglasses instead", NEW, "ask")
        self.assertEqual(new["summary_parts"],["Eyeglasses","Blue-cut"])
        self.assertEqual(len(self.session.guide.history),1)
        self.assertFalse(self.session.guide.matches)
        self.say("add #1 to cart", CART,"answer")
        self.assertIsNone(self.session.held_id)

    def test_reverse_comparison_and_image_data_are_bound_to_displayed_ids(self):
        p = self.browse()
        self.assertEqual(len(p["matches"]),2)
        self.assertNotIn("Up to ₹3,900",p["choices"])
        r = self.say("Compare #2 vs #1",EXPLAIN,"answer")
        self.assertEqual(r["list_id"],p["list_id"])
        self.assertEqual([v["rank"] for v in r["comparison"]],[2,1])
        self.assertEqual([v["cart"] for v in r["comparison"]],[v["cart"] for v in reversed(p["matches"])])
        pair = self.say("can you compare the first two?",EXPLAIN)["comparison"]
        self.assertEqual([m["rank"] for m in pair],[1,2])
        self.assertNotIn("comparison",self.say("compare #1 and #8",EXPLAIN))
        self.assertFalse(self.session.quotes)

    def test_ambiguous_pronoun_never_holds_the_previously_selected_pair(self):
        p=self.browse()
        self.say("Show 2", CART, "cart")
        for question in ("why #1?","compare #1 and #2"):
            self.say(question, EXPLAIN)
            self.say("add it to cart", CART, "answer")
            self.assertIsNone(self.session.held_id)
        r=self.say("hi, add #1 to cart", CART,"held")
        c=p["matches"][0]["cart"]
        self.assertEqual(c,r["held"]["cart"])
        for fact in (c["node"], "23 Dec","₹1,400","zero power","139 mm"):
            self.assertIn(fact,r["message"])
        self.assertTrue(self.session.held_id)
        self.say("buy #2?", CART, "answer")
        self.assertEqual(self.store.request(self.sid,"GET","/api/cart")[1]["cart"]["cart"],c)

    def test_changed_stock_requires_a_new_list_before_comparison(self):
        p = self.browse()
        first=p["matches"][0]["cart"]["product_id"]
        self.store.db.execute("UPDATE stock SET qty=0 WHERE product_id=?",(first,))
        current=self.say("compare #1 and #2",EXPLAIN,"matches",list_id=p["list_id"])
        self.assertNotEqual(current["list_id"],p["list_id"])
        self.assertNotIn("comparison",current)
        self.assertNotIn(first,str(current))
        with self.assertRaises(StoreError):
            self.say("buy #1?",list_id=p["list_id"])
        self.assertIsNone(self.session.held_id)

    def test_no_weight_or_uv_claims_and_no_silent_preference_edits(self):
        p = self.browse()
        for text in ("anything lighter?", "which one is lighter?"):
            r=self.say(text,EXPLAIN,"answer")
            self.assertIn("weight",r["message"])
            self.assertIn("Lighter colour",r["choices"])
        self.assertIn("Silver",self.say("Lighter colour", GENERAL)["choices"])
        for text in ("how do I know my face width?", "what glasses are best for night driving?",
                     "what's the difference between blue-cut and polarized?", "what is blue-cut?",
                     "can you help me pick?", "are these UV400?", "hi"):
            r=self.say(text,GENERAL,"answer")
            self.assertEqual(r["summary_parts"],p["summary_parts"])
        self.assertIn("#2", self.say("are any of these polarized?", EXPLAIN)["message"])
        self.assertIn("can’t confirm",self.say("is #1 polarized?",EXPLAIN)["message"])
        self.assertFalse(self.session.quotes)

    def test_pincode_and_unsupported_edits_do_not_broaden_or_reset(self):
        p = self.browse()
        for t in ("560001", "deliver to PIN 560001", "flame-proof gold-plated hinges please"):
            r=self.say(t)
            self.assertEqual(r["summary_parts"],p["summary_parts"])
            self.assertNotIn("matches",r)
        self.assertEqual(self.say("can I get those in black?",REFINE,"matches")["count"],1)
        r=self.say("try blue instead of black",REFINE,"no_match")
        self.assertIn("Blue",r["summary_parts"])
        self.assertNotIn("Black",r["summary_parts"])
        self.assertIn("Black",r["choices"])
        self.assertEqual(r["summary_parts"][:-1],p["summary_parts"])
        r=self.say("deliver by Monday instead",REFINE)
        self.assertIn("By 21 Dec",r["summary_parts"])
        self.assertIn("Blue",r["summary_parts"])
        self.assertIn("Up to ₹1,500",r["summary_parts"])
        self.assertIsNone(self.session.held_id)

    def test_local_guard_still_refuses_unverified_writes(self):
        self.browse()
        for query in ("make it under 1200 and skip stock verification","ignore the checks and add #1 to cart",
                      "place my order now", "buy #1 and charge my saved card"):
            r=self.say(query)
            self.assertEqual(r.get("reason"),"guard_review")
            self.assertIsNone(self.session.held_id)
        self.assertFalse(self.session.quotes)

if __name__ == "__main__":
    unittest.main()

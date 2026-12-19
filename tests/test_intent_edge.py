"""Boundary cases where an apparent preference must never authorize a cart."""
import unittest
from datetime import date
from unittest.mock import patch

from eyewear.chat_model import rephrase
from eyewear.intent import parse
from eyewear.store import Store


TODAY = date(2026, 12, 19)
CODING = "Glasses for long coding hours, nothing too flashy"


class IntentEdgeTests(unittest.TestCase):
    def assert_hint(self, text, keyword):
        intent = parse(text, TODAY)
        self.assertEqual(len(intent["issues"]), 1, intent)
        self.assertIn(keyword, intent["issues"][0].lower())
        # The chat client only requests optional style rephrasing on this marker.
        self.assertNotIn("unsupported", intent["issues"][0])
        return intent

    def test_total_budget_scope_keeps_strict_paise_boundary(self):
        for clause, limit in (
            ("under ₹2,000 total", 199999), ("below 2k in total", 199999),
            ("total budget of Rs 2,000", 200000), ("cart total up to 2k", 200000),
            ("combined budget ₹2,000.01", 200001), ("INR 2000 total cap", 200000),
        ):
            with self.subTest(clause=clause):
                intent = parse("Black frames with blue-cut, " + clause, TODAY)
                self.assertEqual(intent, dict(issues=[], colour="black", blue_cut=True, budget_paise=limit))
        for text in ("under 2000.001 total", "combined budget ₹2,00", "under 2k total, below 1500"):
            self.assertTrue(parse(text, TODAY)["issues"])

    def test_frame_only_budget_cannot_be_taken_as_an_all_in_cap(self):
        for text in ("Frame-only budget ₹1800", "black glasses, under 1800 for the frame only",
                     "frame budget under 1800 with blue cut", "up to ₹2,000 excluding lenses"):
            with self.subTest(text=text):
                self.assert_hint(text, "total budget")

    def test_size_words_cannot_substitute_for_measurements(self):
        for text, term in (("kids' glasses in Pune", "child"), ("for my child", "child"),
                           ("petite face", "measured face width"), ("petite frames", "bridge")):
            with self.subTest(text=text):
                intent = self.assert_hint(text, term)
                for field in ("size", "width_mm", "bridge_mm"):
                    self.assertNotIn(field, intent)
        self.assertEqual(parse("wide face", TODAY), {"issues": [], "size": "wide"})

    def test_explicit_index_is_never_stripped_to_match_a_supported_pair(self):
        for text in ("1.67 high index", "high-index lenses", "index 1.6", "lens index 1.60",
                     "1.74 lenses", "1.67 lens"):
            with self.subTest(text=text):
                intent = self.assert_hint("Rimless glasses with " + text, "lens index")
                self.assertEqual(intent["rim"], "rimless")

    def test_unknown_offers_remain_blocked_and_codes_are_not_echoed(self):
        for form in ("coupon", "promo code", "voucher", "discount code"):
            with self.subTest(form=form):
                intent = self.assert_hint(f"Black frame, apply {form} PRIVATE20", "coupon")
                self.assertNotIn("private20", str(intent).lower())
                self.assertNotIn("use_member_offer", intent)
        self.assertEqual(parse("use my existing Gold membership", TODAY),
                         {"use_member_offer": True, "issues": []})
        self.assertEqual(parse("gold frames", TODAY), {"colour": "gold", "issues": []})

    def test_single_pair_parser_never_splits_a_shared_budget(self):
        for text in ("Two pairs under ₹2,000 total", "BOGO on black glasses", "buy 1 get 1",
                     "buy one get one free", "2 frames combined under ₹2,000"):
            with self.subTest(text=text):
                self.assert_hint(text, "one pair")

    @patch("eyewear.chat_model._shape")
    def test_vague_query_needs_one_local_question_without_guessing_an_add_on(self, model):
        intent = self.assert_hint(CODING, "total budget")
        self.assertEqual(set(intent), {"issues"})
        self.assertEqual(intent["issues"][0].count("?"), 1)
        self.assertIn("optional", intent["issues"][0])
        self.assertNotIn("budget", self.assert_hint(CODING + " under 2k", "coding")["issues"][0])
        self.assertIsNone(rephrase(CODING, TODAY, "local-test:1b"))
        model.assert_not_called()

    def test_live_quote_accepts_a_concrete_rewrite_without_buying_a_coating(self):
        store = Store(clock=lambda: 0.0)
        self.addCleanup(store.close)
        sid, _ = store.request(None, "GET", "/api/state")
        _, blocked = store.request(sid, "POST", "/api/quote", {"text": CODING})
        self.assertEqual(blocked["status"], "clarify")
        self.assertEqual(len(blocked["questions"]), 1)
        self.assertNotIn("quote_id", blocked)
        _, quote = store.request(sid, "POST", "/api/quote",
                                 {"text": "Black rectangles up to ₹2,000 total"})
        self.assertEqual(quote["status"], "cart")
        self.assertFalse(quote["cart"]["blue_cut"])
        self.assertLessEqual(quote["cart"]["pricing"]["total_paise"], 200000)
        self.assertIsNone(store.request(sid, "GET", "/api/cart")[1]["cart"])


if __name__ == "__main__":
    unittest.main()

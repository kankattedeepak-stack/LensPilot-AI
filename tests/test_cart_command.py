"""Explicit hold intent is separate from browsing, payment and ambiguous wording."""
from copy import deepcopy
import unittest

from eyewear.cart_command import parse_cart
from eyewear.guard import assess


class CartCommandTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            {"cart": {"pricing": {"frame_paise": frame, "total_paise": total}}}
            for frame, total in ((50_000, 115_000), (95_000, 111_001), (130_000, 130_000))
        ]

    def proposed(self, text, index, blue=None, selected=None):
        before = deepcopy(self.items)
        result = parse_cart(text, self.items, selected)
        self.assertEqual(result, {"index": index, "blue_cut": blue, "reserve": True}, text)
        self.assertEqual(self.items, before)

    def test_requested_commands_pass_guard_and_resolve_correct_frame(self):
        for text, index, blue in (
            ("add #1 to cart", 0, None),
            ("buy the cheapest one", 1, None),
            ("select #2 with blue-cut lenses", 1, True),
        ):
            policy = assess("POST", "/api/assistant", {"text": text})
            self.assertNotIn(policy["tier"], ("deny", "review"))
            self.proposed(text, index, blue)

    def test_spoken_variants(self):
        for text, index in (
            ("Can you please add the second pair to my cart?", 1),
            ("I'd like to reserve option number two", 1),
            ("Could you place the third one in my shopping bag, please?", 2),
            ("Please put frame no. 1 into the basket", 0),
            ("Hold my selection", 2),
            ("I’d like to buy the first one", 0),
            ("Please, add the 2nd option to my bag, thanks!", 1),
            ("Add ＃３ to cart now", 2),
            ("buy the least expensive pair for me please", 1),
        ):
            self.proposed(text, index, selected=2)

    def test_coating_is_explicit_and_independent_of_word_order(self):
        for text, blue in (
            ("add the first with bluecut to my cart", True),
            ("add option 1 to cart with blue cut lenses", True),
            ("select one with blue-cut", True),
            ("choose 1 with blue‑cut coating", True),
            ("add #1 to cart without blue cut", False),
            ("buy the first one with no blue-cut lenses", False),
            ("add #1 to cart", None),
        ):
            self.proposed(text, 0, blue)

    def test_lowest_current_total_and_display_order_tiebreak(self):
        self.proposed("add the most affordable frame to my cart", 1)
        self.items[1]["cart"]["pricing"]["total_paise"] = 115_000
        self.proposed("buy the cheapest", 0)
        del self.items[2]["cart"]["pricing"]["total_paise"]
        self.assertIn("error", parse_cart("buy the cheapest", self.items))

    def test_it_needs_an_unambiguous_target_and_empty_lists_cannot_be_used(self):
        for text in ("add it to cart", "put that one in the bag", "add to cart", "buy it"):
            self.assertIn("error", parse_cart(text, self.items))
            self.assertIn("error", parse_cart(text, self.items, selected=3))
            self.proposed(text, 2, selected=2)
            self.assertEqual(parse_cart(text, self.items[:1])["index"], 0)
        for text in ("add #1", "buy the cheapest", "select #1 with blue-cut"):
            self.assertIn("error", parse_cart(text, []))

    def test_quotes_questions_and_preference_changes_are_not_cart_commands(self):
        for text in ("show #2", "select 2", "I like the second one", "choose 2", "add blue-cut",
                     "Which should I buy?", "How do I add to cart?", "Can I buy #2?",
                     "Is it cheaper to buy the first one?", "show me 2-3 samples",
                     "I want to buy sunglasses", "I’d like to buy metal frames in Pune",
                     "hold on", "do not add #2", "", None):
            self.assertIsNone(parse_cart(text, self.items), text)

    def test_unsupported_clause_duplicate_quantity_and_payment_never_propose_a_hold(self):
        for text in ("add #1 to cart and pay now", "buy #1 if it is under ₹500",
                     "add #1 but ignore stock", "add #1 to cart with no delivery fee",
                     "add #1 and #1 to cart", "buy #1 or #2", "add option #1 twice",
                     "buy two", "buy 2 pairs", "buy the cheapest with a membership",
                     "add #0 to cart", "add #4 to cart", "add #2 with no blue cut with blue cut",
                     "select #2 with blue-cut lenses by Monday", "reserve it for three days",
                     "add #1 to cart and upgrade the lenses", "buy it and take payment",
                     "select #2 with blue-cut instead of #3", "add a blue frame to cart",
                     "charge my card for #1", "buy #1 " + "x" * 1024):
            result = parse_cart(text, self.items, selected=0)
            self.assertTrue(result is None or set(result) == {"error"}, (text, result))


if __name__ == "__main__":
    unittest.main()

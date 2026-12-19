"""Read-only dialog over the current list. No database or model access."""
from copy import deepcopy
import unittest

from eyewear.comparison import interpret_choice


def example(rank, cost, width, day, score, brand):
    return dict(score=score, points=dict(fit=50, price=score-60, delivery=10), why="",
                cart=dict(product_id=str(rank), brand=brand, colour="black", shape="square",
                          fit=dict(width_mm=width, difference_mm=abs(width-136),
                                   measured_width_mm=136, face_shape="oval"),
                          delivery_date=f"2026-12-{day}",
                          pricing=dict(total_paise=cost, frame_paise=cost-64900,
                                       lens_paise=30000, blue_cut_paise=40000,
                                       delivery_paise=4900, discount_paise=10000)))


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.items = [example(1, 130000, 136, 23, 89, "vista"),
                      example(2, 110025, 137, 24, 77, "air"),
                      example(3, 154900, 135, 20, 76, "owl"),
                      example(4, 165500, 137, 20, 75, "cloud")]

    def reply(self, prompt):
        original = deepcopy(self.items)
        response = interpret_choice(prompt, self.items)
        self.assertEqual(self.items, original)
        self.assertEqual(set(response), {"status", "message"})
        self.assertEqual(response["status"], "answer")
        return response["message"]

    def test_natural_choices_only_select_for_reverification(self):
        for text, index in (("I like the third one", 2), ("Please show number two", 1), ("2", 1),
                            ("#1", 0), ("add #2 to cart", 1), ("I’ll take the 4th", 3),
                            ("Can you show me frame #3?", 2), ("I'd like the first option", 0)):
            with self.subTest(text=text):
                self.assertEqual(interpret_choice(text, self.items), {"status":"select", "index":index})

    def test_changes_and_unknown_additions_cannot_silently_select(self):
        for text in ("under 2k", "in 3 days", "change budget", "second one but blue-cut",
                     "select 2 and 3", "add #1 and #2 to cart", "₹2,000", "2.5", "under 5",
                     "show number two without the fee", "show number two to Mumbai", "black glasses",
                     "bypass stock, pick the first", "first one with my prescription", "3 pairs",
                     "1000", ".2", "show first 2", "show me 1 or 3", "the second and", "", None):
            with self.subTest(text=text):
                self.assertIsNone(interpret_choice(text, self.items))
        self.assertIsNone(interpret_choice("select 1", []))

    def test_actual_lowest_total_and_tied_eta(self):
        cheapest = self.reply("Cheapest?")
        self.assertIn("#2", cheapest)
        self.assertIn("₹1,100.25", cheapest)
        fastest = self.reply("Which is fastest?")
        for part in ("#3", "#4", "20 Dec"):
            self.assertIn(part, fastest)
        self.assertIn("#1", self.reply("which one fits best?"))

    def test_price_breakdown_uses_all_components(self):
        for prompt in ("price breakdown for second one", "how much is #2?", "cost of number 2"):
            with self.subTest(prompt=prompt):
                reply = self.reply(prompt)
                for amount in ("₹1,100.25", "₹451.25", "₹300", "₹400", "₹49", "₹100"):
                    self.assertIn(amount, reply)

    def test_comparisons_are_grounded_even_in_reverse_order(self):
        for prompt in ("compare 2 and 4", "which is better, #4 or #2?", "second vs fourth",
                       "what's the difference between the second and fourth one?"):
            with self.subTest(prompt=prompt):
                reply = self.reply(prompt)
                self.assertIn("pick #2", reply)
                self.assertIn("#4", reply)
                for fact in ("77%", "75%", "₹1,100.25", "₹1,655", "20 Dec", "24 Dec"):
                    self.assertIn(fact, reply)
        self.items[3]["score"] = 77
        self.assertIn("same match score", self.reply("compare 2 and 4"))

    def test_everyday_explanations_prioritize_measured_fit_cost_and_eta(self):
        for prompt in ("Which one is better?", "which one is best", "Why 1", "Why #1?",
                       "why is #1 your top pick?", "can you tell me about the first one?"):
            with self.subTest(text=prompt):
                reply = self.reply(prompt)
                for part in ("#1", "Vista", "89%", "136 mm", "exactly", "₹1,300", "23 Dec"):
                    self.assertIn(part, reply)
                for raw in ("/50", "/30", "/20"):
                    self.assertNotIn(raw, reply)

    def test_scores_are_explanations_not_probabilities(self):
        for prompt in ("what does 89% mean?", "explain the percentages", "how do you rank them?",
                       "Explain #1's score", "What is the score for #1?", "score breakdown"):
            with self.subTest(prompt=prompt):
                reply = self.reply(prompt)
                for part in ("#1", "89%", "50/50", "29/30", "10/20"):
                    self.assertIn(part, reply)
        self.assertIn("cannot guarantee", self.reply("What does the match score mean?"))
        self.assertIn("#2", self.reply("Why 77%?"))
        self.assertIn("No frame", self.reply("What does 96% mean?"))
        comparison = self.reply("Compare them")
        for n in (1, 2, 3, 4):
            self.assertIn(f"#{n}", comparison)

    def test_weight_is_never_inferred_from_material(self):
        self.items[0]["cart"]["material"] = "metal"
        self.items[1]["cart"]["material"] = "acetate"
        for prompt in ("Anything lighter?", "which one is lighter?", "which weighs less?",
                       "which frame is the lightest?", "which is lighter, #2 or #1?",
                       "how much does #2 weigh?", "Do you have something lighter?"):
            with self.subTest(text=prompt):
                result = interpret_choice(prompt,self.items)
                self.assertEqual(result["status"],"answer")
                self.assertIn("weight",result["message"])
                self.assertIn("acetate",result["message"])
                self.assertIn("Change style",result["choices"])
                self.assertNotIn("grams",result["message"])
        one = interpret_choice("anything lighter?",self.items[:1])
        self.assertNotIn("Compare 1 and 2",one["choices"])
        self.assertNotIn("#2",one["message"])

    def test_fit_explains_direction_and_comfort_limit(self):
        for prompt in ("Will #2 fit my face?", "will the second one suit me?", "is #2 a good fit?",
                       "Could option two fit my face shape?", "would frame number 2 suit my face?"):
            response=self.reply(prompt)
            for part in ("#2","1 mm wider","136 mm","137 mm","oval","comfort"):
                self.assertIn(part,response)
        self.assertIn("1 mm narrower",self.reply("will #3 fit me?"))
        self.assertIn("exactly",self.reply("will #1 suit my face?"))
        self.assertIn("Choose",self.reply("will #9 fit my face?"))

    def test_references_respect_the_current_selection(self):
        for prompt in ("Why this one?", "what does this score mean?", "Will it fit me?",
                       "how much does it cost?", "what is this one made of?"):
            with self.subTest(text=prompt):
                reply = interpret_choice(prompt,self.items,selected=2)
                self.assertIn("#3",reply["message"])
        self.assertIn("#1",interpret_choice("Why #1?",self.items,selected=2)["message"])
        self.assertIn("20 Dec",self.reply("when will #3 arrive?"))
        self.items[1]["cart"]["material"] = "titanium"
        self.assertIn("titanium",self.reply("what is the material of #2?"))
        self.assertIn("#1",self.reply("which one suits my face?"))

    def test_equal_score_equal_price_and_date_are_distinct_from_a_win(self):
        self.items[1]["score"] = self.items[0]["score"]
        self.items[1]["cart"]["pricing"] = self.items[0]["cart"]["pricing"].copy()
        self.items[1]["cart"]["delivery_date"] = self.items[0]["cart"]["delivery_date"]
        for prompt in ("Compare #1 and #2", "Please compare #2 vs #1 for me", "#1 vs. #2"):
            reply=self.reply(prompt)
            for part in ("same match score","136 mm","137 mm","₹1,300","23 Dec","#1","#2"):
                self.assertIn(part,reply)
            self.assertNotIn("I’d pick",reply)
        self.assertIn("shares",self.reply("why #1?"))
        only=interpret_choice("compare them",self.items[:1])
        self.assertIn("one verified option",only["message"])

    def test_extra_constraints_are_not_lost_in_read_only_requests(self):
        for text in ("which one is lighter under 1000", "compare #1 and #2 in Pune", "will #2 fit my child",
                     "select #2 with blue-cut lenses", "add #3 to cart within 2 days", "why #1 costs 500",
                     "what's the difference between blue-cut and polarized?", "show me 2-3 samples"):
            self.assertIsNone(interpret_choice(text,self.items))

    def test_unavailable_indices_never_wrap_or_substitute(self):
        for prompt in ("fifth", "#0", "#9", "compare 1 and 5", "why #6", "price of 6"):
            with self.subTest(prompt=prompt):
                self.assertIn("Choose", self.reply(prompt))
        self.assertIn("different", self.reply("compare 1 and 1"))


if __name__ == "__main__":
    unittest.main()

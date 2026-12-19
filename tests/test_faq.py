import unittest

from eyewear.faq import answer


class FAQTests(unittest.TestCase):
    def test_offline_paraphrases(self):
        cases = {
            "How much does blue-cut cost?": "₹400",
            "How much do single-vision lenses cost?": "₹300",
            "Are there extra fees?": "₹49",
            "How long will my reservation last?": "120 seconds",
            "Is my stock reserved?": "quote",
            "What measurements are needed?": "face width",
            "How do I know my size?": "3 mm",
            "Do I need membership?": "optional",
            "What is the member discount?": "₹250",
            "Are progressive lenses supported?": "unsupported",
            "Do you support blue-cut lenses?": "single vision",
            "What is the cutoff for delivery?": "2 PM IST",
            "How long does shipping take?": "warehouse",
            "What are your supported cities?": "Bengaluru",
            " WHERE DO YOU DELIVER? ": "Pune",
        }
        for q, expected in cases.items():
            with self.subTest(q=q):
                self.assertIn(expected, answer(q) or "")

    def test_no_authority_for_ordering_or_advice(self):
        for q in (
            None, "", "Do you?", "hi", "show blue glasses", "What is your returns policy?",
            "What price for black frames?", "How much are lenses under ₹1500?", "Do you ship to Pune?",
            "How long for delivery by Friday?", "Get black frames", "Can you add membership?",
            "Can you reserve stock?", "Can I get single vision lenses?", "Where is my order?",
            "How does delivery work for membership?", "How do I check fit and stock?", "How long is a hold? What is the price?",
            "How long does shipping take or is membership required?", "How do I treat astigmatism?",
            "What is my SPH?", "How much are lenses for OD -2?", "What is delivery? My number is 999999",
            "What is the frame size for a wide face?", "Black rectangle frames under Rs 2,000 in Pune.",
        ):
            with self.subTest(q=q):
                self.assertIsNone(answer(q))


if __name__ == "__main__":
    unittest.main()

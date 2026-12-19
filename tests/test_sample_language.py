"""Display counts must never become shopping constraints or cart quantities."""
from datetime import date
import unittest

from eyewear.phrases import interpret
from eyewear.sample_language import parse_samples


class SampleLanguageTests(unittest.TestCase):
    def expect(self, *requests, limit=5, more=False, terms=""):
        for request in requests:
            with self.subTest(request=request):
                self.assertEqual(parse_samples(request),
                                 {"limit":limit, "more":more, "terms":terms})

    def test_ranges_choose_the_upper_count(self):
        self.expect("show me 2-3 samples", "show me 2–3 samples",
                    "could you show me 2 — 3 sample frames?",
                    "I want to see 2 to 3 examples", "Show me two or three photos",
                    "2‑3 samples", "Show me 2 or 3", "give me two to three samples", "show me some 2 3 samples",
                    "Can I see 2-3 of them?", limit=3)

    def test_photos_and_casual_phrases(self):
        self.expect("show samples", "samples?", "sample", "a handful of examples",
                    "can I see some pictures?", "show me some frames",
                    "show me photos of these", "let me see some pics",
                    "Please show me some options", "show me some examples please",
                    "can you please show us the designs?", "hey, show me the images",
                    "can you share some sample photos", "give me some suggestions",
                    "can i see some of them", "could you show me the matches again?")
        self.expect("show me a sample", "can I see an example", limit=1)
        self.expect("may I see a couple of them?", "a couple of samples", limit=2)
        self.expect("give me a few examples", "show me the first 3", "show the top three options",
                    "I'd like a few samples", limit=3)
        self.expect("show me 20 options", "show me twelve samples", limit=10)

    def test_existing_filters_and_verified_only_references(self):
        self.expect("show only verified options", "show verified frames", "can i see some matching samples?",
                    "show me samples within my budget", "show me some verified products",
                    "give me options that match my requirements")
        self.expect("show me 2–3 samples within my budget", limit=3)
        self.expect("give me three verified samples under 1000", limit=3,terms="under 1000")

    def test_more_means_new_products(self):
        self.expect("show more", "more options", "any other designs?",
                    "can i see more pictures", "some other examples", "any alternatives?",
                    "show me some different frames", more=True)
        self.expect("show 3 more", "give me three other options",
                    "show me two or three more samples", "three more",
                    "next three", "a few more examples", more=True, limit=3)
        self.expect("another sample", "show another one", more=True, limit=1)

    def test_hinglish(self):
        self.expect("mujhe 2-3 samples dikhao", "do teen samples dikhao",
                    "do ya teen options dikhao",
                    "mujhe teen photos dikha do", limit=3)
        self.expect("kuch aur options dikhao", "aur designs dikhao na", more=True)
        self.expect("mujhe do aur samples dikhao", limit=2, more=True)

    def test_budget_eta_and_measurements_survive(self):
        self.expect("show me 3 black sunglasses under 1500", limit=3, terms="black sunglasses under 1500")
        self.expect("show me 2 samples of black sunglasses under 1500 in new delhi within 4 days",
                    limit=2, terms="black sunglasses under 1500 in new delhi within 4 days")
        self.expect("show me samples in 2-3 days", terms="in 2-3 days")
        self.expect("some examples for a wide face", terms="a wide face")
        self.expect("show me options in New Delhi", terms="in new delhi")
        self.expect("show me samples under ₹2,000", terms="under ₹2,000")
        self.expect("show 3 options without blue-cut", limit=3, terms="without blue-cut")
        self.expect("give me 2 examples with bridge 19 mm", limit=2, terms="with bridge 19 mm")
        self.expect("show me 2-3 black ones", limit=3, terms="black")
        self.expect("show me 3 black samples", limit=3, terms="black")
        self.expect("show me some samples under 2k without blue-cut",
                    terms="under 2k without blue-cut")
        self.expect("show me samples but not black", terms="but not black")
        self.expect("show me 2 samples with unknown filters", limit=2, terms="with unknown filters")
        sample = parse_samples("can you show me 2–3 samples of black sunglasses under 1500 in Bengaluru within 4 days?")
        part = interpret(sample["terms"], "results", date(2026,12,19))
        self.assertEqual(part["intent"], {"issues":[], "classification":"sunglasses",
                        "colour":"black", "budget_paise":149999, "city":"bengaluru",
                        "deadline":"2026-12-23","max_eta_days":4})

    def test_other_actions_are_not_browsing(self):
        for text in ("I want sunglasses", "can you show me sunglasses?", "show 2", "show me 3",
                     "Show me the second one", "show me the first one", "show me the best one", "show frame 2", "select #1", "Why #1?",
                     "compare 1 and 2", "I want 2 pairs", "I want to buy 3 sunglasses",
                     "add these samples to the cart", "try sample shopper", "Demo fit",
                     "use my sample profile", "sample fit", "don't show samples",
                     "no more samples", "2 days", "any style", "no budget limit",
                     "no deadline", "cheaper options", "show me cheaper ones",
                     "₹1,500", "139 mm", "5 days", None, "", 2, "x"*1025):
            with self.subTest(text=text):
                self.assertIsNone(parse_samples(text))


if __name__ == "__main__":
    unittest.main()

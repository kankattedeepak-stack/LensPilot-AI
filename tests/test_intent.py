import unittest
from datetime import date

from eyewear.intent import parse

SATURDAY = date(2026, 12, 19)
FRIDAY = date(2026, 12, 25)
RX = "OD SPH -2 CYL -1 AXIS 90 OS SPH -1 CYL 0 AXIS 0 PD 62 mm"


class IntentTests(unittest.TestCase):
    def test_photo_measurement_decimals_never_match_only_the_fraction(self):
        for text in ("131.5 mm face", "face width 131.5mm", "face width is 131.50 mm"):
            self.assertEqual(parse(text, SATURDAY), {"issues": [], "width_mm": 131.5})
        for text in ("131.555 mm face", "132.1.5mm face", "131,5 mm face", ".5 mm face"):
            self.assertTrue(parse(text, SATURDAY)["issues"], text)
            self.assertNotIn("width_mm", parse(text, SATURDAY))

    def test_original_prompt(self):
        query = ("Black rectangle frames for a wide face, under Rs 2,000, "
                 "blue-cut lenses, delivered to Pune by Friday.")
        self.assertEqual(parse(query, SATURDAY), {
            "colour": "black", "shape": "rectangle", "size": "wide",
            "budget_paise": 199999, "blue_cut": True, "city": "pune",
            "deadline": "2026-12-25", "max_eta_days": 6, "issues": [],
        })

    def test_money_in_paise(self):
        for text, expected in [
            ("at most ₹1,540.02", 154002), ("under Rs. 1,540.02", 154001),
            ("up to 2k", 200000), ("less than 2.5k", 249999),
            ("my budget is INR 1,00,000", 10000000), ("≤₹1700", 170000),
            ("budget under ₹2100", 209999), ("no more than 2200 rupees", 220000),
            ("under 2.5k", 249999), ("under 2.5 k INR", 249999),
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse(text, SATURDAY), {"issues": [], "budget_paise": expected})

    def test_everyday_phrasing(self):
        examples = [
            "A pair of black rectangular frames in Pune, Rs 2k max, delivered by Fri.",
            "Please find me some black rectangular specs for my wide face. "
            "Must reach Pune by Friday, below 2k including blue-cut.",
            "I have a wide face and I would like a black rectangle under 2k "
            "including blue cut lenses to Pune by Friday",
        ]
        for i, text in enumerate(examples):
            with self.subTest(text=text):
                intent = parse(text, SATURDAY)
                self.assertFalse(intent["issues"])
                self.assertEqual(intent["budget_paise"], 200000 if i == 0 else 199999)
                self.assertEqual(intent["deadline"], "2026-12-25")
                self.assertEqual(intent["shape"], "rectangle")
                self.assertEqual(intent["city"], "pune")

    def test_malformed_amounts_are_not_truncated(self):
        for text in ("under ₹2,00", "under ₹", "under INR 2,0,00", "under 2.0001", "up to 2.000"):
            with self.subTest(text=text):
                result = parse("black frames " + text, SATURDAY)
                self.assertTrue(result["issues"])
                self.assertNotIn("budget_paise", result)

    def test_dates(self):
        for text, expected in [
            ("by Friday", 0), ("by today", 0), ("before Sunday", 1),
            ("within 7 days", 7), ("by 2027-01-01", 7), ("tomorrow", 1),
        ]:
            with self.subTest(text=text):
                intent = parse(text, FRIDAY)
                self.assertFalse(intent["issues"])
                self.assertEqual(intent["max_eta_days"], expected)
        self.assertEqual(parse("before 2026-12-24", SATURDAY)["deadline"], "2026-12-23")

    def test_independent_lens_and_frame_preferences(self):
        for text, expected in [
            ("blue-cut", {"blue_cut": True}), ("without blue light blocking", {"blue_cut": False}),
            ("no blue cut", {"blue_cut": False}), ("Rx glasses", {"lens_kind": "single_vision"}),
            ("Can you show me frames? My face is wide.", {"size": "wide"}),
            ("blue frames with blue-cut lenses", {"colour": "blue", "blue_cut": True}),
            ("no prescription, no blue-cut", {"lens_kind": "plano", "blue_cut": False}),
            ("zero power", {"lens_kind": "plano"}), ("single vision", {"lens_kind": "single_vision"}),
            ("round frames for a wide oval face", {"face_shape": "oval", "shape": "round", "size": "wide"}),
            ("black rectangles in Pune", {"colour": "black", "shape": "rectangle", "city": "pune"}),
            ("a pair of gray titanium cat-eye glasses to Bangalore",
             {"colour": "grey", "material": "titanium", "shape": "cat eye", "city": "bengaluru"}),
            ("Lenskart Air half-rim medium", {"brand": "lenskart air", "rim": "half rim", "size": "medium"}),
            ("Vincent Chase Online dark gunmetal stainless steel geometric sunglasses",
             {"brand": "vincent chase", "colour": "dark gunmetal", "material": "stainless steel",
              "shape": "geometric", "classification": "sunglasses"}),
            ("John Jacobs clubmaster TR90 eyeglasses",
             {"brand": "john jacobs", "shape": "clubmaster", "material": "tr90", "classification": "eyeframe"}),
            ("brand BRANDED shiny transparent pink non-metal",
             {"brand": "branded", "colour": "shiny transparent pink", "material": "non-metal"}),
            ("extra wide frames", {"size": "extra wide"}),
            ("an extra-narrow fit", {"size": "extra narrow"}),
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse(text, SATURDAY), {"issues": [], **expected})

    def test_membership_consent(self):
        self.assertEqual(parse("no membership", FRIDAY), {"issues": [], "use_member_offer": False})
        self.assertEqual(parse("use my existing membership", FRIDAY), {"issues": [], "use_member_offer": True})
        self.assertEqual(parse("no offers", FRIDAY), {"issues": [], "use_offers": False})
        self.assertEqual(parse("gold glasses", FRIDAY), {"issues": [], "colour": "gold"})

    def test_dimensions(self):
        self.assertEqual(parse("frame width 138 mm for face width 140 mm", SATURDAY),
                         {"issues": [], "width_mm": 140, "frame_width_mm": 138})
        self.assertEqual(parse("140 mm frame width", SATURDAY), {"issues": [], "frame_width_mm": 140})
        for text in ("face width 145 mm, temple 145 mm, bridge 18 mm, lens width 52 mm",
                     "145mm face, 145mm temple length, 18mm bridge, 52mm lens"):
            self.assertEqual(parse(text, SATURDAY), {
                "issues": [], "width_mm": 145, "temple_mm": 145, "bridge_mm": 18, "lens_mm": 52,
            })

    def test_rx(self):
        self.assertEqual(parse(RX, SATURDAY), {
            "issues": [], "lens_kind": "single_vision",
            "rx": {"right": {"sph": -2.0, "cyl": -1.0, "axis": 90},
                   "left": {"sph": -1.0, "cyl": 0.0, "axis": 0},
                   "pd_mm": 62.0, "astigmatism": True},
        })
        intent = parse("left: SPH +0.25, CYL −0.50, AXIS 120°; right SPH 0 CYL 0 AXIS 0 PD 63.5", FRIDAY)
        self.assertFalse(intent["issues"])
        self.assertEqual(intent["rx"]["left"]["cyl"], -0.5)
        self.assertEqual(intent["rx"]["pd_mm"], 63.5)

    def test_unsupported_and_conflicting_inputs_block(self):
        for text in [
            "", "a" * 1025, "black or red", "black and red", "not black", "no red frames",
            "wide and extra wide", "blue lenses", "anti-glare", "contact lenses", "to Goa by Friday",
            "eyeglasses and sunglasses", "branded black frames",
            "buy membership", "no offers, use my membership", "under 1000, under 2000",
            "budget -5", "frame width 0 mm", "under 2,00", "up to 2.501", "₹1540", "by Friday or Saturday",
            "before today", "by 2026-02-29", "next Friday", "before 2026-01-01", "Pune and Delhi",
            "PD 62", "OD SPH -1 CYL -0.5 AXIS 90", RX + " no astigmatism", RX + " zero power",
            RX + " PD 63 mm", "zero power prescription", "use my coupon HACK2026",
        ]:
            with self.subTest(text=text):
                self.assertTrue(parse(text, SATURDAY)["issues"])


if __name__ == "__main__":
    unittest.main()

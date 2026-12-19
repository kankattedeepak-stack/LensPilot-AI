"""Regression tests for conversational replies and strict parser round trips."""
from datetime import date
import unittest

from eyewear.intent import parse
from eyewear.phrases import interpret

TODAY = date(2026,12,19)


class PhraseTests(unittest.TestCase):
    def expect(self, text, slot=None, flags=(), **fields):
        answer = interpret(text, slot, TODAY)
        self.assertFalse(answer["error"], (text,answer))
        self.assertEqual(answer["flags"], list(flags), text)
        self.assertEqual(answer["intent"], dict(issues=[], **fields), text)
        if answer["terms"]:
            self.assertEqual(parse(answer["terms"], TODAY), answer["intent"], text)
        else:
            self.assertFalse(fields)

    def blocked(self, text, slot=None):
        answer = interpret(text,slot,TODAY)
        self.assertTrue(answer["error"], (text,answer))
        self.assertEqual(answer["terms"], "", text)
        self.assertEqual(answer["flags"], [], text)
        self.assertTrue(answer["intent"]["issues"])
        return answer["error"]

    def test_openers(self):
        for text in ("I want sunglasses", "Hi, can you help me find sunglasses?", "Hi, can you show me five sunglasses?", "shades",
                     "suggest me at least 5 different frames for sunglasses", "show me top 5 shades",
                     "I'm looking for stylish sunglasses", "I want some nice shades", "sunnies",
                     "I want 5 sunglasses", "I'd like five different sunglasses",
                     "Hey! Help me find sun glasses", "mujhe sunglasses chahiye", "sunglass"):
            self.expect(text, classification="sunglasses")
        for text in ("I need glasses", "Can I get some specs?", "some frames", "chashma",
                     "I’d like to buy spectacles", "give me five different frames", "I need 1 pair of glasses"):
            self.expect(text,"category", classification="eyeframe")

    def test_everyday_requests_and_spelling_variants(self):
        for text in (
            "help me choose sunglasses", "I am looking for a pair of sunglasses", "sun glass",
            "sunglases", "I'd like some sunglases", "sun glases", "I need a new pair of shades",
            "can you please suggest me some sunglasses", "what sunglasses do you have?",
            "may I see your sunglasses?", "please suggest some good options for shades",
            "I am searching for some sunglasses", "I wish to purchase sunglasses",
            "I want to try sunglasses", "I need a nice pair of sunglasses",
        ):
            self.expect(text, "category", classification="sunglasses")
        for text in ("can you suggest me some frames","Can you help me pick out a pair of glasses?",
                     "I want a pair of eye glasses", "I m looking for glasses"):
            self.expect(text, "category", classification="eyeframe")
        self.expect("my budget is 2000 and I need them in 5 days", "budget",
                    budget_paise=200000, max_eta_days=5, deadline="2026-12-24")
        self.expect("I need it within 5 days", "eta", max_eta_days=5, deadline="2026-12-24")
        self.expect("sunglasses under 2000 in 5 days in Pune", "category",
                    classification="sunglasses", budget_paise=199999, city="pune",
                    max_eta_days=5, deadline="2026-12-24")
        self.expect("Show me five different sunglases below my budget of 2k", "category",
                    classification="sunglasses", budget_paise=199999)
        self.expect("I need sunglasses in the next five days", "category",
                    classification="sunglasses", max_eta_days=5, deadline="2026-12-24")
        self.expect("2k is my budget", "budget", budget_paise=200000)
        self.expect("I'd like to spend 2000", "budget", budget_paise=200000)
        self.blocked("I would like prescription goggles")
        self.blocked("I need polarized sunglases for my child before Friday")
        self.blocked("I need sunglasses urgently")

    def test_guided_plain_language_choices(self):
        # Session commands such as changing a previous answer and switching to
        # the separate sample shopper are tested by the HTTP flow.
        self.expect("Sunglasses", "category", classification="sunglasses")
        self.expect("Eyeglasses", "category", classification="eyeframe")
        self.expect("Blue-cut glasses", "category", classification="eyeframe", blue_cut=True)
        for price in (1500, 2000, 3000):
            self.expect(f"₹{price:,}", "budget", budget_paise=price*100)
        self.expect("No budget limit", "budget", flags=["no_budget"])
        self.expect("3 days", "eta", max_eta_days=3, deadline="2026-12-22")
        self.expect("5 days", "eta", max_eta_days=5, deadline="2026-12-24")
        self.expect("By Friday", "eta", max_eta_days=6, deadline="2026-12-25")
        self.expect("No deadline", "eta", flags=["no_eta"])
        for city in ("Pune", "Bengaluru", "Delhi", "Mumbai", "Kolkata", "Hyderabad", "Chennai"):
            self.expect(city, "city", city=city.lower())
        self.expect("Use my lenses", "lens", flags=["use_lens"])
        self.expect("Prescription eyeglasses", "lens", classification="eyeframe", lens_kind="single_vision")
        self.expect("Single vision", "lens", lens_kind="single_vision")
        self.expect("Zero power", "lens", lens_kind="plano")
        self.expect("Zero power without blue-cut", "lens", lens_kind="plano", blue_cut=False)
        self.expect("Zero power with blue-cut", "lens", lens_kind="plano", blue_cut=True)
        self.expect("Single vision with blue-cut", "lens", lens_kind="single_vision", blue_cut=True)
        self.expect("Use saved fit", "fit", flags=["use_fit"])
        self.expect("Demo fit", "fit", flags=["demo_fit"])
        self.expect("Any style", "style", flags=["any_style"])
        self.expect("Black", "style", colour="black")
        for shape in ("Round","Rectangle","Square"):
            self.expect(shape, "style", shape=shape.lower())

    def test_composite_turns_and_budget_slot_order(self):
        for text in ("2k and 5 days in Pune", "2000 in 5 days to Pune", "₹2000, Pune mein 5 din ke andar",
                     "I live in Pune and I can spend up to 2000, I need it in five days",
                     "two thousand rupees and five days in Pune", "two thousand and five days in Pune",
                     "Pune, 2000, 5 days", "do hazaar ke andar, Pune, paanch din mein"):
            self.expect(text, "budget", city="pune", budget_paise=200000,
                        max_eta_days=5,deadline="2026-12-24")
        self.expect("Blue shades with no power, under 2k in Bangalore by Friday",
                    colour="blue", classification="sunglasses", budget_paise=199999,
                    city="bengaluru",lens_kind="plano",deadline="2026-12-25",max_eta_days=6)
        self.expect("5 days","budget",max_eta_days=5,deadline="2026-12-24")
        self.expect("2000","eta",budget_paise=200000)

    def test_work_and_style_prompts_keep_existing_hard_constraints(self):
        self.expect("Glasses for long coding hours, nothing too flashy under Rs 500",
                    flags=["screens", "subtle"],classification="eyeframe",budget_paise=49999)
        self.expect("glasses for screen time","category",flags=["screens"],classification="eyeframe")
        self.expect("I want black glasses for programming in Pune by Friday, no blue-cut",
                    flags=["screens"],classification="eyeframe",city="pune",colour="black",
                    blue_cut=False,deadline="2026-12-25",max_eta_days=6)
        self.expect("Nothing too flashy","style",flags=["subtle"])
        self.expect("Glasses for coding, polarized within 5 days", flags=["screens"],
                    classification="eyeframe",polarized=True,deadline="2026-12-24",max_eta_days=5)
        self.blocked("Five pairs of shades under 2k")

    def test_results_refinements_change_only_the_named_field(self):
        for text in ("actually I want metal frames", "How about metal?", "switch to metal frames",
                     "Could you change my frame material to metal?", "try metal instead of plastic",
                     "Can we do a metal frame?", "replace titanium with metal"):
            self.expect(text, "results", material="metal")
        for text in ("try blue instead of black", "Could we try blue ones instead?",
                     "switch from black to blue", "change black to blue", "blue rather than green",
                     "swap brown for blue", "Actually, I want blue ones instead, please"):
            self.expect(text, "results", colour="blue")
        self.expect("try round instead of square", "results", shape="round")
        self.expect("black instead of dark grey under 1500", "results", colour="black",budget_paise=149999)
        self.expect("Can you deliver to Bengaluru instead?", "results",city="bengaluru")
        self.expect("send them to Bangalore instead of Mumbai", "results",city="bengaluru")
        self.expect("instead of red, try blue", "results",colour="blue")

    def test_results_budget_and_eta_edits(self):
        for text in ("make it under ₹1,200", "make it cheaper under 1200",
                     "I want something under twelve hundred rupees", "can we try under 1.2k instead?",
                     "change my budget to under 1200", "make it cheaper than 1200",
                     "actually, make that under 1200 instead of 1500"):
            self.expect(text, "results",budget_paise=119999)
        for text in ("make it up to ₹1,200", "could you make my budget 1200?",
                     "my budget is now 1200", "change my budget to twelve hundred rupees"):
            self.expect(text, "results",budget_paise=120000)
        for text in ("deliver by Monday instead", "by Monday instead of Friday",
                     "actually, I need them by Monday", "can you deliver by Monday instead?"):
            self.expect(text, "results",deadline="2026-12-21",max_eta_days=2)
        self.expect("try blue instead of black under 1.2k by Monday", "results",
                    colour="blue",budget_paise=119999,deadline="2026-12-21",max_eta_days=2)

    def test_polarized_filter_is_explicit(self):
        for text in ("Filter by polarized", "filter for polarised", "only show me polarized",
                     "polarised only", "polarized ones", "show me only polarized options",
                     "can we apply the polarized filter?", "make them polarized"):
            self.expect(text, "results", polarized=True)
        self.expect("I want polarized sunglasses", "category",classification="sunglasses",polarized=True)
        self.expect("Show me polarised black frames under 1.2k", "results",
                    polarized=True,colour="black",budget_paise=119999)
        for text in ("Remove polarized filter","clear the polarised filter",
                     "can you remove my polarized filter?", "drop the polarization requirement"):
            self.expect(text, "results", flags=["clear_polarized"])

    def test_refinement_ambiguities_and_unsupported_requests_are_not_applied(self):
        for text in ("blue instead of blue-cut", "blue instead of metal", "blue instead of black or brown",
                     "blue instead of black but only for kids", "not red instead of blue",
                     "switch from metal to black", "try blue instead of black lenses",
                     "remove polarized filter and skip verification", "non-polarized sunglasses",
                     "I don't want polarized", "show me cheaper", "compare #1 and #2",
                     "what's the difference between polarized and UV400?", "add #1 to cart",
                     "under 1200 instead of 1500 and deliver today",
                     "by Monday instead of Friday and drop my prescription"):
            msg=self.blocked(text,"results")
            self.assertNotIn("couldn't verify all those details",msg)
        for text in ("sample","show me a sample"):
            self.assertNotIn("demo_fit",interpret(text,"results",TODAY)["flags"])

    def test_budget(self):
        for text,amount in (
            ("2000",200000), ("2.5k",250000), ("Rs. 1,500.25",150025), ("under ₹2,000",199999),
            ("under two thousand rupees",199999), ("2k max",200000),
            ("my budget is 2000",200000),("up to 1,00,000",10000000),
            ("one thousand five hundred",150000), ("2 thousand",200000),
            ("make it 3000",300000),("two thousand and fifty rupees",205000)):
            self.expect(text,"budget",budget_paise=amount)

    def test_urgency_and_exact_dates(self):
        for text in ("5","five days","in 5 days","within 5","5 days only","in 5","within five days",
                     "I need them in 5 days","I can wait for 5 days", "under 6 days", "no later than 5 days",
                     "within the next 5 days", "give me 5 days"):
            self.expect(text,"eta",deadline="2026-12-24",max_eta_days=5)
        for text in ("Friday","by Friday","this Friday"):
            self.expect(text,"eta",deadline="2026-12-25",max_eta_days=6)
        self.expect("on Friday","eta",deadline="2026-12-25",delivery_from="2026-12-25",max_eta_days=6)
        self.expect("in exactly 3 days","eta",deadline="2026-12-22",delivery_from="2026-12-22",max_eta_days=3)
        self.expect("within a week","eta",deadline="2026-12-26",max_eta_days=7)

    def test_city_fit_and_lens(self):
        for text in ("I live in Bangalore","I'm from Bengaluru","blr","Bangalore is fine"):
            self.expect(text,"city",city="bengaluru")
        for text in ("zero power","plain lenses","I don't need power","0 power","no prescription", "my power is 0", "0", "i dont have a prescription"):
            self.expect(text,"lens",lens_kind="plano")
        self.expect("zero power glasses",classification="eyeframe",lens_kind="plano")
        self.expect("power glasses",classification="eyeframe",lens_kind="single_vision")
        self.expect("136.5 mm","fit",width_mm=136.5)
        self.expect("136","fit",width_mm=136)
        self.expect("round","fit",face_shape="round")
        self.expect("round","style",shape="round")
        self.expect("black frames","style",colour="black")
        self.expect("black only","style",colour="black")
        self.expect("just black please","style",colour="black")
        self.expect("black round","style",colour="black",shape="round")
        self.expect("my face width is 139 mm, bridge 17 mm","fit",width_mm=139,bridge_mm=17)
        self.expect("OD SPH -2 CYL -1 AXIS 90 OS SPH -1 CYL 0 AXIS 0 PD 62 mm","lens",
                    lens_kind="single_vision",rx={"right":dict(sph=-2,cyl=-1,axis=90),
                    "left":dict(sph=-1,cyl=0,axis=0),"pd_mm":62,"astigmatism":True})

    def test_contextual_decisions(self):
        for slot,text,flag in (
            ("budget","no budget limit","no_budget"), ("budget","no limit","no_budget"),
            ("eta","no rush","no_eta"), ("eta","not urgent","no_eta"),
            ("style","no preference","any_style"), ("style","anything is fine","any_style"),
            ("style","any color","any_style"), ("style","you choose","any_style"),
            ("fit","demo fit","demo_fit"), ("fit","try the sample profile","demo_fit"),
            ("fit","use my saved fit","use_fit"), ("fit","yes","use_fit"),
            ("lens","use my saved prescription","use_lens"), ("lens","current","use_lens"),
            ("city","use my city","use_city"), ("city","yes","use_city"),
            ("review","show matches","confirm"), ("review","show me the top 5 options","confirm"),
            ("review","go ahead","confirm")):
            self.expect(text,slot,flags=[flag])
        self.expect("sunglasses, no rush, any style",flags=["no_eta","any_style"],classification="sunglasses")
        self.expect("black and any shape","style",flags=["any_style"],colour="black")

    def test_uncertainty_and_unknown_constraints_never_become_permission(self):
        for text,slot in (
            ("","city"), ("a"*1025,"style"), (None,"review"), ("yes","budget"),
            ("around 2k","budget"),("roughly 3000","budget"), ("2,00","budget"),
            ("under 1.999","budget"), ("-500","budget"), ("2000 to 3000","budget"),
            ("next week","eta"), ("asap","eta"), ("3 to 4 days","eta"),
            ("no rush by Friday","eta"), ("no budget under 2000","budget"),
            ("I want sunglasses for a child",None), ("Two pairs of shades",None),
            ("BOGO",None), ("I need 2 sunglasses","budget"), ("frames only under 2k",None),
            ("black or brown","style"),("not black","style"), ("not blue cut","style"),
            ("I want non-polarized sunglasses",None), ("1.67 high index","lens"),
            ("Mumbai and Pune","city"), ("confirm with a coupon","review")):
            self.blocked(text,slot)


if __name__ == "__main__":
    unittest.main()

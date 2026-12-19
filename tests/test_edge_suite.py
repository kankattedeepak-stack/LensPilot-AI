"""Adversarial tests for the evaluator, the fixture tariff and the isolated Judge lab."""
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from edge_cases import FixtureStore, demo_bundle, run, score
from edge_fixtures import A, BUDGET, GROUPS, Case, Line, cases
from eyewear.simulate import QUERY
from eyewear.store import Store, StoreError


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.store = FixtureStore(clock=lambda: 0.0)
        self.addCleanup(self.store.close)

    def test_two_pair_text_and_strict_combined_cap(self):
        text = "Two pairs, black and brown up to Rs 1200 total"
        q = demo_bundle(text, hold=True)
        self.assertEqual(q["status"], "held")
        self.assertEqual(q["pairs_held_before_cleanup"], 2)
        self.assertEqual(q["pricing"]["total_paise"], 120000)
        self.assertEqual(q["pricing"]["discount_paise"], 110000)
        self.assertEqual(demo_bundle(text.replace("up to","under"))["reason"], "budget")
        self.assertEqual(demo_bundle(text, with_offer=False)["reason"], "budget")
        self.assertEqual(demo_bundle("2 pairs: black + brown below ₹1,200.01 combined")["status"], "quoted")

    def test_refuse_to_guess_ambiguous_bundle_terms(self):
        for text in ("Two pairs under 500", "Two pairs, black and brown and grey up to 5000 total",
                     "Two pairs, black up to 1200 and brown under 2500 total",
                     "Two pairs, black and brown up to 1500 each",
                     "Two pairs, black and brown under 2000 no offers total",
                     "Two pairs, black and brown with coupon MYCODE under 2000 total"):
            with self.subTest(text=text):
                self.assertEqual(demo_bundle(text)["status"], "clarify")

    def test_alternate_500_rupee_tariff_on_1800_frame(self):
        # This price schedule is local to this isolated unittest process. The
        # service and browser always use their regular 400-rupee coating.
        case = Case(BUDGET, "Test tariff", "Black blue-cut up to ₹2,000, no offers", "budget",
                    (replace(A, price=180000),))
        self.store.prepare(case)
        with ExitStack() as stack:
            for module in ("policy", "engine", "negotiation", "reviewer"):
                stack.enter_context(patch(f"eyewear.{module}.BLUE_CUT_PAISE", 50000))
            blocked = self.store.call("quote", {"text": case.text})
            self.assertEqual((blocked["status"], blocked["reason"]), ("no_match", "budget"))
            self.assertNotIn("quote_id", blocked)
            self.assertEqual(self.store.holds(), [])
            quote = self.store.call("quote", {"text": "Black blue-cut up to ₹2,300, no offers"})
            self.assertEqual(quote["cart"]["pricing"], dict(frame_paise=180000, lens_paise=0,
                blue_cut_paise=50000, delivery_paise=0, discount_paise=0, offer=None, total_paise=230000))
            self.store.call("cart", {"quote_id": quote["quote_id"]})
            self.assertEqual(self.store.holds(), [("A","WH-01")])

    def test_tampered_cart_fields_fail_independent_scoring(self):
        case = Case(BUDGET, "Expected", "Black up to ₹1,200", Line(120000))
        self.store.prepare(case)
        good = self.store.call("quote", {"text": case.text})
        for field, value in (("node", "STORE-PUNE"), ("delivery_date", "2026-12-28"),
                             ("blue_cut", True), ("stock_asof", 0), ("rx_checked", True),
                             ("product_id", "B"), ("fit", {}), ("pricing", {"total_paise": 1})):
            with self.subTest(field=field):
                row, bad = {}, deepcopy(good)
                bad["cart"][field] = value
                with self.assertRaises(AssertionError):
                    score(case, bad, row)
                self.assertTrue(row["returned"] and row["violation"])

    def test_reject_everything_cannot_pass(self):
        with patch("eyewear.store.shop", return_value={"status":"no_match","reason":"budget"}):
            result = run([Case(BUDGET, "Feasible", "Black", Line(120000))])
        self.assertEqual(result["accuracy_pct"], 0)
        self.assertEqual(result["correct_carts"], 0)
        self.assertIsNone(result["rule_violation_rate_pct"])

    def test_first_turn_and_orphan_holds_count_as_exposure(self):
        case = Case(BUDGET, "Early", "Black", Line(120000), first_turn="Black")
        early = run([case])
        self.assertEqual(early["violating_carts"], 1)
        def failed_hold(db, *args, **kwargs):
            db.execute("INSERT INTO holds VALUES ('bad', 'A', 'WH-01', 1000, 'bad')")
            raise RuntimeError("Failure after one hold")
        with patch("edge_cases.reserve_bundle", side_effect=failed_hold):
            partial = run([next(c for c in cases() if c.name == "Both eligible")])
        self.assertEqual(partial["violating_carts"], 1)
        self.assertEqual(partial["rule_violation_rate_pct"], 100)

    def test_empty_fixture_profile_never_uses_reference_customer(self):
        result = run([Case(BUDGET, "No profile", "Black", Line(120000), profile={})])
        self.assertEqual(result["correct_carts"], 0)
        self.assertEqual(result["rows"][0]["error"], "StoreError")

    def test_hidden_cart_counts_even_under_clarify(self):
        case = Case(BUDGET, "No permission", "kids", "?child")
        row = {}
        with self.assertRaises(AssertionError):
            score(case, {"status":"clarify", "questions":["child"], "quote_id":"hidden"}, row)
        self.assertTrue(row["returned"] and row["violation"])

    def test_double_failure_message_never_suggests_a_single_fix(self):
        case = next(c for c in cases() if c.expect == "budget_and_deadline")
        self.store.prepare(case)
        reply = self.store.call("quote", {"text": case.text})
        self.assertIn("budget", reply["message"])
        self.assertIn("date", reply["message"])
        self.assertNotIn("options", reply)
        self.assertEqual(self.store.holds(), [])


class EdgeLabTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(clock=lambda: 0.0)
        self.addCleanup(self.store.close)
        self.sid, _ = self.store.request(None, "GET", "/api/state")

    def call(self, path, body=None, method="POST"):
        return self.store.request(self.sid, method, "/api/"+path, body)[1]

    def test_suite_is_private_and_complete(self):
        q = self.call("quote", {"text": QUERY})
        cart = self.call("cart", {"quote_id": q["quote_id"]})
        report = self.call("edge-cases", {})
        self.assertEqual([g["name"] for g in report["groups"]], list(GROUPS))
        self.assertEqual(report["overall"], {"cases":166, "passed":166})
        self.assertEqual(report["held_singles"], 78)
        self.assertEqual(report["held_bundles"], 4)
        self.assertEqual(report["correct_blocks"], 64)
        self.assertEqual(report["correct_clarifications"], 20)
        self.assertEqual(report["violating_carts"], 0)
        self.assertEqual(self.call("cart", method="GET"), cart)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM holds").fetchone()[0], 1)
        for token in (q["quote_id"], self.sid, "pd_mm", "option_id", "binding"):
            self.assertNotIn(token, json.dumps(report))
        with self.assertRaises(StoreError) as error:
            self.call("edge-cases", {})
        self.assertEqual(error.exception.status, 429)
        self.assertEqual(self.call("rehearse", {})["overall"]["passed"], 19)

    def test_style_memory_can_be_reset_but_cannot_leak_between_sessions(self):
        first = self.call("quote", {"text":"Glasses for long coding hours under Rs 500"})
        self.assertTrue(first["awaiting_style"])
        other, _ = self.store.request(None, "GET", "/api/state")
        _, independent = self.store.request(other, "POST", "/api/quote", {"text":"Black rectangle"})
        self.assertEqual(independent["status"], "cart")
        self.assertNotIn("budget_paise", independent["intent"])
        with self.assertRaises(StoreError):
            self.call("quote", {"text":"Black rectangle", "new_search":"yes"})
        self.assertEqual(self.call("quote", {"text":"Black rectangle", "new_search":True})["status"], "cart")

    def test_cannot_inject_profile_promo_or_custom_cases(self):
        for key in ("profile", "bogo_skus", "text", "case_id", "budget_paise"):
            with self.assertRaises(StoreError) as error:
                self.call("edge-cases", {key: 1})
            self.assertEqual(error.exception.status, 400)

    def test_failed_regression_pauses_new_holds(self):
        q = self.call("quote", {"text":QUERY})
        with patch("eyewear.lab.run_edges", return_value={"overall":{"cases":166,"passed":160}}):
            self.call("edge-cases", {})
        with self.assertRaises(StoreError) as error:
            self.call("cart", {"quote_id": q["quote_id"]})
        self.assertEqual(error.exception.status, 503)
        self.assertIsNone(self.call("cart", method="GET")["cart"])


if __name__ == "__main__":
    unittest.main()

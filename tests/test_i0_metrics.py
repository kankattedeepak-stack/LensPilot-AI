"""Scorer negative controls. No app or labelled evaluation scenario is executed."""
import unittest
from iteration0.metrics import compare_receipt, score


def row(kind="cart", passed=True, duration=10, cpu=5):
    return dict(id="test",kind=kind,passed=passed,severity="none" if passed else "major",
                exposed=int(kind=="cart" and passed), violations=0, calls=1,
                steps=[dict(tool="POST /api/assistant", ms=duration, cpu_ms=cpu,
                            cost_inr=cpu*4/3600000,status=200)])


class MetricsTests(unittest.TestCase):
    def test_wrong_total_and_missing_checkout(self):
        cart = dict(product_id="test",node="warehouse",delivery_date="2026-12-24",
                    fit=dict(width_mm=139.0),colour="blue",shape="round",
                    pricing=dict(frame_paise=50000,lens_paise=30000,blue_cut_paise=40000,
                                 discount_paise=5000,delivery_paise=0,total_paise=115000,offer="member10"))
        label = dict(sku="test",node="warehouse",date="2026-12-24",width=139,colour="blue",
                     shape="round",frame=50000,lens=30000,coating=40000,fee=0,
                     saving=5000,total_paise=115000,offer="member10")
        self.assertEqual(compare_receipt(cart,label),[])
        cart["pricing"]["total_paise"] += 1
        self.assertIn("total_paise",compare_receipt(cart,label))
        self.assertIn("total_paise",compare_receipt(cart,{**label,"total_paise":115001}))
        self.assertTrue(compare_receipt({},label))
        self.assertTrue(compare_receipt(None,label))

    def test_false_refusal_fails_even_at_high_accuracy(self):
        result=score([row() for _ in range(11)] + [row(passed=False)])
        self.assertTrue(result["gates"]["accuracy"])
        self.assertFalse(result["gates"]["feasible_completion"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["correct_carts"],11)
        for cases in ([],[row("clarify")],[row(passed=False)]):
            r=score(cases)
            self.assertFalse(r["ok"])
            self.assertIsNone(r["cost_inr_per_correct_cart"])
            self.assertIsNone(r["violation_rate_pct"])

    def test_all_attempts_count_and_limits_are_strict(self):
        r=score([row(duration=i) for i in range(1,20)]+[row("clarify",False,2000)])
        self.assertTrue(r["ok"])
        self.assertEqual(r["p95_ms"],19)
        self.assertAlmostEqual(r["cost_inr_per_correct_cart"],100*4/3600000/19)
        self.assertFalse(score([row(duration=1000)])["ok"])
        self.assertFalse(score([row(cpu=90000)])["ok"])
        self.assertFalse(score([{**row(),"violations":1}])["ok"])
        self.assertFalse(score([{**row(),"severity":"blocker"}])["ok"])

    def test_incomplete_trace_cannot_pass(self):
        self.assertFalse(score([{**row(),"calls":2}])["ok"])
        r=row()
        del r["steps"][0]["cost_inr"]
        self.assertFalse(score([r])["ok"])

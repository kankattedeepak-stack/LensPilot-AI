import unittest

from economics import project


SAMPLE = {"requests": 1000, "cost": {"measured_cpu_ms": 1000}}


class EconomicsTests(unittest.TestCase):
    def test_units_and_outcomes(self):
        r = project(SAMPLE, requests=1000, hold_rate=.2, order_rate=.5,
                    fixed_inr=90, review_rate=.01, review_inr=1, cpu_inr_hour=0,
                    fallback_rate=.1, call_inr=.5, margin_inr=30)
        det = r["deterministic"]
        self.assertEqual(det["annual_inr"], 100)
        self.assertEqual(det["inr_per_verified_hold"], .5)
        self.assertEqual(det["inr_per_paid_order"], 1)
        self.assertEqual(det["extra_orders_to_cover_total"], 4)
        paid = r["capped_fallback"]
        self.assertEqual(paid["model_inr"], 50)
        self.assertEqual(paid["extra_orders_to_cover_model_only"], 2)
        self.assertEqual(paid["conversion_lift_bps_to_cover_total"], 50)
        self.assertEqual(r["uncapped_all_paid"]["annual_inr"], 600)

    def test_capacity_is_rounded_up_and_billed_once(self):
        r = project(SAMPLE, requests=31_536_000, peak_factor=2, min_cores=1,
                    utilization=.5, extra_cpu_ms=500, cpu_inr_hour=1)
        self.assertEqual(r["local_benchmark"]["mean_quote_cpu_ms"], 1)
        self.assertEqual(r["demand"]["peak_requests_per_second"], 2)
        self.assertEqual(r["demand"]["provisioned_cores"], 3)
        self.assertEqual(r["common_costs"]["annual_compute_inr"], 3 * 8760)

    def test_cap_without_fractional_calls(self):
        r = project(SAMPLE, requests=10, fallback_rate=.9, cap_inr=".30", call_inr=".1")
        self.assertEqual(r["capped_fallback"]["paid_calls"], 3)
        self.assertEqual(r["fallback_calls_skipped_by_cap"], 6)
        self.assertEqual(project(SAMPLE, cap_inr=".049")["capped_fallback"]["paid_calls"], 0)

    def test_missing_outcomes(self):
        r = project(SAMPLE, hold_rate=0, call_inr=0)
        self.assertIsNone(r["capped_fallback"]["inr_per_verified_hold"])
        self.assertIsNone(r["capped_fallback"]["inr_per_paid_order"])
        self.assertEqual(r["uncapped_all_paid"]["annual_inr"], r["deterministic"]["annual_inr"])

    def test_invalid_inputs(self):
        for key, value in (("requests", 0), ("min_cores", "1.5"), ("order_rate", 1.01),
                           ("fallback_rate", -1), ("call_inr", "NaN"), ("margin_inr", 0),
                           ("utilization", 0), ("peak_factor", .5)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                project(SAMPLE, **{key: value})

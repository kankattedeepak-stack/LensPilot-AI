"""Regression cases for the read-only verifier, independent of the shopping SQL."""
import copy
import unittest
from datetime import timedelta, timezone
from unittest.mock import patch

from eyewear.db import connect
from eyewear.engine import reserve, shop
from eyewear.intent import parse
from eyewear.policy import resolve, verify
from eyewear.reviewer import review
from eyewear.simulate import DEMO_TIME as NOW, PROFILE, QUERY, seed_catalog, seed_live


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        seed_catalog(self.db, 1)
        seed_live(self.db, NOW)
        self.req, errors = resolve(parse(QUERY, NOW.date()), copy.deepcopy(PROFILE))
        self.assertFalse(errors)
        self.cart = shop(self.db, QUERY, PROFILE, now=NOW)["cart"]

    def check(self, *failed, req=None, cart=None, now=NOW):
        flags = review(self.db, self.req if req is None else req, self.cart if cart is None else cart, now)
        self.assertEqual(set(flags), {"source", "intent", "fit", "lens", "stock", "delivery", "pricing", "budget"})
        self.assertTrue(all(type(v) is bool for v in flags.values()))
        if failed:
            for name in failed:
                self.assertFalse(flags[name], flags)
        else:
            self.assertTrue(all(flags.values()), flags)

    def test_no_primary_verifier_calls_and_no_write_or_commit(self):
        self.db.execute("PRAGMA query_only=ON")
        self.db.execute("BEGIN")
        with patch("eyewear.policy.verify", side_effect=AssertionError), \
                patch("eyewear.policy.price", side_effect=AssertionError), \
                patch("eyewear.engine.build_query", side_effect=AssertionError):
            self.check(now=NOW.astimezone(timezone.utc))
        self.assertTrue(self.db.in_transaction)

    def test_consistent_bug_in_primary_price_calculation_is_caught(self):
        # The original gate would agree with itself on the second call.
        def undercharge(row, req, now):
            candidate, reason = verify(row, req, now)
            if candidate:
                price = candidate["pricing"]
                price["total_paise"] -= price["blue_cut_paise"]
                price["blue_cut_paise"] = 0
            return candidate, reason

        with patch("eyewear.engine.verify", side_effect=undercharge):
            result = shop(self.db, QUERY, PROFILE, now=NOW)
        self.assertEqual(result["reason"], "review_failed")
        self.assertNotIn("cart", result)

    def test_incomplete_second_opinion_prevents_new_hold(self):
        quote = shop(self.db, QUERY, PROFILE, now=NOW)
        for missing in ({}, {"source": True}):
            with patch("eyewear.engine.review", return_value=missing):
                result = reserve(self.db, QUERY, PROFILE, quote, "buyer", now=NOW)
            self.assertEqual(result["status"], "rejected")
        self.assertEqual(self.db.execute("SELECT count(*) FROM holds").fetchone()[0], 0)

    def test_declared_facts_and_intent_are_checked_separately(self):
        self.check("source", cart=dict(self.cart, name="Substituted"))
        self.check("intent", req=dict(self.req, _selected_sku="OTHER"))
        self.check("intent", req=dict(self.req, colour="brown"))
        self.check("intent", req=dict(self.req, bridge_mm=19))
        self.check("fit", req=dict(self.req, frame_width_mm=140))
        self.check("fit", req=dict(self.req, fit_ranges={"bridge_mm": [12, 15]}))
        self.check("fit", cart=dict(self.cart, fit=dict(self.cart["fit"], lens_mm=48)))
        self.check("fit", req=dict(self.req, face_shape="square"),
                   cart=dict(self.cart, fit=dict(self.cart["fit"], face_shape="square")))

    def test_unauthorized_offer_even_if_totals_add_up(self):
        original = self.cart["pricing"]["total_paise"]
        forged = dict(self.cart["pricing"], discount_paise=9500, offer="member10", total_paise=original-9500)
        altered = dict(self.cart, pricing=forged)
        self.check("pricing", "budget", cart=altered, req=dict(self.req, budget_paise=original-1))
        self.check(cart=altered, req=dict(self.req, member=True))
        self.check("pricing", cart=altered, req=dict(self.req, member=True, use_member_offer=False))
        self.check("pricing", cart=dict(self.cart, pricing=dict(self.cart["pricing"], delivery_paise=False)))
        self.check("pricing", cart=dict(self.cart, pricing=dict(self.cart["pricing"], membership_fee=0)))

    def test_rechecks_active_holds_and_source_freshness(self):
        self.db.execute("INSERT INTO holds VALUES (?,?,?,?,?)",
                        ("other", self.cart["product_id"], self.cart["node"], int(NOW.timestamp())+1, "receipt"))
        self.check("stock")
        self.check(now=NOW + timedelta(seconds=1))
        self.check(now=NOW + timedelta(seconds=300))
        self.check("stock", "delivery", now=NOW + timedelta(seconds=301))
        self.check("stock", "delivery", now=NOW - timedelta(seconds=1))
        self.db.execute("UPDATE routes SET fee_paise=fee_paise+1, days=days+1")
        self.check("pricing", "delivery", now=NOW+timedelta(seconds=1))

    def test_cutoff_exact_day_and_maximum_window(self):
        self.check("delivery", req=dict(self.req, delivery_from="2026-12-25"))
        self.check("delivery", req=dict(self.req, max_eta_days=4))
        cutoff = NOW.replace(hour=14)
        stamp = int(cutoff.timestamp())
        self.db.execute("UPDATE stock SET asof=?", (stamp,))
        self.db.execute("UPDATE routes SET asof=?", (stamp,))
        refreshed = dict(self.cart, stock_asof=stamp, route_asof=stamp)
        self.check("delivery", cart=refreshed, now=cutoff)
        self.check(cart=dict(refreshed, eta_days=6, delivery_date="2026-12-25"), now=cutoff)

    def test_rechecks_both_eyes_coatings_and_lab_limits(self):
        for side in ("left", "right"):
            rx = copy.deepcopy(self.req["rx"])
            rx[side] = dict(sph=-6, cyl=-1, axis=75)
            self.check("lens", req=dict(self.req, rx=rx))
        rx = copy.deepcopy(self.req["rx"])
        rx["right"]["axis"] = None
        self.check("lens", req=dict(self.req, rx=rx))
        self.check("lens", req=dict(self.req, rx=dict(self.req["rx"], pd_mm=54)))
        self.check("lens", cart=dict(self.cart, rx_checked=1))
        self.db.execute("UPDATE capabilities SET blue_cut=0")
        self.check("lens")

    def test_missing_records_and_invalid_inputs_block(self):
        self.check("source", cart={})
        self.check("source", cart=dict(self.cart, extra="unknown item"))
        self.check("source", cart=dict(self.cart, product_id=["invalid"]))
        self.check("source", now=NOW.replace(tzinfo=None))
        self.db.execute("DELETE FROM routes")
        self.check("source")


if __name__ == "__main__":
    unittest.main()

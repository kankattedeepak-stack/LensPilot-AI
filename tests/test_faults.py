"""Check the isolated failures against the synthetic in-memory storefront."""
import unittest

from eyewear.faults import SCENARIOS, inject
from eyewear.store import Store, StoreError


class FaultCases(unittest.TestCase):
    def start(self, scenario):
        store = Store(clock=lambda: 0.0)
        self.addCleanup(store.close)
        store.is_sandbox = True
        session, _ = store.request(None, "GET", "/api/state")
        _, quote = store.request(session, "POST", "/api/quote", {"text": SCENARIOS[scenario]})
        self.assertEqual(quote["status"], "cart")
        return store, session, quote

    def test_private_session_and_authoritative_quote_required(self):
        store, sid, quote = self.start("stock")
        cart = quote["cart"]
        store.is_sandbox = False
        with self.assertRaises(PermissionError):
            inject(store, sid, cart, "stock")
        store.is_sandbox = True
        for trial, case in [(cart, "unsupported"), (dict(cart, node="WH-01"), "stock")]:
            with self.assertRaises(ValueError):
                inject(store, sid, trial, case)
        store.request(None, "GET", "/api/state")
        with self.assertRaises(ValueError):
            inject(store, sid, cart, "stock")
        store.request(sid, "POST", "/api/cart", {"quote_id": quote["quote_id"]})

    def test_conflicts_never_change_profile_or_issue_tokens(self):
        for scenario in ("prescription", "guard"):
            with self.subTest(scenario=scenario):
                store, sid, quote = self.start(scenario)
                session = store.sessions[sid]
                before = repr(session.profile)
                result = inject(store, sid, quote["cart"], scenario)
                self.assertIs(result["blocked"], True)
                self.assertEqual(repr(session.profile), before)
                self.assertFalse(session.held_id)
                self.assertFalse(set(session.quotes) - {quote["quote_id"]})
                event = session.graph.snapshot()["events"][0]
                self.assertEqual(event["status"], "review" if scenario == "guard" else "clarify")

    def test_original_holds_fail_and_alternatives_are_possible(self):
        limits = {
            "reroute": ("within 5 days", "within 5 days", 84900, 2),
            "stock": ("within 2 days", "within 5 days", 80000, 5),
            "price": ("1,650", "1,950", 195000, 5),
            "delay": ("5 days", "9 days", 85000, 9),
        }
        for case, (old, new, total, eta) in limits.items():
            with self.subTest(scenario=case):
                store, sid, quote = self.start(case)
                original = quote["cart"]
                change = inject(store, sid, original, case)
                self.assertIs(change["blocked"], False)
                with self.assertRaises(StoreError) as blocked:
                    store.request(sid, "POST", "/api/cart", {"quote_id": quote["quote_id"]})
                self.assertEqual(blocked.exception.status, 409)
                self.assertIsNone(store.request(sid, "GET", "/api/cart")[1]["cart"])
                request = {"text": SCENARIOS[case].replace(old, new), "product_id": original["product_id"]}
                _, result = store.request(sid, "POST", "/api/quote", request)
                self.assertEqual(result["status"], "cart")
                current = result["cart"]
                self.assertEqual(current["pricing"]["total_paise"], total)
                self.assertEqual(current["eta_days"], eta)
                if case in ("reroute", "stock"):
                    self.assertNotEqual(current["node"], original["node"])
                else:
                    self.assertEqual(current["node"], original["node"])

    def test_sandbox_inventory_change_does_not_affect_second_store(self):
        sandbox, sid, quote = self.start("stock")
        control, buyer, baseline = self.start("stock")
        control.is_sandbox = False
        self.assertEqual(quote["cart"], baseline["cart"])
        inject(sandbox, sid, quote["cart"], "stock")
        held = control.request(buyer, "POST", "/api/cart", {"quote_id": baseline["quote_id"]})[1]
        self.assertEqual(held["cart"]["cart"], baseline["cart"])

"""Public decision trail and guard/sentinel regression tests."""
import json
import unittest
from unittest.mock import patch

from eyewear.simulate import QUERY
from eyewear.store import StoreError
from tests.http_fixture import fixture_store


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elapsed = 0
        cls.s = fixture_store(clock=lambda: cls.elapsed)

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def setUp(self):
        self.s.sentinel.failures.clear()
        self.s.sessions.clear()
        self.s.db.execute("DELETE FROM holds")
        self.sid, self.state = self.s.request(None, "GET", "/api/state")

    def call(self, action, data=None, method="POST"):
        return self.s.request(self.sid, method, "/api/" + action, data)[1]

    def quote(self, text=QUERY):
        return self.call("quote", {"text": text})

    def trail(self):
        return self.call("evidence", method="GET")

    def test_evidence_privacy_and_quote_lineage(self):
        q = self.quote()
        token = q["quote_id"]
        self.call("cart", {"quote_id": token})
        history = self.trail()
        for v in (token, self.sid, "pd_mm", "sph", "astigmatism", "cyl", "axis", "width_mm", QUERY):
            self.assertNotIn(v, json.dumps(history))
        hold, quote = history["events"]
        self.assertEqual(quote["event_id"], q["event_id"])
        self.assertEqual(len(quote["checks"]), 8)
        self.assertTrue(all(quote["checks"].values()))
        self.assertEqual(hold["checks"], quote["checks"])
        self.assertIn(["event:2", "reserves", "event:1"], hold["edges"])
        self.assertTrue(all(step["ms"] >= 0 for step in hold["steps"]))
        self.assertFalse(self.s.request(None, "GET", "/api/evidence")[1]["events"])

    def test_graph_traversal_is_required(self):
        q = self.quote()
        graph = self.s.sessions[self.sid].graph
        edges = graph.events[q["event_id"]]["edges"]
        edges[:] = [x for x in edges if x[1] != "supplied by"]
        with self.assertRaises(StoreError):
            self.call("cart", {"quote_id": q["quote_id"]})
        self.assertIsNone(self.call("cart", method="GET")["cart"])
        self.assertEqual(self.trail()["events"][0]["status"], "blocked")

    def test_memory_is_rechecked(self):
        sku = self.quote()["cart"]["product_id"]
        req = dict(text="black rectangle eyeglasses", memory_sku=sku)
        q = self.call("quote", req)
        self.assertEqual(q["cart"]["pricing"]["total_paise"], 86000)
        self.assertIn("recalls", [e[1] for e in self.trail()["events"][0]["edges"]])
        with self.assertRaises(StoreError):
            self.call("quote", dict(req, text="red rectangle eyeglasses"))
        self.call("profile", {"profile": dict(self.state["profile"], width_mm=132)})
        self.assertEqual(self.trail()["revision"], 2)
        with self.assertRaises(StoreError):
            self.call("cart", {"quote_id": q["quote_id"]})
        self.assertNotIn("quote_id", self.call("quote", dict(req,text="wide black rectangle eyeglasses")))

    def test_issue_runs_only_one_isolated_probe(self):
        q = self.quote()
        counter = self.trail()["monitor"]["runs"]
        data = {"event_id": q["event_id"], "category": "stock", "rating": "issue"}
        report = self.call("feedback", data)
        self.assertIs(report["feedback"]["probe"], True)
        with self.assertRaises(StoreError):
            self.call("feedback", data)
        self.assertEqual(self.trail()["monitor"]["runs"], counter + 1)
        self.assertIsNone(self.s.db.execute("SELECT 1 FROM holds").fetchone())

    def test_failed_replay_latches_holds_but_allows_release(self):
        q = self.quote()
        self.call("cart", {"quote_id": q["quote_id"]})
        with patch("eyewear.monitor.probe", side_effect=RuntimeError):
            fb = self.call("feedback", {"event_id": 1, "category": "pricing", "rating": "issue"})
            self.assertIs(fb["feedback"]["probe"], False)
        self.call("cart", method="DELETE")
        q = self.quote()
        self.s.sentinel.scan(self.s.feed_time)
        self.assertFalse(self.trail()["monitor"]["holds_enabled"])
        with self.assertRaises(StoreError) as error:
            self.call("cart", {"quote_id": q["quote_id"]})
        self.assertEqual(error.exception.status, 503)
        self.assertFalse(self.call("cart", method="GET")["cart"])

    def test_periodic_probes(self):
        before = self.trail()["monitor"]["runs"]
        type(self).elapsed += 901
        monitor = self.trail()["monitor"]
        self.assertTrue(monitor["holds_enabled"])
        self.assertEqual(monitor["runs"], before + 6)

    def test_bounded_evidence_and_active_hold(self):
        q = self.quote()
        token = {"quote_id": q["quote_id"]}
        self.call("cart", token)
        for _ in range(70):
            self.quote("How long is stock held?")
        trail = self.trail()
        self.assertEqual(len(trail["events"]), 64)
        self.assertTrue(self.call("cart", token)["cart"])

    def test_lab_has_its_own_store(self):
        q = self.quote()
        cart = self.call("cart", {"quote_id": q["quote_id"]})
        result = self.call("rehearse", {})
        from judge_cases import CASES
        self.assertGreater(len(CASES), 0)
        self.assertEqual(result["overall"]["passed"], len(CASES))
        self.assertEqual(result["task_completion"]["passed"], sum(c.outcome == "cart" for c in CASES))
        self.assertEqual(self.call("cart", method="GET"), cart)
        with self.assertRaises(StoreError) as error:
            self.call("rehearse", {})
        self.assertEqual(error.exception.status, 429)
        with self.assertRaises(StoreError):
            self.call("rehearse", {"text": "unexpected"})

    def test_cost_scenario_input_budget(self):
        scenario = self.call("scenarios", {"fallback_rate": .1})
        self.assertEqual(scenario["capped_fallback"]["model_inr"], 150000)
        for value in (-1, "0", True, 1.5):
            with self.assertRaises(StoreError):
                self.call("scenarios", {"fallback_rate": value})

    def test_model_route_budget(self):
        with patch.object(self.s, "model", "demo"), patch("eyewear.chat_model.rephrase", return_value=None) as model:
            for _ in range(5):
                self.call("rephrase", {"text": "boxy glasses"})
            self.assertEqual(model.call_count, 3)
            self.assertEqual(self.trail()["suggestions_left"], 0)

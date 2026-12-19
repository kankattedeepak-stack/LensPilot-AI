"""Real loopback HTTP requests with a controllable elapsed-time clock."""
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from eyewear.simulate import QUERY
from tests.http_fixture import fixture_store
from server import StoreServer

AIR = "TEST-01"


class StoreHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elapsed = 0
        cls.store = fixture_store(clock=lambda: cls.elapsed)
        cls.server = StoreServer(0, store=cls.store)
        cls.worker = threading.Thread(target=cls.server.serve_forever, args=(0.02,), daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join()

    def call(self, method, path, data=None, expected=200, cookie=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        request_headers = {"Origin": f"http://127.0.0.1:{self.server.server_port}"}
        if cookie is not None:
            request_headers["Cookie"] = cookie
        if data is not None:
            request_headers["Content-Type"] = "application/json"
        request_headers.update(headers or {})
        body = json.dumps(data).encode() if data is not None else None
        try:
            conn.request(method, path, body, request_headers)
            response = conn.getresponse()
            payload = response.read()
            self.assertEqual(response.status, expected, payload[:300])
            if response.getheader("Content-Type").startswith("application/json"):
                payload = json.loads(payload)
            if expected >= 400:
                self.assertTrue(payload["error"])
            return payload, response.getheader("Set-Cookie")
        finally:
            conn.close()

    def session(self):
        state, header = self.call("GET", "/api/state")
        self.assertIn("HttpOnly", header)
        self.assertIn("SameSite=Strict", header)
        return state, header.split(";")[0]

    def setUp(self):
        # Fully expire previous sessions and inventory windows before each case.
        # Stay on the demonstration calendar so weekday promises remain comparable.
        with self.store.lock:
            self.store.sessions.clear()
            self.store.db.execute("DELETE FROM holds")
            type(self).elapsed += 301
        self.state, self.cookie = self.session()

    def api(self, method, path, body=None, expected=200, **kwargs):
        kwargs.setdefault("cookie", self.cookie)
        return self.call(method, "/api/" + path, body, expected, **kwargs)[0]

    def test_over_budget_continuation_explains_most_relevant_failure(self):
        result = self.api("POST", "quote", {"text":QUERY.replace("2,000", "1,000")})
        self.assertEqual(result["status"], "no_match")
        self.assertEqual(result["reason"], "budget")
        self.assertNotIn("cart", result)

    def test_question_is_informational_only(self):
        result = self.api("POST", "quote", {"text":"How long is stock held?"})
        self.assertEqual(result["status"], "answer")
        self.assertIn("120 seconds", result["message"])
        self.assertNotIn("quote_id", result)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_initial_session_state(self):
        self.assertEqual(len(self.state["products"]), 5)
        self.assertEqual(self.state["profile"]["city"], "pune")
        self.assertIsNone(self.state["cart"])
        self.assertFalse(self.state["ai_enabled"])
        p = next(p for p in self.state["products"] if p["product_id"] == AIR)
        self.assertTrue(all(p[k] == 1 for k in ("has_stock", "blue_cut", "plano", "single_vision")))
        self.assertEqual(p["price_paise"], 56_000)
        self.assertNotIn("rx", p)

    def test_static_assets_only(self):
        with tempfile.TemporaryDirectory() as directory, patch("server.WEB", Path(directory)):
            (Path(directory) / "index.html").write_bytes(b"store")
            self.assertEqual(self.call("GET", "/")[0], b"store")
            self.call("GET", "/../server.py", expected=404)
            self.call("GET", "/%2e%2e/README.md", expected=404)

    def test_private_proxy_preview(self):
        # Exercise preview behavior while keeping the test socket loopback-only.
        headers = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "preview.example",
                   "Origin": "https://preview.example"}
        with patch.object(self.server, "server_address", ("0.0.0.0", self.server.server_port)):
            state, cookie = self.call("GET", "/api/state", headers=headers)
            self.assertIn("SameSite=None; Partitioned", cookie)
            self.assertIn("Secure", cookie)
            quote = self.api("POST", "quote", {"text": QUERY}, headers=headers)
            self.assertEqual(quote["status"], "cart")
            headers["Origin"] = "https://different.example"
            self.api("POST", "quote", {"text": QUERY}, 403, headers=headers)

    def test_mutation_origin_and_malformed_request(self):
        self.api("POST", "quote", {"text": QUERY}, 403, headers={"Origin": "https://example.org"})
        self.api("POST", "quote", {"text": QUERY}, 415, headers={"Content-Type": "text/plain"})
        self.api("POST", "quote", {"text": QUERY}, 409, cookie="")
        self.api("POST", "quote", {"text": ""}, 400)
        self.api("POST", "quote", {"text": "X" * 1025}, 400)
        self.api("POST", "quote", {"text": "X" * 16384}, 413)
        self.api("POST", "quote", {"text": QUERY, "product_id": "unknown"}, 404)
        self.api("POST", "profile", {"profile": {"city": "Pune"}}, 400)

    def test_quote_cart_and_release(self):
        result = self.api("POST", "quote", {"text": QUERY})
        self.assertEqual(result["status"], "cart")
        self.assertEqual(result["cart"]["product_id"], AIR)
        self.assertEqual(result["intent"]["budget_paise"], 199_999)
        self.assertNotIn("binding", result)
        self.assertNotIn("pd_mm", json.dumps(result))
        req = {"quote_id": result["quote_id"], "total_paise": 1}
        held = self.api("POST", "cart", req)
        self.assertEqual(held["cart"]["cart"]["pricing"]["total_paise"], 126_000)
        self.assertEqual(self.api("POST", "cart", req), held)
        self.assertEqual(self.api("GET", "state")["cart"], held["cart"])
        self.api("POST", "profile", {"profile": self.state["profile"]}, 409)
        self.assertIsNone(self.api("DELETE", "cart")["cart"])
        self.api("POST", "cart", req, 409)

    def test_exact_selection_not_replaced_and_rejected_when_incompatible(self):
        # This product costs more than the globally cheapest pair for the same profile.
        sku = "TEST-02"
        request = {"text": "eyeglasses in Pune", "product_id": sku}
        result = self.api("POST", "quote", request)
        self.assertEqual(result["cart"]["product_id"], sku)
        blocked = self.api("POST", "quote", dict(request, text="eyeglasses in Pune under 2000"))
        self.assertEqual(blocked["status"], "no_match")
        self.assertNotIn("quote_id", blocked)
        held = self.api("POST", "cart", {"quote_id": result["quote_id"]})
        self.assertEqual(held["cart"]["cart"]["product_id"], sku)
        incomplete = next(p for p in self.state["products"] if p["width_mm"] is None)
        bad = self.api("POST", "quote", dict(request, product_id=incomplete["product_id"]))
        self.assertEqual(bad["reason"], "measurements")

    def test_cart_and_profile_isolation(self):
        other_state, other_cookie = self.session()
        ids = [self.api("POST", "quote", {"text": t})["quote_id"]
               for t in (QUERY, "Round frames in Pune", "Aviator glasses")]
        req = {"quote_id": ids[0]}
        self.api("POST", "cart", req, 409, cookie=other_cookie)
        self.api("POST", "cart", req)
        self.api("POST", "cart", {"quote_id": ids[1]}, 409)
        self.assertIsNone(self.api("GET", "cart", cookie=other_cookie)["cart"])
        self.api("DELETE", "cart", cookie=other_cookie)
        self.assertIsNotNone(self.api("GET", "cart")["cart"])
        updated = dict(other_state["profile"], city="Mumbai", member=True)
        self.api("POST", "profile", {"profile": updated}, cookie=other_cookie)
        self.assertEqual(self.api("GET", "state")["profile"]["city"], "pune")

    def test_profile_edit_and_membership(self):
        old = self.api("POST", "quote", {"text": QUERY})
        updated = dict(self.state["profile"], member=True)
        self.api("POST", "profile", {"profile": updated})
        self.api("POST", "cart", {"quote_id": old["quote_id"]}, 409)
        result = self.api("POST", "quote", {"text": QUERY})
        self.assertEqual(result["cart"]["pricing"]["total_paise"], 120_400)
        updated.pop("rx")
        updated.update(lens_kind="plano")
        self.api("POST", "profile", {"profile": updated})
        sun = self.api("POST", "quote", {"text": "Sunglasses in Pune"})
        self.assertEqual(sun["cart"]["classification"], "sunglasses")

    def test_elapsed_time_refresh_and_invalidated_quotes(self):
        q = self.api("POST", "quote", {"text": QUERY})
        self.api("POST", "cart", {"quote_id": q["quote_id"]})
        type(self).elapsed += 75
        self.assertEqual(self.api("GET", "cart")["cart"]["seconds_left"], 45)
        type(self).elapsed += 45
        self.assertIsNone(self.api("GET", "cart")["cart"])
        self.api("POST", "cart", {"quote_id": q["quote_id"]}, 409)
        type(self).elapsed += 190
        self.assertEqual(self.api("POST", "quote", {"text": QUERY})["status"], "cart")

    def test_race_for_last_unit(self):
        other = self.session()[1]
        cookies = (self.cookie, other)
        request = {"text": "eyeglasses in Pune", "product_id": "TEST-01"}
        with self.store.lock:
            stock = self.store.db.execute("SELECT qty FROM stock WHERE node='WH-01' AND product_id=?",
                                          (request["product_id"],)).fetchone()[0]
        self.assertEqual(stock, 1)
        qids = [self.api("POST", "quote", request, cookie=c)["quote_id"] for c in cookies]

        def buy(i):
            conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            try:
                conn.request("POST", "/api/cart", json.dumps({"quote_id": qids[i]}),
                             {"Cookie": cookies[i], "Content-Type": "application/json"})
                return conn.getresponse().status
            finally:
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(buy, range(2))), [200, 409])

    def test_rephrase_with_configured_model(self):
        def model(text, today, name):
            self.assertFalse(self.store.lock.locked())
            self.assertEqual(name, "local-demo")
            return text.replace("boxy", "square")
        with patch.object(self.store, "model", "local-demo"), patch("eyewear.chat_model.rephrase", model):
            self.assertTrue(self.api("GET", "state")["ai_enabled"])
            result = self.api("POST", "rephrase", {"text": "boxy frames in Pune"})
            self.assertEqual(result, {"suggestion": "square frames in Pune"})

    def test_rephrase_disabled(self):
        self.assertIsNone(self.api("POST", "rephrase", {"text": QUERY})["suggestion"])


if __name__ == "__main__":
    unittest.main()

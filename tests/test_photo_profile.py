"""Exercise the boundary between in-browser photo fitting and the shopping API."""
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from eyewear.simulate import QUERY
from tests.http_fixture import fixture_store
from server import StoreServer
from tests import test_server as http


class PhotoProfileTests(unittest.TestCase):
    call = http.StoreHTTPTests.call
    session = http.StoreHTTPTests.session
    api = http.StoreHTTPTests.api

    def setUp(self):
        self.server = StoreServer(0, store=fixture_store(clock=lambda: 0.0))
        worker = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.state, self.cookie = self.session()
        self.profile = dict(self.state["profile"], fit_source="photo_scale", fit_confirmed=True,
                            face_shape="round", width_mm=138.5)

    def save(self, profile, expected=200):
        return self.api("POST", "profile", {"profile": profile}, expected)

    def test_missing_or_invalid_confirmation_keeps_existing_quote(self):
        old = self.api("POST", "quote", {"text": QUERY})
        for value in (False, 1, 0, "true", None, {}):
            self.save(dict(self.profile, fit_confirmed=value), 400)
        for source in ("manual", "camera", "photo", None, ["photo_scale"]):
            self.save(dict(self.profile, fit_source=source), 400)
        for key in ("fit_source", "fit_confirmed", "face_shape", "width_mm"):
            self.save({k: v for k, v in self.profile.items() if k != key}, 400)
        state = self.api("GET", "state")
        self.assertEqual(state["profile"], self.state["profile"])
        self.assertIsNone(state["fit_source"])
        self.assertEqual(self.api("POST", "cart", {"quote_id": old["quote_id"]})["cart"]["cart"],
                         old["cart"])

    def test_both_modes_need_valid_shape_and_explicit_width(self):
        for source in ("photo_shape", "photo_scale"):
            profile = dict(self.profile, fit_source=source)
            for value in (125.5, 139.1, 200.5, True, "139", 0, [], None):
                self.save(dict(profile, width_mm=value), 400)
            for key in ("face_shape", "width_mm"):
                self.save({k: v for k, v in profile.items() if k != key}, 400)
            for shape in ("", "unrecognized", None, ["oval"]):
                self.save(dict(profile, face_shape=shape), 400)
            for width in (126, 139.5, 200):
                reply = self.save(dict(profile, width_mm=width, face_shape=" Oval "))
                self.assertEqual(reply["fit_source"], source)
                self.assertEqual(reply["profile"]["width_mm"], width)
                self.assertEqual(reply["profile"]["face_shape"], "oval")

    def test_no_image_or_free_metadata_in_profile_state_or_evidence(self):
        marker = "private-test-image-marker"
        for source in (self.profile, self.state["profile"]):
            for key in ("photo", "image", "landmarks", "face_proportion", "fit_metadata", "photo_id"):
                self.save(dict(source, **{key: marker}), 400)
            self.save(dict(source, rx=dict(source["rx"], points=marker)), 400)
            self.save(dict(source, fit_ranges={"width_mm": [marker, marker]}), 400)
        self.api("POST", "profile", {"profile": self.profile, "image": marker}, 400)
        self.api("POST", "profile", {"image": marker}, 415, headers={"Content-Type": "image/jpeg"})
        self.assertNotIn(marker, json.dumps(self.api("GET", "state")))
        self.assertNotIn(marker, json.dumps(self.api("GET", "evidence")))

    def test_photo_fit_replaces_old_quote_and_drives_hold(self):
        old = self.api("POST", "quote", {"text": QUERY})
        result = self.save(self.profile)
        self.assertEqual(result["fit_source"], "photo_scale")
        self.assertNotIn("fit_source", result["profile"])
        self.assertNotIn("fit_confirmed", result["profile"])
        self.assertEqual(result["profile"]["rx"], self.state["profile"]["rx"])
        self.api("POST", "cart", {"quote_id": old["quote_id"]}, 409)
        fresh = self.api("POST", "quote", {"text": QUERY})
        self.assertEqual(fresh["cart"]["fit"]["measured_width_mm"], 138.5)
        self.assertEqual(fresh["cart"]["fit"]["face_shape"], "round")
        self.assertEqual(fresh["cart"]["pricing"], old["cart"]["pricing"])
        held = self.api("POST", "cart", {"quote_id": fresh["quote_id"]})
        self.assertEqual(held["cart"]["cart"], fresh["cart"])
        self.assertNotIn("photo_scale", json.dumps(held))
        self.save(dict(self.profile, width_mm=133), 409)
        self.assertEqual(self.api("GET", "state")["profile"], result["profile"])

    def test_photo_profile_cannot_bypass_fit_or_lens_checks(self):
        self.save(dict(self.profile, face_shape="square"))
        self.assertNotIn("quote_id", self.api("POST", "quote", {"text": QUERY}))
        self.save(dict(self.profile, width_mm=131))
        self.assertNotIn("quote_id", self.api("POST", "quote", {"text": QUERY}))
        self.save(dict(self.profile, rx=None), 400)
        self.save(dict(self.profile, rx=dict(self.profile["rx"], pd_mm=None)), 400)
        self.assertIsNone(self.api("GET", "cart")["cart"])

    def test_shape_only_provenance_is_session_local_and_manual_save_clears_it(self):
        other, other_cookie = self.session()
        choice = self.api("POST", "quote", {"text": QUERY.replace("2,000", "1,000")})["options"][0]
        result = self.save(dict(self.profile, fit_source="photo_shape"))
        self.api("POST", "accept", {"option_id": choice["option_id"]}, 409)
        state = self.api("GET", "state")
        self.assertEqual(state["fit_source"], "photo_shape")
        self.assertEqual(state["profile"], result["profile"])
        untouched = self.api("GET", "state", cookie=other_cookie)
        self.assertIsNone(untouched["fit_source"])
        self.assertEqual(untouched["profile"], other["profile"])
        self.assertIsNone(self.save(self.state["profile"])["fit_source"])
        self.assertIsNone(self.api("GET", "state")["fit_source"])

    def test_local_static_mime_and_camera_scope(self):
        # Tiny synthetic assets exercise MIME handling without loading the vision model.
        with tempfile.TemporaryDirectory() as directory, patch("server.WEB", Path(directory)):
            for name, mime in (("index.html", "text/html"), ("model.bin", "application/octet-stream"),
                               ("model.wasm", "application/wasm")):
                (Path(directory) / name).write_bytes(b"sample")
                conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
                try:
                    conn.request("GET", "/" + name)
                    res = conn.getresponse()
                    self.assertEqual(res.status, 200)
                    self.assertTrue(res.getheader("Content-Type").startswith(mime))
                    self.assertEqual(res.getheader("Permissions-Policy"), "camera=(self)")
                    self.assertEqual(res.read(), b"sample")
                finally:
                    conn.close()


if __name__ == "__main__":
    unittest.main()

"""Small, entirely fabricated customer records."""
import contextlib
import csv
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path

from eyewear.customer import confirm_profile, history_draft

DATE = date(2026, 4, 7)
ROW = dict(customer_id="TEST", customer_name="private", purchase_date="2026-04-07",
           face_shape="Oval", face_proportion=" Wide / Short ", zone="West",
           vision="Mild myopia (to −2)", astigmatism="Low (≤0.5)", sph_right="-1.5",
           cyl_right="-0.50", axis_right="85", sph_left="-1", cyl_left="0",
           axis_left="", pd_mm="62.5", product_id="one", frame_size="medium")


class TestCustomer(unittest.TestCase):
    def draft(self, *rows):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "demo.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, ROW)
                writer.writeheader()
                writer.writerows(rows)
            return history_draft(path, "TEST", DATE)

    def test_date_selection_and_privacy(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            d = self.draft(dict(ROW, purchase_date="2026-03-01", sph_left=""),
                           ROW, dict(ROW, customer_id="OTHER", pd_mm="58"),
                           dict(ROW, product_id="two", pd_mm="62.50"),
                           dict(ROW, purchase_date="2026-04-08", pd_mm="64"),
                           dict(ROW, purchase_date="bad", pd_mm=""))
        self.assertEqual(buf.getvalue(), "")
        self.assertEqual(d, {
            "source_date": "2026-04-07", "requires_confirmation": True,
            "face_shape": "oval", "face_proportion": "wide / short",
            "lens_kind": "single_vision",
            "rx": {"pd_mm": 62.5, "astigmatism": True,
                   "right": {"sph": -1.5, "cyl": -0.5, "axis": 85},
                   "left": {"sph": -1, "cyl": 0, "axis": None}},
        })

    def test_inconsistent_same_day(self):
        for key, value in (("pd_mm", "60"), ("axis_right", "90"),
                           ("face_proportion", "balanced"), ("face_shape", "Square"),
                           ("astigmatism", "High (>1.5)"), ("vision", "Hyperopia (+)")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "same-day"):
                self.draft(ROW, dict(ROW, **{key: value}))

    def test_zero_power(self):
        row = dict(ROW, sph_right="0", sph_left="0", cyl_right="0", axis_right="",
                   vision="Zero power", astigmatism="None")
        d = self.draft(row)
        self.assertEqual(d["lens_kind"], "plano")
        self.assertNotIn("rx", d)
        with self.assertRaisesRegex(ValueError, "same-day"):
            self.draft(row, dict(row, pd_mm="68"))

    def test_missing_or_invalid_latest_history_never_falls_back(self):
        for key, value in (("pd_mm", ""), ("pd_mm", "NaN"), ("pd_mm", "0"),
                           ("axis_right", ""), ("axis_right", "0"), ("axis_right", "181"),
                           ("astigmatism", "none"), ("vision", "Zero power"),
                           ("vision", "progressive"), ("sph_left", "bad"), ("face_shape", "")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.draft(dict(ROW, purchase_date="2026-01-01"), dict(ROW, **{key: value}))
        with self.assertRaises(ValueError):
            self.draft(dict(ROW, purchase_date="2026-04-08"), dict(ROW, customer_id="OTHER"))

    def test_explicit_confirmation_never_transfers_account_privileges(self):
        d = self.draft(ROW)
        d["member"] = True
        for flag in (False, 1, "yes"):
            with self.assertRaises(ValueError):
                confirm_profile(d, width_mm=139, city="Pune", confirmed=flag)
        for width, city in [(None, "Pune"), (float("nan"), "Pune"), (139, " ")]:
            with self.assertRaises(ValueError):
                confirm_profile(d, width_mm=width, city=city, confirmed=True)
        p = confirm_profile(d, width_mm=139, city=" Pune ", confirmed=True)
        self.assertEqual(set(p), {"city", "width_mm", "face_shape", "lens_kind",
                                  "face_proportion", "rx"})
        self.assertEqual((p["city"], p["width_mm"]), ("pune", 139))
        self.assertEqual(p["rx"], d["rx"])
        self.assertIsNot(p["rx"], d["rx"])
        self.assertTrue(d["requires_confirmation"])


if __name__ == "__main__":
    unittest.main()

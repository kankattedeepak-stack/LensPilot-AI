import csv
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from eyewear.db import connect
from eyewear.ingest import export_history, load_csv

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "odin_sample.csv"


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "input.csv"
        with SAMPLE.open(encoding="utf-8", newline="") as src:
            self.header, self.first, self.second, self.third = csv.reader(src)

    def write(self, *rows):
        with self.path.open("w", encoding="utf-8-sig", newline="") as out:
            csv.writer(out).writerows([self.header, *rows])
        return self.path

    def test_sample_deduplicates_without_loading_history(self):
        self.assertEqual(len(self.header), 48)
        self.assertEqual(load_csv(self.db, SAMPLE), {
            "rows": 3, "products": 2, "duplicates": 1, "rejected_rows": 0, "rejected_skus": 0,
            "incomplete_products": 0, "incomplete_rows": 0,
        })
        result = self.db.execute(
            "SELECT shape, rim, colour, size, width_mm, bridge_mm, price_paise, market_paise "
            "FROM products WHERE product_id='DEMO-140'"
        ).fetchone()
        self.assertEqual(tuple(result), ("rectangle", "full rim", "black", "wide", 140, 18, 109950, 240000))
        self.assertNotIn("C001", "".join(self.db.iterdump()))
        with self.assertRaisesRegex(ValueError, "empty"):
            load_csv(self.db, SAMPLE)

    def test_conflicting_and_malformed_rows_exclude_whole_skus(self):
        self.third[self.header.index("lenskart_price")] = "1,100"
        bad = self.second.copy()
        bad[self.header.index("catalog_temple_length_mm")] = "14 cm"
        load = load_csv(self.db, self.write(self.first, self.third, bad, self.second, []))
        self.assertEqual((load["products"], load["rejected_skus"], load["rejected_rows"]), (0, 2, 5))
        reasons = dict(self.db.execute("SELECT row_num, reason FROM ingest_rejects"))
        self.assertIn("Conflicting", reasons[2])
        self.assertIn("temple_mm", reasons[5])
        self.assertIn("product_id", reasons[6])

    def test_partial_database_write_rolls_back(self):
        self.db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON products
             WHEN NEW.product_id = 'DEMO-132' BEGIN SELECT RAISE(ABORT, 'stop'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            load_csv(self.db, SAMPLE)
        self.assertIsNone(self.db.execute("SELECT 1 FROM products").fetchone())
        self.db.execute("DROP TRIGGER fail_second")
        self.assertEqual(load_csv(self.db, SAMPLE)["products"], 2)

    def test_ambiguous_headers_require_exact_mapping(self):
        self.header.append("frame width mm")
        self.first.append("145")
        self.write(self.first)
        with self.assertRaisesRegex(ValueError, "width_mm"):
            load_csv(self.db, self.path)
        load_csv(self.db, self.path, {"width_mm": "frame width mm"})
        item = self.db.execute("SELECT width_mm, size FROM products").fetchone()
        self.assertEqual(tuple(item), (145, "wide"))  # A label never overwrites a measurement.

    def test_invalid_values_never_inserted(self):
        for col, value in (("lenskart_price", "5,01"), ("lenskart_price", "19.999"),
                           ("catalog_lens_width_mm", "NaN"), ("classification", ""), ("frame_type", "unknown"),
                           ("image_url", "javascript:alert(0)"), ("frame_size", "one size")):
            with self.subTest(col=col, value=value):
                row = self.first.copy()
                row[self.header.index(col)] = value
                stats = load_csv(self.db, self.write(row))
                self.assertEqual(stats["rejected_rows"], 1)

    def test_blanks_preserved_for_discovery_only(self):
        for row in self.first, self.third:
            for k in ("frame_color", "frame_size", "catalog_lens_width_mm", "catalog_bridge_mm"):
                row[self.header.index(k)] = ""
            row[self.header.index("image_url")] = "https://example.org/file name.jpg"
            row[self.header.index("frame_shape")] = "Geometric"
            row[self.header.index("classification")] = "sunglasses"
        stats = load_csv(self.db, self.write(self.first, self.second, self.third))
        self.assertEqual((stats["incomplete_products"], stats["incomplete_rows"]), (1, 2))
        item = self.db.execute(
            "SELECT brand, classification, shape, size, colour, lens_mm, bridge_mm, image_url "
            "FROM products WHERE product_id='DEMO-140'"
        ).fetchone()
        self.assertEqual(tuple(item), ("vista", "sunglasses", "geometric", None, None, None,
                                       None, "https://example.org/file%20name.jpg"))

    def test_minimal_catalog_with_aliases(self):
        fields = ["product_id", "product_name", "brand", "frame shape", "type", "material",
                  "colour", "frame_size", "Lenskart price", "bridge (mm)", "frame (mm)",
                  "lens (mm)", "temple (mm)", "classification"]
        self.header = fields
        row = ["0001", "Cat", "Ray Ban", "Cat-Eye", "Semi Rimless", "Metal", "Gray", "XL",
               "INR 1,25,000.5", "18.5mm", "144", "54.5", "145", "eyeframe"]
        load_csv(self.db, self.write(row))
        item = self.db.execute(
            "SELECT product_id, brand, shape, rim, colour, size, price_paise, market_paise, "
            "bridge_mm, image_url, side_image_url FROM products"
        ).fetchone()
        self.assertEqual(tuple(item), ("0001", "ray-ban", "cat eye", "half rim", "grey",
                                       "extra wide", 12500050, None, 18.5, None, None))

    def test_missing_classification_header_fails_closed(self):
        position = self.header.index("classification")
        self.header.pop(position)
        self.first.pop(position)
        with self.assertRaisesRegex(ValueError, "classification"):
            load_csv(self.db, self.write(self.first))

    def test_raw_export_is_separate_and_exclusive(self):
        archive = self.path.with_suffix(".jsonl")
        self.assertEqual(export_history(SAMPLE, archive), 3)
        first = json.loads(archive.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(first, dict(zip(self.header, self.first)))
        with self.assertRaises(FileExistsError):
            export_history(SAMPLE, archive)
        self.assertIsNone(self.db.execute("SELECT 1 FROM products").fetchone())


if __name__ == "__main__":
    unittest.main()

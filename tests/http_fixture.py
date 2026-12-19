"""Five invented SKUs with different purchase and reservation boundaries.

Sorted SKU order controls simulated store allocation. 04 is local in Bengaluru,
01 has one warehouse unit and 03 omits width to exercise eligibility refusal.
"""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from eyewear.store import Store

HEADER = ("product_id", "product_name", "brand_name", "frame_shape", "frame_type",
          "frame_material", "frame_color", "frame_size", "catalog_frame_width_mm",
          "catalog_bridge_mm", "catalog_lens_width_mm", "catalog_temple_length_mm",
          "lenskart_price", "market_price", "classification")
ROWS = [
    ("TEST-01", "Ink", "Studio", "rectangle", "full rim", "acetate", "black", "wide", 139, 16, 54, 144, 560, 990, "eyeframe"),
    ("TEST-02", "Circle", "Studio", "round", "full rim", "metal", "green", "wide", 140, 17, 53, 144, 2200, 2800, "eyeframe"),
    ("TEST-03", "Unknown", "Studio", "oval", "full rim", "metal", "red", "wide", "", 16, 55, 143, 650, 850, "eyeframe"),
    ("TEST-04", "Flight", "Studio", "aviator", "full rim", "metal", "gunmetal", "wide", 138, 17, 54, 145, 500, 950, "eyeframe"),
    ("TEST-05", "Daylight", "Studio", "square", "full rim", "acetate", "blue", "wide", 139, 16, 55, 145, 900, 1150, "sunglasses"),
]


def fixture_store(*, clock):
    with TemporaryDirectory() as d:
        path = Path(d) / "fixtures.csv"
        with path.open("w", encoding="utf-8", newline="") as target:
            writer = csv.writer(target)
            writer.writerow(HEADER)
            writer.writerows(ROWS)
        return Store(catalog=path, clock=clock)

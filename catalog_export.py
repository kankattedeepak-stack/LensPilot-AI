"""Project a verified purchase file to a reusable 17-column product-only CSV."""
import argparse
import csv
from contextlib import closing
from pathlib import Path

from eyewear.db import connect
from eyewear.ingest import load_csv

HEADERS = ("product_id", "product_name", "brand_name", "frame_shape", "frame_type",
           "frame_material", "frame_color", "frame_size", "catalog_frame_width_mm",
           "catalog_bridge_mm", "catalog_lens_width_mm", "catalog_temple_length_mm",
           "lenskart_price", "market_price", "image_url", "side_image_url", "classification")
SQL = """SELECT product_id,name,brand,shape,rim,material,colour,size,width_mm,bridge_mm,
         lens_mm,temple_mm,price_paise,market_paise,image_url,side_image_url,classification
         FROM products ORDER BY product_id"""


def export_catalog(path, output):
    with closing(connect()) as db:
        stats = load_csv(db, path)
        if stats["rejected_rows"]:
            raise ValueError("Resolve catalog conflicts and rejected rows before exporting.")
        rows = db.execute(SQL).fetchall()
        with output.open("x", encoding="utf-8", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(HEADERS)
            for row in rows:
                fields = list(row)
                for i in (12, 13):
                    if fields[i] is not None:
                        fields[i] = f"{fields[i] // 100}.{fields[i] % 100:02}"
                writer.writerow(fields)
        with closing(connect()) as check:
            load_csv(check, output)
            if rows != check.execute(SQL).fetchall():
                raise ValueError("Product export did not survive re-import.")
        return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(export_catalog(args.source, args.destination))

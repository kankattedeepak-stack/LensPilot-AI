"""One fresh 10k catalog through the local storefront. No customer files or remote calls."""
from __future__ import annotations

import csv
import hashlib
import json
import threading
from contextlib import closing
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

from eyewear.db import connect
from eyewear.simulate import DEMO_TIME, seed_catalog
from eyewear.store import Store
from iteration0.oracle import issues
from judge_cases import Shopper, require
from server import StoreServer

SIZE = 10_000
CPU_RATE = 4.0  # illustrative INR per CPU hour


def write_fixture(path):
    """Change the first catalog row's SKU and price before the CSV import."""
    with closing(connect()) as source, path.open("w", encoding="utf-8", newline="") as output:
        seed_catalog(source, SIZE)
        writer = csv.writer(output)
        writer.writerow(("product_id", "product_name", "brand_name", "frame_shape", "frame_type",
                         "frame_material", "frame_color", "frame_size", "catalog_frame_width_mm",
                         "catalog_bridge_mm", "catalog_lens_width_mm", "catalog_temple_length_mm",
                         "lenskart_price", "market_price", "classification"))
        for row in source.execute("SELECT * FROM products ORDER BY product_id"):
            cols = list(row[:12])
            price = row["price_paise"]
            if cols[0] == "DEMO00000":
                cols[0], price = "A-FRESH-10000", 65_125
            writer.writerow(cols + [f"{price / 100:.2f}", f"{row['market_paise'] / 100:.2f}", row["classification"]])
    with path.open(encoding="utf-8", newline="") as f:
        return next(csv.DictReader(f))


def exercise(server, report, source):
    client = Shopper(server.server_port)

    def call(label, method, endpoint, data=None):
        start, cpu = perf_counter(), process_time()
        result = client.call(method, endpoint, data)
        elapsed, used = perf_counter()-start, process_time()-cpu
        report["steps"].append(dict(tool=method+" /api/"+endpoint, input=label,
                                    result=result.get("status", "ok"), ms=round(elapsed*1000, 4),
                                    cpu_ms=round(used*1000, 4), estimated_inr=used*CPU_RATE/3600))
        return result

    sku = source["product_id"]
    price = int(Decimal(source["lenskart_price"])*100)
    total = price + 30_000 + 40_000
    spec = dict(category="eyeframe", city="pune", days=5, blue=True, limit=total, offers=True,
                lens_kind="single_vision", attrs=dict(colour="black", shape="rectangle", width_mm=139,
                                                      bridge_mm=16, temple_mm=146))
    state = call("catalog", "GET", "state")
    products = {p["product_id"]: p for p in state["products"]}
    require(len(products) == SIZE and "DEMO00000" not in products, "wrong_catalog")
    require(sku in products and products[sku]["price_paise"] == price, "wrong_csv_price")
    require(products[sku]["has_stock"], "stock_flag")
    db = server.store.db
    with server.store.lock:
        rows = db.execute("SELECT COUNT(*) FROM stock").fetchone()[0]
        qty = db.execute("SELECT qty FROM stock WHERE product_id=? AND node='WH-01'", (sku,)).fetchone()
    require(rows == 2*SIZE and qty and qty[0] == 1, "stock_projection")
    require(state["cart"] is None and not state["ai_enabled"], "state")
    report.update(products=len(products), stock_rows=rows, sku=sku, frame_paise=price)
    profile = dict(state["profile"], city="pune")
    saved = call("fictional_profile", "POST", "profile", {"profile":profile})
    require(saved["profile"] == profile, "profile")
    text = ("Black rectangle eyeglasses, frame width 139 mm, bridge 16 mm, temple 146 mm, "
            f"blue-cut, in Pune within 5 days up to Rs {total/100:.2f}")
    page = call("filter", "POST", "assistant", {"text":text})
    for stage, answer in (("lens","Use my lenses"), ("fit","Use saved fit")):
        if page.get("status") == "ask" and page.get("step") == stage:
            page = call(stage, "POST", "assistant", {"text":answer})
    require(page["status"] == "matches", "no_shortlist")

    def check(cart, key=False):
        with server.store.lock:
            failed = issues(db, cart, spec, profile, own_hold=key)
        report["checked"] += 1
        report["violations"] += int(bool(failed))
        require(not failed, "unsafe_"+",".join(failed))

    for match in page["matches"]:
        check(match["cart"])
    require(page["matches"][0]["cart"]["product_id"] == sku, "wrong_top_pick")
    q = call("select_first", "POST", "assistant", {"text":"Show #1","list_id":page["list_id"]})
    require(q["status"] == "cart" and not q["reserved"], "missing_quote")
    pair = q["cart"]
    check(pair)
    due = (DEMO_TIME.date()+timedelta(days=5)).isoformat()
    require(pair == page["matches"][0]["cart"] and pair["node"]=="WH-01" and
            pair["delivery_date"] == due and pair["pricing"]["frame_paise"] == price and
            pair["pricing"]["total_paise"] == total, "wrong_receipt")
    report.update(total_paise=total, delivery_date=due, node=pair["node"])
    require(call("before_approval","GET","cart")["cart"] is None, "unexpected_write")
    key=q["quote_id"]
    held=call("approve","POST","cart",{"quote_id":key})["cart"]
    check(held["cart"],key)
    read=call("readback","GET","cart")["cart"]
    check(read["cart"],key)
    require(held["cart"] == read["cart"] == pair,"changed_hold")
    evidence=call("independent_review","GET","evidence")["events"]
    event=next(e for e in evidence if e["event_id"]==q["event_id"])
    require(len(event["checks"])==8 and all(v is True for v in event["checks"].values()), "review")
    require(any(e["action"]=="hold" and e["status"]=="held" and e["policy"]["tier"]=="sandbox"
                for e in evidence),"unguarded_write")
    report["review"]=event["checks"]
    call("release","DELETE","cart")
    require(call("after_release","GET","cart")["cart"] is None,"release")
    with server.store.lock:
        require(db.execute("SELECT count(*) FROM holds").fetchone()[0]==0,"inventory_leak")
    report["released"]=True


def main():
    report=dict(scope="One loopback HTTP journey, generated catalog, simulated fulfilment",
                ok=False,checked=0,violations=0,steps=[],cpu_inr_per_hour=CPU_RATE)
    try:
        with TemporaryDirectory() as work:
            path=Path(work)/"fresh.csv"
            first=write_fixture(path)
            report["csv_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            start=perf_counter()
            store=Store(catalog=path,clock=lambda:0.0)
            report["load_ms"]=round((perf_counter()-start)*1000, 3)
            with StoreServer(0,store=store) as server:
                worker=threading.Thread(target=server.serve_forever,args=(.01,),daemon=True)
                worker.start()
                try:
                    exercise(server,report,first)
                finally:
                    server.shutdown()
                    worker.join()
        costs=sum(s["estimated_inr"] for s in report["steps"])
        peak=max(s["ms"] for s in report["steps"])
        report.update(peak_http_ms=peak,estimated_cpu_inr_per_correct_cart=costs,
                      api_inr=0,model_calls=0,ok=costs<.10 and peak<1000)
    except Exception as error:
        # Never include machine paths, session IDs, submitted data or raw errors.
        report["failure"]=str(error) if isinstance(error,AssertionError) else type(error).__name__
    print(json.dumps(report,indent=2,allow_nan=False))
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())

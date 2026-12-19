"""Acceptance gates for the data source, stock loss and consent on the actual HTTP API."""
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest

from eyewear.simulate import DEMO_TIME
from eyewear.store import Store
from server import StoreServer
from judge_cases import Shopper

ROOT=Path(__file__).resolve().parents[1]
MERCHANT=ROOT/"examples"/"fresh_catalog.csv"
STAMP=int(DEMO_TIME.timestamp())
ASK="Gunmetal aviator eyeglasses to Bengaluru within 2 days up to ₹849"


def csv_file(path, fields, rows):
    with path.open("w",encoding="utf-8",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(fields.split())
        writer.writerows(rows)


class FreshStore(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.stock=self.folder/"stock.csv"
        self.routes=self.folder/"routes.csv"
        self.change(1,STAMP-2)
        self.route(4,STAMP-2)

    def change(self,qty,ts):
        csv_file(self.stock,"product_id node qty asof",
                 [("NEW-A","BLR-LOCAL",qty,ts),("NEW-A","WH-FRESH",3,ts)])

    def route(self,days,ts):
        csv_file(self.routes,"node city days fee_paise asof",
                 [("BLR-LOCAL","bengaluru",1,4900,ts),("WH-FRESH","bengaluru",days,0,ts)])

    def start(self,catalog=MERCHANT):
        store=Store(catalog=catalog,stock_path=self.stock,routes_path=self.routes,
                    base_time=DEMO_TIME,clock=lambda:0.0)
        self.server=StoreServer(0,store=store)
        worker=threading.Thread(target=self.server.serve_forever,args=(.01,),daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.buyer=Shopper(self.server.server_port)
        return self.buyer.call("GET","state")

    def say(self,text):
        return self.buyer.call("POST","assistant",{"text":text})

    def quote(self,query=ASK):
        r=self.say(query)
        for answer in ["Use my lenses","Use saved fit"]:
            self.assertEqual(r["status"],"ask",r.get("message"))
            r=self.say(answer)
        self.assertEqual(r["status"],"matches",r.get("message"))
        self.assertEqual(r["matches"][0]["cart"]["product_id"],"NEW-A")
        q=self.say("Show #1")
        self.assertEqual(q["status"],"cart")
        return q

    def test_changed_price_is_used_by_page_and_chat(self):
        csv_path=self.folder/"another.csv"
        csv_path.write_text(MERCHANT.read_text().replace(",500.00,",",475.00,"),encoding="utf-8")
        state=self.start(csv_path)
        self.assertEqual(state["dataset"]["tag"], hashlib.sha256(csv_path.read_bytes()).hexdigest()[:12])
        self.assertEqual(state["dataset"]["mode"],"file")
        self.assertFalse(state["dataset"]["bundled"])
        self.assertEqual(next(p for p in state["products"] if p["product_id"]=="NEW-A")["price_paise"],47500)
        self.assertEqual(self.quote()["cart"]["pricing"]["total_paise"],82400)

    def test_stock_lost_requires_approval_then_separate_hold(self):
        self.start()
        q=self.quote()
        self.assertEqual(q["cart"]["pricing"]["total_paise"],84900)
        self.assertEqual(q["cart"]["eta_days"],2)
        self.change(0,STAMP-1)
        response=self.buyer.call("POST","cart",{"quote_id":q["quote_id"]},409)
        self.assertIsNone(self.buyer.call("GET","cart")["cart"])
        rec=response["recovery"]
        self.assertEqual(rec["old_cart"],q["cart"])
        option=next(o for o in rec["options"] if o["kind"]=="deadline")
        self.assertEqual((option["product_id"],option["node"],option["total_paise"],option["eta_days"]),
                         ("NEW-A","WH-FRESH",80000,5))
        self.buyer.call("POST","cart",{"quote_id":option["option_id"]},409)
        approved=self.buyer.call("POST","accept",{"option_id":option["option_id"]})
        self.assertIsNone(self.buyer.call("GET","cart")["cart"])
        self.assertEqual(approved["cart"]["node"],"WH-FRESH")
        self.assertEqual(approved["cart"]["pricing"]["total_paise"],80000)
        self.assertNotEqual(approved["quote_id"],q["quote_id"])
        self.buyer.call("POST","accept",{"option_id":option["option_id"]},409)
        held=self.buyer.call("POST","cart",{"quote_id":approved["quote_id"]})
        self.assertEqual(held["cart"]["cart"],approved["cart"])
        self.assertEqual(held,self.buyer.call("GET","cart"))
        self.assertIsNone(self.buyer.call("DELETE","cart")["cart"])

    def test_second_change_rejects_expired_terms(self):
        self.start()
        q=self.quote()
        self.change(0,STAMP-1)
        rec=self.buyer.call("POST","cart",{"quote_id":q["quote_id"]},409)["recovery"]
        opt=rec["options"][0]
        self.route(8,STAMP)
        self.buyer.call("POST","accept",{"option_id":opt["option_id"]},409)
        self.assertIsNone(self.buyer.call("GET","cart")["cart"])

    def test_reroute_within_original_limits_still_needs_fresh_approval(self):
        self.start()
        q=self.quote(ASK.replace("2 days","6 days"))
        self.assertEqual(q["cart"]["node"],"WH-FRESH")
        csv_file(self.stock,"product_id node qty asof",[("NEW-A","BLR-LOCAL",1,STAMP)])
        rec=self.buyer.call("POST","cart",{"quote_id":q["quote_id"]},409)["recovery"]
        self.assertEqual(rec["cart"]["node"],"BLR-LOCAL")
        self.assertIsNone(self.buyer.call("GET","cart")["cart"])

    def test_bad_feed_stops_writes_and_clean_feed_recovers(self):
        self.start()
        q=self.quote()
        self.stock.write_text("corrupt",encoding="utf8")
        state=self.buyer.call("GET","state")
        self.assertFalse(state["dataset"]["available"])
        self.assertFalse(any(p["has_stock"] for p in state["products"]))
        self.buyer.call("POST","cart",{"quote_id":q["quote_id"]},409)
        self.assertIsNone(self.buyer.call("GET","cart")["cart"])
        self.change(2,STAMP)
        self.assertTrue(self.buyer.call("GET","state")["dataset"]["available"])

    def test_original_purchase_layout_no_identity_in_state(self):
        store=Store(catalog=ROOT/"examples"/"odin_sample.csv")
        self.addCleanup(store.close)
        _,r=store.request(None,"GET","/api/state")
        self.assertEqual(len(r["products"]),2)
        self.assertNotIn("Fictional One",json.dumps(r))
        self.assertEqual(r["dataset"]["mode"],"simulated")
        self.assertEqual(r["dataset"]["rows"],3)

    def test_reject_half_feed_and_empty_or_unsafe_catalog(self):
        with self.assertRaises(ValueError):
            Store(catalog=MERCHANT,stock_path=self.stock)
        for content in ["wrong,header\n", MERCHANT.read_text().replace("NEW-A",'<unsafe>')]:
            f=self.folder/"bad.csv"
            f.write_text(content)
            with self.assertRaises(ValueError):
                Store(catalog=f)

if __name__=="__main__":
    unittest.main()

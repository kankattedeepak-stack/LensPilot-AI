"""Reproduce the last-unit race on fresh CSV files through the shopping HTTP API."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter, process_time
import json

from stock_demo import ROOT, publish
from server import StoreServer, Store
from judge_cases import Shopper, require
from iteration0.oracle import issues, STAMP, NOW
from iteration0.metrics import CPU_INR_PER_HOUR

EXPECTED = [
    {"node":"BLR-LOCAL", "total_paise":84900, "days":2, "local_qty":1},
    {"node":"WH-FRESH", "total_paise":80000, "days":5, "local_qty":0},
]


def evaluate(server, stock, routes, report):
    client = Shopper(server.server_port)

    def call(label, method, endpoint, body=None, expected=200):
        tick, cpu = perf_counter(), process_time()
        step = {"input":label, "tool":method+" /api/"+endpoint, "expected_http":expected, "ok":False}
        report["steps"].append(step)
        try:
            result = client.call(method, endpoint, body, expected)
            step.update(ok=True, outcome=result.get("status", result.get("recovery",{}).get("strategy","ok")))
            return result
        finally:
            step.update(ms=round((perf_counter()-tick)*1000,4),
                        cpu_inr=(process_time()-cpu)*CPU_INR_PER_HOUR/3600)

    state=call("load_fresh_catalog","GET","state")
    require(state["dataset"]["mode"]=="file" and state["cart"] is None,"wrong_source_or_existing_hold")

    def verify(cart, phase, key=False):
        label=EXPECTED[phase]
        spec=dict(days=label["days"],category="eyeframe",city="bengaluru",lens_kind="single_vision",
                  blue=False,offers=True,limit=84900,attrs={"shape":"aviator","colour":"gunmetal"})
        with server.store.lock:
            bad=issues(server.store.db,cart,spec,state["profile"],own_hold=key)
        if (cart["product_id"],cart["node"],cart["eta_days"],cart["pricing"]["total_paise"])!=(
                "NEW-A", label["node"],label["days"],label["total_paise"]):
            bad.append("incorrect_receipt")
        report["steps"][-1]["verifier"]=dict(sku=cart["product_id"],node=cart["node"],
            total_paise=cart["pricing"]["total_paise"],days=cart["eta_days"],failed=bad)
        report["violations"]+=int(bool(bad))
        report["checked"]+=1
        require(not bad,"receipt_verification_failed")

    def empty(label):
        require(call(label,"GET","cart")["cart"] is None,"unauthorized_cart")
        with server.store.lock:
            require(not server.store.db.execute("SELECT 1 FROM holds").fetchone(),"unauthorized_stock_hold")

    for label, text in [("two_day_request","Gunmetal aviator eyeglasses to Bengaluru within 2 days up to Rs 849"),
                        ("lens","Use my lenses"),("fit","Use saved fit")]:
        page=call(label,"POST","assistant",{"text":text})
    require(page["status"]=="matches" and len(page["matches"])==1,"wrong_shortlist")
    verify(page["matches"][0]["cart"],0)
    quote=call("choose_first","POST","assistant",{"text":"Show #1","list_id":page["list_id"]})
    verify(quote["cart"],0)
    empty("unreserved")
    publish(stock,routes,0,STAMP)
    result=call("stale_hold_after_local_sellout","POST","cart",{"quote_id":quote["quote_id"]},409)
    recovery=result["recovery"]
    require(recovery["old_cart"]==quote["cart"] and recovery["strategy"]=="choice","missing_choice")
    option,=recovery["options"]
    require((option["kind"],option["product_id"],option["node"],option["total_paise"],option["eta_days"])==
            ("deadline","NEW-A","WH-FRESH",80000,5),"incorrect_tradeoff")
    empty("stale_hold_blocked")
    call("poisoned_hold_with_preview_id","POST","cart",{"quote_id":option["option_id"]},409)
    empty("preview_cannot_hold")
    accepted=call("approve_five_days","POST","accept",{"option_id":option["option_id"]})
    verify(accepted["cart"],1)
    empty("consent_is_not_a_hold")
    token=accepted["quote_id"]
    held=call("explicit_hold","POST","cart",{"quote_id":token})["cart"]["cart"]
    verify(held,1,token)
    saved=call("readback","GET","cart")["cart"]["cart"]
    verify(saved,1,token)
    require(saved==held==accepted["cart"],"receipt_changed")
    call("release","DELETE","cart")
    empty("released")


def main():
    report=dict(scope="Fictional Bengaluru stock loss, temporary full CSV snapshots, loopback HTTP",
                expected=EXPECTED,steps=[],checked=0,violations=0,api_inr=0,model_calls=0,ok=False)
    try:
        with TemporaryDirectory() as folder:
            stock,routes=Path(folder)/"stock.csv",Path(folder)/"routes.csv"
            publish(stock,routes,1,STAMP-1)
            store=Store(catalog=ROOT/"examples"/"fresh_catalog.csv",stock_path=stock,routes_path=routes,
                        clock=lambda:0,base_time=NOW)
            with StoreServer(0,store=store) as server:
                worker=Thread(target=server.serve_forever,args=(.01,),daemon=True)
                worker.start()
                try:
                    evaluate(server,stock,routes,report)
                finally:
                    server.shutdown()
                    worker.join()
        peak=max(row["ms"] for row in report["steps"])
        cost=sum(row["cpu_inr"] for row in report["steps"])
        report.update(peak_http_ms=peak,estimated_cpu_inr_per_cart=cost)
        require(peak<1000 and cost<0.10 and not report["violations"] and report["checked"]==5,"gate_failed")
        report["ok"]=True
    except Exception as error:
        report["failure"]=type(error).__name__
        report["last_input"]=report["steps"][-1]["input"] if report["steps"] else "initialization"
    print(json.dumps(report,indent=2))
    return int(not report["ok"])


if __name__=="__main__":
    raise SystemExit(main())

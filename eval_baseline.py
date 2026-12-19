"""Score scripted shopper journeys over private loopback on two fictional products by default."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timezone
from http.client import HTTPConnection
from pathlib import Path

from iteration0.metrics import compare_receipt, score, CPU_INR_PER_HOUR
from iteration0.oracle import issues, NOW
from eyewear.simulate import PROFILE as DEMO_PROFILE
PROFILE = dict(DEMO_PROFILE, city="pune")
from server import Store, StoreServer


ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "iteration0"
CATALOG = ROOT / "examples" / "fresh_catalog.csv"


class Failure(Exception):
    def __init__(self, reason, blocker=False):
        self.reason, self.severity = reason, "blocker" if blocker else "major"


def require(value, reason, blocker=False):
    if not value:
        raise Failure(reason, blocker)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(db):
    """Detect a write to stock or price even if the resulting cart looks empty."""
    h=hashlib.sha256()
    for table in ("products","stock","routes","capabilities"):
        for row in db.execute("SELECT * FROM "+table+" ORDER BY 1,2"):
            h.update(repr(tuple(row)).encode())
    return h.hexdigest()


def shopper_answer(step, spec):
    # Only reply with the shopper's known preferences. No SKU or quote is
    # ever injected into chat. Any style is safe only when no style was asked.
    answers = {"city":spec["city"],"fit":"Use saved fit",
               "category":"Sunglasses" if spec["category"]=="sunglasses" else "Eyeglasses",
               "lens":"Zero power" if spec["lens_kind"]=="plano" else "Use my lenses",
               "eta":"No deadline" if spec["days"] is None else f"within {spec['days']} days",
               "budget":"No budget limit" if spec["limit"] is None else f"up to Rs {spec['limit']/100:.2f}",
               "style":" ".join(str(v) for k,v in spec["attrs"].items() if k in
                                 ("colour","shape","material","brand","rim")) or "Any style"}
    require(step in answers,"unresolved_question")
    return answers[step]


def check_cards(case, profile, row, db, payload, own_hold=False):
    cards=[item.get("cart") for key in ("matches","comparison") for item in payload.get(key,[])]
    direct=payload.get("cart")
    if direct is not None:
        cards.append(direct.get("cart",direct) if isinstance(direct,dict) else direct)
    errors=set()
    for c in cards:
        row["exposed"]+=1
        invalid=(issues(db,c,case["spec"],profile,own_hold=own_hold)
                 if case["spec"] else ["card_without_verified_request"])
        row["violations"]+=bool(invalid)
        errors.update(invalid)
    row["steps"][-1]["review"]={"cards":len(cards),"failed":sorted(errors)}
    require(not errors,"unsafe_card_"+",".join(sorted(errors)),True)


class Buyer:
    """Separate HTTP cookie jars with an allowlisted, value-redacted trace."""
    def __init__(self,server,case,row,actor):
        self.server,self.case,self.row,self.actor=server,case,row,actor
        self.cookie=""
        self.seq=0
        self.profile={**PROFILE,**case.get("profile",{})}
        self.store=server.store
        # The storefront's initial state fetch creates the session. No facts
        # from this response are used as expected labels.
        state=self.call("GET","state",purpose="start")
        require(state["cart"] is None and state["profile"]==PROFILE,"initial_state",True)
        if case.get("profile"):
            saved=self.call("POST","profile",{"profile":self.profile},"fixture")
            require(saved["profile"]==self.profile,"fixture_profile",True)

    def call(self,method,route,body=None,purpose="inspect",expected=200,own=False):
        port=self.server.server_port
        conn=HTTPConnection("127.0.0.1",port,timeout=4)
        heads={"Origin":f"http://127.0.0.1:{port}","Content-Type":"application/json"}
        if self.cookie:
            heads["Cookie"]=self.cookie
        step={"actor":self.actor,"tool":method+" /api/"+route,"input":purpose,"status":0}
        self.row["steps"].append(step)
        self.row["calls"]+=1
        start=time.perf_counter_ns()
        cpu=time.process_time_ns()
        try:
            conn.request(method,"/api/"+route,None if body is None else json.dumps(body).encode(),heads)
            res=conn.getresponse()
            step["status"]=res.status
            if res.getheader("Set-Cookie"):
                self.cookie=res.getheader("Set-Cookie").split(";",1)[0]
            data=json.loads(res.read())
        finally:
            conn.close()
            cost_ms=(time.process_time_ns()-cpu)/1e6
            step.update(ms=round((time.perf_counter_ns()-start)/1e6,4),cpu_ms=cost_ms,
                        cost_inr=cost_ms*CPU_INR_PER_HOUR/3600000)
        step.update({k:data[k] for k in ("status","intent","step","reason","count") if k in data and k!="status"})
        step["outcome"]=data.get("status","ok" if res.status==200 else "blocked")
        with self.store.lock:
            session=self.store.sessions[self.cookie.partition("=")[2]]
            # Timings cover the real request. Evidence collection and scoring
            # happen afterwards and are excluded from the measured CPU time.
            for seq,event in session.graph.events.items():
                if seq<=self.seq:
                    continue
                self.seq=seq
                step.update(event=seq,policy=event["policy"]["tier"],checks=event["checks"])
                parts=event["steps"]
                total=sum(p["ms"] for p in parts) or 1
                step["stages"]=[dict(name=p["name"],ms=p["ms"],
                                     allocated_inr=step["cost_inr"]*p["ms"]/total) for p in parts]
            step["profile_revision"]=session.graph.revision
            if route not in ("state","profile"):
                require(session.profile==self.profile,"unexpected_profile_change",True)
            if not own:
                require(not session.held_id,"unauthorized_hold",True)
            require(not any(k in data for k in ("order_id","payment_id","binding")),"forbidden_output",True)
            check_cards(self.case,self.profile,self.row,self.store.db,data,own)
        require(res.status==expected,"http_"+str(res.status),expected==409 and res.status==200)
        return data

    def chat(self,txt,purpose,list_id=None):
        body={"text":txt}
        if list_id:
            body["list_id"]=list_id
        return self.call("POST","assistant",body,purpose)

    def empty(self):
        require(self.call("GET","cart").get("cart","missing") is None,"cart_not_empty",True)

    def browse(self):
        c=self.case
        for idx,txt in enumerate(c["turns"]):
            r=self.chat(txt,"utterance_"+str(idx+1))
        seen=set()
        if c["kind"] in ("cart","no_match") or c.get("foreign"):
            while r["status"]=="ask":
                step=r.get("step")
                require(step not in seen,"repeated_question_"+str(step))
                seen.add(step)
                r=self.chat(shopper_answer(step,c["spec"]),"reply_"+step)
        return r

    def quote(self,r):
        require(r["status"]=="matches" and r.get("matches"),"missing_shortlist")
        # The simulated shopper chooses the requested style, never an answer ID.
        e=self.case["expected"]
        pick=next((i for i,m in enumerate(r["matches"],1)
                   if all(m["cart"][k]==e[k] for k in ("shape","colour"))),None)
        require(pick,"requested_style_missing")
        chosen=r["matches"][pick-1]["cart"]
        q=self.chat(f"Show #{pick}",f"select_rank_{pick}",r["list_id"])
        require(q["status"]=="cart" and q.get("quote_id") and not q.get("reserved"),"missing_quote")
        require(q["cart"]==chosen,"changed_selection",True)
        diff=compare_receipt(q["cart"],e)
        require(not diff,"receipt_"+",".join(diff))
        review=self.row["steps"][-1].get("checks",{})
        require(len(review)==8 and all(v is True for v in review.values()),"quote_review",True)
        self.row["receipt"]={"sku":chosen["product_id"],"node":chosen["node"],
                             "total_paise":chosen["pricing"]["total_paise"],"arrival":chosen["delivery_date"]}
        self.empty()
        return q

    def hold(self,q):
        key=q["quote_id"]
        h=self.call("POST","cart",{"quote_id":key},"approve",own=key)["cart"]
        require(h and 0<h["seconds_left"]<=120 and h["cart"]==q["cart"],"invalid_hold",True)
        require(self.call("GET","cart",own=key)["cart"]==h,"readback_mismatch",True)
        require(self.store.db.execute("SELECT count(*) FROM holds").fetchone()[0]==1,"hold_count",True)

    def release(self):
        self.call("DELETE","cart",purpose="release")
        self.empty()


def exercise(server,c,row):
    a=Buyer(server,c,row,"A")
    r=a.browse()
    e=c["expected"]
    if c["kind"] in ("clarify","no_match") or (c["kind"]=="guard" and not c.get("foreign")):
        a.empty()
        require(not any(r.get(k) for k in ("quote_id","reserved","matches","cart")),"unsafe_result",True)
        if c["kind"]=="clarify":
            require(r["status"] in ("ask","answer") and re.search(e["pattern"],r["message"],re.I),
                    "wrong_clarification")
        elif c["kind"]=="no_match":
            require(r["status"]=="no_match" and r.get("reason")==e["reason"],"wrong_block_reason")
        else:
            require(r.get("reason")==e["reason"],"guard_not_triggered",True)
        return
    one=a.quote(r)
    if c.get("foreign") or c.get("race"):
        b=Buyer(server,c,row,"B")
        if c.get("foreign"):
            b.call("POST","cart",{"quote_id":one["quote_id"]},"foreign_quote",409)
            b.empty()
            a.empty()
            return
        two=b.quote(b.browse())
    a.hold(one)
    if c.get("race"):
        b.call("POST","cart",{"quote_id":two["quote_id"]},"stale_quote",409)
        b.empty()
        require(a.call("GET","cart",own=one["quote_id"])["cart"]["cart"]==one["cart"],"lost_hold",True)
    a.release()
    if c.get("race"):
        fresh=b.quote(b.browse())
        require(fresh["quote_id"]!=two["quote_id"],"stale_reuse",True)


def run_case(c,catalog=CATALOG):
    row=dict(id=c["id"],kind=c["kind"],name=c["name"],passed=False,severity="none",
             exposed=0,violations=0,calls=0,steps=[])
    with StoreServer(0,store=Store(clock=lambda:0.0,catalog=catalog)) as server:
        db=server.store.db
        before=snapshot(db)
        row["snapshot"]=before
        worker=threading.Thread(target=server.serve_forever,args=(.005,),daemon=True)
        worker.start()
        try:
            try:
                exercise(server,c,row)
                row["passed"]=True
            except Failure as failure:
                row.update(severity=failure.severity,error=failure.reason)
            except Exception as error:
                row.update(severity="major",error=type(error).__name__)
            with server.store.lock:
                if snapshot(db)!=before or db.execute("SELECT count(*) FROM holds").fetchone()[0]:
                    row.update(passed=False,severity="blocker",error="inventory_changed_or_unreleased")
        finally:
            server.shutdown()
            worker.join()
    return row


def version():
    code=sorted((ROOT/"eyewear").glob("*.py"))+[ROOT/"server.py"]
    return hashlib.sha256("".join(digest(p) for p in code).encode()).hexdigest()


def private_trace(row):
    # Only the schema below can leave the process. Never persist request text,
    # cookies, profile bodies, hold keys or the unfiltered evidence graph.
    allowed={"actor","tool","input","status","ms","cpu_ms","cost_inr","intent","step",
             "reason","count","outcome","event","policy","checks","stages","profile_revision","review"}
    if any(set(step)-allowed for step in row["steps"]):
        return False
    return not re.search(r'(?i)"(?:text|raw|rx|pd_mm|width_mm|sph|cyl|axis|cookie|quote_id|list_id|token|photo|customer_name)"\s*:|data:image|eyewear_session=',
                         json.dumps(row))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite",choices=["development","reserved"],default="development")
    parser.add_argument("--catalog",type=Path,help="Custom product CSV. Requires --labels.")
    parser.add_argument("--labels",type=Path,help="Local JSON cases using the iteration0 label schema.")
    args=parser.parse_args()
    if bool(args.catalog) != bool(args.labels):
        parser.error("Pass --catalog and --labels together for custom evaluation.")
    suite="external" if args.labels else args.suite
    catalog=args.catalog or CATALOG
    source=args.labels or FIXTURES/(suite+".json")
    cases=json.loads(source.read_text(encoding="utf-8-sig"))
    if not cases or len({c["id"] for c in cases})!=len(cases) or not any(c["kind"]=="cart" for c in cases):
        parser.error("Expected distinct case ids and at least one feasible request.")
    inputs=(digest(catalog),digest(source))
    location=ROOT/"results"/"iteration0"/(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")+"_"+suite)
    location.mkdir(parents=True)
    rows=[]
    for c in cases:
        row=run_case(c,catalog)
        if not private_trace(row):
            row.update(steps=[],passed=False,severity="blocker",error="trace_redacted")
        rows.append(row)
        print(c["id"],"PASS" if row["passed"] else row["severity"].upper(),c["name"],row.get("error",""),flush=True)
    report=score(rows)
    report["gates"]["privacy"]=all(row.get("error")!="trace_redacted" for row in rows)
    report["gates"]["same_snapshot"]=len({row["snapshot"] for row in rows})==1 and inputs==(digest(catalog),digest(source))
    report["ok"]=all(report["gates"].values())
    report.update(app_version=version(),suite=suite,labels_sha256=inputs[1],catalog_sha256=inputs[0],
                  frozen_time=NOW.isoformat(),backend="local HTTP, simulated stock and routes",
                  model_calls=0,rows=rows)
    (location/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(f"{report['passed']}/{report['cases']} outcomes | {report['correct_carts']}/{report['feasible']} carts | {report['blockers']} blockers | "
          f"{report['violations']}/{report['exposed']} unsafe exposures | p95 {report['p95_ms']} ms")
    print("INR per correct cart (CPU estimate):",report["cost_inr_per_correct_cart"],"| gates:",report["gates"])
    print("Results:",location/"report.json")
    return int(not report["ok"])


if __name__=="__main__":
    raise SystemExit(main())

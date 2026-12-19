"""A judge can break a quote in a short-lived private copy of the shopping service."""
from __future__ import annotations

import secrets
from copy import deepcopy
from dataclasses import dataclass

from .faults import SCENARIOS, inject
from .store import Store, StoreError

MAX_TRIALS = 8


@dataclass
class Trial:
    store: Store
    buyer: str
    token: str
    expires: int
    report: dict
    quote_id: str | None = None

    def close(self):
        self.store.close()


def _summary(reply):
    """Only preset tests are exportable. No session identifiers, text or profile fields."""
    keys = ("product_id", "total_paise", "eta_days")
    result = reply["recovery"] or {}
    cart = result.get("cart") or {}
    expected = {"outcome": reply["outcome"], "product_id": cart.get("product_id"),
                "total_paise": cart.get("pricing", {}).get("total_paise"), "eta_days": cart.get("eta_days"),
                "options": [{k: item[k] for k in ("kind", *keys)} for item in result.get("options", ())]}
    return {"version": 1, "scenario": reply["scenario"], "expected": expected}


def _finish(trial, trace):
    report = deepcopy(trial.report)
    events = trial.store.sessions[trial.buyer].graph.snapshot()["events"]
    report["trace"] = [{"action":e["action"], "status":e["status"], "steps":e["steps"],
                         "elapsed_ms":e["elapsed_ms"], "checks":e["checks"]} for e in reversed(events)]
    trace.step("Isolated test", report["scenario"] + " · " + report["outcome"])
    report["trial_id"] = trial.token
    return report


def run(parent, session, data, stamp, trace):
    """Every press starts a new private trial. Only the parent session can advance it."""
    name = data["scenario"]
    custom = data.get("quote_id")
    if custom:
        q = session.quotes.get(custom)
        if not q or session.held_id == custom or not session.graph.permits(q.origin, q.result["cart"]):
            raise StoreError(409, "Select a current, unreserved quote for this test.")
    if session.trial:
        session.trial.close()
        session.trial = None
    if sum(s.trial is not None for s in parent.sessions.values()) >= MAX_TRIALS:
        raise StoreError(429, "The test area is full. Please try again in a moment.")

    box = Store(clock=parent.clock)
    box.is_sandbox = True
    try:
        payload = {"text": SCENARIOS[name]}
        if custom:
            # Respect other buyers' active holds without copying any reservation authority.
            parent.db.backup(box.db)
            box.db.execute("""UPDATE stock SET qty=max(0,qty-(SELECT count(*) FROM holds h
                           WHERE h.node=stock.node AND h.product_id=stock.product_id AND h.expires>?))""",
                           (stamp,))
            box.db.execute("DELETE FROM holds")
            box.start, box.epoch, box.feed_time = parent.start, parent.epoch, stamp
            box._index_products()
            box.ingestion, box.tag, box.bundled = parent.ingestion, parent.tag, parent.bundled
            box.sentinel.last = stamp
            payload = {"text": q.text}
            if "selected_sku" in q.result:
                payload["product_id"] = q.result["selected_sku"]
            trace.link(trace.root, "simulates", (f"event:{q.origin}", f"Quote #{q.origin}"))
        sid, _ = box.request(None, "GET", "/api/state")
        if custom:
            box.sessions[sid].profile = deepcopy(q.guided_profile or session.profile)
        _, initial = box.request(sid, "POST", "/api/quote", payload)
        if initial.get("status") != "cart" or (custom and initial["cart"] != q.result["cart"]):
            raise StoreError(409, "The original offer has changed. Verify the pair before testing it.")
        original = initial["cart"]
        fault = inject(box, sid, original, name)
        recovery = None
        if not fault["blocked"]:
            # Make a real stale reservation attempt. Even a valid alternative must
            # pass through a new confirmation before the test can hold inventory.
            try:
                box.request(sid, "POST", "/api/cart", {"quote_id": initial["quote_id"]})
            except StoreError as conflict:
                if conflict.status != 409 or not conflict.recovery:
                    raise StoreError(503, "Could not verify recovery in this test.") from conflict
                recovery = conflict.recovery
            else:
                raise StoreError(503, "Safety test failed. The isolated cart has been discarded.")
        if box.db.execute("SELECT 1 FROM holds LIMIT 1").fetchone():
            raise StoreError(503, "Unexpected test reservation. Sandbox discarded.")
        outcome = ("recovered" if recovery and recovery["status"] == "cart"
                   else "negotiation" if recovery and recovery.get("options") else "blocked")
        report = {"outcome": outcome, "scenario": name, "original": original, "fault": fault,
                  "input": None if custom else payload["text"], "recovery": recovery,
                  "sandbox": True, "held": False}
        if not custom:
            report["regression"] = _summary(report)
        trial = Trial(box, sid, secrets.token_urlsafe(24), stamp+180, report,
                      (recovery or {}).get("quote_id"))
        public = _finish(trial, trace)
        session.trial = trial
        return public
    except Exception:
        box.close()
        raise


def advance(session, data, trace):
    trial = session.trial
    if not trial or trial.token != data["trial_id"]:
        raise StoreError(409, "This test has ended. Start a new challenge.")
    op = data["action"]
    if op == "reset":
        trial.close()
        session.trial = None
        trace.step("Test reset", "Discarded the private inventory and any test hold")
        return {"outcome": "reset", "sandbox": True}
    if op == "accept" and trial.report["outcome"] == "negotiation":
        _, quote = trial.store.request(trial.buyer, "POST", "/api/accept", {"option_id": data["option_id"]})
        # The test dialog needs only the receipt. Do not echo revised shopper text.
        quote.pop("approved_text", None)
        trial.quote_id = quote["quote_id"]
        trial.report.update(outcome="approved", recovery=quote)
        trace.step("Test approval", "One revised limit · test cart still empty")
    elif op == "hold" and trial.quote_id and trial.report["outcome"] in ("approved", "recovered"):
        _, result = trial.store.request(trial.buyer, "POST", "/api/cart", {"quote_id": trial.quote_id})
        trial.report.update(outcome="held", held=True, seconds_left=result["cart"]["seconds_left"])
        trace.step("Test hold", "Verified inside the isolated inventory only")
    else:
        raise StoreError(409, "That action is unavailable at this stage of the test.")
    return _finish(trial, trace)

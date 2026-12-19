"""Recheck server-owned proposals and rebuild failed quotes without reserving anything."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import secrets

from .engine import shop
from .guard import assess
from .policy import TTL_SECONDS, CUTOFF_HOUR
from .trail import Trace


@dataclass
class Choice:
    text: str
    preview: dict
    origin: int
    revision: int
    expires: int
    guided: bool = False


def offer_choices(store, session, text, sku, public, now, trace, *, guided_profile=None):
    # Options are one session-local generation, with no reservation authority.
    from .negotiation import propose
    options = []
    profile = session.profile if guided_profile is None else guided_profile
    for plan in propose(store.db, text, profile, now, product_id=sku):
        cart, revised = plan["cart"], plan["text"]
        payload = {"text": revised, "product_id": cart["product_id"]}
        if assess("POST", "/api/quote", payload)["tier"] != "read":
            continue
        stamp = int(now.timestamp())
        cutoff = now.replace(hour=CUTOFF_HOUR, minute=0, second=0, microsecond=0)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        expires = min(stamp + 120, min(cart["stock_asof"], cart["route_asof"]) + TTL_SECONDS + 1,
                      int((cutoff if now < cutoff else midnight).timestamp()))
        if expires <= stamp:
            continue
        token = secrets.token_urlsafe(24)
        session.options[token] = Choice(revised, cart, trace.event_id, session.graph.revision, expires, guided_profile is not None)
        option = {k: plan[k] for k in ("kind", "before", "after")}
        option.update({k: cart[k] for k in ("product_id", "delivery_date", "node", "eta_days", "city",
                                           "blue_cut", "lens_kind")})
        option.update(option_id=token, seconds_left=expires-stamp,
                      total_paise=cart["pricing"]["total_paise"], width_mm=cart["fit"]["width_mm"])
        options.append(option)
        trace.link(trace.root, "offers " + plan["kind"] + " change", session.graph.frame(cart))
    if options:
        public["options"] = options
        public["message"] = "No pair meets every requirement. Each option below changes just one limit."
    trace.step("One change at a time", f"{len(options)} verified alternatives · no hold")


def accept(store, session, token, now, stamp, trace):
    from .store import StoreError
    choice = session.options.get(token)
    if (not choice or choice.expires <= stamp or choice.revision != session.graph.revision
            or choice.origin not in session.graph.events):
        raise StoreError(409, "This option is no longer available. Run your original request again.")
    if session.held_id:
        raise StoreError(409, "Remove the held pair before changing your requirements.")
    # Consuming either choice consumes the whole set. No browser-supplied text or prices.
    session.options.clear()
    trace.link(trace.root, "approves change to", (f"event:{choice.origin}", f"Request #{choice.origin}"))
    payload = {"text": choice.text, "product_id": choice.preview["product_id"]}
    if assess("POST", "/api/quote", payload)["tier"] != "read":
        raise StoreError(409, "Please check your request again.")
    profile = session.profile
    if choice.guided:
        if session.guide is None:
            raise StoreError(409, "Search expired. Verify the pair again.")
        profile = session.guide.profile(session.profile)
    fresh = shop(store.db, choice.text, profile, now=now, product_id=payload["product_id"],
                 trace=trace if choice.guided else None)
    if fresh.get("cart") != choice.preview:
        raise StoreError(409, "This option changed. Run your original search for current choices.")
    trace.step("Customer approval", "Selected terms rechecked against current data")
    if choice.guided:
        from .guide import recovered_quote
        response = recovered_quote(session, choice.text, profile, fresh, now, stamp, trace)
    else:
        response = store._quote(session, payload, now, stamp, trace)
    response["approved_text"] = choice.text
    return response


def recover(store, session, quote, failed_event, now, stamp):
    """Try alternate fulfilment first, then any allowed frame, then a single explicit change."""
    old = quote.result["cart"]
    if quote.guided_profile is not None:
        return _recover_guided(store, session, quote.text, quote.guided_profile, old, failed_event, now, stamp)
    payload = {"text": quote.text}
    pin = quote.result.get("selected_sku")
    policy = assess("POST", "/api/quote", payload)
    if policy["tier"] != "read":
        return None
    tr = Trace("recovery")
    session.graph.begin(tr, policy)
    tr.link(tr.root, "rechecks", (f"event:{failed_event}", f"Blocked hold #{failed_event}"))
    tr.step("Reservation stopped", "No inventory taken. Checking the same frame first.")
    if pin or shop(store.db, quote.text, session.profile, now=now,
                   product_id=old["product_id"]).get("status") == "cart":
        payload["product_id"] = pin or old["product_id"]
    else:
        tr.step("Other frames", "Same frame unavailable within the original limits")
    reply = store._quote(session, payload, now, stamp, tr)
    if reply["status"] == "cart":
        new = reply["cart"]
        reply["strategy"] = "same_frame" if new["product_id"] == old["product_id"] else "other_frame"
        tr.step("Replacement", "Fresh verified quote · confirmation required")
    else:
        reply["strategy"] = "choice" if reply.get("options") else "blocked"
    reply["old_cart"] = old
    reply["event_id"] = tr.event_id
    store._finish(session, tr, "quoted" if reply["status"] == "cart" else reply["status"],
                  "" if reply["status"] == "cart" else reply.get("reason", ""))
    return reply

def recover_selection(store, session, search, old, now, stamp, trace):
    """Typed cart actions can go stale between displaying and selecting a frame."""
    from .guide import canonical
    trace.step("Selection changed", "Original card unavailable. No hold was made.")
    reply = _recover_guided(store,session,canonical(search.terms,now.date()),
                            search.profile(session.profile),old,trace.event_id,now,stamp)
    if not reply:
        return dict(status="answer",message="The offer changed. Refresh your options before choosing.",
                    choices=["Refresh options"])
    return dict(status="recovery", recovery=reply, list_id=reply["list_id"],
                message="Your previous offer changed. Please review the new terms before reserving.")


def _recover_guided(store, session, text, profile, old, failed_event, now, stamp):
    """Recheck the original SKU. A trade-off cannot update terms before approval."""
    from .guide import canonical, recovered_quote, _discard
    s=session.guide
    if not s or s.profile(session.profile)!=profile:
        return None
    # Compare semantics, not spelling. An accepted proposal may express a
    # deadline in days, while regular guided quotes use an absolute date.
    from .intent import parse
    if not text or parse(text,now.date())!={**s.terms,"issues":[]}:
        return None
    text=canonical(s.terms,now.date())
    sku=old["product_id"]
    policy=assess("POST","/api/quote",{"text":text,"product_id":sku})
    if policy["tier"]!="read":
        return None
    tr=Trace("recovery")
    session.graph.begin(tr,policy)
    tr.link(tr.root,"rechecks",(f"event:{failed_event}",f"Blocked request #{failed_event}"))
    tr.link(tr.root,"original pair",session.graph.frame(old))
    tr.step("Reservation stopped","No inventory taken. Rechecking the selected frame and original fit.")
    session.options.clear()
    _discard(session)
    s.reset_results()
    fresh=shop(store.db,text,profile,now=now,product_id=sku,trace=tr)
    if fresh["status"]=="cart":
        reply=recovered_quote(session,text,profile,fresh,now,stamp,tr)
        reply["strategy"]="same_frame"
        tr.step("Replacement","Verified on the same terms. New confirmation required.")
    else:
        reply=fresh
        if fresh.get("reason") in ("budget","deadline"):
            offer_choices(store,session,text,sku,reply,now,tr,guided_profile=profile)
        reply["strategy"]="choice" if reply.get("options") else "blocked"
        if reply["strategy"]=="blocked":
            tr.step("No replacement","No eligible route for the selected SKU. Cart unchanged.")
    reply.update(guided=True,old_cart=old,event_id=tr.event_id,sample=s.fit=="demo",
                 list_id=s.list_id,summary_parts=s.summary(session.profile),edits=s.edits(session.profile))
    store._finish(session,tr,"quoted" if reply["status"]=="cart" else reply["status"],
                  "" if reply["status"]=="cart" else reply.get("reason",""))
    return reply

"""Session-scoped adapter over the local catalog, policy, quote and reservation engine."""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import threading
import time
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .db import SCHEMA, transaction
from .guard import assess
from . import repair
from .monitor import Sentinel
from .trail import ContextGraph, Trace
from .engine import reserve, shop
from .ingest import load_csv
from .snapshot_feed import SnapshotFeed
from .policy import local_time
from .intent import parse, style_context
from .faq import answer
from .policy import TTL_SECONDS, band, resolve
from .simulate import CITIES, DEMO_TIME, PROFILE, seed_live

CATALOG = Path(__file__).resolve().parents[1] / "examples" / "demo_catalog.csv"
VISIBLE = ("city", "shape", "colour", "size", "blue_cut", "budget_paise", "deadline")
SESSION_LIFETIME = 3600


class StoreError(Exception):
    def __init__(self, status, message, *, stale=False):
        super().__init__(message)
        self.status = status
        self.stale = stale
        self.recovery = None


@dataclass
class Session:
    last_seen: int
    profile: dict = field(default_factory=lambda: {**deepcopy(PROFILE), "city": "pune"})
    # Display provenance only. No photo data or control flags go to the cart engine.
    fit_source: str | None = None
    quotes: dict = field(default_factory=dict)
    held_id: str | None = None
    options: dict = field(default_factory=dict)
    trial: object | None = None
    graph: ContextGraph = field(default_factory=ContextGraph)
    # The optional local model gets a bounded number of style attempts per session.
    suggestions_left: int = 3
    last_run: dict = field(default_factory=dict)
    style_pending: tuple | None = None
    guide: object | None = None


@dataclass
class Quote:
    text: str
    result: dict
    expires: int
    origin: int
    guided_profile: dict | None = None
    sample: bool = False


class Store:
    """One in-memory store. All SQLite access is serialized across request threads."""

    def __init__(self, clock=time.monotonic, model=None, *, catalog=None, stock_path=None,
                 routes_path=None, base_time=None):
        self.feed = SnapshotFeed(stock_path,routes_path) if stock_path is not None or routes_path is not None else None
        self.epoch = local_time(base_time) if base_time else (local_time() if self.feed else DEMO_TIME)
        self.catalog = Path(catalog) if catalog is not None else CATALOG
        self.model = model
        self.is_sandbox = False
        self.clock, self.start = clock, clock()
        self.lock = threading.Lock()
        self.sessions = {}
        self.db = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        try:
            # Identify the input without recording or transmitting any source paths.
            before = self.catalog.stat()
            with self.catalog.open("rb") as source:
                self.tag = hashlib.file_digest(source, "sha256").hexdigest()
            self.ingestion = load_csv(self.db, self.catalog)
            after = self.catalog.stat()
            if (before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):
                raise ValueError("Catalog changed during startup. Retry with a stable file.")
            if not self.ingestion["products"] or self.ingestion["rejected_rows"]:
                raise ValueError(f"Catalog rejected. Check required fields, duplicates, units and price. "
                                 f"{self.ingestion['rejected_rows']} rejected rows.")
            if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}",sku)
                   or sku in ("constructor","prototype","__proto__") for sku, in
                   self.db.execute("SELECT product_id FROM products")):
                raise ValueError("Invalid SKU. Use a letter or digit followed by letters, digits or ._:-")
            self.bundled = self.catalog == CATALOG  # Bundled data is always synthetic.
            # The lens feasibility and discount policies remain explicitly simulated.
            seed_live(self.db, self.epoch)
            if self.feed:
                self.feed.refresh(self.db,self.now(),initial=True)
            self.feed_time = int(self.epoch.timestamp())
            self.sentinel = Sentinel(self.feed_time)
            self._index_products()
        except BaseException:
            self.db.close()
            raise

    def dataset(self):
        return dict(**self.ingestion, name="Synthetic demo" if self.bundled else "Imported CSV",
                    bundled=self.bundled,tag=self.tag[:12],
                    revision=self.feed.revision if self.feed else 1,
                    mode="file" if self.feed else "simulated",
                    available=self.feed.available if self.feed else True)

    def _index_products(self):
        # Only reindex on catalog initialization. Every hold reads current facts.
        products = self.db.execute("""
            SELECT p.*, c.blue_cut, c.single_vision, c.plano,
                   EXISTS(SELECT 1 FROM stock s WHERE s.product_id=p.product_id
                          AND s.qty > 0) AS has_stock
            FROM products p JOIN capabilities c USING(product_id) ORDER BY p.product_id
        """)
        self.products = {row["product_id"]: dict(row) for row in products}

    def close(self):
        with self.lock:
            for session in self.sessions.values():
                if session.trial:
                    session.trial.close()
                    session.trial = None
            self.db.close()

    def now(self):
        # Advance the demo's calendar and reservations using elapsed real time.
        return self.epoch + timedelta(seconds=self.clock() - self.start)

    def _tick(self):
        now = self.now()
        stamp = int(now.timestamp())
        if stamp - self.sentinel.last >= 900:
            self.sentinel.scan(stamp)
        if self.feed:
            self.feed.refresh(self.db,now)
        elif stamp - self.feed_time > TTL_SECONDS:
            # Synthetic feed heartbeat only. Production must use source timestamps.
            # Existing quotes already expire at or before this boundary.
            with transaction(self.db, write=True):
                self.db.execute("UPDATE stock SET asof=?", (stamp,))
                self.db.execute("UPDATE routes SET asof=?", (stamp,))
            self.feed_time = stamp
        self.db.execute("DELETE FROM holds WHERE expires <= ?", (stamp,))
        for key, session in list(self.sessions.items()):
            if session.trial and (stamp >= session.trial.expires or stamp-session.last_seen > SESSION_LIFETIME):
                session.trial.close()
                session.trial = None
            session.options = {k: v for k,v in session.options.items() if v.expires > stamp}
            if stamp - session.last_seen > SESSION_LIFETIME:
                del self.sessions[key]
                continue
            session.quotes = {k: v for k, v in session.quotes.items() if v.expires > stamp}
            if session.held_id not in session.quotes:
                session.held_id = None
        return now, stamp

    @staticmethod
    def _cart(session, stamp):
        if session.held_id is None:
            return {"cart": None}
        q = session.quotes[session.held_id]
        return {"cart": {"cart": q.result["cart"], "seconds_left": q.expires - stamp,
                         **({"sample":True} if q.sample else {})}}

    @staticmethod
    def _profile(session, profile):
        if session.held_id:
            raise StoreError(409, "Remove your reserved pair before changing your profile.")
        if not isinstance(profile, dict):
            raise StoreError(400, "Enter your fit, lens choice and delivery city.")
        # The browser analyzes photos locally. The public form accepts only the
        # reviewed shape and width, never unstructured history, images or landmarks.
        if "face_proportion" in profile:
            raise StoreError(400, "Use the face shape and width fields for this profile.")
        source = None
        if "fit_source" in profile or "fit_confirmed" in profile:
            profile = profile.copy()
            source = profile.pop("fit_source", None)
            if source not in ("photo_shape", "photo_scale") or profile.pop("fit_confirmed", None) is not True:
                raise StoreError(400, "Review and confirm the photo fit before saving.")
            # A shape-only result requires an independently supplied width.
            # Neither mode may substitute a previous profile value for a missing field.
            width = profile.get("width_mm")
            if type(width) not in (int, float) or not 126 <= width <= 200 or (2 * width) % 1:
                raise StoreError(400, "Enter a face width of 126 to 200 mm in 0.5 mm steps.")
        req, errors = resolve({"issues": []}, profile)
        if errors:
            raise StoreError(400, " ".join(errors))
        if req["city"] not in CITIES:
            raise StoreError(400, "Choose one of the supported delivery cities.")
        # Demo membership is an explicit simulator toggle. A merchant deployment
        # must replace this with authenticated, server-supplied entitlements.
        session.profile = {**deepcopy(profile), "city": req["city"], "face_shape": req["face_shape"]}
        session.profile.setdefault("member", False)
        session.fit_source = source
        session.quotes.clear()
        if session.guide:
            # Preserve conversational preferences, never reuse old fit or old selections.
            search = session.guide
            search.reset_results()
            search.history.clear()
            search.fit = ""
            search.needs_rx = False
            # Retain explicit dimensions until the new profile matches or the
            # shopper explicitly replaces them. The next turn checks both.
            search.step = search.next_step()
        session.options.clear()
        session.style_pending = None
        if session.trial:
            session.trial.close()
            session.trial = None
        return {"profile": session.profile, "fit_source": session.fit_source}

    def _quote(self, session, data, now, stamp, trace):
        text = data.get("text")
        sku = data.get("product_id")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1024 or len(text) > 1024:
            raise StoreError(400, "Enter a request of 1 to 1,024 characters.")
        if "product_id" in data and (not isinstance(sku, str) or sku not in self.products):
            raise StoreError(404, "This product is unavailable.")
        memory = data.get("memory_sku")
        if sku is None and memory is None:
            response = answer(text)
            if response:
                trace.step("FAQ retrieval", "Informational response only")
                return {"status":"answer", "message":response}
        # A short style answer must not erase an earlier cap, coating or date.
        # An explicit new search (including New chat) starts without those terms.
        continued = False
        if data.get("new_search"):
            session.style_pending = None
        if session.style_pending and not sku and not memory:
            kept, day = session.style_pending
            combined = kept + ", " + text
            if day != now.date() or assess("POST", "/api/quote", {"text":combined})["tier"] != "read":
                session.options.clear()
                return {"status":"clarify", "questions":["Start a new chat and restate your full requirements."]}
            text = combined
            continued = True
            trace.step("Style follow-up", "Kept previous constraints and rechecked combined request")
        parsed = parse(text, now.date())
        if memory is not None:
            source = self.products.get(memory)
            if (not source or sku or any(not source[k] or parsed.get(k) != source[k]
                                         for k in ("colour", "shape", "classification"))):
                raise StoreError(400, "Saved style changed. Start a fresh search.")
            trace.step("Style memory", "Colour, shape and category checked against catalog")
        session.options.clear()
        trace.step("Routing", "Pinned product" if sku else "Structured search")
        result = shop(self.db, text, session.profile, now=now, product_id=sku, trace=trace)
        public = {k: v for k, v in result.items() if k != "binding"}
        public["intent"] = {k: parsed[k] for k in VISIBLE if k in parsed}
        if continued:
            public["combined_text"] = text
        if not sku and not memory:
            if result["status"] == "clarify":
                retained = style_context(text, parsed, now.date())
                if retained:
                    session.style_pending = (retained, now.date())
                if session.style_pending:
                    public["awaiting_style"] = True
            else:
                session.style_pending = None
        if result["status"] == "cart":
            token = secrets.token_urlsafe(24)
            expires = int(datetime.fromisoformat(result["expires_at"]).timestamp())
            if len(session.quotes) >= 32:
                oldest = next(k for k in session.quotes if k != session.held_id)
                del session.quotes[oldest]
            trace.step("Quote issued", "No inventory change")
            session.graph.quote(trace, result["cart"], memory)
            session.quotes[token] = Quote(text, result, expires, trace.event_id)
            public.update(quote_id=token, seconds_left=expires - stamp)
        elif result["status"] == "no_match" and sku:
            product = self.products[sku]
            if any(product[k] is None for k in ("size", "width_mm", "colour", "bridge_mm",
                                                "temple_mm", "lens_mm")):
                public.update(reason="measurements", message="This frame has incomplete fit data. "
                              "Choose a frame with verified measurements.")
            elif product["size"] != band(product["width_mm"]):
                public.update(reason="fit", message="This frame's width and size label disagree. "
                              "Choose another frame.")
            elif product["classification"] == "sunglasses" and result["reason"] == "lens":
                public["message"] = ("Demo sunglasses only support zero power without blue-cut. "
                                     "Please check your lens requirements.")
        if (public["status"] == "no_match" and public.get("reason") in ("budget", "deadline")
                and not session.held_id):
            repair.offer_choices(self, session, text, sku, public, now, trace)
        return public

    def _hold(self, session, token, now, stamp, trace):
        if self.sentinel.failures:
            raise StoreError(503, "The local checks failed. Reservations are paused for review.")
        if not isinstance(token, str) or token not in session.quotes:
            raise StoreError(409, "This quote has expired or changed. Verify your pair again.")
        if session.held_id and token != session.held_id:
            raise StoreError(409, "Your cart already holds a pair. Remove it to switch frames.")
        q = session.quotes[token]
        if not session.graph.permits(q.origin, q.result["cart"]):
            raise StoreError(409, "The decision or profile has changed. Verify again.")
        trace.link(trace.root, "reserves", (f"event:{q.origin}", f"Quote #{q.origin}"))
        trace.link(trace.root, "uses", session.graph.profile())
        trace.step("Context graph", f"Verified quote #{q.origin} and current profile")
        # No price, SKU, profile, prescription or inventory state comes from this POST.
        profile = q.guided_profile if q.guided_profile is not None else session.profile
        held = reserve(self.db, q.text, profile, q.result, token, now=now, trace=trace)
        if held["status"] != "held":
            raise StoreError(409, "Availability or pricing changed. I checked your options again.", stale=True)
        trace.step("Reservation", "One held pair · no payment")
        session.held_id, q.expires = token, held["expires"]
        return self._cart(session, stamp)

    def _feedback(self, session, data):
        event = session.graph.events.get(data["event_id"])
        if not event or event["action"] not in ("hold", "quote", "accept", "recovery", "assistant") or "feedback" in event:
            raise StoreError(409, "Choose a recent quote or hold that has not received feedback.")
        issue = data["rating"] == "issue"
        event["feedback"] = {
            "rating": data["rating"], "category": data["category"],
            "probe": self.sentinel.check(data["category"]) if issue else None,
        }
        return {"feedback": event["feedback"]}

    def request(self, session_id, method, path, data=None):
        return self._dispatch(session_id, method, path, data, scope=self.lock)

    def _dispatch(self, session_id, method, path, data, *, scope):
        """All external requests acquire the lock. A nested hold already owns it."""
        data = {} if data is None else data
        trace = Trace("pending")
        decision = assess(method, path, data)
        action = trace.action = decision["action"]
        with scope:
            now, stamp = self._tick()
            if session_id not in self.sessions:
                if decision["tier"] == "deny":
                    raise StoreError(decision["status"], decision["message"])
                if method != "GET":
                    raise StoreError(409, "Your session expired. Reload the page to start again.")
                if len(self.sessions) >= 512:
                    raise StoreError(503, "This demo is busy. Try again later.")
                session_id = secrets.token_urlsafe(32)
                self.sessions[session_id] = Session(stamp)
            session = self.sessions[session_id]
            session.last_seen = stamp
            graph = session.graph
            if decision["tier"] == "read":
                if action == "state":
                    # Availability badges use the same snapshot as the search, minus active holds.
                    available={p[0] for p in self.db.execute("""
                        SELECT DISTINCT s.product_id FROM stock s WHERE s.qty >
                        (SELECT count(*) FROM holds h WHERE h.product_id=s.product_id AND h.node=s.node)
                        AND s.asof BETWEEN ? AND ?""",(stamp-TTL_SECONDS,stamp))}
                    items = [dict(p,has_stock=int(sku in available)) for sku,p in self.products.items()]
                    return session_id, dict(products=items, dataset=self.dataset(), profile=session.profile,
                                            fit_source=session.fit_source,
                                            now=now.isoformat(), ai_enabled=bool(self.model),
                                            **self._cart(session, stamp))
                if action == "cart":
                    current=self._cart(session,stamp)
                    if self.feed or not self.bundled:
                        current["dataset"]=self.dataset()
                    return session_id,current
                if action == "scenarios":
                    from .lab import scenarios
                    return session_id, scenarios(data)
                if action == "evidence":
                    return session_id, {**graph.snapshot(), "monitor": self.sentinel.state(),
                                        "suggestions_left": session.suggestions_left if self.model else 0}

            graph.begin(trace, decision)
            try:
                if decision["tier"] == "deny":
                    raise StoreError(decision["status"], decision["message"])
                if decision["tier"] == "review":
                    if action in ("quote","assistant"):
                        session.options.clear()
                    trace.step("Exception", "Customer clarification required")
                    response = ({"status": "clarify", "questions": [decision["message"]], "reason": "guard_review"}
                                if action == "quote" else {"suggestion": None})
                    if action == "assistant":
                        response = dict(status="answer",message=decision["message"], reason="guard_review")
                    status = "review"
                elif action == "assistant":
                    from .guide import chat
                    response = chat(self, session, data, now, stamp, trace)
                    status = "quoted" if response["status"]=="cart" else response["status"]
                elif action == "profile":
                    old = graph.profile()
                    response = self._profile(session, data.get("profile"))
                    graph.revision += 1
                    trace.link(graph.profile(), "replaces", old)
                    trace.step("Profile saved", "Previous quotes invalidated")
                    status = "saved"
                elif action == "quote":
                    response = self._quote(session, data, now, stamp, trace)
                    status = "quoted" if response["status"] == "cart" else response["status"]
                    if status == "clarify":
                        trace.step("Exception", "Customer clarification required")
                elif action == "accept":
                    response = repair.accept(self, session, data["option_id"], now, stamp, trace)
                    status = "quoted" if response["status"] == "cart" else response["status"]
                elif action in ("challenge", "trial"):
                    if self.is_sandbox:
                        raise StoreError(403, "Tests cannot start nested tests.")
                    from .challenge import run, advance
                    response = (run(self, session, data, stamp, trace) if action == "challenge"
                                else advance(session, data, trace))
                    status = response["outcome"]
                elif action == "hold":
                    response = self._hold(session, data.get("quote_id"), now, stamp, trace)
                    status = "held"
                elif action == "release":
                    if session.held_id:
                        source = session.quotes[session.held_id].origin
                        trace.link(trace.root, "releases", (f"event:{source}", f"Quote #{source}"))
                        self.db.execute("DELETE FROM holds WHERE request_key=?", (session.held_id,))
                        del session.quotes[session.held_id]
                        session.held_id = None
                    trace.step("Release", "Cart empty")
                    response, status = {"cart": None}, "released"
                elif action == "feedback":
                    response = self._feedback(session, data)
                    source = data["event_id"]
                    trace.link(trace.root, "evaluates", (f"event:{source}", f"Decision #{source}"))
                    passed = response["feedback"]["probe"]
                    trace.step("Feedback", "Saved" if passed is None else
                               ("Synthetic check passed" if passed else "Check failed · holds paused"))
                    status = "recorded"
                elif action in ("rehearse", "edges"):
                    if action in session.last_run and self.clock() - session.last_run[action] < 3:
                        raise StoreError(429, "Please wait three seconds before another run.")
                    session.last_run[action] = self.clock()
                    status = "pending"
                elif action == "rephrase":
                    if self.model and session.suggestions_left:
                        session.suggestions_left -= 1
                        # Defer model work to outside of the database critical section.
                        status = "pending"
                    else:
                        trace.step("Model routing", "Disabled or session limit reached")
                        response, status = {"suggestion": None}, "skipped"
                else:
                    raise StoreError(403, "This action is unavailable.")
            except StoreError as error:
                trace.step("Blocked", f"HTTP {error.status} · no action")
                self._finish(session, trace, "blocked", decision["reason"] if decision["tier"] == "deny"
                             else f"http_{error.status}")
                if action == "hold" and error.stale:
                    q = session.quotes.pop(data["quote_id"])
                    error.recovery = repair.recover(self, session, q, trace.event_id, now, stamp)
                    if error.recovery:
                        error.recovery["dataset"]=self.dataset()
                raise
            if status != "pending":
                self._finish(session, trace, status, response.get("reason", "") if status != "quoted" else "")
                if action in ("quote", "assistant", "accept", "challenge", "trial"):
                    response["event_id"] = trace.event_id
                if action=="assistant" and response.pop("_reserve",False):
                    # End the quote event first. The cart endpoint checks that
                    # event, the authenticated session's nonce and all facts
                    # in the reservation transaction under the existing lock.
                    from .guide import receipt
                    revised=response.pop("_revised",None)
                    if decision["tier"]!="sandbox" or status!="quoted":
                        session.quotes.pop(response.get("quote_id"),None)
                        raise StoreError(409,"Please use the Add to cart button on a current quote.")
                    _,reservation=self._dispatch(session_id,"POST","/api/cart",
                                                  {"quote_id":response["quote_id"]},scope=nullcontext())
                    held=reservation["cart"]
                    search=session.guide
                    if revised is not None:
                        search.terms=revised
                        search.reset_results()
                    if search.history:
                        from dataclasses import replace
                        search.history[-1]=replace(search.history[-1],outcome="held")
                    response=dict(status="held",intent=response["intent"],cart=held["cart"],held=held,
                        reserved=True,event_id=trace.event_id,seconds_left=held["seconds_left"],
                        selected_index=response["selected_index"],sample=bool(held.get("sample")),
                        message=receipt(held["cart"],response["selected_index"]),step=search.step,
                        summary_parts=search.summary(session.profile),edits=search.edits(session.profile),
                        choices=["Show my cart"])
                if action in ("assistant","quote","accept") or (action in ("hold","release") and (self.feed or not self.bundled)):
                    response["dataset"]=self.dataset()
                return session_id, response

        if action in ("rehearse", "edges"):
            from .lab import rehearse, run_edges
            try:
                report = run_edges() if action == "edges" else rehearse()
            except Exception:
                with self.lock:
                    trace.step("Isolated rehearsal", "Run unavailable")
                    self._finish(session, trace, "blocked")
                raise
            with self.lock:
                score = report["overall"]
                passed = score["cases"] > 0 and score["passed"] == score["cases"] and not report.get("violating_carts")
                trace.step("Isolated rehearsal", f'{score["passed"]}/{score["cases"]} cases passed')
                if not passed:
                    self.sentinel.failures.add("edge cases" if action == "edges" else "rehearsal")
                self._finish(session, trace, "passed" if passed else "failed")
            return session_id, report

        from .chat_model import rephrase
        suggestion = rephrase(data["text"], now.date(), self.model)
        with self.lock:
            trace.step("Local style suggestion", "Confirmation required" if suggestion else "No suggestion")
            self._finish(session, trace, "review" if suggestion else "skipped")
        return session_id, {"suggestion": suggestion}

    @staticmethod
    def _finish(session, trace, status, reason=""):
        protected = session.quotes[session.held_id].origin if session.held_id else None
        session.graph.finish(trace, status, reason, protected)

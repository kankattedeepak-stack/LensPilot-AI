"""Bounded, session-local evidence. Never store text, a token, a measurement or an Rx here."""
from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter_ns


@dataclass
class Trace:
    action: str
    started: int = field(default_factory=perf_counter_ns)
    steps: list = field(default_factory=list)
    checks: dict = field(default_factory=dict)
    edges: list = field(default_factory=list)
    nodes: dict = field(default_factory=dict)
    previous: int = 0

    def step(self, name, detail):
        now = perf_counter_ns()
        self.steps.append({"name": name, "detail": detail,
                           "ms": round((now - (self.previous or self.started)) / 1e6, 3)})
        self.previous = now

    def link(self, left, relation, right):
        self.nodes.update((left, right))
        self.edges.append([left[0], relation, right[0]])


class ContextGraph:
    """An event carries facts and typed edges. Hold permission follows the current profile edge."""
    def __init__(self):
        self.revision = 1
        self.events = {}
        self.seq = 0

    def begin(self, trace, decision):
        self.seq += 1
        trace.event_id = self.seq
        trace.root = (f"event:{self.seq}", f"{trace.action.title()} #{self.seq}")
        trace.policy = {k: decision[k] for k in ("tier", "reason", "score")}
        trace.step("Action guard", decision["tier"] + " · " + decision["reason"].replace("_", " "))

    def profile(self):
        return (f"profile:{self.revision}", f"Profile v{self.revision}")

    @staticmethod
    def frame(cart):
        return ("sku:" + cart["product_id"], cart["product_id"])

    def quote(self, trace, cart, memory=None):
        root = trace.root
        sku = self.frame(cart)
        trace.link(root, "uses", self.profile())
        if memory:
            trace.link(root, "recalls", ("style:" + memory, "Saved colour and shape"))
        trace.link(root, "selects", sku)
        trace.link(sku, "supplied by", ("node:" + cart["node"], cart["node"]))
        trace.link(root, "includes", (f"lens:{trace.event_id}",
                   cart["lens_kind"].replace("_", " ").title() + (" + blue-cut" if cart["blue_cut"] else "")))
        trace.link(root, "costs", (f"price:{trace.event_id}", f'₹{cart["pricing"]["total_paise"]/100:,.2f}'))
        node = ("node:" + cart["node"], cart["node"])
        route = (f"route:{trace.event_id}", cart["city"].title() + " · " + cart["delivery_date"])
        trace.link(node, "delivers to", route)

    def permits(self, event_id, cart):
        # A stale, evicted or incomplete decision needs a new quote. The engine
        # still re-queries the source and validates the issuer binding in reserve().
        event = self.events.get(event_id)
        if not event or event["status"] != "quoted":
            return False
        origin = f"event:{event_id}"
        def walk(*relations):
            current = {origin}
            for relation in relations:
                current = {dst for src, predicate, dst in event["edges"]
                           if src in current and predicate == relation}
            return current
        return (walk("uses") == {self.profile()[0]}
                and walk("selects") == {self.frame(cart)[0]}
                and walk("selects", "supplied by") == {"node:" + cart["node"]}
                and walk("selects", "supplied by", "delivers to") == {f"route:{event_id}"}
                and len(event["checks"]) == 8 and all(event["checks"].values()))

    def finish(self, trace, outcome, reason="", protect=None):
        if not trace.edges:
            trace.link(trace.root, "uses", self.profile())
        record = dict(event_id=trace.event_id, action=trace.action, policy=trace.policy,
                      status=outcome, reason=reason, steps=trace.steps, checks=trace.checks,
                      nodes=trace.nodes, edges=trace.edges,
                      elapsed_ms=round((perf_counter_ns() - trace.started) / 1e6, 3))
        self.events[trace.event_id] = record
        if len(self.events) > 64:
            del self.events[next(k for k in self.events if k != protect)]

    def snapshot(self):
        return {"revision": self.revision, "events": list(reversed(self.events.values()))}

"""Exercise the local HTTP storefront. Fixed sandbox checks, never a live judge score."""
from __future__ import annotations

import argparse
import json
import math
import statistics
import threading
from dataclasses import dataclass, field
from datetime import date
from http.client import HTTPConnection
from pathlib import Path
from time import perf_counter

from eyewear.store import Store
from server import StoreServer


@dataclass(frozen=True)
class Case:
    name: str
    text: str
    outcome: str
    expected: dict | str  # Independent receipt, no-match reason or clarification keyword
    edits: dict = field(default_factory=dict)
    pin: str | None = None


def receipt(sku, shape, colour, width, day, total, *, city="pune", node="WH-01", frame=500,
            lens=300, blue=0, fee=0, saving=0, offer=None, size="wide", kind="eyeframe"):
    """Fixed expected values in rupees, converted to API units. Totals are supplied independently."""
    return dict(product_id=sku, colour=colour, shape=shape, width_mm=width, size=size,
                delivery_date=f"2026-12-{day}", city=city, node=node, classification=kind,
                lens_kind="single_vision" if lens else "plano", rx_checked=bool(lens),
                blue_cut=bool(blue), pricing=dict(
                    frame_paise=100*frame, lens_paise=100*lens, blue_cut_paise=100*blue,
                    delivery_paise=100*fee, discount_paise=100*saving, offer=offer,
                    total_paise=100*total))


RECTANGLE = "DEMO00000"
SUN = "DEMO01608"
PIN = "DEMO05673"
LAST = "DEMO04542"
PLANO = dict(lens_kind="plano", rx=None)
STRICT = "Black rectangle with blue-cut under 1,650 in Pune"
PROFILE = dict(width_mm=139, face_shape="oval", city="pune", lens_kind="single_vision",
               member=False, rx=dict(pd_mm=63, astigmatism=True,
                                     right=dict(sph=-2, cyl=-1, axis=90),
                                     left=dict(sph=-1.5, cyl=0, axis=None)))
# Receipts use the synthetic seed 404 and the demo tariff, with amounts in rupees.
CASES = (
    Case("wide-blue-cut", "Please find me some black rectangular specs for my wide face. "
         "Must reach Pune by Friday, below 2k including blue-cut.", "cart",
         receipt(RECTANGLE, "rectangle", "black", 139, 24, 1650, frame=950, blue=400)),
    Case("store-fee-inclusive", "Glasses to Bangalore within 2 days, up to ₹849", "cart",
         receipt("DEMO01690", "square", "brown", 139, 21, 849,
                 city="bengaluru", node="STORE-BENGALURU", fee=49)),
    Case("round-square-face", "Round frames for a square face, under ₹1,500 in Mumbai", "cart",
         receipt("DEMO05673", "round", "blue", 139, 24, 850, city="mumbai", frame=550),
         dict(face_shape="square")),
    Case("narrow", "Narrow eyeglasses in Pune under 1600", "cart",
         receipt("DEMO05626", "rectangle", "gold", 133, 23, 800,
                 size="narrow"), dict(width_mm=133)),
    Case("existing-member", STRICT, "cart", receipt(RECTANGLE, "rectangle", "black", 139, 24,
         1555, frame=950, blue=400, saving=95, offer="member10"), dict(member=True), pin=RECTANGLE),
    Case("plano-public-offer", "Sunglasses in Pune under ₹1,500", "cart",
         receipt(SUN, "round", "green", 139, 22, 1400, frame=1500, lens=0,
                 saving=100, offer="save100", kind="sunglasses"), PLANO, pin=SUN),
    Case("offers-declined", "Sunglasses in Pune, no offers", "cart",
         receipt(SUN, "round", "green", 139, 22, 1500, frame=1500, lens=0,
                 kind="sunglasses"), dict(PLANO, member=True), pin=SUN),
    Case("pinned-sku", "Glasses to Pune under 5k", "cart", receipt(
         PIN, "round", "blue", 139, 23, 850, frame=550), pin=PIN),
    Case("last-unit", "Glasses in Pune", "cart",
         receipt(LAST, "aviator", "brown", 139, 23, 800), pin=LAST),
    Case("exclusive-budget", STRICT, "no_match", "budget", pin=RECTANGLE),
    Case("fee-over-budget", "Glasses to Bangalore within 2 days, under ₹849", "no_match", "budget"),
    Case("urgent", "Blue cut to Mumbai by tomorrow", "no_match", "deadline"),
    Case("no-stock", "Glasses in Pune", "no_match", "availability", pin="DEMO08213"),
    Case("high-power", "Eyeglasses in Pune", "no_match", "lens",
         dict(rx=dict(PROFILE["rx"], right=dict(sph=-12, cyl=-1, axis=90)))),
    Case("shape-conflict", "Please find a round frame under 2k delivered to Pune", "no_match",
         "fit_or_style", dict(face_shape="round")),
    Case("size-conflict", "I have a narrow face. Black frames to Pune by Friday", "clarify", "size"),
    Case("incomplete-rx", "Glasses with PD 65 mm", "clarify", "SPH"),
    Case("unverified-member", "Please use my existing membership to get black frames",
         "clarify", "membership"),
    Case("ambiguous-city", "Black frames under 2k in Pune or Delhi", "clarify", "city"),
)


def require(ok, message):
    if not ok:
        raise AssertionError(message)


class Shopper:
    """A fresh first-party cookie jar for each simulated person."""
    def __init__(self, port):
        self.port = port
        self.cookie = ""

    def call(self, method, endpoint, data=None, expected=200):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        try:
            conn.request(method, "/api/" + endpoint,
                         None if data is None else json.dumps(data).encode(), headers)
            res = conn.getresponse()
            body = json.loads(res.read())
            require(res.status == expected, f"{method} {endpoint} got HTTP {res.status}, expected {expected}")
            cookie = res.getheader("Set-Cookie")
            if cookie:
                self.cookie = cookie.split(";", 1)[0]
            require(self.cookie, "Missing session cookie")
            return body
        finally:
            conn.close()


def check_receipt(cart, expected, profile):
    fit = cart["fit"]
    for key, value in expected.items():
        actual = fit[key] if key in ("size", "width_mm") else cart[key]
        require(actual == value, f"{key} expected {value!r}, got {actual!r}")
    require(fit["measured_width_mm"] == profile["width_mm"] and
            fit["face_shape"] == profile["face_shape"], "Fit used the wrong profile")
    require(abs(fit["width_mm"] - profile["width_mm"]) <= 3, "Width mismatch")
    require(all(fit[k] > 0 for k in ("bridge_mm", "temple_mm", "lens_mm")), "Incomplete dimensions")
    eta = (date.fromisoformat(cart["delivery_date"]) - date(2026, 12, 19)).days
    require(eta == cart["eta_days"], "Delivery date and ETA disagree")
    p = cart["pricing"]
    require(p["frame_paise"] + p["lens_paise"] + p["blue_cut_paise"] + p["delivery_paise"]
            - p["discount_paise"] == p["total_paise"], "Line items do not balance")


def run_case(port, case, row, client=Shopper):
    buyer = client(port)
    state = buyer.call("GET", "state")
    require(state["cart"] is None and state["profile"] == PROFILE, "Unexpected starting state")
    profile = dict(PROFILE, **case.edits)
    if case.edits:
        saved = buyer.call("POST", "profile", {"profile": profile})
        require(saved["profile"] == profile, "Profile update failed")
    request = dict(text=case.text)
    if case.pin:
        request.update(product_id=case.pin)
    started = perf_counter()
    quote = buyer.call("POST", "quote", request)
    row.update(quote_ms=round(1000 * (perf_counter() - started), 3), actual=quote["status"])
    require(quote["status"] == case.outcome, f"Expected {case.outcome}, got {quote['status']}")
    require(buyer.call("GET", "cart")["cart"] is None, "Quote wrote to cart")
    if case.outcome != "cart":
        require("cart" not in quote and "quote_id" not in quote, "Block issued a cart or hold token")
        if case.outcome == "no_match":
            row["reason"] = quote["reason"]
            require(quote["reason"] == case.expected, f"Expected {case.expected}, got {quote['reason']}")
        else:
            require(case.expected.lower() in " ".join(quote["questions"]).lower(),
                    f"Missing clarification about {case.expected}")
        return
    check_receipt(quote["cart"], case.expected, profile)
    require(quote["reserved"] is False, "Quote claimed a reservation")
    token = dict(quote_id=quote["quote_id"])
    other = None
    if case.pin == LAST:
        other = client(port)
        require(other.call("GET", "cart")["cart"] is None, "Second buyer cart not empty")
        second_token = dict(quote_id=other.call("POST", "quote", request)["quote_id"])
    started = perf_counter()
    hold = buyer.call("POST", "cart", token)["cart"]
    row["hold_ms"] = round(1000 * (perf_counter() - started), 3)
    require(0 < hold["seconds_left"] <= 120, "Invalid hold duration")
    require(hold["cart"] == quote["cart"] == buyer.call("GET", "cart")["cart"]["cart"],
            "Reservation did not preserve the verified quote")
    row.update(sku=hold["cart"]["product_id"], total_paise=hold["cart"]["pricing"]["total_paise"],
               delivery=hold["cart"]["delivery_date"])
    if other:
        other.call("POST", "cart", second_token, expected=409)
        require(other.call("GET", "cart")["cart"] is None, "Second buyer took the held unit")
        blocked = other.call("POST", "quote", request)
        require(blocked.get("reason") == "stock" and "quote_id" not in blocked,
                "Held unit remained available")
    buyer.call("DELETE", "cart")
    require(buyer.call("GET", "cart")["cart"] is None, "Cart did not clear")
    if other:
        restored = other.call("POST", "quote", request)
        check_receipt(restored["cart"], case.expected, PROFILE)
    row["released"] = True


def evaluate():
    rows = []
    with StoreServer(0, store=Store(clock=lambda: 0.0)) as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            for case in CASES:
                row = {"name": case.name, "expected": case.outcome, "passed": False}
                started = perf_counter()
                try:
                    run_case(server.server_port, case, row)
                    row["passed"] = True
                except Exception as error:
                    row["error"] = f"{type(error).__name__}: {error}"
                row["scenario_ms"] = round(1000 * (perf_counter() - started), 3)
                rows.append(row)
        finally:
            server.shutdown()
            worker.join()
    return summarize(rows, "Staged loopback HTTP")


def summarize(rows, transport):
    def score(outcome):
        sample = [r for r in rows if outcome is None or r["expected"] == outcome]
        passed = sum(r["passed"] for r in sample)
        return dict(passed=passed, cases=len(sample), percent=round(100 * passed / len(sample), 2))

    def latency(name):
        values = sorted(r[name] for r in rows if name in r)
        if not values:
            return {"n": 0}
        return dict(n=len(values), mean=round(statistics.mean(values), 3),
                    p95=values[math.ceil(0.95 * len(values)) - 1])

    return dict(scope=transport + ", synthetic demo catalog, simulated stock, fixed 2026-12-19 IST",
                task_completion=score("cart"), correct_blocks=score("no_match"),
                correct_clarifications=score("clarify"), overall=score(None),
                latency_ms={k: latency(k + "_ms") for k in ("quote", "hold", "scenario")}, rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Also write JSON to this file")
    args = parser.parse_args()
    report = evaluate()
    output = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output, encoding="utf-8")
    print(output, end="")
    return int(report["overall"]["passed"] != report["overall"]["cases"])


if __name__ == "__main__":
    raise SystemExit(main())

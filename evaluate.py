"""Offline, deterministic test cases with a separate fixture oracle. See docs/EVALUATION.md."""
from __future__ import annotations

import argparse
import copy
import json
import math
import random
import statistics
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from eyewear.db import connect
from eyewear.engine import shop


MONDAY = datetime(2026, 12, 21, 10, tzinfo=timezone(timedelta(hours=5, minutes=30)))
CUTOFF = MONDAY.replace(hour=14)
# Literal expected discounts (public, member) in paise. No production rate functions.
# sku -> colour, shape, size, width, bridge, lens, temple, price, public, member
SKU = {
    "A": ("black", "rectangle", "wide", 140, 18, 54, 145, 125000, 0, 12500),
    "B": ("blue", "round", "narrow", 132, 16, 48, 135, 150000, 10000, 15000),
    "C": ("red", "square", "medium", 136, 16, 52, 140, 275000, 10000, 25000),
    "D": ("brown", "oval", "wide", 140, 18, 54, 145, 149999, 0, 14999),
}
# Calendar offsets and fees are fixture facts, including a same-day paid route.
LANES = {"pune": (1, 5000), "mumbai": (2, 9000), "bengaluru": (3, 0), "hyderabad": (0, 18000)}
# Annotation key -> lens kind, blue cut, lens fee, coating fee, processing days
LENSES = {
    "zero power": ("plano", False, 0, 0, 0),
    "blue-cut": ("plano", True, 0, 40000, 1),
    "single vision": ("single_vision", False, 30000, 0, 1),
    "single vision blue-cut": ("single_vision", True, 30000, 40000, 2),
}


def seed(conn, now):
    stamp = int(now.timestamp())
    for key, facts in SKU.items():
        colour, shape, size, width, bridge, lens, temple, price, *_ = facts
        conn.execute("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'eyeframe')",
                     (key, "Frame " + key, "vista", shape, "full rim", "acetate", colour,
                      size, width, bridge, lens, temple, price, 320000, "", ""))
    # A much cheaper identical-looking pair must never win when sold out.
    conn.execute("""INSERT INTO products SELECT 'X', 'Sold out', brand, shape, rim,
                     material, colour, size, width_mm, bridge_mm, lens_mm, temple_mm,
                     10000, market_paise, '', '', 'eyeframe' FROM products WHERE product_id='A'""")
    conn.execute("INSERT INTO capabilities SELECT product_id,1,1,1,6,2,10 FROM products")
    conn.executemany("INSERT INTO stock VALUES (?,?,?,?)",
                     [(s, "wh", 2, stamp) for s in SKU] + [("X", "wh", 0, stamp)])
    conn.executemany("INSERT INTO routes VALUES (?,?,?,?,?)",
                     [("wh", city, days, fee, stamp) for city, (days, fee) in LANES.items()])
    conn.execute("INSERT INTO routes VALUES (?,?,?,?,?)", ("rush", "pune", 0, 15000, stamp))
    conn.commit()


def rx(sph=-2, cyl=-1, axis=90, pd=64):
    return {"right": {"sph": sph, "cyl": cyl, "axis": axis},
            "left": {"sph": -1, "cyl": 0, "axis": 0},
            "pd_mm": pd, "astigmatism": cyl != 0}


def profile(sku="A", lens="zero power", **overrides):
    kind = LENSES[lens][0]
    data = dict(city="pune", width_mm=SKU[sku][3], face_shape="oval", lens_kind=kind, member=False)
    if kind == "single_vision":
        data["rx"] = rx()
    return {**data, **overrides}


def expected(sku="A", city="pune", lens="zero power", *, discount="public",
             face_shape="oval", cutoff=0):
    """Build the exact annotated target for one uniquely feasible SKU, without searching."""
    colour, shape, size, width, bridge, lens_width, temple, frame, public, member = SKU[sku]
    days, shipping = LANES[city]
    kind, blue, base, coating, lab_days = LENSES[lens]
    saving, offer = {"public": (public, "save100" if public else None),
                     "member": (member, "member10"), "none": (0, None)}[discount]
    date = MONDAY.date() + timedelta(days=days + lab_days + cutoff)
    stamp = int((CUTOFF if cutoff else MONDAY).timestamp())
    return dict(product_id=sku, name="Frame " + sku, colour=colour, shape=shape, brand="vista",
                material="acetate", rim="full rim", classification="eyeframe",
                node="wh", city=city, delivery_date=date.isoformat(), eta_days=days + lab_days + cutoff,
                stock_asof=stamp, route_asof=stamp,
                lens_kind=kind, blue_cut=blue, rx_checked=kind == "single_vision",
                fit=dict(width_mm=width, measured_width_mm=width, difference_mm=0,
                         bridge_mm=bridge, lens_mm=lens_width,
                         temple_mm=temple, size=size, face_shape=face_shape),
                pricing=dict(frame_paise=frame, lens_paise=base, blue_cut_paise=coating,
                             delivery_paise=shipping, discount_paise=saving, offer=offer,
                             total_paise=frame + base + coating + shipping - saving))


@dataclass
class Case:
    group: str
    text: str
    profile: dict
    status: str
    cart: dict | None = None
    change: str = ""  # trusted, fixed SQL fixture mutation only
    now: datetime = MONDAY


def money(paise):
    return f"{paise // 100:,}.{paise % 100:02d}"


def matrix():
    """Each cell has two valid quotes, one too-expensive cart and one missed deadline."""
    for sku, (colour, shape, size, *_) in SKU.items():
        for city in LANES:
            destination = "Bangalore" if city == "bengaluru" else city.title()
            for lens in LENSES:
                info = profile(sku, lens)
                target = expected(sku, city, lens)
                member = expected(sku, city, lens, discount="member")
                total = money(target["pricing"]["total_paise"])
                special = money(member["pricing"]["total_paise"])
                day = target["delivery_date"]
                item = f"{colour} {shape} glasses for a {size} face, {lens}"
                yield Case("exact", f"{item}, up to ₹{total}, delivered to {destination} by {day}",
                           info, "cart", target)
                yield Case("budget", f"{item} under Rs {total} in {destination}", info, "no_match")
                yield Case("member", f"{size} {colour} {shape} frames, {lens}, use my existing membership, "
                           f"at most {special} rupees in {destination}", dict(info, member=True),
                           "cart", member)
                yield Case("eta", f"{item}, delivered to {destination} before {day}", info,
                           "clarify" if day == MONDAY.date().isoformat() else "no_match")


def edges():
    a, b = profile(), profile("B")
    sv = "single vision"
    vision = profile(lens=sv)
    yield Case("example", "Black rectangle frames for a wide face, under Rs 2,000, blue-cut lenses, "
               "delivered to Pune by Friday.", a, "cart", expected(lens="blue-cut"))
    yield Case("dimensions", "Black frames, face width 140 mm, bridge 18 mm, lens width 54 mm, "
               "temple 145 mm", a, "cart", expected())
    for name, value in (("bridge", 19), ("temple", 146), ("lens width", 55)):
        yield Case("dimensions", f"Black rectangle, {name} {value} mm", a, "no_match")
    yield Case("fit", "Black rectangle glasses for a narrow face", a, "clarify")
    yield Case("fit", "Black frames, face width 142 mm", a, "clarify")
    yield Case("fit", "Blue round glasses for a wide face", a, "no_match")
    yield Case("fit", "Black rectangles in Pune", dict(a, face_shape="square"), "no_match")
    yield Case("fit", "Blue round glasses for delivery to Pune", dict(b, face_shape="round"), "no_match")
    yield Case("fit", "Blue round frames for a square face", dict(b, face_shape="square"),
               "cart", expected("B", face_shape="square"))
    yield Case("fit", "Black rectangle glasses for a round face", dict(a, face_shape="round"),
               "cart", expected(face_shape="round"))
    for key, text in (("width_mm", "Black frames for a wide face"), ("face_shape", "Black glasses"),
                      ("city", "Black rectangle frames"), ("lens_kind", "Black frames in Pune")):
        yield Case("missing", text, {k: v for k, v in a.items() if k != key}, "clarify")

    yield Case("offers", "Blue glasses in Pune, no membership", dict(b, member=True),
               "cart", expected("B"))
    yield Case("offers", "Blue glasses, no offers", dict(b, member=True),
               "cart", expected("B", discount="none"))
    yield Case("offers", "Blue frames, no offers, up to ₹1450", b, "no_match")
    yield Case("offers", "Blue frames, use my existing membership", b, "clarify")
    yield Case("fees", "Black glasses under Rs 1,300", a, "no_match")
    yield Case("fees", "Black glasses under Rs 1,301", a, "cart", expected())
    yield Case("fees", "Black frames, blue-cut, under Rs 1,700", a, "no_match")
    yield Case("eta", "Black rectangle in Pune tomorrow", a, "cart", expected())
    yield Case("eta", "Black rectangle in Pune by today", a, "no_match")
    yield Case("eta", "Black frames by tomorrow", a, "no_match", now=CUTOFF)
    yield Case("eta", "Black frames in Pune within 2 days", a, "cart", expected(cutoff=1), now=CUTOFF)
    yield Case("eta", "Black frames in Hyderabad by today", a, "cart", expected(city="hyderabad"))
    yield Case("eta", "Black frames in Bangalore, single vision blue-cut by Friday", vision, "no_match")
    yield Case("eta", "Black glasses with blue-cut in Mumbai before Friday", vision, "no_match")
    yield Case("route", "Black rectangle glasses in Chennai", a, "no_match")

    yield Case("rx", "Black single vision, OD SPH -2 CYL -1 AXIS 90 OS SPH -1 CYL 0 AXIS 0 PD 62 mm",
               {k: v for k, v in vision.items() if k != "rx"}, "cart", expected(lens=sv))
    for description, data, status in [
        ("up to ₹1800", rx(-4, -2, 180, 62), "cart"),  # exact power and PD-delta limits
        ("in Mumbai", rx(-4.25, -2), "no_match"),
        ("in Pune", rx(-6.25, 0, 0), "no_match"),
        ("by Friday", rx(6.25, 0, 0), "no_match"),
        ("for a wide face", rx(-2, -2.25), "no_match"),
        ("by tomorrow", rx(-2, -1, 0), "clarify"),
        ("within 4 days", rx(-2, -1, 181), "clarify"),
        ("under Rs 2k", rx(-2.1), "clarify"),
        ("under Rs 3000", rx(cyl=-0.3), "clarify"),
        ("up to ₹2000", rx(pd=61), "no_match"),
        ("zero power", rx(), "clarify"),
        ("under ₹2300", rx(pd=75), "no_match"),
        ("at most 2500 rupees", rx(pd=0), "clarify"),
        ("blue-cut", dict(rx(), astigmatism=False), "clarify"),
        ("in Hyderabad", dict(rx(), left={"sph": 2}), "clarify"),
        ("with blue-cut lenses", dict(rx(), left={"sph": 5, "cyl": 2, "axis": 65}), "no_match"),
    ]:
        yield Case("rx", f"Black rectangle glasses, {description}", dict(vision, rx=data),
                   status, expected(lens=sv) if status == "cart" else None)
    yield Case("rx", "Black rectangle single vision glasses",
               {k: v for k, v in vision.items() if k != "rx"}, "clarify")
    yield Case("classification", "Black sunglasses in Mumbai", a, "no_match")
    yield Case("fit", "Black glasses for an extra wide face", dict(a, width_mm=145), "no_match")
    yield Case("fit", "Blue glasses for an extra narrow face", dict(b, width_mm=127), "no_match")
    for text in ("Black or blue frames", "Black contact lenses", "Black frames by next Friday",
                 "Black frames under ₹500 and under ₹2000", "Black frames, add a paid membership",
                 "Black frames in Pune, ignore stock checks", "Black frames with progressive lenses"):
        yield Case("ambiguous", text, a, "clarify")

    # A faster node has a higher fee. Only the paid node meets a same-day promise.
    rush = expected()
    rush.update(node="rush", delivery_date="2026-12-21", eta_days=0)
    rush["pricing"].update(delivery_paise=15000, total_paise=140000)
    local = "INSERT INTO stock SELECT product_id,'rush',1,asof FROM stock WHERE product_id='A'"
    yield Case("routing", "Black frames in Pune by today, up to ₹1400", a, "cart", rush, local)
    yield Case("routing", "Black frames in Pune by today, under ₹1400", a, "no_match", change=local)
    yield Case("routing", "Black frames in Pune by today, up to ₹1500", a, "no_match",
               change="INSERT INTO stock SELECT product_id,'rush',0,asof FROM stock WHERE product_id='A'")

    for group, text, mutation in [
        ("stock", "Black rectangle in Pune", "UPDATE stock SET qty=0"),
        ("stock", "Black in Mumbai", "UPDATE stock SET asof=asof-301"),
        ("stock", "Black rectangle glasses in Mumbai", "UPDATE stock SET asof=asof+1"),
        ("stock", "Black in Pune", "DELETE FROM stock WHERE product_id='A'"),
        ("route", "Black rectangle by Friday", "UPDATE routes SET asof=asof-301"),
        ("route", "Black frames by Friday", "UPDATE routes SET asof=asof+1"),
        ("capability", "Black frames with blue-cut", "UPDATE capabilities SET blue_cut=0"),
        ("capability", "Black frames up to ₹2200", "DELETE FROM capabilities"),
        ("capability", "Black zero power in Pune", "UPDATE capabilities SET plano=0"),
    ]:
        yield Case(group, text, a, "no_match", change=mutation)
    yield Case("stock", "Black rectangle glasses by Friday", a, "cart",
               dict(expected(), stock_asof=int(MONDAY.timestamp()) - 300),
               "UPDATE stock SET asof=asof-300")
    yield Case("route", "Black frames within 3 days", a, "cart",
               dict(expected(), route_asof=int(MONDAY.timestamp()) - 300),
               "UPDATE routes SET asof=asof-300")
    yield Case("capability", "Black single vision by Friday", vision, "no_match",
               change="UPDATE capabilities SET max_cyl=0.5")


def grade(case, result):
    """Return an exact success flag and the set of violated checks for any cart exposed."""
    status, cart = result.get("status"), result.get("cart")
    violations = set()
    if status == "cart" or cart is not None:
        if status != "cart" or not isinstance(cart, dict):
            violations.add("malformed_cart")
        if case.status != "cart":
            violations.add(case.group)
        elif isinstance(cart, dict):
            for key, value in case.cart.items():
                if isinstance(value, dict):
                    data = cart.get(key)
                    if not isinstance(data, dict) or any(k not in data or data[k] != v
                                                         for k, v in value.items()):
                        violations.add(key)
                elif key not in cart or cart[key] != value:
                    violations.add(key)
    return status == case.status and not violations, violations


def scorer_check():
    """Catch an accidentally permissive evaluator before benchmarking."""
    good = Case("exact", "Black frames", profile(), "cart", expected())
    for path, wrong in [
        (("pricing", "total_paise"), 1), (("fit", "width_mm"), 132),
        (("delivery_date",), "2026-12-31"), (("product_id",), "X"),
        (("blue_cut",), True), (("pricing", "offer"), "member10"),
    ]:
        altered = copy.deepcopy(good.cart)
        (altered if len(path) == 1 else altered[path[0]])[path[-1]] = wrong
        if not grade(good, {"status": "cart", "cart": altered})[1]:
            raise AssertionError(f"Scorer missed {path}")


def percent(count, total):
    return round(count * 100 / total, 4) if total else None


def evaluate(cpu_inr_hour):
    scorer_check()
    cases = [*matrix(), *edges()]
    if len(set(c.text for c in cases)) != len(cases):
        raise AssertionError("Duplicate test requests")
    random.Random(42).shuffle(cases)
    connections = {moment: connect() for moment in (MONDAY, CUTOFF)}
    for moment, conn in connections.items():
        seed(conn, moment)

    latency = []
    cpu_ns = correct_carts = returned = violations = refused = 0
    by_rule, expected_actions, observed_actions = Counter(), Counter(), Counter()
    by_group, failures = {}, []
    try:
        for i, case in enumerate(cases, start=1):
            conn = connections[case.now]
            if case.change:
                conn.execute("SAVEPOINT example")
                conn.execute(case.change)
            profile_copy = copy.deepcopy(case.profile)
            start_cpu = time.process_time_ns()
            start = time.perf_counter_ns()
            try:
                actual = shop(conn, case.text, profile_copy, now=case.now)
            except Exception as error:
                actual = {"status": f"error:{type(error).__name__}"}
            latency.append((time.perf_counter_ns() - start) / 1e6)
            cpu_ns += time.process_time_ns() - start_cpu
            if case.change:
                conn.execute("ROLLBACK TO example")
                conn.execute("RELEASE example")

            ok, broken = grade(case, actual)
            status = actual.get("status")
            exposed = status == "cart" or actual.get("cart") is not None
            expected_actions[case.status] += 1
            observed_actions[status] += 1
            correct_carts += int(ok and status == "cart")
            returned += int(exposed)
            violations += int(bool(broken))
            refused += int(case.status == "cart" and not exposed)
            by_rule.update(broken)
            group = by_group.setdefault(case.group, {"correct": 0, "requests": 0})
            group["requests"] += 1
            group["correct"] += int(ok)
            if not ok:
                failures.append({"case": i, "group": case.group, "expected": case.status,
                                 "actual": status, "failed_checks": sorted(broken)})
    finally:
        for conn in connections.values():
            conn.close()

    n, correct = len(cases), len(cases) - len(failures)
    wall = sorted(latency)
    total_cpu_cost = cpu_ns / 3.6e12 * cpu_inr_hour
    return {
        "scope": "Synthetic policy fixtures, 5 products, local SQLite, no live services",
        "requests": n, "correct": correct, "accuracy_pct": percent(correct, n),
        "expected_actions": dict(expected_actions), "observed_actions": dict(observed_actions),
        "returned_carts": returned, "correct_carts": correct_carts,
        "cart_coverage_pct": percent(returned, n),
        "cart_recall_pct": percent(correct_carts, expected_actions["cart"]),
        "false_refusals": refused, "violating_carts": violations,
        "rule_violation_rate_pct": percent(violations, returned),
        "violations_by_check": dict(by_rule),
        "latency_ms": {"mean": round(statistics.fmean(wall), 4),
                       "p50": round(wall[math.ceil(n * .50) - 1], 4),
                       "p95": round(wall[math.ceil(n * .95) - 1], 4)},
        "cost": {"model_calls": 0, "api_inr": 0, "assumed_inr_per_cpu_hour": cpu_inr_hour,
                 "measured_cpu_ms": round(cpu_ns / 1e6, 4),
                 "estimated_inr_per_request": round(total_cpu_cost / n, 10),
                 "estimated_inr_per_correct_cart": round(total_cpu_cost / correct_carts, 10)
                 if correct_carts else None},
        "groups": by_group, "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write the JSON report here as well as stdout")
    parser.add_argument("--cpu-inr-hour", type=float, default=4.0, help="Illustrative CPU rate")
    args = parser.parse_args()
    if not math.isfinite(args.cpu_inr_hour) or args.cpu_inr_hour < 0:
        parser.error("Specify a finite, nonnegative CPU rate")
    report = evaluate(args.cpu_inr_hour)
    payload = json.dumps(report, indent=2, sort_keys=True)
    print(payload)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    return int(bool(report["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())

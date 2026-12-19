"""Reproducible catalog-scale benchmark with an independent in-memory reference search."""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from eyewear.db import connect
from eyewear.engine import shop
from eyewear.ingest import load_csv
from eyewear.simulate import seed_catalog, seed_live

NOW = datetime.fromisoformat("2026-12-19T11:00:00+05:30")
SEED = 4281
FACES = {
    "oval": {"square", "rectangle", "oval", "round", "cat eye", "clubmaster", "aviator", "geometric"},
    "square": {"round", "oval", "cat eye"}, "round": {"aviator", "square", "rectangle"},
    "heart": {"round", "oval", "cat eye"}, "oblong": {"round", "square", "aviator"},
}
DIMS = ("width_mm", "lens_mm", "bridge_mm", "temple_mm")
STYLES = ("colour", "shape")


def complete(p):
    """Eligibility to be an anchor, independent of whether any node can fulfil it."""
    if not p["colour"] or not all(p[k] and p[k] > 0 for k in DIMS):
        return False
    w = p["width_mm"]
    return any(lo <= w < hi and p["size"] == name for lo, hi, name in (
        (126, 130, "extra narrow"), (130, 134, "narrow"), (134, 138, "medium"),
        (138, 142, "wide"), (142, math.inf, "extra wide")))


def snapshot(conn):
    """Read source facts separately. Never run the shopping query to generate labels."""
    def rows(table):
        return [dict(x) for x in conn.execute("SELECT * FROM " + table)]

    def fresh(r):
        return 0 <= NOW.timestamp() - r["asof"] <= 300

    products = rows("products")
    anchors = sorted((p for p in products if complete(p)), key=lambda p: p["product_id"])
    if not anchors:
        raise ValueError("The catalog contains no complete, size-consistent products.")
    grouped = defaultdict(list)
    for p in anchors:
        grouped[p["classification"], p["size"]].append(p)
    stocks = defaultdict(list)
    stock_rows = rows("stock")
    for s in stock_rows:
        if s["qty"] > 0 and fresh(s):
            stocks[s["product_id"]].append(s)
    routes = {(r["node"], r["city"]): r for r in rows("routes") if fresh(r)}
    capabilities = {c["product_id"]: c for c in rows("capabilities")}
    return (anchors, sorted({city for _, city in routes}), (grouped, stocks, routes, capabilities),
            dict(products=len(products), size_consistent_complete=len(anchors),
                 stock_rows=len(stock_rows), fresh_routes=len(routes)))


def generate(i, rng, anchors, cities):
    """Generate a structured test specification first, then render a natural-language query."""
    p = rng.choice(anchors)
    face = rng.choice([f for f, shapes in FACES.items() if p["shape"] in shapes])
    generous = i % 10 in (3, 6, 8)
    if i % 9 == 1 and not generous:
        face = rng.choice(list(FACES))
    power, blue, member = [rng.random() < prob for prob in (.45, .4, .32)]
    if generous:
        power = blue = False
    profile = dict(face_shape=face, width_mm=p["width_mm"], member=member,
                   lens_kind="single_vision" if power else "plano")
    if power:
        profile["rx"] = dict(right=dict(sph=rng.choice([-1, -2.5, -4, -7]), cyl=-1, axis=90),
                             left=dict(sph=-1.25, cyl=0, axis=0), astigmatism=True,
                             pd_mm=rng.choice([57, 61, 64, 67, 70]))
    mode = i % 20
    keys = () if mode == 0 else ("shape",) if mode <= 2 else ("colour",) if mode <= 4 else STYLES
    requested = {k: p[k] for k in keys}
    product = "sunglasses" if p["classification"] == "sunglasses" else "eyeglasses"
    item = " ".join([*requested.values(), product])
    extras = ["single vision" if power else "zero power"]
    if blue:
        extras.append(rng.choice(["blue-cut", "blue light filter"]))
    if i % 7 == 1 and p["bridge_mm"].is_integer():
        requested["bridge_mm"] = p["bridge_mm"]
        extras.append(f"bridge {p['bridge_mm']:.0f} mm")
    offers = i % 11 != 0
    if not offers:
        extras.append("no offers")
    elif member and i % 3 == 0:
        extras.append("use my membership")
    city = rng.choice(cities)
    days = 7 if generous else rng.choice([0, 1, 2, 3, 4, 6, 6, 7, 9, 10])
    when = {0: "by today", 1: "by tomorrow", 6: "by Friday"}.get(days, f"within {days} days")
    rupees = rng.choice([500, 1000, 1500, 2000, 3000, 6000, 8000,
                         max(1, p["price_paise"] // 100 + 1000)])
    if generous:
        rupees = p["price_paise"] // 100 + 200
    strict = rng.choice([False, True])
    budget = f"under Rs {rupees:,}" if strict else f"up to ₹{rupees:,}"
    sections = [f"{item} for a {p['size']} face", *extras, budget, f"deliver to {city.title()} {when}"]
    rng.shuffle(sections)
    return dict(text=", ".join(sections), profile=profile, category=p["classification"],
                size=p["size"], attrs=requested, city=city, days=days, limit=rupees * 100 - strict,
                blue=blue, offers=offers)


def reference(case, grouped, stocks, routes, caps):
    """Enumerate feasible pairs in Python, with the fixed clock before cut-off and no holds."""
    user = case["profile"]
    rx, blue = user.get("rx"), case["blue"]
    lab = int(bool(rx)) + int(blue)
    feasible = {}
    for p in grouped[case["category"], case["size"]]:
        if any(p[k] != v for k, v in case["attrs"].items()):
            continue
        gap = abs(user["width_mm"] - p["width_mm"])
        if gap > 3 or p["shape"] not in FACES[user["face_shape"]]:
            continue
        sku, frame = p["product_id"], p["price_paise"]
        c = caps.get(sku)
        if not c or not c[user["lens_kind"]] or (blue and not c["blue_cut"]):
            continue
        if rx:
            if not 52 <= rx["pd_mm"] <= 74:
                continue
            if abs(rx["pd_mm"] - p["bridge_mm"] - p["lens_mm"]) > c["max_pd_delta"]:
                continue
            eyes = (rx["left"], rx["right"])
            if any(abs(eye["cyl"]) > c["max_cyl"] or abs(eye["sph"]) > c["max_power"]
                   or abs(eye["sph"] + eye["cyl"]) > c["max_power"] for eye in eyes):
                continue
        saving, offer = 0, None
        if case["offers"] and frame >= 150000:
            saving, offer = 10000, "save100"
        if case["offers"] and user["member"] and min(frame // 10, 25000) > saving:
            saving, offer = min(frame // 10, 25000), "member10"
        lens, coat = 30000 if rx else 0, 40000 if blue else 0
        for s in stocks[sku]:
            r = routes.get((s["node"], case["city"]))
            if not r or lab + r["days"] > case["days"]:
                continue
            total = frame + lens + coat + r["fee_paise"] - saving
            if total > case["limit"]:
                continue
            rank = (gap, total, lab + r["days"], sku, s["node"])
            prices = dict(frame_paise=frame, lens_paise=lens, blue_cut_paise=coat,
                          delivery_paise=r["fee_paise"], discount_paise=saving,
                          offer=offer, total_paise=total)
            feasible[sku, s["node"]] = (rank, prices, p)
    return feasible


def grade(case, result, feasible):
    target = min(feasible, key=lambda key: feasible[key][0], default=None)
    cart, action = result.get("cart"), result.get("status")
    if cart is None and action != "cart":
        return target, None, [] if not target and action == "no_match" else ["action"]
    if not isinstance(cart, dict):
        return target, None, ["malformed_cart"]
    pair = (cart.get("product_id"), cart.get("node"))
    if pair not in feasible:
        return target, pair, ["ineligible_pair"]
    rank, prices, p = feasible[pair]
    user = case["profile"]
    checks = dict(city=case["city"], lens_kind=user["lens_kind"], blue_cut=case["blue"],
                  rx_checked="rx" in user, eta_days=rank[2], classification=case["category"],
                  delivery_date=(NOW.date() + timedelta(days=rank[2])).isoformat())
    failed = [k for k, v in checks.items() if cart.get(k) != v]
    if any(cart.get("pricing", {}).get(k) != v or k not in cart.get("pricing", {}) for k, v in prices.items()):
        failed.append("pricing")
    if any(cart.get("fit", {}).get(k) != p[k] for k in (*DIMS, "size")):
        failed.append("fit")
    if action != "cart":
        failed.append("action")
    if not failed and pair != target:
        failed.append("ranking")
    return target, pair, failed


def run(conn, count, cpu_rate, seed=SEED):
    anchors, cities, facts, stats = snapshot(conn)
    rng = random.Random(seed)
    expected, actual, reasons = Counter(), Counter(), Counter()
    latency, failures, prompts = [], [], set()
    cpu = returned = violations = correct_carts = multiple = 0
    for i in range(count):
        case = generate(i, rng, anchors, cities)
        prompts.add(case["text"])
        allowed = reference(case, *facts)
        multiple += len(allowed) > 1
        expected["cart" if allowed else "no_match"] += 1
        start_cpu = time.process_time_ns()
        start = time.perf_counter_ns()
        try:
            result = shop(conn, case["text"], case["profile"], now=NOW)
        except Exception as error:
            result = {"status": f"error:{type(error).__name__}"}
        latency.append((time.perf_counter_ns() - start) / 1e6)
        cpu += time.process_time_ns() - start_cpu
        actual[result["status"]] += 1
        target, pair, errors = grade(case, result, allowed)
        exposed = result["status"] == "cart" or result.get("cart") is not None
        returned += exposed
        correct_carts += exposed and not errors
        violations += int(exposed and bool(errors) and errors != ["ranking"])
        if errors:
            reasons.update(errors)
            failures.append(dict(index=i, query=case["text"], expected_pair=target,
                                 actual_pair=pair, status=result["status"], errors=errors))
    def pct(n, d):
        return round(100 * n / d, 4) if d else None

    latency.sort()
    cost = cpu / 3.6e12 * cpu_rate
    return dict(clock=NOW.isoformat(), seed=seed, catalog=stats, requests=count,
                unique_prompts=len(prompts), multiple_feasible_pairs=multiple,
                expected_actions=dict(expected), observed_actions=dict(actual),
                accuracy_pct=pct(count - len(failures), count), returned_carts=returned,
                correct_carts=correct_carts, cart_coverage_pct=pct(returned, count),
                cart_recall_pct=pct(correct_carts, expected["cart"]), violating_carts=violations,
                rule_violation_rate_pct=pct(violations, returned), failed_checks=dict(reasons),
                latency_ms=dict(mean=round(statistics.fmean(latency), 4),
                                p50=round(latency[math.ceil(.50 * count) - 1], 4),
                                p95=round(latency[math.ceil(.95 * count) - 1], 4)),
                cost=dict(model_calls=0, api_inr=0, assumed_inr_per_cpu_hour=cpu_rate,
                          measured_cpu_ms=round(cpu / 1e6, 4), estimated_inr_per_request=round(cost / count, 10),
                          estimated_inr_per_correct_cart=round(cost / correct_carts, 10) if correct_carts else None),
                failures=failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, help="Import ODIN products instead of generating 10,000 SKUs.")
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=SEED, help="Sampling seed for additional unseen requests")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cpu-inr-hour", type=float, default=4.0)
    args = parser.parse_args()
    if args.count <= 0 or not math.isfinite(args.cpu_inr_hour) or args.cpu_inr_hour < 0:
        parser.error("Specify a positive count and a finite nonnegative CPU rate.")
    conn = connect()
    try:
        if args.csv:
            load_csv(conn, args.csv)
        else:
            seed_catalog(conn, n=10000)
        seed_live(conn, NOW)
        report = run(conn, args.count, args.cpu_inr_hour, args.seed)
    finally:
        conn.close()
    source = "CSV" if args.csv else "Generated"
    report["scope"] = source + " catalog, synthetic requests, profiles and fulfilment, in-memory SQLite"
    payload = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    print(payload)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    return int(bool(report["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())

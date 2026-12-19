"""Run generated demo requests through Store.request, with a checked hold and release."""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import time
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import benchmark
from eyewear.store import Store


def distribution(values):
    samples = sorted(values)
    if not samples:
        return {"n": 0, "mean": None, "p50": None, "p95": None}
    return dict(n=len(samples), mean=round(statistics.fmean(samples), 4),
                p50=round(samples[math.ceil(0.50 * len(samples)) - 1], 4),
                p95=round(samples[math.ceil(0.95 * len(samples)) - 1], 4))


def percent(n, d):
    return round(100 * n / d, 4) if d else None


def run(store, count, seed):
    anchors, cities, facts, catalog = benchmark.snapshot(store.db)
    buyer, state = store.request(None, "GET", "/api/state")
    if state["now"] != benchmark.NOW.isoformat() or state["cart"] is not None:
        raise RuntimeError("The demo clock or initial cart differs from the reference fixture.")
    rng = random.Random(seed)
    expected, actual, checks = Counter(), Counter(), Counter()
    failures, prompts, timings = [], set(), defaultdict(list)
    returned = correct = no_match = holds = completed = 0
    exposures = violations = guard_reviews = cpu_ns = 0

    def call(label, method, endpoint, data=None):
        # Exclude generation, oracle, report construction and test assertions from timings.
        nonlocal flow_ms, cpu_ns
        started_cpu = time.process_time_ns()
        started = time.perf_counter_ns()
        try:
            return store.request(buyer, method, "/api/" + endpoint, data)[1]
        finally:
            elapsed = (time.perf_counter_ns() - started) / 1e6
            cpu_ns += time.process_time_ns() - started_cpu
            flow_ms += elapsed
            timings[label].append(elapsed)

    for i in range(count):
        case = benchmark.generate(i, rng, anchors, cities)
        prompts.add(case["text"])
        feasible = benchmark.reference(case, *facts)
        expected["cart" if feasible else "no_match"] += 1
        result = {}
        errors = []
        status = "error"
        target = pair = None
        exposed = violation = False
        flow_ms = 0.0
        try:
            profile = dict(case["profile"], city=case["city"])
            saved = call("profile", "POST", "profile", {"profile": deepcopy(profile)})
            if saved.get("profile") != profile:
                errors.append("profile_mismatch")
            result = call("quote", "POST", "quote", {"text": case["text"]})
            status = result["status"]
            guard_reviews += result.get("reason") == "guard_review"
            exposed = status == "cart" or result.get("cart") is not None
            target, pair, issues = benchmark.grade(case, result, feasible)
            errors.extend(issues)
            violation = exposed and any(k != "ranking" for k in issues)
            if call("check_empty", "GET", "cart")["cart"] is not None:
                errors.append("unexpected_cart_before_hold")
                violation = True
            if status == "cart":
                quoted = deepcopy(result["cart"])
                if result["reserved"] is not False:
                    errors.append("quote_claimed_hold")
                if not errors:
                    correct += 1
                held = call("hold", "POST", "cart", {"quote_id": result["quote_id"]})["cart"]
                if held is not None:
                    holds += 1
                readback = call("read_hold", "GET", "cart")["cart"]
                for stage, item in (("hold", held), ("readback", readback)):
                    if not item:
                        errors.append(stage + "_missing")
                    elif item["cart"] != quoted or not 0 < item["seconds_left"] <= 120:
                        errors.append(stage + "_mismatch")
                        violation = True
                if call("release", "DELETE", "cart")["cart"] is not None:
                    errors.append("release_failed")
                if call("check_release", "GET", "cart")["cart"] is not None:
                    errors.append("still_held")
                    violation = True
            elif "quote_id" in result:
                errors.append("unexpected_quote_id")
                violation = True
            # With one buyer on a frozen clock, even an invisible hold is a failure.
            if store.db.execute("SELECT 1 FROM holds LIMIT 1").fetchone():
                errors.append("orphaned_hold")
                violation = True
        except Exception as error:
            errors.append("error:" + type(error).__name__)
            if exposed and pair is None:
                violation = True
        timings["flow"].append(flow_ms)
        timings["feasible" if feasible else "infeasible"].append(flow_ms)
        actual[status] += 1
        returned += exposed
        exposures += exposed or violation
        violations += violation
        if errors:
            checks.update(errors)
            failures.append(dict(index=i, status=status, expected_pair=target, actual_pair=pair,
                                 reason=result.get("reason"), errors=errors))
            # Clear a failed reservation before making the next independent comparison.
            store.request(buyer, "DELETE", "/api/cart")
            if store.db.execute("SELECT 1 FROM holds LIMIT 1").fetchone():
                raise RuntimeError(f"Unreleased inventory after case {i}. Stopped to avoid invalid labels.")
        elif status == "cart":
            completed += 1
        else:
            no_match += 1

    return dict(
        scope="In-process Store.request, generated 10k demo catalog, synthetic requests and simulated fulfilment",
        clock=benchmark.NOW.isoformat(), seed=seed, catalog=catalog, requests=count,
        unique_prompts=len(prompts), expected_actions=dict(expected), observed_actions=dict(actual),
        guard_reviews=guard_reviews, returned_carts=returned, correct_carts=correct, holds=holds,
        completed_flows=completed, correct_no_match=no_match,
        task_completion_pct=percent(completed, expected["cart"]),
        accuracy_pct=percent(completed + no_match, count), violating_carts=violations,
        exposed_flows=exposures, rule_violation_rate_pct=percent(violations, exposures),
        latency_ms={k: distribution(v) for k, v in timings.items()},
        cost=dict(paid_model_calls=0, api_inr=0, measured_cpu_ms=round(cpu_ns / 1e6, 4)),
        failed_checks=dict(checks), failures=failures,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=4281)
    parser.add_argument("--output", type=Path, help="Write a copy of the JSON report")
    args = parser.parse_args()
    if args.count < 1:
        parser.error("Supply a positive case count.")
    with closing(Store(clock=lambda: 0.0)) as store:
        report = run(store, args.count, args.seed)
    output = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    print(output)
    return int(bool(report["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())

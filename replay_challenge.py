"""Replay Break my AI in disposable stores. Run all presets, or pass a downloaded JSON file.

The JSON is a comparison target, never a command. Only its known scenario name
reaches the store. Output is a JSON report; exit 0 = pass, 1 = regression, 2 = bad input.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from contextlib import closing
from pathlib import Path

from eyewear.store import Store


def _result(outcome, product_id=None, total_paise=None, eta_days=None, options=()):
    return dict(outcome=outcome, product_id=product_id, total_paise=total_paise,
                eta_days=eta_days, options=list(options))


def _option(kind, product_id, total, days):
    return _result("negotiation", options=[dict(kind=kind, product_id=product_id,
                                              total_paise=total, eta_days=days)])


# Hand-labelled outcomes for the synthetic demo catalog and 19 December demo clock.
# Do not generate expected values from the feature being tested.
SQUARE = "DEMO01690"
EXPECTED = {
    "reroute": _result("recovered", SQUARE, 84_900, 2),
    "stock": _option("deadline", SQUARE, 80_000, 5),
    "price": _option("budget", "DEMO00000", 195_000, 5),
    "delay": _option("deadline", "DEMO05673", 85_000, 9),
    "prescription": _result("blocked"),
    "guard": _result("blocked"),
}
FIELDS = ("product_id", "total_paise", "eta_days")


def _require(test):
    if not test:
        raise ValueError("Invalid replay format")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _check_prices(item):
    _require(isinstance(item["product_id"], str) and re.fullmatch(r"DEMO[0-9]{5}", item["product_id"]))
    _require(type(item["total_paise"]) is int and 0 <= item["total_paise"] <= 1_000_000_000)
    _require(type(item["eta_days"]) is int and 0 <= item["eta_days"] <= 370)


def parse_case(raw):
    """Only accept the compact versioned export. No free text, session keys or profile fields."""
    _require(len(raw) <= 8192)
    item = json.loads(raw, object_pairs_hook=_unique)
    _require(isinstance(item, dict) and set(item) == {"version", "scenario", "expected"})
    _require(type(item["version"]) is int and item["version"] == 1)
    _require(isinstance(item["scenario"], str) and item["scenario"] in EXPECTED)
    expected = item["expected"]
    _require(isinstance(expected, dict) and set(expected) == {"outcome", "options", *FIELDS})
    outcome, options = expected["outcome"], expected["options"]
    _require(outcome in ("recovered", "negotiation", "blocked"))
    if outcome == "recovered":
        _check_prices(expected)
    else:
        _require(all(expected[k] is None for k in FIELDS))
    _require(isinstance(options, list) and len(options) <= 2 and bool(options) == (outcome == "negotiation"))
    kinds = set()
    for option in options:
        _require(isinstance(option, dict) and set(option) == {"kind", *FIELDS})
        _require(option["kind"] in ("deadline", "budget") and option["kind"] not in kinds)
        kinds.add(option["kind"])
        _check_prices(option)
    return item["scenario"], expected


def observed(reply):
    """Read actual results independently of the downloadable snapshot."""
    recovery = reply.get("recovery") or {}
    cart = recovery.get("cart") or {}
    options = [{k: option[k] for k in ("kind", *FIELDS)} for option in recovery.get("options", [])]
    return _result(reply["outcome"], cart.get("product_id"), cart.get("pricing", {}).get("total_paise"),
                   cart.get("eta_days"), options)


def replay(scenario, expected):
    with closing(Store(clock=lambda: 0.0)) as store:
        key, _ = store.request(None, "GET", "/api/state")
        _, reply = store.request(key, "POST", "/api/challenge", {"scenario": scenario})
        _, cart = store.request(key, "GET", "/api/cart")
        actual = observed(reply)
        differences = {k: {"expected": expected[k], "actual": v}
                       for k, v in actual.items() if v != expected[k]}
        if reply["scenario"] != scenario:
            differences["scenario"] = "Incorrect challenge"
        if cart["cart"] is not None or reply["held"] or not reply["sandbox"]:
            differences["isolation"] = "Unexpected hold or non-sandbox response"
        events = {(e["action"], e["status"]) for e in reply["trace"]}
        if scenario in ("guard", "prescription"):
            status = "review" if scenario == "guard" else "clarify"
            if ("quote", status) not in events or not reply["fault"]["blocked"]:
                differences["probe"] = "Missing guard or profile conflict"
        elif ("hold", "blocked") not in events:
            differences["probe"] = "Original hold did not fail safely"
        if scenario == "reroute":
            recovered = (reply.get("recovery") or {}).get("cart") or {}
            checks = reply["trace"][-1]["checks"]
            if (recovered.get("node") != "STORE-BENGALURU" or reply["original"]["node"] != "WH-01"
                    or len(checks) != 8 or not all(checks.values())):
                differences["reroute"] = "Route or independent verification changed"
        elif (reply.get("recovery") or {}).get("quote_id"):
            differences["consent"] = "Quote issued before approval"
        if reply.get("regression") != {"version": 1, "scenario": scenario, "expected": actual}:
            differences["export"] = "Export does not match the returned result"
        return {"scenario": scenario, "passed": not differences, "actual": actual, "differences": differences}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Replay one exported challenge or all six demo scenarios.")
    parser.add_argument("file", nargs="?", type=Path, help="JSON downloaded from Break my AI")
    args = parser.parse_args(argv)
    if args.file:
        try:
            with args.file.open("rb") as stream:
                cases = [parse_case(stream.read(8193))]
        except (OSError, ValueError, RecursionError):
            parser.error("Expected a readable version 1 Break my AI JSON export (up to 8 KiB).")
    else:
        cases = EXPECTED.items()
    rows = []
    for name, required in cases:
        try:
            rows.append(replay(name, required))
        except Exception as exc:
            rows.append({"scenario": name, "passed": False, "error": type(exc).__name__})
    passed = sum(row["passed"] for row in rows)
    print(json.dumps({"passed": passed, "cases": len(rows), "results": rows}, indent=2))
    return int(passed != len(rows))


if __name__ == "__main__":
    sys.exit(main())

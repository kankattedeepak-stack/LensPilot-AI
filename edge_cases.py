"""Offline Track 04 rehearsal. Run python edge_cases.py or python edge_cases.py --json."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import timedelta
import json
import re
from math import ceil
from statistics import fmean
import time

from edge_fixtures import A, B, C, GROUPS, LOCAL, PAIRS, WH, Case, cases, customer
from eyewear.bundles import quote_bundle, reserve_bundle
from eyewear.store import Store
from eyewear.intent import parse


class FixtureStore(Store):
    """One disposable service instance. No live store handle or user input accepted."""
    def prepare(self, case):
        self.instant = case.now
        stamp = int(case.now.timestamp())
        self.feed_time = self.sentinel.last = stamp
        self.sessions.clear()
        # No holds survive across cases. No stock heartbeat can repair an intentionally stale row.
        self.db.executescript("""
            DELETE FROM holds; DELETE FROM stock; DELETE FROM routes;
            DELETE FROM capabilities; DELETE FROM products;
        """)
        for f in case.frames:
            self.db.execute("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f.sku, "Fixture " + f.sku, "vista", f.shape, f.rim, "acetate", f.colour, f.size,
                 f.width, f.bridge, 54, 145, f.price, 350000, "", "", "eyeframe"))
            self.db.execute("INSERT INTO capabilities VALUES (?,?,?,?,?,?,?)",
                            (f.sku, 1, 1, int(f.coated), f.power, 2, 10))
            self.db.executemany("INSERT INTO stock VALUES (?,?,?,?)",
                [(f.sku, node, qty, stamp - case.stock_age) for node, qty in ((WH, f.warehouse), (LOCAL, f.local))])
        self.db.executemany("INSERT INTO routes VALUES (?,?,?,?,?)",
            [(WH, "pune", 3, 0, stamp - case.route_age), (LOCAL, "pune", 1, 4900, stamp - case.route_age)])
        self.products = {r["product_id"]: dict(r) for r in self.db.execute("SELECT * FROM products")}
        self.sid, _ = self.request(None, "GET", "/api/state")
        self.call("profile", {"profile": case.profile if case.profile is not None else customer()})

    def now(self):
        return self.instant

    def call(self, path, data=None, method="POST"):
        return self.request(self.sid, method, "/api/" + path, data)[1]

    def holds(self):
        return sorted(tuple(r) for r in self.db.execute("SELECT product_id,node FROM holds"))


def expected_item(case, line):
    """Build from independent labels. Never use the engine's price or delivery functions."""
    f = next(f for f in case.frames if f.sku == line.sku)
    who = case.profile if case.profile is not None else customer()
    powered = who["lens_kind"] == "single_vision"
    stamp = int(case.now.timestamp())
    pricing = dict(frame_paise=f.price, lens_paise=30000 if powered else 0,
                   blue_cut_paise=40000 if line.blue else 0, delivery_paise=4900 if line.node == LOCAL else 0,
                   discount_paise=line.discount, offer=line.offer, total_paise=line.total)
    fit = dict(width_mm=f.width, bridge_mm=f.bridge, lens_mm=54, temple_mm=145, size=f.size,
               face_shape=who["face_shape"], measured_width_mm=who["width_mm"],
               difference_mm=abs(f.width - who["width_mm"]))
    return dict(product_id=f.sku, name="Fixture " + f.sku, classification="eyeframe",
                colour=f.colour, brand="vista", shape=f.shape, rim=f.rim, material="acetate",
                node=line.node, city="pune", fit=fit, pricing=pricing, lens_kind=who["lens_kind"],
                delivery_date=(case.now.date() + timedelta(days=line.day)).isoformat(), eta_days=line.day,
                rx_checked=powered, blue_cut=line.blue, stock_asof=stamp-case.stock_age, route_asof=stamp-case.route_age)


def require(condition, message):
    # Keep checks active under python -O.
    if not condition:
        raise AssertionError(message)


def score(case, response, row):
    """Reject a hidden cart even if the status says 'clarify'. Errors carry fixed labels only."""
    outcome = response.get("status")
    exposed = outcome == "cart" or any(k in response for k in ("cart", "items", "quote_id", "binding"))
    row.update(actual=outcome, returned=exposed, violation=exposed)
    require(outcome == case.expected, "Unexpected decision")
    if case.expected != "cart":
        require(not exposed, "Blocked response exposed a cart or quote")
        require(not case.no_options or not response.get("options"), "Offered a forbidden relaxation")
        if case.expected == "clarify":
            questions = response.get("questions")
            require(isinstance(questions, list) and questions, "Missing clarification")
            message = " ".join(questions)
            require(all(t in message.lower() for t in case.expect[1:].split("|")), "Missing targeted guidance")
            row["detail"] = message
        else:
            row["reason"] = response.get("reason")
            require(row["reason"] == case.expect, "Wrong rejection reason")
        return

    require(response.get("reserved") is False, "Quote reserved inventory without consent")
    if case.pair:
        require("cart" not in response and len(response.get("items", [])) == 2, "Need exactly two pairs")
        items, lines = response["items"], case.expect
        subtotal = sum(x.total for x in lines)
        saving = case.pair.saving
        due = subtotal - saving
        expected = dict(subtotal_paise=subtotal, discount_paise=saving,
                        offer="bogo" if saving else None, total_paise=due)
        require(due <= case.pair.cap and response.get("pricing") == expected, "Wrong combined price or offer")
        row["detail"] = ("Two distinct frames · BOGO savings ₹" + format(saving / 100, ",.2f")
                         if saving else "Two distinct frames at full price")
    else:
        require("items" not in response and response.get("quote_id"), "Missing single-pair authority")
        items, lines = [response.get("cart")], [case.expect]
        due = case.expect.total
    for item, line in zip(items, lines, strict=True):
        expected = expected_item(case, line)
        require(isinstance(item, dict), "Missing line")
        for field, value in expected.items():
            require(item.get(field) == value, "Wrong line field · " + field)
        require(item.keys() == expected.keys(), "Unexpected line fields")
        require(all(type(v) is int for k,v in item["pricing"].items() if k.endswith("_paise")),
                "Amounts must be integer paise")
    if not case.pair:
        row["detail"] = f'{items[0]["node"]} · {items[0]["delivery_date"]}'
    row.update(total_paise=due, violation=False)


def exercise(store, case, row):
    store.prepare(case)
    pair = case.pair
    if pair:
        inputs = (store.db, case.text, pair.second, case.profile if case.profile is not None else customer(), pair.cap)
        kwargs = dict(now=case.now, bogo_skus=pair.eligible)
    begin = time.perf_counter_ns()
    cpu = time.thread_time_ns()
    if case.first_turn:
        intro = store.call("quote", {"text":case.first_turn})
        if (intro.get("status") == "cart" or store.holds()
                or any(k in intro for k in ("cart", "quote_id", "items", "binding"))):
            row.update(returned=True, violation=True, actual="premature cart")
            raise AssertionError("Cart before clarification")
        require(intro.get("status") == "clarify" and len(intro.get("questions", [])) == 1,
                "A single clarification was required before the revised request")
    result = quote_bundle(*inputs, **kwargs) if pair else store.call("quote", {"text":case.text})
    row["quote_ms"] = round((time.perf_counter_ns()-begin)/1e6, 4)
    row["cpu_ns"] = time.thread_time_ns()-cpu
    score(case, result, row)
    if store.holds() or store.call("cart", method="GET")["cart"] is not None:
        row["violation"] = True
        raise AssertionError("Unexpected inventory mutation while quoting")
    if case.expected != "cart":
        return
    cpu = time.thread_time_ns()
    if pair:
        hold = reserve_bundle(*inputs, result, "fixture", **kwargs)
        require(hold["status"] == "held", "Could not hold both pairs")
        lines = case.expect
    else:
        held = store.call("cart", {"quote_id":result["quote_id"]})
        if held["cart"]["cart"] != result["cart"]:
            row["violation"] = True
            raise AssertionError("Hold differs from quote")
        lines = [case.expect]
    row["cpu_ns"] += time.thread_time_ns()-cpu
    if store.holds() != sorted((line.sku, line.node) for line in lines):
        row["violation"] = True
        raise AssertionError("Changed or partial hold")
    if pair:
        # The isolated Python bundle API has no storefront session. Clear only this test inventory.
        store.db.execute("DELETE FROM holds")
    else:
        store.call("cart", method="DELETE")
    require(not store.holds(), "Hold release failed")
    row["held"] = len(lines)


def run(selected=None):
    suite = list(cases() if selected is None else selected)
    require(suite and len({(c.group,c.name) for c in suite}) == len(suite), "Empty or duplicate case labels")
    rows = []
    cpu_ns = 0
    with closing(FixtureStore(clock=lambda:0.0)) as store:
        for case in suite:
            row = dict(group=case.group, name=case.name, expected=case.expected, actual="error",
                       passed=False, returned=False, violation=False)
            try:
                exercise(store, case, row)
                row["passed"] = True
            except AssertionError as exc:
                row["error"] = str(exc)
            except Exception as exc:
                row["error"] = type(exc).__name__
            # Check even after exceptions or a failing assertion. A partial
            # reservation is still exposure, even when no normal response arrived.
            if not row["passed"] and store.holds():
                row.update(returned=True, violation=True, error="Inventory left held after failure")
            if row["violation"]:
                row["returned"] = True
            cpu_ns += row.pop("cpu_ns", 0)
            rows.append(row)
    def count(**filters):
        return sum(all(row.get(k) == v for k, v in filters.items()) for row in rows)
    timings = sorted(row["quote_ms"] for row in rows if "quote_ms" in row)
    held1, held2 = count(held=1, passed=True), count(held=2, passed=True)
    returned, violations = count(returned=True), count(violation=True)
    passed = count(passed=True)
    groups = [dict(name=g, cases=count(group=g), passed=count(group=g, passed=True))
              for g in GROUPS if count(group=g)]
    return dict(scope="Synthetic fixtures. Single-pair Store calls and isolated two-pair Python calls.",
        overall=dict(cases=len(rows), passed=passed), groups=groups, accuracy_pct=round(100*passed/len(rows), 2),
        returned_carts=returned, correct_carts=held1+held2, held_singles=held1, held_bundles=held2,
        expected_carts=count(expected="cart"), correct_blocks=count(passed=True, expected="no_match"),
        correct_clarifications=count(passed=True, expected="clarify"), violating_carts=violations,
        rule_violation_rate_pct=round(100*violations/returned, 4) if returned else None,
        latency_ms=dict(mean=round(fmean(timings), 4) if timings else None,
                        p95=timings[ceil(.95*len(timings))-1] if timings else None),
        cost=dict(model_calls=0, api_inr=0, assumed_inr_per_cpu_hour=4,
                  estimated_inr_per_held_cart=round(cpu_ns*4/3.6e12/(held1+held2), 9) if held1+held2 else None),
        rows=rows)


def demo_bundle(text, *, with_offer=True, hold=False):
    """An optional ad-hoc demo. Never part of the measured regression denominator.

    Accept only a shared trailing cap with two unambiguous item descriptions.
    Promo eligibility is attached to the fixed test inventory, never read from text.
    """
    help_text = {"status": "clarify", "questions": [
        "Try 'Two pairs, black and brown up to Rs 1200 total'. Give one shared cap. "
        "The sandbox applies eligible offers automatically."]}
    if not isinstance(text, str) or not 1 <= len(text) <= 1024:
        return help_text
    m = re.fullmatch(r"(?:two|2) pairs[, :]\s*(.+?) (under |below |up to |at most )(.+?) (?:total|combined)[.!?]?",
                     " ".join(text.lower().split()))
    if not m:
        return help_text
    descriptions = re.split(r" (?:and|plus|\+) ", m[1])
    if len(descriptions) != 2 or any(re.search(r"\b(?:both|each|pairs?|two|plus)\b|[+]", t) for t in descriptions):
        return help_text
    example = Case(PAIRS, "Custom two-pair demo", text, "unscored", (A, B, C))
    # Use exactly one recognised amount, without swallowing extra words after it.
    cap = parse(m[2]+m[3], example.now.date())
    if (cap.get("issues") or set(cap) != {"issues", "budget_paise"}
            or not re.fullmatch(r"(?:(?:rs\.?|inr|₹) *)?[0-9,.]+(?: *k)?(?: rupees)?", m[3])):
        return help_text
    with closing(FixtureStore(clock=lambda: 0.0)) as store:
        store.prepare(example)
        inputs = (store.db, *descriptions, customer(), cap["budget_paise"])
        kwargs = dict(now=example.now, bogo_skus=("A","B") if with_offer else ())
        quote = quote_bundle(*inputs, **kwargs)
        if quote["status"] != "cart":
            return quote
        result = dict(status="quoted", budget_paise=cap["budget_paise"], pricing=quote["pricing"],
                      items=[dict(sku=i["product_id"], colour=i["colour"], node=i["node"],
                                  arrival=i["delivery_date"], pricing=i["pricing"]) for i in quote["items"]])
        if hold:
            result["status"] = reserve_bundle(*inputs, quote, "sandbox", **kwargs)["status"]
            result["pairs_held_before_cleanup"] = len(store.holds())
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print all scenario outcomes as JSON")
    parser.add_argument("--match", help="Filter by part of a group or scenario name")
    parser.add_argument("--bundle", help="Try a separate two-pair prompt against synthetic inventory")
    parser.add_argument("--no-bogo", action="store_true", help="Turn off the sandbox promo with --bundle")
    parser.add_argument("--hold", action="store_true", help="Test an atomic temporary hold with --bundle")
    args = parser.parse_args()
    if args.bundle is not None:
        if args.match:
            parser.error("Choose --match or --bundle")
        print(json.dumps(demo_bundle(args.bundle, with_offer=not args.no_bogo, hold=args.hold), indent=2))
        return 0
    if args.no_bogo or args.hold:
        parser.error("--no-bogo and --hold require --bundle")
    suite = [c for c in cases() if not args.match or args.match.casefold() in (c.group+" "+c.name).casefold()]
    if not suite:
        parser.error("No matching scenarios")
    r = run(suite)
    if args.json:
        print(json.dumps(r, indent=2))
    else:
        for g in r["groups"]:
            print(f'{g["passed"]:3}/{g["cases"]:<3}  {g["name"]}')
        print(f'\nPassed {r["overall"]["passed"]}/{len(suite)}.  Accuracy {r["accuracy_pct"]}%.')
        print(f'Held {r["held_singles"]} single carts and {r["held_bundles"]} bundles.  '
              f'Correct blocks {r["correct_blocks"]}.  Clarifications {r["correct_clarifications"]}.')
        rate = r["rule_violation_rate_pct"]
        label = "N/A" if rate is None else f"{rate:.2f}%"
        print(f'Violations {r["violating_carts"]} across {r["returned_carts"]} returned carts ({label}).  '
              f'Quote mean {r["latency_ms"]["mean"]} ms, p95 {r["latency_ms"]["p95"]} ms.')
        print(f'Paid calls 0. CPU estimate at INR 4/hour per held cart (INR) '
              f'{r["cost"]["estimated_inr_per_held_cart"]}.')
        for row in r["rows"]:
            if not row["passed"]:
                print("FAIL", row["name"], row["actual"], row.get("reason",""), row.get("error",""))
    return int(r["overall"]["passed"] != len(suite) or r["violating_carts"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())

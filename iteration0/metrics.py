"""Independent receipt comparison and Iteration 0 gates. Currency is INR, amounts in paise."""
from math import ceil, fsum, isfinite

CPU_INR_PER_HOUR = 4
_MONEY = {"frame":"frame_paise", "lens":"lens_paise", "coating":"blue_cut_paise",
          "fee":"delivery_paise", "saving":"discount_paise", "total_paise":"total_paise"}


def compare_receipt(cart, expected):
    """Return only field names. A missing offer differs from an explicit null."""
    if not isinstance(cart, dict):
        return ["cart"]
    price, fit = cart.get("pricing"), cart.get("fit")
    if not isinstance(price, dict) or not isinstance(fit, dict):
        return ["pricing_or_fit"]
    missing = object()
    actual = {k:cart.get(k, missing) for k in ("node", "colour", "shape")}
    actual.update(sku=cart.get("product_id", missing), date=cart.get("delivery_date", missing),
                  width=fit.get("width_mm", missing), offer=price.get("offer", missing))
    actual.update({k:price.get(field, missing) for k,field in _MONEY.items()})
    errors = [k for k,v in actual.items() if k not in expected or v != expected[k]
              or (k in _MONEY and (type(v) is not int or v < 0))]
    if not any(k in _MONEY for k in errors):
        subtotal = sum(actual[k] for k in ("frame","lens","coating","fee"))
        if subtotal - actual["saving"] != actual["total_paise"]:
            errors.append("total_paise")
    return errors


def _number(value):
    return type(value) in (float, int) and isfinite(value) and value >= 0


def score(rows):
    """Assess all outcomes and feasible carts separately. Missing measurements fail closed."""
    rows = list(rows)
    n = len(rows)
    passed = sum(r["passed"] is True for r in rows)
    feasible = [r for r in rows if r["kind"]=="cart"]
    carts = sum(r["passed"] is True for r in feasible)
    blockers = sum(r["severity"]=="blocker" for r in rows)
    exposed = sum(r["exposed"] for r in rows)
    violations = sum(r["violations"] for r in rows)
    durations, cpu, traced = [], [], 0
    for row in rows:
        measured = 0
        for step in row["steps"]:
            if (_number(step.get("ms")) and _number(step.get("cpu_ms"))
                    and _number(step.get("cost_inr")) and step.get("tool")
                    and type(step.get("status")) is int):
                measured += 1
                durations.append(step["ms"])
                cpu.append(step["cpu_ms"])
        traced += int(measured == len(row["steps"]) == row["calls"] and measured > 0)
    durations.sort()
    p95 = durations[ceil(.95 * len(durations)) - 1] if durations else None
    mean = fsum(durations)/len(durations) if durations else None
    cpu_ms = fsum(cpu)
    total = cpu_ms * CPU_INR_PER_HOUR / 3_600_000
    cost = total / carts if carts and traced==n else None
    gates = {
        "accuracy": n>0 and 10*passed >= 9*n,
        "feasible_completion": bool(feasible) and carts == len(feasible),
        "no_blockers": blockers==0,
        "no_violations": exposed >= carts > 0 and violations==0,
        "latency": p95 is not None and p95 < 1000,
        "cost": cost is not None and cost < .10,
        "traces": n>0 and traced==n,
    }
    return dict(passed=passed, cases=n, correct_carts=carts, feasible=len(feasible),
                accuracy_pct=round(100*passed/n, 4) if n else 0,
                blockers=blockers, exposed=exposed, violations=violations,
                violation_rate_pct=round(100*violations/exposed,4) if exposed else None,
                p95_ms=p95, mean_ms=mean, cpu_ms=cpu_ms, api_inr=0,
                cpu_inr_per_hour=CPU_INR_PER_HOUR, cost_inr_per_correct_cart=cost,
                trace_coverage_pct=round(100*traced/n,4) if n else 0,
                gates=gates, ok=all(gates.values()))

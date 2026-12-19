"""Project annual costs in INR. All business inputs are illustrative, never telemetry."""
from __future__ import annotations

import argparse
import json
from decimal import Decimal, InvalidOperation
from math import ceil
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent / "results" / "scale.json"
YEAR_HOURS = 365 * 24
# Inputs are decimal strings so a tight spending cap never rounds up to another call.
KNOBS = {
    "requests": (100_000_000, "Annual shopping requests"),
    "hold_rate": ("0.20", "Fraction of requests that lead to a verified hold"),
    "order_rate": ("0.25", "Fraction of held pairs that convert to paid orders"),
    "extra_cpu_ms": ("2", "Additional mean CPU ms per request, including expected writes"),
    "peak_factor": ("10", "Peak request rate divided by annual average"),
    "utilization": ("0.60", "Target peak CPU utilization per core"),
    "min_cores": (2, "Minimum continuously provisioned cores"),
    "cpu_inr_hour": ("4", "INR per provisioned core hour"),
    "fixed_inr": ("1200000", "Other fixed yearly costs, excluding compute and reviews"),
    "review_rate": ("0.001", "Fraction of requests needing human review"),
    "review_inr": ("5", "Incremental INR per human review"),
    "fallback_rate": ("0.02", "Fraction eligible for one paid fallback call"),
    "call_inr": ("0.05", "INR per hypothetical paid model call"),
    "cap_inr": ("150000", "Annual fallback model spend ceiling in the scenario"),
    "margin_inr": ("250", "Net contribution per incremental order before agent costs"),
}


def project(benchmark, **overrides):
    raw = {name: default for name, (default, _) in KNOBS.items()}
    if set(overrides) - set(raw):
        raise ValueError("Unrecognized scenario parameter")
    raw.update(overrides)
    a = {key: Decimal(str(value)) for key, value in raw.items()}
    for key, value in a.items():
        if not value.is_finite() or value < 0 or value > 10**15:
            raise ValueError(f"{key} must be finite and between 0 and 10^15")
        if key.endswith("_rate") or key == "utilization":
            if value > 1:
                raise ValueError(f"{key} must be a fraction between 0 and 1")
        if key in ("requests", "min_cores") and (value < 1 or value != int(value)):
            raise ValueError(f"{key} must be a positive integer")
    if a["peak_factor"] < 1 or not a["margin_inr"] or not a["utilization"]:
        raise ValueError("Peak factor must be at least one. Margin and utilization must be positive.")
    sample = Decimal(str(benchmark["requests"]))
    cpu = Decimal(str(benchmark["cost"]["measured_cpu_ms"]))
    if not all(x.is_finite() and x > 0 for x in (sample, cpu)):
        raise ValueError("Provide a nonempty benchmark with positive measured CPU time.")
    quote_ms = cpu / sample
    n = int(a["requests"])
    holds = n * a["hold_rate"]
    orders = holds * a["order_rate"]
    peak = n * a["peak_factor"] / (YEAR_HOURS * 3600)
    required = ceil(peak * (quote_ms + a["extra_cpu_ms"]) / 1000 / a["utilization"])
    cores = max(required, int(a["min_cores"]))
    hosting = cores * a["cpu_inr_hour"] * YEAR_HOURS
    reviews = n * a["review_rate"] * a["review_inr"]
    base = hosting + reviews + a["fixed_inr"]
    eligible = int(n * a["fallback_rate"])
    routed = eligible
    if a["call_inr"] and eligible * a["call_inr"] > a["cap_inr"]:
        routed = int(a["cap_inr"] // a["call_inr"])

    def scenario(calls):
        model = calls * a["call_inr"]
        annual = base + model
        return dict(
            paid_calls=calls,
            model_inr=model,
            annual_inr=annual,
            inr_per_request=annual / n,
            inr_per_verified_hold=annual / holds if holds else None,
            inr_per_paid_order=annual / orders if orders else None,
            extra_orders_to_cover_total=ceil(annual / a["margin_inr"]),
            extra_orders_to_cover_model_only=ceil(model / a["margin_inr"]),
            conversion_lift_bps_to_cover_total=annual / a["margin_inr"] / n * 10000,
        )

    def numbers(data):
        if isinstance(data, dict):
            return {key: numbers(value) for key, value in data.items()}
        if isinstance(data, Decimal):
            return int(data) if data == int(data) else round(float(data), 10)
        return data

    return numbers(dict(
        scope="Hypothetical annual INR scenarios. Only quote CPU is sourced from a local benchmark.",
        assumptions=a,
        local_benchmark=dict(requests=sample, mean_quote_cpu_ms=quote_ms),
        demand=dict(expected_verified_holds=holds, expected_paid_orders=orders,
                    peak_requests_per_second=peak, cpu_only_cores_required=required,
                    provisioned_cores=cores),
        common_costs=dict(annual_compute_inr=hosting, annual_reviews_inr=reviews,
                          annual_fixed_inr=a["fixed_inr"]),
        fallback_calls_skipped_by_cap=eligible - routed,
        deterministic=scenario(0),
        capped_fallback=scenario(routed),
        uncapped_all_paid=scenario(n),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--benchmark", type=Path, default=DEFAULT, help="Local shopping benchmark JSON")
    for key, (default, help_text) in KNOBS.items():
        parser.add_argument("--" + key.replace("_", "-"), default=default, help=help_text)
    args = vars(parser.parse_args())
    try:
        bench = json.loads(args.pop("benchmark").read_text(encoding="utf-8"))
        print(json.dumps(project(bench, **args), indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, InvalidOperation, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

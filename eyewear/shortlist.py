"""Compare distinct, verified frame choices. A comparison cannot reserve a pair.

Scores are transparent shopping preferences. They do not estimate the probability
of a physical fit. Filter every hard constraint first, then score the survivors.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from .db import transaction
from .engine import _MESSAGES, _rank, _reason, build_query
from .intent import parse
from .policy import local_time, resolve, verify
from .reviewer import review

_REQUIRED = {"source", "intent", "fit", "lens", "stock", "delivery", "pricing", "budget"}
REFERENCE_PAISE = 500_000
REFERENCE_DAYS = 7


def _spare(available, used, weight):
    """Proportion unused, rounded half up. A verified zero-day target is met in full."""
    if available == 0:
        return weight if used == 0 else 0
    remaining = max(0, available - used)
    return (2 * weight * remaining + available) // (2 * available)


def _points(cart, req):
    gap = Decimal(str(cart["fit"]["difference_mm"]))
    fit = (50 - 5 * gap).to_integral_value(rounding=ROUND_HALF_UP)
    price = _spare(req.get("budget_paise", REFERENCE_PAISE), cart["pricing"]["total_paise"], 30)
    # An exact day is a hard target. Earlier delivery would violate that request.
    delivery = 20 if "delivery_from" in req else _spare(
        req.get("max_eta_days", REFERENCE_DAYS), cart["eta_days"], 20)
    return {"fit": max(0, int(fit)), "price": price, "delivery": delivery}


def _explain(cart, req):
    fit = cart["fit"]
    gap = fit["difference_mm"]
    if gap:
        direction = "wider" if fit["width_mm"] > fit["measured_width_mm"] else "narrower"
        width = f"{gap:.4g} mm {direction} than your measurement"
    else:
        width = "Exact width match"
    total = cart["pricing"]["total_paise"]
    amount = f"₹{total // 100:,}" + (f".{total % 100:02d}" if total % 100 else "")
    eta = cart["eta_days"]
    if "delivery_from" in req:
        arrival = "on your requested day"
    elif "max_eta_days" in req:
        spare = req["max_eta_days"] - eta
        arrival = (f"{spare} day{'s' if spare != 1 else ''} to spare" if spare else "on your deadline")
    else:
        arrival = f"delivery in {eta} day{'s' if eta != 1 else ''}" if eta else "delivery today"
    return f"{width} · {amount} total · {arrival}"


def shortlist(conn, text, profile, *, now, limit=5, exclude=()):
    """Use one snapshot to rank up to limit distinct SKUs and count all matches.

    Each SKU keeps the same route as a fresh pinned shop() call. Returning five
    cards never grants five cart permissions. A selection goes through the usual
    shop() and reserve() path with the exact SKU and original hard constraints.
    """
    if type(limit) is not int or limit < 1:
        raise ValueError("Choose a positive whole number of frames.")
    now = local_time(now)
    req, errors = resolve(parse(text, now.date()), {} if profile is None else profile)
    if errors:
        return {"status": "clarify", "questions": errors}
    with transaction(conn):
        best = {}
        for row in conn.execute(*build_query(req, now)):
            item, failure = verify(row, req, now)
            if failure or item is None:
                continue
            sku = row["product_id"]
            if sku not in best or _rank(item) < _rank(best[sku]):
                best[sku] = item

        if not best:
            reason = _reason(conn, req, now)
            return {"status": "no_match", "reason": reason,
                    "message": _MESSAGES.get(reason, "No frame meets all the requested limits.")}

        ranked = []
        seen = set(exclude)
        for sku, cart in best.items():
            if sku in seen:
                continue
            checks = review(conn, {**req, "_selected_sku": sku}, cart, now)
            if not isinstance(checks, dict) or checks.keys() != _REQUIRED or not all(
                    value is True for value in checks.values()):
                continue
            points = _points(cart, req)
            ranked.append(dict(cart=cart, points=points, score=sum(points.values())))
        if not ranked and seen:
            return {"status":"exhausted"}
        if not ranked:
            return {"status": "no_match", "reason": "review_failed",
                    "message": "No frame passed the independent checks. Please verify again."}

        ranked.sort(key=lambda item: (-item["score"], _rank(item["cart"])))
        matches = ranked[:limit]
        for item in matches:
            item["why"] = _explain(item["cart"], req)
        return {"status": "matches", "count": len(ranked), "matches": matches}

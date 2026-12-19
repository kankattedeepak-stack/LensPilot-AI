"""Isolated two-pair exercise. No public storefront endpoint or checkout.

The trusted caller supplies the current promotion SKU list, a confirmed profile,
two single-pair preferences and ONE inclusive cap (integer paise). Each pair
ships separately. An eligible pair of distinct SKUs gets the cheaper frame
free. No other promotion stacks. These are fictional test terms.
"""
from datetime import datetime, timedelta
from hmac import compare_digest

from .db import transaction
from .engine import _binding, build_query
from .intent import parse
from .policy import CUTOFF_HOUR, IST, TTL_SECONDS, local_time, resolve, verify
from .reviewer import review


def _eligible(skus):
    if not isinstance(skus, (set, list, tuple, frozenset)) or not all(
            isinstance(s, str) and s.strip() for s in skus):
        raise ValueError("Expected a trusted collection of SKU identifiers.")
    return frozenset(skus)


def _requests(first, second, profile, when):
    common, errors = resolve({"issues": []}, profile)
    requests = []
    for index, text in enumerate((first, second), 1):
        intent = parse(text, when.date())
        if {"budget_paise", "use_member_offer", "use_offers"}.intersection(intent):
            errors.append("Use one combined budget and select promotions at bundle level.")
        req, issues = resolve(intent, profile)
        errors.extend(f"Pair {index}. {message}" for message in issues)
        if common.get("city") != req.get("city"):
            errors.append("Use the confirmed destination city for both pairs.")
        requests.append({**req, "use_offers": False})
    return requests, list(dict.fromkeys(errors))


def _frame(item):
    return item["pricing"]["frame_paise"]


def _total(item):
    return item["pricing"]["total_paise"]


def _tie(item):
    return item["fit"]["difference_mm"], item["eta_days"], item["product_id"], item["node"]


def _candidates(conn, req, when):
    # Only the cheapest feasible route per SKU can win. A different route for
    # that SKU cannot change the frame price or promotion eligibility.
    best = {}
    for row in conn.execute(*build_query(req, when)):
        item, reason = verify(row, req, when)
        if reason:
            continue
        sku = item["product_id"]
        if sku not in best or (_total(item), _tie(item)) < (_total(best[sku]), _tie(best[sku])):
            best[sku] = item
    return list(best.values())


def _partners(left, right, eligible):
    """Exact cheapest distinct partners in O(n log n) time and O(n) space.

    If a discount is unavailable, only the two cheapest partners matter
    since at most one has the same SKU. For BOGO, fix the more expensive
    frame. The cheaper frame is free, so rank possible partners by extras
    only. Sweep in both directions to cover either ordering of frame prices.
    """
    def full_price(item):
        return _total(item), _tie(item)

    def extras(item):
        return _total(item) - _frame(item), _tie(item)

    any_right = sorted(right, key=full_price)[:2]
    nonpromo = sorted((b for b in right if b["product_id"] not in eligible), key=full_price)[:2]
    for a in left:
        for b in nonpromo if a["product_id"] in eligible else any_right:
            if a["product_id"] != b["product_id"]:
                yield a, b
                break

    x, y = (sorted((i for i in pool if i["product_id"] in eligible), key=_frame)
            for pool in (left, right))
    for reverse, (paid, free) in enumerate(((x, y), (y, x))):
        prefix, cursor = [], 0
        for a in paid:
            while cursor < len(free) and _frame(free[cursor]) <= _frame(a):
                prefix = sorted([*prefix, free[cursor]], key=extras)[:2]
                cursor += 1
            for b in prefix:
                if a["product_id"] != b["product_id"]:
                    yield (b, a) if reverse else (a, b)
                    break


def _pricing(a, b, eligible):
    subtotal = _total(a) + _total(b)
    bogo = {a["product_id"], b["product_id"]} <= eligible
    saving = min(_frame(a), _frame(b)) if bogo else 0
    return dict(subtotal_paise=subtotal, discount_paise=saving,
                offer="bogo" if bogo else None, total_paise=subtotal - saving)


def _rank(pair, eligible):
    a, b = pair
    return (_pricing(a, b, eligible)["total_paise"],
            a["fit"]["difference_mm"] + b["fit"]["difference_mm"],
            a["eta_days"] + b["eta_days"], _tie(a), _tie(b))


def _review_pair(conn, requests, items, prices, budget, eligible, when):
    """Confirm both lines from source facts, then recompute combined charges."""
    keys = {"source", "intent", "fit", "lens", "stock", "delivery", "pricing", "budget"}
    if len(items) != 2 or len({i["product_id"] for i in items}) != 2:
        return False
    for req, item in zip(requests, items):
        checks = review(conn, req, item, when)
        if set(checks) != keys or any(ok is not True for ok in checks.values()):
            return False
    bogo = all(i["product_id"] in eligible for i in items)
    frames = [_frame(i) for i in items]
    extras = sum(i["pricing"][k] for i in items for k in (
        "delivery_paise", "lens_paise", "blue_cut_paise"))
    due = extras + (max(frames) if bogo else sum(frames))
    return due <= budget and prices == dict(subtotal_paise=sum(frames) + extras,
        discount_paise=sum(frames) + extras - due, total_paise=due, offer="bogo" if bogo else None)


def _receipt(first, second, profile, budget, eligible, quote):
    return _binding(["bundle-v1", first, second, budget, sorted(eligible)], profile, quote)


def quote_bundle(conn, first: str, second: str, profile: dict, budget_paise: int, *, now, bogo_skus=()):
    """Find the lowest payable two-item cart. No inventory is held by a quote."""
    when = local_time(now)
    eligible = _eligible(bogo_skus)
    if type(budget_paise) is not int or not 0 < budget_paise <= 1_000_000_000:
        return {"status": "clarify", "questions": ["Confirm one positive combined cap in paise."]}
    requests, errors = _requests(first, second, profile, when)
    if errors:
        return {"status": "clarify", "questions": errors}

    with transaction(conn):
        left, right = (_candidates(conn, req, when) for req in requests)
        if not left or not right:
            return {"status": "no_match", "reason": "availability"}
        best = min(_partners(left, right, eligible), key=lambda pair: _rank(pair, eligible), default=None)
        if best is None:
            return {"status": "no_match", "reason": "distinct_skus"}
        prices = _pricing(*best, eligible)
        if prices["total_paise"] > budget_paise:
            return {"status": "no_match", "reason": "budget"}
        if not _review_pair(conn, requests, best, prices, budget_paise, eligible, when):
            return {"status": "no_match", "reason": "review_failed"}

        cutoff = when.replace(hour=CUTOFF_HOUR, minute=0, second=0, microsecond=0)
        midnight = (when + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        oldest = min(min(i["stock_asof"], i["route_asof"]) for i in best)
        end = min(int(when.timestamp()) + 120, oldest + TTL_SECONDS + 1,
                  int((cutoff if when < cutoff else midnight).timestamp()))
        quote = dict(status="cart", items=list(best), pricing=prices, reserved=False,
                     as_of=when.isoformat(), expires_at=datetime.fromtimestamp(end, IST).isoformat(),
                     fulfilment="simulated", policy="demo-two-pair-v1")
        quote["binding"] = _receipt(first, second, profile, budget_paise, eligible, quote)
        return quote


def reserve_bundle(conn, first, second, profile, budget_paise, quote, request_key, *, now, bogo_skus=()):
    """Atomically hold two reviewed lines for a trusted, unique caller-scoped key."""
    if not isinstance(request_key, str) or not 1 <= len(request_key) <= 118:
        raise ValueError("Supply a unique, server-scoped idempotency key.")
    if not isinstance(quote, dict) or quote.get("status") != "cart":
        return {"status": "rejected", "reason": "quote_required"}
    keys = [f"bundle:{request_key}:{index}" for index in (1, 2)]
    eligible = _eligible(bogo_skus)
    with transaction(conn, write=True):
        when = local_time(now)
        stamp = int(when.timestamp())
        try:
            receipt = _receipt(first, second, profile, budget_paise, eligible, quote)
            if not compare_digest(receipt, quote["binding"]):
                return {"status": "rejected", "reason": "requote_required"}
            created = local_time(datetime.fromisoformat(quote["as_of"]))
            expiry = int(datetime.fromisoformat(quote["expires_at"]).timestamp())
        except (KeyError, ValueError, TypeError, OverflowError):
            return {"status": "rejected", "reason": "invalid_quote"}
        if when < created or stamp >= expiry:
            return {"status": "rejected", "reason": "expired_or_invalid_quote"}
        held = conn.execute("SELECT * FROM holds WHERE request_key IN (?,?)", keys).fetchall()
        if held:
            if len(held) != 2 or any(row["receipt"] != receipt or row["expires"] != expiry for row in held):
                return {"status": "rejected", "reason": "expired_or_reused_key"}
            return {"status": "held", "keys": keys, "expires": expiry}

        fresh = quote_bundle(conn, first, second, profile, budget_paise, now=when, bogo_skus=eligible)
        if fresh.get("items") != quote["items"] or fresh.get("pricing") != quote["pricing"]:
            return {"status": "rejected", "reason": "requote_required"}
        conn.executemany("INSERT INTO holds VALUES (?,?,?,?,?)",
                         [(key, row["product_id"], row["node"], expiry, receipt)
                          for key, row in zip(keys, fresh["items"])])
        return {"status": "held", "keys": keys, "expires": expiry}

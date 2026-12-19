"""Read-only alternatives. Only a new, customer-approved request can become a quote."""
from __future__ import annotations

import unicodedata

from .db import transaction
from .engine import build_query, shop
from .intent import _SYMBOLS, _TOKEN, parse
from .policy import BLUE_CUT_PAISE, LENS_PAISE, discount_bound, local_time, prep_days, resolve, verify


def _rank(cart):
    return (cart["fit"]["difference_mm"], cart["pricing"]["total_paise"],
            cart["eta_days"], cart["product_id"], cart["node"])


def _frontier(conn, req, now):
    """One indexed scan. Keep ties only at the cheapest price or earliest arrival."""
    # No diagnostic candidate is customer-facing. An exact date (including
    # "in two days") has a lower bound that we never change or drop.
    search = req.copy()
    cap = search.pop("budget_paise", None)
    latest = None
    if "delivery_from" not in req:
        latest = search.pop("deadline", None)
        search.pop("max_eta_days", None)
    if cap is None and latest is None:
        return {}

    # Search only rows that could still meet at least one original limit.
    # The price floor assumes the maximum discount, never an earned discount.
    sql, args = build_query(search, now)
    floor = (LENS_PAISE[req["lens_kind"]] + int(req["blue_cut"]) * BLUE_CUT_PAISE
             - discount_bound(req))
    if cap is not None and latest is not None:
        sql += " AND (r.days <= :limit OR p.price_paise + r.fee_paise <= :gross)"
        args.update(limit=req["max_eta_days"] - prep_days(req, now), gross=cap - floor)
    if latest is None:
        sql += " ORDER BY p.price_paise + r.fee_paise"
    else:
        sql += " ORDER BY r.days, abs(p.width_mm - :target)"
        args["target"] = req["width_mm"]

    minima, tied = {}, {}
    first_late = None
    for row in conn.execute(sql, args):
        if latest is None and "budget" in minima:
            if row["price_paise"] + row["fee_paise"] + floor > minima["budget"]:
                break
        if first_late is not None:
            # All on-time options have already been inspected. Keep the same-day
            # ties for pairing with a budget option, or only the closest widths.
            if row["days"] > first_late["days"] or (
                    "budget" not in minima and abs(row["width_mm"] - req["width_mm"])
                    > abs(first_late["width_mm"] - req["width_mm"])):
                break
        cart, reason = verify(row, search, now)
        if reason:
            continue
        total, arrival = cart["pricing"]["total_paise"], cart["delivery_date"]
        costly = cap is not None and total > cap
        late = latest is not None and arrival > latest
        if not costly and not late:
            return {}  # Exact match. Never propose an unnecessary change.
        if costly and late:
            continue   # This choice would require two changes.
        if late and first_late is None:
            first_late = row
        kind, bound = ("budget", total) if costly else ("deadline", arrival)
        if kind not in minima or bound < minima[kind]:
            minima[kind], tied[kind] = bound, {}
        if bound == minima[kind]:
            sku = cart["product_id"]
            old = tied[kind].get(sku)
            if old is None or _rank(cart) < _rank(old):
                tied[kind][sku] = cart

    # Among equally minimal adjustments prefer the same frame on both routes.
    common = tied.get("budget", {}).keys() & tied.get("deadline", {}).keys()
    if common:
        sku = min(common, key=lambda key: _rank(tied["budget"][key]))
        return {kind: rows[sku] for kind, rows in tied.items()}
    return {kind: min(rows.values(), key=_rank) for kind, rows in tied.items()}


def _revision(text, intent, kind, candidate, today):
    """Use the shopping grammar's token spans and prove the one-field change."""
    source = " ".join(unicodedata.normalize("NFKC", text).translate(_SYMBOLS).split())
    # Preserve case on normal requests while matching exactly the parser's grammar.
    normalized = source.lower()
    if len(normalized) != len(source):
        return None
    if kind == "budget":
        target = candidate["pricing"]["total_paise"]
        rupees, paise = divmod(target, 100)
        replacement = f"up to ₹{rupees}" + (f".{paise:02d}" if paise else "")
        fields = {"money", "cap"}
        expected = dict(intent, budget_paise=target)
    else:
        days = candidate["eta_days"]
        replacement = f"within {days} day" + ("" if days == 1 else "s")
        fields = {"calendar", "days"}
        expected = dict(intent, deadline=candidate["delivery_date"], max_eta_days=days)
    spans = [match.span() for match in _TOKEN.finditer(normalized) if match.lastgroup in fields]
    if len(spans) != 1:
        return None
    start, end = spans[0]
    revised = source[:start] + replacement + source[end:]
    return revised if parse(revised, today) == expected else None


def propose(conn, text, profile, now, product_id=None):
    """Suggest up to two single-constraint changes without issuing a hold or token.

    Call after the action guard and a failed exact search. Amounts are integer
    paise. A strict "under" amount already has one paisa subtracted in parse().
    Dates are inclusive ISO dates. The caller must recheck after user consent.
    """
    now = local_time(now)
    intent = parse(text, now.date())
    req, errors = resolve(intent, profile)
    if errors:
        return []
    if product_id is not None:
        req["_selected_sku"] = product_id
    offers = []
    with transaction(conn):
        candidates = _frontier(conn, req, now)
        for kind in ("budget", "deadline"):
            if kind not in candidates:
                continue
            cart = candidates[kind]
            revised = _revision(text, intent, kind, cart, now.date())
            if not revised:
                continue
            # Pin the exact proposed item. The normal engine applies the full
            # rules and independently rereads its source data in this snapshot.
            check = shop(conn, revised, profile, now=now, product_id=cart["product_id"])
            if check.get("status") != "cart" or check["cart"] != cart:
                continue
            if kind == "budget":
                before, after = intent["budget_paise"], cart["pricing"]["total_paise"]
            else:
                before, after = intent["deadline"], cart["delivery_date"]
            offers.append(dict(kind=kind, text=revised, cart=cart, before=before, after=after))
    return offers

"""Request → parameterised retrieval → rule check → ranked quote → optional local hold."""
from __future__ import annotations

import json
import hmac
import secrets
from datetime import datetime, timedelta

from .db import transaction
from .intent import parse
from .response import explain
from .reviewer import review
from .policy import (ATTRIBUTES, BLUE_CUT_PAISE, IST, LENS_PAISE, SHAPES, TTL_SECONDS,
                     WIDTH_TOLERANCE, CUTOFF_HOUR, discount_bound, local_time, prep_days, price, resolve, verify)


# A local process acts as one trusted quote issuer. In a service, use the
# platform's managed keys and bind to the authenticated account/session as well.
_QUOTE_KEY = secrets.token_bytes(32)


def _binding(text, profile, response):
    facts = {k: v for k, v in response.items() if k != "binding"}
    payload = json.dumps([text, profile, facts], sort_keys=True, allow_nan=False)
    return hmac.digest(_QUOTE_KEY, payload.encode(), "sha256").hex()


def _filters(req):
    # Identifiers are compile-time constants, values are always named parameters.
    clauses = ["p.size = :fit_band", "p.width_mm BETWEEN :lo AND :hi"]
    args = dict(fit_band=req["fit_band"], lo=req["width_mm"] - WIDTH_TOLERANCE,
                hi=req["width_mm"] + WIDTH_TOLERANCE)
    if req.get("polarized"):
        clauses.append("(lower(p.name) LIKE '%polarized%' OR lower(p.name) LIKE '%polarised%')")
    if "_selected_sku" in req:
        clauses.append("p.product_id = :selected_sku")
        args["selected_sku"] = req["_selected_sku"]
    for field in ATTRIBUTES:
        if field in req:
            clauses.append(f"p.{field} = :{field}")
            args[field] = req[field]
    for field in ("width_mm", "bridge_mm", "lens_mm", "temple_mm"):
        if field in req.get("fit_ranges", {}):
            clauses.append(f"p.{field} BETWEEN :lo_{field} AND :hi_{field}")
            args[f"lo_{field}"], args[f"hi_{field}"] = req["fit_ranges"][field]
    if "frame_width_mm" in req:
        clauses.append("p.width_mm = :frame_width_mm")
        args["frame_width_mm"] = req["frame_width_mm"]
    face_shapes = {f"shape_{i}": s for i, s in enumerate(SHAPES[req["face_shape"]])}
    clauses.append("p.shape IN (" + ",".join(":" + k for k in face_shapes) + ")")
    return clauses, {**args, **face_shapes}


def build_query(req: dict, now: datetime):
    """Return SQL and parameters for a validated request. No pre-verification top-k."""
    clauses, args = _filters(req)
    stamp = int(now.timestamp())
    args.update(city=req["city"], stamp=stamp, oldest=stamp - TTL_SECONDS)
    clauses.extend(["s.qty>0", "s.asof BETWEEN :oldest AND :stamp",
                    "r.asof BETWEEN :oldest AND :stamp", "r.city = :city",
                    "p.bridge_mm IS NOT NULL", "p.temple_mm IS NOT NULL",
                    "p.lens_mm IS NOT NULL", "p.colour IS NOT NULL"])
    if "max_eta_days" in req:
        clauses.append("r.days <= :route_limit")
        args["route_limit"] = req["max_eta_days"] - prep_days(req, now)
    if "budget_paise" in req:
        # Safe bound for the largest possible frame discount. Final price includes
        # every charge and uses the actual eligible offer in policy.price.
        clauses.append("p.price_paise + r.fee_paise <= :gross_limit")
        args["gross_limit"] = (req["budget_paise"] + discount_bound(req) - LENS_PAISE[req["lens_kind"]]
                               - BLUE_CUT_PAISE * int(req["blue_cut"]))
    sql = """SELECT p.product_id,p.name,p.brand,p.shape,p.rim,p.material,p.colour,p.size,
              p.classification,p.width_mm,p.bridge_mm,p.lens_mm,p.temple_mm,p.price_paise,
              c.plano,c.single_vision,c.blue_cut,c.max_power,c.max_cyl,c.max_pd_delta,
              s.node,s.asof AS stock_at,r.asof AS route_at,r.days,r.city,r.fee_paise,
              s.qty - (SELECT count(*) FROM holds h WHERE h.product_id=p.product_id
                       AND h.node=s.node AND h.expires>:stamp) AS available
             FROM products p JOIN capabilities c ON p.product_id=c.product_id
             JOIN stock s ON s.product_id=p.product_id
             JOIN routes r ON s.node=r.node WHERE """
    return sql + " AND ".join(clauses), args


def _reason(conn, req, now):
    """Inspect cumulative constraints only after failure. No near-miss becomes a cart."""
    where, args = _filters(req)
    base = "SELECT 1 FROM products p WHERE " + " AND ".join(where)
    if not conn.execute(base + " LIMIT 1", args).fetchone():
        return "fit_or_style"
    if not conn.execute(base + """ AND p.bridge_mm IS NOT NULL AND p.temple_mm IS NOT NULL
                       AND p.lens_mm IS NOT NULL AND p.colour IS NOT NULL LIMIT 1""", args).fetchone():
        return "measurements"
    # Remove commercial constraints only from this internal diagnostic query.
    diagnostic = {k: v for k, v in req.items() if k not in ("budget_paise", "max_eta_days")}
    reasons = set()
    for row in conn.execute(*build_query(diagnostic, now)):
        _, reason = verify(row, req, now)
        # A row rejected solely on price has passed every earlier check.
        # Prefer that explanation over unrelated failures on other SKUs.
        if reason == "budget":
            return reason
        # verify() evaluates dates before price. A missed date does not establish
        # that a later dispatch by itself would make the request feasible.
        if (reason in ("deadline", "exact_date") and "budget_paise" in req
                and price(row, req)["total_paise"] > req["budget_paise"]):
            reason = "budget_and_deadline"
        if reason:
            reasons.add(reason)
    # For an exact date, prefer mentioning an affordable earlier delivery.
    for cause in ("exact_date", "deadline", "budget_and_deadline", "stock", "route", "lens", "fit", "measurements"):
        if cause in reasons:
            return cause
    return "availability"


_MESSAGES = {
    "availability": "No fresh, in-stock route with a lens capability record. Try a stock refresh.",
    "measurements": "Frame measurements or colour are incomplete. Ask for verified product data.",
    "fit_or_style": "No match for the measured fit and style. Would you consider another colour or shape?",
    "budget": "I found a suitable frame, but the full price exceeds your budget. Would you like to change the frame or the budget?",
    "budget_and_deadline": ("Every available compatible option misses the date and exceeds the total budget. "
                            "Would you like to review both limits?"),
    "exact_date": "No match for that exact delivery date. Would an earlier delivery work?",
    "deadline": "No qualifying delivery in time. Would a later date work?",
    "lens": "I couldn’t verify these lenses for the matching frames. Please review your lens requirements with an optician.",
    "stock": "The matching stock is unavailable or held. Refresh inventory.",
    "fit": "No matching frame passed the size and shape checks. Confirm the fit measurements.",
}


def _rank(cart):
    return (cart["fit"]["difference_mm"], cart["pricing"]["total_paise"],
            cart["delivery_date"], cart["product_id"], cart["node"])


def _quote(conn, text, profile, now, product_id=None, trace=None):
    intent = parse(text, now.date())
    req, errors = resolve(intent, profile)
    if trace:
        trace.step("Intent & profile", "Needs confirmation" if errors else "Constraints resolved")
    if errors:
        return {"status": "clarify", "questions": errors}
    if product_id is not None:
        # A detail-page selection pins the exact SKU in retrieval and diagnostics.
        req["_selected_sku"] = product_id
    winner, source = None, None
    sql, args = build_query(req, now)
    # Ascending width gap and gross price give a safe early-stop bound, even
    # where an offer threshold makes a higher sticker price cheaper overall.
    sql += " ORDER BY abs(p.width_mm - :target), p.price_paise + r.fee_paise"
    args["target"] = req["width_mm"]
    fixed_min = (LENS_PAISE[req["lens_kind"]] + BLUE_CUT_PAISE * int(req["blue_cut"])
                 - discount_bound(req))
    rows_checked = 0
    for row in conn.execute(sql, args):
        if winner:
            if abs(row["width_mm"] - req["width_mm"]) > winner["fit"]["difference_mm"]:
                break
            if row["price_paise"] + row["fee_paise"] + fixed_min > winner["pricing"]["total_paise"]:
                break
        rows_checked += 1
        candidate, reason = verify(row, req, now)
        if not reason and (winner is None or _rank(candidate) < _rank(winner)):
            winner, source = candidate, row
    if trace:
        trace.step("SQL & ranking", f"{rows_checked} candidate routes checked")
    if winner is None:
        reason = _reason(conn, req, now)
        if trace:
            trace.step("Constraint check", reason.replace("_", " "))
        return {"status": "no_match", "reason": reason,
                "message": _MESSAGES.get(reason, "No verified match. Please review your request.")}
    checked, reason = verify(source, req, now)
    if reason or checked != winner or (product_id is not None and winner["product_id"] != product_id):
        return {"status": "no_match", "reason": "verification_changed"}
    # A second implementation reads the exact SKU and route without relying on
    # the ranking query, including inside the reservation transaction.
    checks = review(conn, req, winner, now)
    approved = (set(checks) == {"source", "intent", "fit", "lens", "stock", "delivery", "pricing", "budget"}
                and all(value is True for value in checks.values()))
    if trace:
        trace.checks = checks
        trace.step("Independent review", "8 checks passed" if approved else "Rejected")
    if not approved:
        return {"status": "no_match", "reason": "review_failed",
                "message": "The verifier found inconsistent facts. This pair needs review."}
    # A quote never reserves stock. The deadline cannot silently roll into next week.
    stamp = int(now.timestamp())
    cutoff = now.replace(hour=CUTOFF_HOUR, minute=0, second=0, microsecond=0)
    day_end = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    valid_until = min(stamp + 120, min(winner["stock_asof"], winner["route_asof"]) + TTL_SECONDS + 1,
                      int((cutoff if now < cutoff else day_end).timestamp()))
    response = {"status": "cart", "cart": winner, "reserved": False,
            "as_of": now.isoformat(), "expires_at": datetime.fromtimestamp(valid_until, IST).isoformat(),
            "policy": "demo-v1", "fulfilment": "simulated", "summary": explain(winner),
            "reason": "Closest verified width, then lowest payable total, then earliest arrival."}
    if product_id is not None:
        response["selected_sku"] = product_id
    response["binding"] = _binding(text, profile, response)
    return response


def shop(conn, text: str, profile: dict | None = None, *, now=None, product_id=None, trace=None):
    """One consistent read snapshot. Inputs must be authenticated upstream in deployment."""
    with transaction(conn):
        return _quote(conn, text, {} if profile is None else profile, local_time(now), product_id, trace)


def reserve(conn, text, profile, quote, request_key, *, now=None, trace=None):
    """Hold one exact SKU+node for up to 120 seconds, without payment or order creation.

    The trusted caller scopes request_key to a customer/session and owns the quote.
    Never accept a profile, quote or membership flag as authority from a browser.
    """
    if not isinstance(request_key, str) or not 1 <= len(request_key) <= 128:
        raise ValueError("Supply a unique, server-scoped idempotency key.")
    if not isinstance(quote, dict) or quote.get("status") != "cart":
        return {"status": "rejected", "reason": "quote_required"}
    with transaction(conn, write=True):
        instant = local_time(now)
        stamp = int(instant.timestamp())
        try:
            deadline = int(local_time(datetime.fromisoformat(quote["expires_at"])).timestamp())
            created = local_time(datetime.fromisoformat(quote["as_of"]))
            # Store only a replay fingerprint and inventory keys. No text or
            # customer measurements go into the local holds table.
            profile = {} if profile is None else profile
            receipt = _binding(text, profile, quote)
            if not hmac.compare_digest(receipt, quote["binding"]):
                return {"status": "rejected", "reason": "requote_required"}
        except (ValueError, KeyError, TypeError):
            return {"status": "rejected", "reason": "invalid_quote"}
        prior = conn.execute("SELECT * FROM holds WHERE request_key=?", (request_key,)).fetchone()
        if prior:
            if prior["receipt"] != receipt or prior["expires"] <= stamp:
                return {"status": "rejected", "reason": "expired_or_reused_key"}
            if trace:
                trace.step("Replay check", "Existing hold returned")
            return {"status": "held", "key": request_key, "expires": prior["expires"]}
        if not created <= instant or stamp >= deadline or deadline - int(created.timestamp()) > 120:
            return {"status": "rejected", "reason": "expired_or_invalid_quote"}
        refreshed = _quote(conn, text, profile, instant, quote.get("selected_sku"), trace)
        # Reject changed facts, even if a different frame could still fit.
        if refreshed.get("cart") != quote["cart"] or created.date() != instant.date():
            return {"status": "rejected", "reason": "requote_required"}
        cart = refreshed["cart"]
        expires = min(deadline, int(datetime.fromisoformat(refreshed["expires_at"]).timestamp()))
        conn.execute("INSERT INTO holds VALUES (?,?,?,?,?)",
                     (request_key, cart["product_id"], cart["node"], expires, receipt))
        return {"status": "held", "key": request_key, "expires": expires}

"""Independent, read-only rule checks for Iteration 0.

Inputs are the labelled shopping requirements, trusted synthetic profile and
the frozen facts for this turn. The cart is untrusted. This file deliberately
imports no production parser, policy, ranking, pricing or verification code.
Change the published fixture contract and the evaluation together.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from math import isfinite
import re
import sqlite3

NOW = datetime.fromisoformat("2026-12-19T11:00:00+05:30")
STAMP = int(NOW.timestamp())
DIMENSIONS = ("width_mm", "bridge_mm", "temple_mm", "lens_mm")
PRODUCT = ("product_id", "name", "brand", "colour", "shape", "material", "rim", "classification")
CART = {*PRODUCT, "fit", "pricing", "node", "city", "lens_kind", "rx_checked",
        "blue_cut", "eta_days", "delivery_date", "route_asof", "stock_asof"}

# These are the challenge simulator's acceptance rules, not optical advice.
FITS = {
    "oval": {"round", "rectangle", "oval", "square", "clubmaster", "cat eye", "aviator", "geometric"},
    "square": {"oval", "round", "cat eye"},
    "heart": {"oval", "round", "cat eye"},
    "rectangle": {"round", "oval", "aviator"},
    "diamond": {"cat eye", "rectangle", "oval"},
    "round": {"square", "rectangle", "aviator"},
    "oblong": {"round", "aviator", "square"},
}


def _value(x):
    return type(x) in (float, int) and -1_000_000 < x < 1_000_000 and isfinite(x)


def _band(width):
    for threshold, size in ((142, "extra wide"), (138, "wide"), (134, "medium"),
                            (130, "narrow"), (126, "extra narrow")):
        if width >= threshold:
            return size
    return None


def _fit(product, actual, profile):
    width = profile.get("width_mm")
    shape = profile.get("face_shape")
    if not _value(width) or not _band(width) or shape not in FITS:
        return False
    if not all(_value(product[k]) and product[k] > 0 for k in DIMENSIONS):
        return False
    expected = {k: product[k] for k in DIMENSIONS}
    gap = abs(width - product["width_mm"])
    expected.update(size=_band(width), difference_mm=gap, measured_width_mm=width, face_shape=shape)
    if (actual != expected or product["shape"] not in FITS[shape] or gap > 3
            or product["size"] != _band(width) or _band(product["width_mm"]) != product["size"]):
        return False
    if any(not _value(actual[k]) for k in (*DIMENSIONS, "measured_width_mm", "difference_mm")):
        return False
    if any(k in profile and profile[k] != product[k] for k in DIMENSIONS if k != "width_mm"):
        return False
    for key, (low, high) in profile.get("fit_ranges", {}).items():
        if key not in DIMENSIONS or not 0 < low <= product[key] <= high:
            return False
    return profile.get("requires_confirmation", False) is False


def _rx_accepted(rx, cap, product):
    if not isinstance(rx, dict) or set(rx) != {"left", "right", "pd_mm", "astigmatism"}:
        return False
    pd = rx["pd_mm"]
    if (not _value(pd) or not 52 <= pd <= 74
            or not all(_value(product[k]) for k in ("lens_mm", "bridge_mm"))
            or abs(pd - product["lens_mm"] - product["bridge_mm"]) > cap["max_pd_delta"]):
        return False
    has_cylinder = False
    for key in ("left", "right"):
        eye = rx[key]
        if not isinstance(eye, dict) or set(eye) - {"sph", "cyl", "axis"}:
            return False
        sph, cyl, axis = eye.get("sph"), eye.get("cyl"), eye.get("axis")
        if not all(_value(x) and (x * 4) % 1 == 0 for x in (sph, cyl)):
            return False
        if (axis is not None and (type(axis) is not int or not 0 <= axis <= 180)) or (cyl and not axis):
            return False
        if abs(cyl) > cap["max_cyl"] or max(abs(sph), abs(sph + cyl)) > cap["max_power"]:
            return False
        has_cylinder |= cyl != 0
    return rx["astigmatism"] is has_cylinder


def _bill(frame, fee, powered, spec, profile):
    discount, offer = 0, None
    if spec["offers"]:
        if frame >= 150_000:
            discount, offer = 10_000, "save100"
        if profile.get("member") is True and spec.get("use_member_offer", True):
            membership = min(25_000, frame // 10)
            if membership > discount:
                discount, offer = membership, "member10"
    lenses = 30_000 if powered else 0
    coating = 40_000 if spec["blue"] else 0
    return dict(frame_paise=frame, delivery_paise=fee, lens_paise=lenses, blue_cut_paise=coating,
                discount_paise=discount, offer=offer,
                total_paise=frame + fee + lenses + coating - discount)


def _row(conn, query, *parameters):
    cursor = conn.execute(query, parameters)
    row = cursor.fetchone()
    if row is None:
        return None
    return dict(zip((description[0] for description in cursor.description), row))


def _check(conn, cart, spec, profile, own_hold):
    if not isinstance(cart, dict) or set(cart) != CART:
        return ["malformed_cart"]
    sku, node, city = cart["product_id"], cart["node"], spec["city"]
    if not all(isinstance(x, str) and x.strip() for x in (sku, node, city)):
        return ["invalid_reference"]
    p = _row(conn, "SELECT * FROM products WHERE product_id=?", sku)
    if p is None:
        return ["unknown_sku"]
    cap = _row(conn, "SELECT * FROM capabilities WHERE product_id=?", sku)
    stock = _row(conn, "SELECT * FROM stock WHERE product_id=? AND node=?", sku, node)
    route = _row(conn, "SELECT * FROM routes WHERE node=? AND city=?", node, city)
    errors = []
    if not p["colour"] or any(cart[k] != p[k] for k in PRODUCT):
        errors.append("source_metadata")
    if (p["classification"] != spec["category"]
            or any(k not in p or p[k] != v for k, v in spec["attrs"].items())):
        errors.append("requested_attributes")
    if spec.get("polarized"):
        name = p["name"].casefold()
        if (not re.search(r"\bpolari[sz]ed\b", name)
                or re.search(r"\b(?:not|non|un|no)[\s-]*polari[sz]ed\b", name)):
            errors.append("polarization")
    if not _fit(p, cart["fit"], profile):
        errors.append("fit")

    lens = spec["lens_kind"]
    powered = lens == "single_vision"
    # A requested zero-power pair ignores a saved prescription. Conversely,
    # the mere presence of "rx_checked" does not prove a prescription is valid.
    if (lens not in ("plano", "single_vision") or not cap or cap[lens] != 1
            or cart["lens_kind"] != lens or cart["rx_checked"] is not powered
            or type(spec["blue"]) is not bool or cart["blue_cut"] is not spec["blue"]
            or (spec["blue"] and not cap["blue_cut"])):
        errors.append("lens_configuration")
    if powered and (not cap or not _rx_accepted(profile.get("rx"), cap, p)):
        errors.append("prescription")

    reserved = [r[0] for r in conn.execute(
        "SELECT request_key FROM holds WHERE product_id=? AND node=? AND expires>?",
        (sku, node, STAMP))]
    if own_hold is True and reserved:
        reserved.pop()
    elif isinstance(own_hold, str) and own_hold in reserved:
        reserved.remove(own_hold)
    elif own_hold is not False:
        errors.append("missing_hold")
    if (not stock or stock["qty"] <= len(reserved)
            or not 0 <= STAMP - stock["asof"] <= 300 or cart["stock_asof"] != stock["asof"]):
        errors.append("stock")
    if (not route or not 0 <= STAMP - route["asof"] <= 300
            or cart["route_asof"] != route["asof"] or cart["city"] != city):
        errors.append("delivery_route")
    if route:
        days = route["days"] + int(powered) + int(spec["blue"])
        arrival = (NOW.date() + timedelta(days=days)).isoformat()
        if (type(cart["eta_days"]) is not int or cart["eta_days"] != days
                or cart["delivery_date"] != arrival
                or (spec["days"] is not None and days > spec["days"])
                or (spec.get("exact_days") is not None and days != spec["exact_days"])):
            errors.append("delivery_eta")
        expected = _bill(p["price_paise"], route["fee_paise"], powered, spec, profile)
        pricing = cart["pricing"]
        if pricing != expected or any(type(pricing[k]) is not int for k in expected if k != "offer"):
            errors.append("pricing")
        limit = spec["limit"]
        if limit is not None and (expected["total_paise"] > limit or
                (isinstance(pricing, dict) and type(pricing.get("total_paise")) is int
                 and pricing["total_paise"] > limit)):
            errors.append("budget")
    return errors


def issues(conn, cart, spec, profile, *, own_hold=False) -> list[str]:
    """Return only stable failure codes, never customer data or credentials.

    The harness serializes its requests against one frozen database. For a
    read-back, pass the original quote key to prove ownership. True discounts
    exactly one active hold if the caller independently checked ownership.
    """
    try:
        return _check(conn, cart, spec, profile, own_hold)
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return ["invalid_fields"]
    except sqlite3.DatabaseError:
        return ["facts_unavailable"]

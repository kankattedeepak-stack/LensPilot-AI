"""Read-only second opinion on one proposed pair, before a quote or a new hold.

Consume a resolved request and an untrusted candidate. Read the underlying tables
again in a single statement in the caller's transaction. No ranking query, primary
verifier, pricing function, lab-day calculator or candidate cache is used here.
The parser, schema, policy constants and input validators remain shared trust roots.
"""
from __future__ import annotations

import sqlite3
import re
from datetime import timedelta

from .policy import (ATTRIBUTES, BLUE_CUT_PAISE, CUTOFF_HOUR, FIT_FIELDS, LAB_DAYS,
                     LENS_PAISE, MEMBER_CAP, PUBLIC_SAVING, SHAPES, TTL_SECONDS,
                     WIDTH_TOLERANCE, band, local_time, number, valid_rx)

_CHECKS = ("source", "intent", "fit", "lens", "stock", "delivery", "pricing", "budget")
_ITEM = ("product_id", "name", "classification", "colour", "shape", "brand", "rim", "material")
_CART_FIELDS = frozenset((*_ITEM, "node", "city", "fit", "pricing", "delivery_date", "eta_days",
                          "lens_kind", "rx_checked", "blue_cut", "stock_asof", "route_asof"))

# Exact primary-key lookups only. Recount holds for the proposed node, including
# other shoppers' reservations. No specific hold is privileged during verification.
_FACTS = """
    SELECT p.product_id,p.name,p.classification,p.colour,p.shape,p.brand,p.rim,p.material,
           p.size,p.width_mm,p.lens_mm,p.bridge_mm,p.temple_mm,p.price_paise,
           c.plano,c.single_vision,c.blue_cut,c.max_power,c.max_cyl,c.max_pd_delta,
           s.node,s.qty,s.asof AS stock_time,r.city,r.fee_paise,r.days,r.asof AS route_time,
           (SELECT count(*) FROM holds
            WHERE product_id=:sku AND node=:node AND expires>:now) AS held
      FROM products AS p
      JOIN capabilities AS c ON c.product_id=p.product_id
      JOIN stock AS s ON s.product_id=p.product_id AND s.node=:node
      JOIN routes AS r ON r.node=s.node AND r.city=:city
     WHERE p.product_id=:sku
"""


def _fit(facts, req, cart):
    if not all(number(facts[k]) and facts[k] > 0 for k in FIT_FIELDS[:-1]):
        return False
    size = band(req["width_mm"])
    gap = abs(facts["width_mm"] - req["width_mm"])
    if not (size and size == req["fit_band"] == facts["size"] == band(facts["width_mm"])
            and req.get("size", size) == size and gap <= WIDTH_TOLERANCE
            and facts["shape"] in SHAPES[req["face_shape"]]
            and req.get("frame_width_mm", facts["width_mm"]) == facts["width_mm"]):
        return False
    for field, (lo, hi) in req.get("fit_ranges", {}).items():
        if field not in FIT_FIELDS[:-1] or not 0 < lo <= facts[field] <= hi:
            return False
    expected = {k: facts[k] for k in FIT_FIELDS}
    expected.update(face_shape=req["face_shape"], measured_width_mm=req["width_mm"], difference_mm=gap)
    return cart["fit"] == expected and all(number(cart["fit"][k]) for k in (
        *FIT_FIELDS[:-1], "measured_width_mm", "difference_mm"))


def _lens(facts, req, cart):
    powered = req["lens_kind"] == "single_vision"
    if not (req["lens_kind"] in ("plano", "single_vision") and facts[req["lens_kind"]] == 1
            and type(req["blue_cut"]) is bool and (not req["blue_cut"] or facts["blue_cut"] == 1)
            and cart["blue_cut"] is req["blue_cut"] and cart["lens_kind"] == req["lens_kind"]
            and cart["rx_checked"] is powered):
        return False
    rx = req.get("rx")
    if not powered:
        return rx is None
    if not valid_rx(rx) or not 52 <= rx["pd_mm"] <= 74:
        return False
    if abs(facts["lens_mm"] + facts["bridge_mm"] - rx["pd_mm"]) > facts["max_pd_delta"]:
        return False
    for eye in (rx["left"], rx["right"]):
        if (abs(eye["sph"]) > facts["max_power"] or abs(eye["cyl"]) > facts["max_cyl"]
                or abs(eye["sph"] + eye["cyl"]) > facts["max_power"]):
            return False
    return True


def _prices(facts, req):
    frame, shipping = facts["price_paise"], facts["fee_paise"]
    coating = BLUE_CUT_PAISE if req["blue_cut"] else 0
    lens = LENS_PAISE[req["lens_kind"]]
    discount, offer = 0, None
    if req.get("use_offers", True):
        if frame >= 150_000:
            discount, offer = PUBLIC_SAVING, "save100"
        if req.get("member") is True and req.get("use_member_offer", True):
            saving = min(frame // 10, MEMBER_CAP)
            if saving > discount:
                discount, offer = saving, "member10"
    return dict(frame_paise=frame, lens_paise=lens, blue_cut_paise=coating,
                delivery_paise=shipping, discount_paise=discount, offer=offer,
                total_paise=frame + lens + coating + shipping - discount)


def review(conn, req, cart, now) -> dict[str, bool]:
    """All flags must pass. Return only fixed names and booleans, even on failure."""
    blocked = dict.fromkeys(_CHECKS, False)
    if not isinstance(req, dict) or not isinstance(cart, dict) or cart.keys() != _CART_FIELDS:
        return blocked
    try:
        if now is None:
            return blocked
        now = local_time(now)
        stamp = int(now.timestamp())
        row = conn.execute(_FACTS, dict(sku=cart["product_id"], node=cart["node"],
                                       city=req["city"], now=stamp)).fetchone()
        if row is None:
            return blocked
        days = row["days"] + LAB_DAYS[req["lens_kind"]] + int(req["blue_cut"]) + int(now.hour >= CUTOFF_HOUR)
        date = (now.date() + timedelta(days=days)).isoformat()
        prices = _prices(row, req)
        return dict(
            source=all(cart[k] == row[k] for k in _ITEM) and bool(row["colour"])
                   and cart["node"] == row["node"],
            intent=not req.get("issues") and req.get("requires_confirmation", False) is False
                   and req.get("_selected_sku", row["product_id"]) == row["product_id"]
                   and (not req.get("polarized") or
                        (bool(re.search(r"\bpolari[sz]ed\b",row["name"],re.I)) and
                         not re.search(r"\b(?:non|not|un|no)[\s-]*polari[sz]ed\b",row["name"],re.I)))
                   and all(row[k] == req[k] for k in ATTRIBUTES if k in req)
                   and (not req.get("use_member_offer") or req.get("member") is True),
            fit=_fit(row, req, cart),
            lens=_lens(row, req, cart),
            stock=row["qty"] > row["held"] and 0 <= stamp - row["stock_time"] <= TTL_SECONDS
                  and type(cart["stock_asof"]) is int and cart["stock_asof"] == row["stock_time"],
            delivery=0 <= stamp - row["route_time"] <= TTL_SECONDS
                     and type(cart["route_asof"]) is int and cart["route_asof"] == row["route_time"]
                     and cart["city"] == row["city"] == req["city"]
                     and type(cart["eta_days"]) is int and cart["eta_days"] == days
                     and cart["delivery_date"] == date and days <= req.get("max_eta_days", days)
                     and req.get("delivery_from", date) <= date <= req.get("deadline", date),
            pricing=cart["pricing"] == prices
                    and all(type(cart["pricing"][k]) is int for k in prices if k != "offer"),
            budget="budget_paise" not in req or (type(req["budget_paise"]) is int
                   and prices["total_paise"] <= req["budget_paise"]),
        )
    except (sqlite3.Error, KeyError, IndexError, TypeError, ValueError, OverflowError, AttributeError):
        # An unreadable source or malformed proposal must never yield approval.
        return blocked

"""An explicit, replaceable hackathon policy. No clinical or merchant approval implied."""
from datetime import datetime, timedelta, timezone
from math import isfinite
import re

IST = timezone(timedelta(hours=5, minutes=30), "IST")
TTL_SECONDS = 300
CUTOFF_HOUR = 14
WIDTH_TOLERANCE = 3
KINDS = ("plano", "single_vision")
LAB_DAYS = {"plano": 0, "single_vision": 1}
LENS_PAISE = {"plano": 0, "single_vision": 30_000}
BLUE_CUT_PAISE = 40_000
MEMBER_CAP = 25_000
PUBLIC_SAVING = 10_000
# Illustrative hard allowlist used by the benchmark, not a claim of physical fit.
SHAPES = {
    "oval": ("rectangle", "square", "round", "oval", "cat eye", "aviator", "clubmaster", "geometric"),
    "round": ("rectangle", "square", "aviator"),
    "square": ("round", "oval", "cat eye"),
    "heart": ("round", "oval", "cat eye"),
    "diamond": ("oval", "rectangle", "cat eye"),
    "oblong": ("square", "round", "aviator"),
    "rectangle": ("round", "oval", "aviator"),
}
# Explicit columns shared by the SQL builder and the independent post-filter.
ATTRIBUTES = ("colour", "shape", "material", "brand", "rim", "classification",
              "bridge_mm", "lens_mm", "temple_mm")
FIT_FIELDS = ("width_mm", "bridge_mm", "lens_mm", "temple_mm", "size")


def local_time(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(IST)
    if now.utcoffset() is None:
        raise ValueError("Use an ISO timestamp with a UTC offset, e.g. +05:30")
    return now.astimezone(IST)


def number(value):
    return type(value) in (float, int) and -1_000_000 < value < 1_000_000 and isfinite(value)


def band(width):
    """Size bands for the demo, using the public Lenskart five-size chart."""
    if not number(width) or width < 126:
        return None
    for limit, label in ((130, "extra narrow"), (134, "narrow"), (138, "medium"), (142, "wide")):
        if width < limit:
            return label
    return "extra wide"


def valid_rx(rx):
    """A complete two-eye, single-vision job only. Never discard prism/ADD etc."""
    if not isinstance(rx, dict) or set(rx) != {"right", "left", "astigmatism", "pd_mm"}:
        return False
    if not number(rx["pd_mm"]) or rx["pd_mm"] <= 0:
        return False
    astig = False
    for side in ("right", "left"):
        eye = rx[side]
        if not isinstance(eye, dict) or set(eye) - {"sph", "cyl", "axis"}:
            return False
        for key in ("sph", "cyl"):
            value = eye.get(key)
            if not number(value) or value * 4 != round(value * 4):
                return False
        axis = eye.get("axis")
        if axis is not None and (type(axis) is not int or not 0 <= axis <= 180):
            return False
        if eye["cyl"] != 0:
            if not axis:
                return False
            astig = True
    return rx["astigmatism"] is astig


def resolve(intent: dict, profile: dict) -> tuple[dict, list[str]]:
    """Merge trusted account facts with the session. Fail closed on conflicts."""
    errors = list(intent["issues"])
    if not isinstance(profile, dict):
        return {}, ["Provide a valid customer profile."]
    allowed = {"width_mm", "face_shape", "face_proportion", "lens_kind", "rx", "city",
               "member", "bridge_mm", "temple_mm", "lens_mm", "requires_confirmation", "fit_ranges"}
    if set(profile) - allowed:
        errors.append("Check unrecognised profile fields before shopping.")
    if profile.get("requires_confirmation", False) is not False:
        errors.append("Confirm the historical profile and current prescription first.")
    req = {**profile, **intent}
    if isinstance(profile.get("face_shape"), str):
        profile = {**profile, "face_shape": profile["face_shape"].lower().strip()}
    for key in ("width_mm", "face_shape", "lens_kind", "rx", "bridge_mm", "temple_mm", "lens_mm"):
        if key in profile and key in intent and profile[key] != intent[key]:
            errors.append(f"Confirm which {key} to use. The request conflicts with the profile.")
    city = req.get("city")
    if not isinstance(city, str) or not city.strip():
        errors.append("Which city should receive the order?")
    else:
        city = city.lower().strip()
        req["city"] = {"bangalore": "bengaluru", "new delhi": "delhi"}.get(city, city)
    shape = req.get("face_shape")
    if not isinstance(shape, str) or shape.lower().strip() not in SHAPES:
        errors.append("What is the customer's face shape?")
    else:
        req["face_shape"] = shape.lower().strip()
    size = band(req.get("width_mm"))
    if not size:
        errors.append("Provide measured face width in mm. Widths below 126 mm need a separate fit review.")
    elif req.get("size", size) != size:
        errors.append("Confirm the requested size against the measured width.")
    req["fit_band"] = size
    for key in ("bridge_mm", "temple_mm", "lens_mm"):
        if key in req and (not number(req[key]) or req[key] <= 0):
            errors.append(f"Check the measurement for {key}.")
    # A fitter may provide a narrower envelope based on facial proportions or
    # a known comfortable pair. Never infer millimetres from a free-text ratio.
    limits = req.get("fit_ranges", {})
    if not isinstance(limits, dict) or set(limits) - set(FIT_FIELDS[:-1]):
        errors.append("Check the fit range fields.")
    else:
        for key, bounds in limits.items():
            if (not isinstance(bounds, (tuple, list)) or len(bounds) != 2
                    or not all(number(v) for v in bounds) or not 0 < bounds[0] <= bounds[1]):
                errors.append(f"Check the confirmed fit range for {key}.")
                continue
            exact = req.get("frame_width_mm" if key == "width_mm" else key)
            if number(exact) and not bounds[0] <= exact <= bounds[1]:
                errors.append(f"The requested {key} conflicts with your confirmed fit range.")
    if req.get("lens_kind") not in KINDS:
        errors.append("Do you need zero power or single-vision prescription lenses?")
    elif req["lens_kind"] == "single_vision" and not valid_rx(req.get("rx")):
        errors.append("Confirm both eyes' SPH, CYL, AXIS for nonzero CYL, astigmatism and measured PD.")
    elif req["lens_kind"] == "plano" and req.get("rx") is not None:
        errors.append("Confirm zero power or provide a single-vision order.")
    if type(req.get("member", False)) is not bool:
        errors.append("Check membership eligibility.")
    if req.get("use_member_offer") and req.get("member") is not True:
        errors.append("The requested member discount needs a verified existing membership.")
    req.setdefault("classification", "eyeframe")
    req.setdefault("blue_cut", False)
    return req, list(dict.fromkeys(errors))


def compatible(row, req):
    if row[req["lens_kind"]] != 1 or (req["blue_cut"] and row["blue_cut"] != 1):
        return False
    if req["lens_kind"] == "plano":
        return req.get("rx") is None
    rx = req.get("rx")
    if not valid_rx(rx) or not 52 <= rx["pd_mm"] <= 74:
        return False
    if abs(row["lens_mm"] + row["bridge_mm"] - rx["pd_mm"]) > row["max_pd_delta"]:
        return False
    for side in ("right", "left"):
        sph, cyl = rx[side]["sph"], rx[side]["cyl"]
        if abs(cyl) > row["max_cyl"] or max(abs(sph), abs(sph + cyl)) > row["max_power"]:
            return False
    return True


def price(row, req):
    """Tax-inclusive demo amounts in paise. At most one discount, no membership SKU."""
    frame, delivery = row["price_paise"], row["fee_paise"]
    lens = LENS_PAISE[req["lens_kind"]]
    blue = BLUE_CUT_PAISE if req["blue_cut"] else 0
    choices = [(0, None)]
    if req.get("use_offers", True):
        if frame >= 150_000:
            choices.append((PUBLIC_SAVING, "save100"))
        if req.get("member") and req.get("use_member_offer", True):
            choices.append((min(MEMBER_CAP, frame // 10), "member10"))
    discount, offer = max(choices, key=lambda pair: pair[0])
    return dict(frame_paise=frame, lens_paise=lens, blue_cut_paise=blue,
                delivery_paise=delivery, discount_paise=discount, offer=offer,
                total_paise=frame + lens + blue + delivery - discount)


def discount_bound(req):
    if not req.get("use_offers", True):
        return 0
    if req.get("member") and req.get("use_member_offer", True):
        return max(PUBLIC_SAVING, MEMBER_CAP)
    return PUBLIC_SAVING


def prep_days(req, now):
    return LAB_DAYS[req["lens_kind"]] + int(req["blue_cut"]) + int(now.hour >= CUTOFF_HOUR)


def polarized_label(name):
    """Positive catalog declaration only. A brand, a tint and UV protection are unrelated."""
    return (bool(re.search(r"\bpolari[sz]ed\b",name or "",re.I))
            and not re.search(r"\b(?:non|not|un|no)[\s-]*polari[sz]ed\b",name or "",re.I))


def verify(row, req, now):
    """Recheck a joined row without trusting SQL, a precomputed total or an LLM."""
    if req.get("polarized") and not polarized_label(row["name"]):
        return None, "polarization"
    if ("frame_width_mm" in req and row["width_mm"] != req["frame_width_mm"]) or any(
            k in req and row[k] != req[k] for k in ATTRIBUTES):
        return None, "attributes"
    if not row["colour"] or any(not number(row[k]) or row[k] <= 0 for k in FIT_FIELDS[:-1]):
        return None, "measurements"
    if (row["size"] != band(row["width_mm"]) or row["size"] != band(req["width_mm"])
            or abs(row["width_mm"] - req["width_mm"]) > WIDTH_TOLERANCE
            or row["shape"] not in SHAPES[req["face_shape"]]):
        return None, "fit"
    if any(not low <= row[k] <= high for k, (low, high) in req.get("fit_ranges", {}).items()):
        return None, "fit"
    if not compatible(row, req):
        return None, "lens"
    stamp = int(now.timestamp())
    if row["available"] <= 0 or not 0 <= stamp - row["stock_at"] <= TTL_SECONDS:
        return None, "stock"
    if row["city"] != req["city"] or not 0 <= stamp - row["route_at"] <= TTL_SECONDS:
        return None, "route"
    delivery = now.date() + timedelta(days=row["days"] + prep_days(req, now))
    if "delivery_from" in req and delivery.isoformat() < req["delivery_from"]:
        return None, "exact_date"
    if "deadline" in req and delivery.isoformat() > req["deadline"]:
        return None, "deadline"
    costs = price(row, req)
    if "budget_paise" in req and costs["total_paise"] > req["budget_paise"]:
        return None, "budget"
    return dict(product_id=row["product_id"], name=row["name"], classification=row["classification"],
                colour=row["colour"], shape=row["shape"], brand=row["brand"], rim=row["rim"],
                material=row["material"], node=row["node"], city=row["city"],
                fit={**{k: row[k] for k in FIT_FIELDS}, "face_shape": req["face_shape"],
                     "measured_width_mm": req["width_mm"],
                     "difference_mm": abs(row["width_mm"] - req["width_mm"])},
                pricing=costs, delivery_date=delivery.isoformat(),
                eta_days=(delivery - now.date()).days, lens_kind=req["lens_kind"],
                rx_checked=req["lens_kind"] == "single_vision", blue_cut=req["blue_cut"],
                stock_asof=row["stock_at"], route_asof=row["route_at"]), None

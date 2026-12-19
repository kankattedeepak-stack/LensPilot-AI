"""Hand-labelled, fictional decisions. This module imports no production policy code.

All amounts are integer paise. Thursday + 1 day is Friday. Each scenario starts
from its own stock snapshot. No shopper data, parser output or past result feeds
the annotations.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

THU = datetime(2026, 12, 24, 11, tzinfo=timezone(timedelta(hours=5, minutes=30)))
LOCAL, WH = "STORE-PUNE", "WH-01"
BUDGET, LAB, STOCK, RX, FIT, CONFLICT, PAIRS, VAGUE = (
    "All-in price and offers", "Lab time and delivery", "Store and warehouse",
    "Prescription and mount", "Fit and measurements", "Conflicting requirements",
    "Two pairs and BOGO", "Conversational requests",
)
GROUPS = (BUDGET, LAB, STOCK, RX, FIT, CONFLICT, PAIRS, VAGUE)


@dataclass(frozen=True)
class Frame:
    sku: str = "A"
    price: int = 120000
    colour: str = "black"
    shape: str = "rectangle"
    rim: str = "full rim"
    width: float = 139
    size: str = "wide"
    bridge: float | None = 17
    power: int = 6
    coated: bool = True
    warehouse: int = 1
    local: int = 1


A = Frame()
B = Frame("B", 110000, "brown", "oval")
C = Frame("C", 95000, "brown", "oval")
R = Frame("R", 80000, rim="rimless", power=4)


@dataclass(frozen=True)
class Line:
    """Expected line. A bundle's saving is applied only after checking both lines."""
    total: int
    day: int = 3
    node: str = WH
    sku: str = "A"
    blue: bool = False
    discount: int = 0
    offer: str | None = None


@dataclass(frozen=True)
class Pair:
    second: str
    cap: int
    eligible: tuple = ("A", "B")
    saving: int = 0


@dataclass(frozen=True)
class Case:
    group: str
    name: str
    text: str
    # A line, two lines, a no-match reason, or '?' followed by required clarification text.
    expect: Line | tuple[Line, Line] | str
    frames: tuple = (A,)
    profile: dict | None = None
    now: datetime = THU
    pair: Pair | None = None
    stock_age: int = 0
    route_age: int = 0
    no_options: bool = False
    first_turn: str | None = None

    @property
    def expected(self):
        if not isinstance(self.expect, str):
            return "cart"
        return "clarify" if self.expect.startswith("?") else "no_match"


def customer(*, powered=False, sph=-2, cyl=-1, pd=64, **values):
    profile = dict(width_mm=139, face_shape="oval", member=False, city="pune", lens_kind="plano")
    if powered:
        profile.update(lens_kind="single_vision", rx={
            "left": dict(sph=-1, cyl=0, axis=None),
            "right": dict(sph=sph, cyl=cyl, axis=90), "pd_mm": pd, "astigmatism": cyl != 0})
    return {**profile, **values}


def budgets():
    pricey = (replace(A, price=180000),)
    yield Case(BUDGET, "Frame alone fits", "Black frames under ₹2,000, no offers", Line(180000), pricey)
    yield Case(BUDGET, "Coating pushes total over cap", "Black blue-cut under ₹2,000, no offers", "budget", pricey)
    yield Case(BUDGET, "Frame cap needs an all-in limit", "Black frames, frame only budget ₹1,800", "?total budget")
    yield Case(BUDGET, "Delivery fee breaks cap", "Black by Friday up to ₹1,200", "budget")
    yield Case(BUDGET, "Fee included exactly", "Black by Friday up to ₹1,249 total", Line(124900, 1, LOCAL))
    yield Case(BUDGET, "Unknown coupon", "Black under ₹1,100, use coupon VIP50", "?coupon")
    yield Case(BUDGET, "Unverified Gold", "Black with my gold membership", "?verified existing")
    expensive = (replace(A, price=240000),)
    member = customer(member=True)
    yield Case(BUDGET, "No discount allowed", "Black no offers up to ₹2,300", "budget", expensive, member)
    yield Case(BUDGET, "Public offer makes pair eligible", "Black up to ₹2,300",
               Line(230000, discount=10000, offer="save100"), expensive)
    yield Case(BUDGET, "Member offer makes pair eligible", "Black use my gold membership up to ₹2,160",
               Line(216000, discount=24000, offer="member10"), expensive, member)
    yield Case(BUDGET, "Declined membership", "Black without membership up to ₹2,160", "budget", expensive, member)
    yield Case(BUDGET, "Cannot stack discounts", "Black up to ₹2,060", "budget", expensive, member)
    yield Case(BUDGET, "Member discount ceiling", "Black up to ₹2,750",
               Line(275000, discount=25000, offer="member10"), (replace(A, price=300000),), member)
    yield Case(BUDGET, "Public offer starts at threshold", "Black up to ₹1,400",
               Line(140000, discount=10000, offer="save100"), (replace(A, price=150000),))
    yield Case(BUDGET, "One paisa below offer threshold", "Black up to ₹1,400", "budget",
               (replace(A, price=149999),))
    # A cheaper sticker can be more expensive after the offer.
    yield Case(BUDGET, "Discount reverses ranking", "Black up to ₹1,500",
               Line(140000, sku="D", discount=10000, offer="save100"),
               (replace(A, price=149999), replace(A, sku="D", price=150000)))
    for lens, powered, coating, total, day in (
        ("zero power", False, False, 120000, 3), ("blue-cut", False, True, 160000, 4),
        ("prescription", True, False, 150000, 4), ("prescription blue-cut", True, True, 190000, 5),
    ):
        for label, prefix, amount, success in (
            ("Strict", "under", total, False), ("Inclusive", "up to", total, True),
            ("One paisa short", "at most", total - 1, False), ("One paisa spare", "below", total + 1, True)
        ):
            text = f"Black {lens} glasses {prefix} ₹{amount//100:,}.{amount%100:02d}"
            expected = Line(total, day, blue=coating) if success else "budget"
            yield Case(BUDGET, f"{label} · {lens}", text, expected, profile=customer(powered=powered))


def logistics():
    # Rounded dates, stock choices and full totals are annotated independently of SQL.
    for lens, powered, blue, local_days, wh_days, local_price, wh_price in (
        ("zero power", False, False, 1, 3, 124900, 120000),
        ("blue-cut", False, True, 2, 4, 164900, 160000),
        ("prescription", True, False, 2, 4, 154900, 150000),
        ("prescription blue-cut", True, True, 3, 5, 194900, 190000),
    ):
        person = customer(powered=powered)
        for hour, penalty in ((11, 0), (14, 1)):
            # Re-run identical requests at cutoff. Another day can make even local stock too late.
            for limit, weekday in enumerate(("Friday", "Saturday", "Sunday", "Monday", "Tuesday", "Wednesday"), 1):
                if wh_days + penalty <= limit:
                    target = Line(wh_price, wh_days + penalty, WH, blue=blue)
                elif local_days + penalty <= limit:
                    target = Line(local_price, local_days + penalty, LOCAL, blue=blue)
                else:
                    target = "deadline"
                yield Case(LAB, f"{lens.capitalize()} · {hour}:00 · by {weekday}",
                           f"Black {lens} to Pune by {weekday}", target, profile=person, now=THU.replace(hour=hour))
        for label, wh, local, target in (
            ("Local only", 0, 1, Line(local_price, local_days, LOCAL, blue=blue)),
            ("Warehouse only", 1, 0, Line(wh_price, wh_days, WH, blue=blue)),
            ("Both empty", 0, 0, "availability"),
            ("Warehouse too slow", 1, 1, Line(local_price, local_days, LOCAL, blue=blue)),
            ("Fast store empty", 1, 0, "deadline"),
        ):
            deadline = f" within {local_days} days" if label in ("Warehouse too slow", "Fast store empty") else ""
            yield Case(STOCK, f"{label} · {lens}", f"Black {lens} in Pune{deadline}", target,
                       (replace(A, warehouse=wh, local=local),), person)
    yield Case(STOCK, "Wrong city cannot borrow a Pune route", "Black in Mumbai by Friday", "availability")
    for source in ("stock", "route"):
        for age, label, target in ((-1, "Future", "availability"), (300, "Last fresh second", Line(120000)),
                                   (301, "Stale", "availability")):
            yield Case(STOCK, f"{label} {source}", "Black glasses in Pune", target, **{source + "_age": age})
    yield Case(LAB, "Exact date cannot arrive earlier", "Black on Saturday", "exact_date")
    yield Case(LAB, "Before Friday excludes Friday", "Black before Friday", "deadline")


def compatibility():
    high = customer(powered=True, sph=-5)
    yield Case(RX, "High power on rimless", "Black rimless prescription", "lens", (R,), high)
    yield Case(RX, "Select compatible full rim", "Black prescription", Line(150000, 4), (A, R), high)
    yield Case(RX, "Lab limit inclusive", "Black rimless prescription", Line(110000, 4, sku="R"),
               (R,), customer(powered=True, sph=-3))
    yield Case(RX, "Combined power exceeds mount", "Black rimless prescription", "lens", (R,),
               customer(powered=True, sph=-3.25))
    yield Case(RX, "Unsupported refractive index", "Black rimless with 1.67 high index lenses", "?lens index", (R,), high)
    yield Case(RX, "Axis missing", "Black OD SPH -2 CYL -1 AXIS 0 OS SPH -1 CYL 0 AXIS 0 PD 64",
               "?axis", profile=customer(powered=True))
    yield Case(RX, "Coating unsupported on this SKU", "Black blue-cut", "lens", (replace(A, coated=False),))
    for label, values, ok in (("Cylinder at limit", {"cyl": -2}, True),
                               ("Cylinder beyond limit", {"cyl": -2.25}, False),
                               ("PD delta at limit", {"pd": 61}, True),
                               ("PD delta too large", {"pd": 60.5}, False)):
        yield Case(RX, label, "Black prescription", Line(150000, 4) if ok else "lens",
                   profile=customer(powered=True, **values))
    for text, target, person in (
        ("Black for a wide face", Line(120000), customer()),
        ("Black wide face", "?measured width", customer(width_mm=132)),
        ("Black petite frames", "?measured face width", customer()),
        ("Black kids frames", "?child", customer()),
        ("Black rectangle", "fit_or_style", customer(face_shape="square")),
        ("Black wide frames", "fit_or_style", customer(fit_ranges={"bridge_mm": [18, 19]})),
        ("Black wide frames, bridge 17 mm", Line(120000), customer(fit_ranges={"bridge_mm": [17, 19]})),
        ("Black bridge 16 mm", "?fit range", customer(fit_ranges={"bridge_mm": [17, 19]})),
        ("Black rectangle frames for a 139.5 mm face", Line(120000), customer(width_mm=139.5)),
    ):
        yield Case(FIT, text, text, target, profile=person)
    for label, frame, face, target in (
        ("Size label contradicts mm", replace(A, width=133), 139, "fit_or_style"),
        ("Mislabel within tolerance", replace(A, width=137), 139, "fit"),
        ("Three mm inclusive", replace(A, width=145, size="extra wide"), 142, Line(120000)),
        ("Half mm outside fit", replace(A, width=145.5, size="extra wide"), 142, "fit_or_style"),
        ("Narrow at 130 mm", replace(A, width=130, size="narrow"), 130, Line(120000)),
        ("Missing bridge", replace(A, bridge=None), 139, "measurements"),
    ):
        yield Case(FIT, label, "Black rectangle", target, (frame,), customer(width_mm=face))
    for name, text, expect in (
        ("Tiny budget and urgent coating", "Black blue-cut under ₹100 by Friday", "budget_and_deadline"),
        ("Conflicting cities", "Black to Pune and Mumbai", "?conflicting city"),
        ("Two price caps", "Black under ₹1000 and up to ₹1500", "?conflicting budget"),
        ("Mutually exclusive sizes", "Narrow and wide black frames", "?conflicting size"),
        ("Coating requested and refused", "Blue-cut without blue-cut", "?conflicting blue-cut"),
        ("No power and prescription", "Black prescription zero power", "?conflicting lens type"),
        ("Two dates", "Black by Friday and by Saturday", "?conflicting deadline"),
    ):
        yield Case(CONFLICT, name, text, expect, no_options=True)


def multiples():
    items = (A, B)
    yield Case(PAIRS, "Repeated frame wording", "A black frame and a black frame", "?one pair")
    yield Case(PAIRS, "Repeated plural wording", "Black frames and black frames", "?one pair")
    yield Case(PAIRS, "Single-pair chat cannot drop a pair", "Two pairs under ₹2,000 with BOGO", "?one pair")
    for name, eligible, cap, target, discount in (
        ("Both eligible", ("A","B"), 120000, (Line(120000), Line(110000, sku="B")), 110000),
        ("One paisa over combined cap", ("A","B"), 119999, "budget", 0),
        ("Only one SKU eligible", ("B",), 120000, "budget", 0),
        ("No offer at full price", (), 230000, (Line(120000), Line(110000, sku="B")), 0),
        ("No offer over cap", (), 229999, "budget", 0),
    ):
        yield Case(PAIRS, name, "Black", target, items, pair=Pair("Brown", cap, eligible, discount))
    yield Case(PAIRS, "Cheapest brown alone loses", "Black", (Line(120000), Line(110000, sku="B")),
               (A, B, C), pair=Pair("Brown", 120000, saving=110000))
    yield Case(PAIRS, "Do not stack member savings", "Black", "budget", items, customer(member=True),
               pair=Pair("Brown", 119999))
    yield Case(PAIRS, "Same SKU twice", "Black", "distinct_skus", items, pair=Pair("Black", 250000))
    yield Case(PAIRS, "Second pair out of stock", "Black", "availability",
               (A, replace(B, warehouse=0, local=0)), pair=Pair("Brown", 250000))
    yield Case(PAIRS, "Second pair fails bridge", "Black", "availability",
               (A, replace(B, bridge=19)), customer(fit_ranges={"bridge_mm":[16,18]}), pair=Pair("Brown", 250000))
    yield Case(PAIRS, "Second pair misses Friday", "Black", "availability",
               items, pair=Pair("Brown blue-cut by Friday", 250000))
    for cap, expected in ((269800, (Line(194900, 3, LOCAL, blue=True), Line(184900, 3, LOCAL, "B", True))),
                          (269799, "budget")):
        yield Case(PAIRS, f"Keep both lens charges and fees · {cap} paise", "Black blue-cut by Sunday",
                   expected, items, customer(powered=True), pair=Pair("Brown blue-cut by Sunday", cap, saving=110000))


def conversation():
    vague = "Glasses for long coding hours, nothing too flashy"
    yield Case(VAGUE, "Long coding hours", vague, "?coding|total budget")
    yield Case(VAGUE, "Clarify and finish in two turns", "Black rectangle, zero power up to ₹1,200",
               Line(120000), first_turn=vague)
    yield Case(VAGUE, "Avoid vague preference guessing", "Nothing too flashy, please", "?frame style")
    yield Case(VAGUE, "Keep cap after style clarification", "Black rectangle", "budget",
               first_turn=vague + " under Rs 500")
    yield Case(VAGUE, "Keep coating and date after clarification", "Black rectangle", "deadline",
               first_turn=vague + " with blue-cut by Friday")
    yield Case(VAGUE, "Keep feasible deadline and cap", "Black rectangle", Line(124900, 1, LOCAL),
               first_turn=vague + " to Pune by Friday up to ₹1,249")
    yield Case(VAGUE, "No surprise coating", "Please find me black glasses without blue-cut", Line(120000))
    yield Case(VAGUE, "Simple request with price ceiling", "Can you show me black frames up to ₹1,200 total?",
               Line(120000))


def cases():
    yield from budgets()
    yield from logistics()
    yield from compatibility()
    yield from multiples()
    yield from conversation()

"""Closed English grammar. A nonempty issues list ALWAYS blocks cart creation.

Example: black rectangle frames for a wide face under Rs 2,000, blue-cut,
Pune by Friday. Use "up to" for an inclusive budget. "By Friday" includes
today on Friday. Supply the destination-local date as today. Rx uses
OD SPH -2 CYL -1 AXIS 90 OS SPH -2 CYL 0 AXIS 0 PD 64 mm. Unsupported
tokens, conflicting values and partial prescriptions require clarification.
Numeric fit rules and lab ranges belong to the verifier.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal

_DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_SHORT_DAYS = {d[:3]: d for d in _DAYS} | {"tues": "tuesday", "thurs": "thursday"}
_SYMBOLS = str.maketrans({"−": "-", "–": "-", "‑": "-", "‐": "-", "≤": "<=", "’": "'"})
_PREFIX = (
    r"less than|lower than|under|below|no more than|at most|up to|upto|within|"
    r"max(?:imum)?(?: budget)?|budget(?: of| is)?|<=|<"
)
_MONEY = r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)(?:\.\d{1,2})?"
_TOTAL = r"(?:combined|total|cart total|grand total)"
_POWER = r"[+-]?(?:\d{1,3}(?:\.\d{1,3})?|\.\d{1,3})"
_JOIN = r"\s*[,;/]?\s*"
_LABEL = r"\s*[:=]?\s*"
_CUT = r"blue[ -]?(?:cut|light(?:[ -](?:filter(?:ing)?|block(?:ing)?|protection))?|ray)"
_FACE = r"round|oval|square|diamond|heart|oblong|rectangular|rectangle"
_DIM = r"face width|frame width|bridge(?: width)?|temple(?: length)?|lens(?: width)?"
# Static vocabulary from the supplied catalog. More specific labels precede
# shorter labels, so e.g. "black gold" is one colour.
_COLOURS = (
    r"shiny transparent pink|crystal transparent|brown transparent|black gold|"
    r"dark gunmetal|dark grey|light grey|brown demi|matte black|light brown|"
    r"rose gold|midnight blue|milky brown|black|blue|transparent|gold|brown|"
    r"gunmetal|silver|red|green|gray|purple|demi|tortoise|pink|grey|white|"
    r"rose|copper|yellow|blaze|orange|violet|crystal"
)
_BRANDS = (
    r"vincent chase essentials|vincent chase|john jacobs screen glasses|john jacobs|"
    r"lenskart air|lenskart studio|lenskart hustlr|lenskart boost|lenskart|"
    r"fossil|owndays|tommy hilfiger|french connection|ojos|marc jacobs|hugo|"
    r"polaroid|le petit lunetier|parim|fallon colby|mont blanc|s oliver|meller|"
    r"idee|brand branded|air|vista|ray[ -]ban|oakley"
)
_ALIASES = {
    "new delhi": "delhi", "bangalore": "bengaluru", "gray": "grey",
    "rectangular": "rectangle", "cat-eye": "cat eye", "cateye": "cat eye",
    "broad": "wide", "large": "wide", "small": "narrow", "regular": "medium",
    "extra-wide": "extra wide", "extra-narrow": "extra narrow",
    "rectangles": "rectangle", "squares": "square", "ovals": "oval", "aviators": "aviator",
    "full-rim": "full rim", "half-rim": "half rim", "ray ban": "ray-ban",
    "brand branded": "branded", "eyeframes": "eyeframe", "eyeglasses": "eyeframe",
    "sun glasses": "sunglasses", "sun-glasses": "sunglasses", "non metal": "non-metal",
}

# Match whole phrases before individual words. Consuming spans once prevents
# blue-cut from becoming a blue frame or a face shape from becoming a frame.
_RULES = {
    "eye": rf"(?P<side>right(?: eye)?|left(?: eye)?|od|os|re|le){_LABEL}"
           rf"sph(?:ere)?{_LABEL}(?P<sph>{_POWER}){_JOIN}cyl(?:inder)?{_LABEL}"
           rf"(?P<cyl>{_POWER}){_JOIN}axis{_LABEL}(?P<axis>\d{{1,3}})°?",
    "pd": rf"(?:pd(?:_mm)?|pupillary distance){_LABEL}(?P<pd_val>\d{{1,3}}(?:\.\d{{1,3}})?)(?:\s*mm)?",
    "astig": r"(?:no |without )?astigmatism",
    "days": r"(?P<days_op>within|in) (?P<num_days>\d{1,4}) (?:calendar )?days?",
    "calendar": r"(?:(?P<when>by|before|on or before|on|no later than) )?"
                r"(?P<day>today|tomorrow|\d{4}-\d{2}-\d{2}|" + "|".join([*_DAYS, *_SHORT_DAYS]) + ")",
    "money": rf"(?:{_TOTAL} )?(?:budget(?: is)? )?(?P<op>{_PREFIX}){_LABEL}(?:(?:rs\.?|inr|₹)\s*)?"
             rf"(?P<amount>{_MONEY})(?![,.]\d)(?P<k>\s*k)?(?:\s*(?:rupees|inr|rs\.?|/-))?"
             rf"(?: (?:in )?{_TOTAL})?",
    "cap": rf"(?:(?:rs\.?|inr|₹)\s*)?(?P<cap_amt>{_MONEY})(?![,.]\d)(?P<cap_k>\s*k)?"
           rf"(?:\s*(?:rupees|inr|rs\.?))? (?:{_TOTAL} )?(?:max(?:imum)?|or less|at most|budget|cap)",
    "dim": rf"(?P<dim_label>{_DIM}){_LABEL}(?:is |of )?(?P<mm>\d{{1,3}}(?:\.\d{{1,2}})?)\s*mm",
    "dim_rev": rf"(?<![.,])(?P<mm_rev>\d{{1,3}}(?:\.\d{{1,2}})?)\s*mm (?P<label_rev>{_DIM}|(?:wide )?face)",
    "face": rf"(?P<face_name>{_FACE})(?:[ -]shaped)? face|"
            rf"(?:face shape|face is){_LABEL}(?:is )?(?P<face_val>{_FACE})",
    "polarized": r"polari[sz]ed",
    "coating": rf"(?:no |without |with |add )?{_CUT}(?: coating)?",
    "plano": r"plano|zero[ -]power|non[ -]?prescription|no (?:power|prescription)|without prescription",
    "single": r"single[ -]vision|prescription|powered|rx",
    "decline": r"(?:no|without|skip|do not use|don't use) (?:(?:my|a) )?(?:existing )?(?:gold )?membership(?: discount)?",
    "member": r"(?:use|apply|with) (?:my )?(?:existing )?(?:gold )?membership(?: (?:discount|offer))?"
              r"|(?:use|apply) (?:my )?member (?:discount|offer)",
    "no_offers": r"(?:no|without|skip) (?:offers?|discounts?)",
    "city": r"pune|mumbai|new delhi|delhi|bengaluru|bangalore|hyderabad|chennai|kolkata",
    "brand": rf"(?:{_BRANDS})(?: online)?",
    "classification": r"sun[ -]?glasses|eyeframes?|eyeglasses",
    "rim": r"(?:half|full)[ -]rim|rimless",
    "material": r"stainless steel|italian acetate|hd acetate|japanese acetate|acetate|"
                r"metal|titanium|plastic|steel|tr90|polycarbonate|ultem|non[ -]metal|wire",
    "colour": rf"(?:{_COLOURS})(?! lens(?:es)?\b(?! (?:width|\d)))",
    "shape": r"rectangles?|rectangular|round|squares?|ovals?|cat[ -]?eye|aviators?|geometric|clubmaster",
    "size": r"(?:(?:size|face is) )?(?P<fit>extra[ -](?:wide|narrow)|wide|broad|narrow|medium|regular|large|small)"
            r"(?:[ -](?:sized?|face(?! shape)|fit))?",
    "filler": r"i'm|i'd like|i would like|can you|could you|recommend|suitable|"
              r"i|my|a|an|the|some|need|want|looking for|please|find|show|me|get|have|"
              r"(?:must |should )?(?:reach|arrive|be delivered)|to be delivered|including fees|including|incl\.?|"
              r"glasses|spectacles|specs|frames?|pair of|a pair|lenses|lens|"
              r"for|with|and|in|to|at|deliver(?:y|ed|able)?|ship(?:ped)?|send|"
              r"colour|color|shape|brand|material|all[ -]in",
}

# Keep every gap for the final coverage check. Unknown text is never reprinted
# in diagnostics, since it can contain private prescription details.
_TOKEN = re.compile(r"(?<!\w)(?:" + "|".join(f"(?P<{k}>{v})" for k, v in _RULES.items()) + r")(?!\w)")
_GAP = re.compile(r"[\s,.!?;:()]*")

# These are blockers, never filler tokens. A cue does not establish a child's
# eligibility, a physical measurement, an available discount or an optical spec.
_CLARIFICATIONS = (
    (r"\b(?:bogo|buy[ -](?:1|one)[ -]get[ -](?:1|one)|pairs|(?:2|two|both) (?:frames|glasses))\b",
     "This cart verifies one pair at a time. I can't apply a two-pair discount here. "
     "Would you like to check one pair with its own budget?"),
    (r"\b(?:kids?|child(?:ren)?|junior|toddler)\b",
     "A child's fit needs a separate review. This demo cannot verify children's frames "
     "against an adult profile."),
    (r"\bpetite\b",
     "Please replace 'petite' with your measured face width and preferred bridge width in mm."),
    (r"\b(?:(?:high|low|refractive|lens)[ -]index|index 1\.\d+|1\.\d{1,3}[ -](?:index|lens(?:es)?))\b",
     "I can't verify that lens index for this frame. Please confirm the combination with an optician."),
    (r"\b(?:coupons?|vouchers?|promo[ -]?code|discount code)\b",
     "I can't validate a custom coupon. Would you like to check the price with eligible demo offers only?"),
    (r"\b(?:frames?[ -]only|only (?:the )?frames?|frame budget|excluding (?:the )?lenses)\b",
     "I check the whole cart. What is your total budget including lenses, coatings and delivery?"),
)


def _guidance(text: str, result: dict) -> list[str]:
    hints = [hint for pattern, hint in _CLARIFICATIONS if re.search(pattern, text)]
    if not hints and re.search(r"\b(?:coding|programming|screen time|(?:nothing|not) (?:too )?flashy)\b", text):
        # Offer a concrete edit without treating a use case as consent to an add-on.
        use = "for coding" if re.search(r"\b(?:coding|programming)\b", text) else "for your glasses"
        budget = "" if "budget_paise" in result else " and total budget"
        hints.append(f"What frame style{budget} should I check {use}? "
                     "For a subtle look, try asking for black rectangles. Blue-cut is optional.")
    return hints


def _deadline(day: str, today: date) -> date:
    day = _SHORT_DAYS.get(day, day)
    if day in _DAYS:
        return today + timedelta(days=(_DAYS.index(day) - today.weekday()) % 7)
    if day in ("today", "tomorrow"):
        return today + timedelta(days=int(day == "tomorrow"))
    return date.fromisoformat(day)


def parse(text: str, today: date) -> dict:
    """Return JSON-ready hard constraints. Never fill in unseen profile data."""
    if not isinstance(text, str) or not text.strip() or len(text) > 1024:
        return {"issues": ["Provide one request of 1–1024 characters."]}
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = " ".join(normalized.translate(_SYMBOLS).split())
    issues: list[str] = []
    result: dict = {"issues": issues}
    rx: dict = {}
    goods = r"\b(?:frames?(?! (?:width|size|shape|colou?r|material)\b)|eyeglasses|glasses|spectacles|specs|sunglasses)\b"
    if (len(re.findall(r"\bpair\b", normalized)) > 1
            or re.search(goods + r".*?\band\b.*?" + goods, normalized)):
        issues.append("Please specify just one pair at a time.")
    if re.search(r"\b(?:" + _RULES["material"] + r") lens(?:es)?\b", normalized):
        issues.append("Check whether this material is for the frame or the lenses.")
    if re.search(r"\blens(?:es)? (?:colou?r|material|tint|in (?:the )?(?:" + _COLOURS +
                 r")\b|(?:in |of )?(?:acetate|plastic|metal|polycarbonate|steel|tr90)\b)", normalized):
        issues.append("Confirm lens tint or material separately. Only frame colours and materials are supported.")

    def put(key: str, value, target: dict = result) -> None:
        if key in target and target[key] != value:
            label = {"blue_cut": "blue-cut", "budget_paise": "budget", "lens_kind": "lens type",
                     "deadline": "deadline", "max_eta_days": "deadline", "delivery_from": "deadline",
                     "use_member_offer": "membership"}.get(key, key.replace("_", " "))
            issues.append(f"Clarify conflicting {label} values.")
        else:
            target[key] = value

    end = 0
    unknown = False
    for m in _TOKEN.finditer(normalized):
        if not _GAP.fullmatch(normalized[end:m.start()]):
            unknown = True
        end = m.end()
        key, word = m.lastgroup, m.group()
        if key == "filler":
            continue
        if key in ("money", "cap"):
            raw = m["amount"] or m["cap_amt"]
            amount = Decimal(raw.replace(",", "")) * (100_000 if m["k"] or m["cap_k"] else 100)
            strict = m["op"] in {"under", "below", "less than", "lower than", "<"}
            if amount <= 0 or amount > 1_000_000_000:
                issues.append("Specify a positive budget up to INR 10,000,000.")
            else:
                put("budget_paise", int(amount) - int(strict))
        elif key in ("days", "calendar"):
            try:
                deadline = (today + timedelta(days=int(m["num_days"])) if key == "days"
                            else _deadline(m["day"], today) - timedelta(days=int(m["when"] == "before")))
                if deadline < today:
                    issues.append("Specify a future or same-day deadline.")
                if ((key == "days" and m["days_op"] == "in") or
                        (key == "calendar" and m["when"] in (None, "on"))):
                    put("delivery_from", deadline.isoformat())
                put("deadline", deadline.isoformat())
                put("max_eta_days", (deadline - today).days)
            except (ValueError, OverflowError):
                issues.append("Check the delivery date.")
        elif key in ("dim", "dim_rev"):
            label = (m["dim_label"] or m["label_rev"]).split()[0]
            field = {"face": "width_mm", "wide": "width_mm", "frame": "frame_width_mm"}.get(label, label + "_mm")
            amount_mm = m["mm"] or m["mm_rev"]
            mm = float(amount_mm) if "." in amount_mm else int(amount_mm)
            if mm == 0:
                issues.append("Specify positive measurements in mm.")
            put(field, mm)
        elif key == "face":
            name = m["face_name"] or m["face_val"]
            put("face_shape", _ALIASES.get(name, name))
        elif key == "size":
            put("size", _ALIASES.get(m["fit"], m["fit"]))
        elif key == "polarized":
            put("polarized", True)
        elif key == "coating":
            put("blue_cut", not word.startswith(("no ", "without ")))
        elif key in ("single", "plano"):
            put("lens_kind", "plano" if key == "plano" else "single_vision")
        elif key in ("member", "decline"):
            put("use_member_offer", key == "member")
        elif key == "no_offers":
            put("use_offers", False)
        elif key == "eye":
            side = "right" if m["side"].split()[0] in ("right", "od", "re") else "left"
            put(side, {"sph": float(m["sph"]), "cyl": float(m["cyl"]), "axis": int(m["axis"])}, rx)
        elif key == "pd":
            put("pd_mm", float(m["pd_val"]), rx)
        elif key == "astig":
            put("astigmatism", word == "astigmatism", rx)
        else:
            if key == "brand":
                word = word.removesuffix(" online")
            put(key, _ALIASES.get(word, word))

    if rx:
        if not {"left", "right", "pd_mm"}.issubset(rx):
            issues.append("Provide OD and OS with SPH, CYL, AXIS and total PD in mm.")
        else:
            put("astigmatism", any(rx[eye]["cyl"] != 0 for eye in ("left", "right")), rx)
            put("lens_kind", "single_vision")
            result["rx"] = rx
    if result.get("use_member_offer") and result.get("use_offers") is False:
        issues.append("Confirm whether to use the member offer.")
    hints = _guidance(normalized, result)
    if hints:
        issues.extend(hints)
    elif unknown or not _GAP.fullmatch(normalized[end:]) or len(result) == 1:
        issues.append("Rephrase unsupported or unclear terms. Include a destination and eyewear preferences.")
    issues[:] = list(dict.fromkeys(issues))
    return result


_STYLE_CUE = re.compile(
    r"\b(?:(?:for )?(?:long )?(?:coding|programming)(?: hours)?|(?:for )?screen time|"
    r"(?:nothing|not) (?:too )?flashy)\b", re.I)


def style_context(text, intent, today):
    """Keep only unambiguous constraints from a style clarification.

    A different style is never inferred as consent to an add-on. Only the
    recognised soft wording may be removed, and all other fields must reparse
    identically. Never carry a raw eye prescription through this channel.
    """
    if (len(intent["issues"]) != 1 or not intent["issues"][0].startswith("What frame style")
            or len(intent) < 2 or "rx" in intent):
        return None
    clean = " ".join(_STYLE_CUE.sub(" ", text).split()).strip(" ,.?!")
    clean = re.sub(r" +,(?!\d)", ",", clean)
    return clean if clean and parse(clean, today) == dict(intent, issues=[]) else None

"""Conversational answers for guided shopping, without guessing hard constraints.

Every nonempty terms fragment must pass the original shopping parser. Flags are
explicit UI decisions, never product data, discounts or authorization to reserve.
"""
from __future__ import annotations

from datetime import date
import re
import unicodedata

from .intent import _COLOURS, _MONEY, _RULES, _SYMBOLS, _TOKEN, parse


def _result(terms="", intent=None, flags=(), error=""):
    return dict(terms=terms, intent=intent or {"issues": [error] if error else []},
                flags=list(dict.fromkeys(flags)), error=error)


_HINTS = {
    "category": "Are you looking for sunglasses or eyeglasses?",
    "budget": "What's your maximum total, including lenses and delivery? Try ₹2,000 or ‘no budget limit’.",
    "eta": "How soon do you need them? Try ‘5 days’, ‘by Friday’ or ‘no rush’.",
    "city": "Which city should I check? Try Pune, Mumbai, Delhi, Bengaluru, Hyderabad, Chennai or Kolkata.",
    "lens": "Do you want zero power or your saved prescription?",
    "style": "Which frame colour or shape do you like? Try ‘black round’ or ‘any style’.",
    "fit": "Please confirm your saved fit or give a measured face width in mm.",
    "review": "Would you like to see the matches, or change a detail first?",
    "results": "What would you like to change about these frames? You can ask for a different colour, material, price or delivery day.",
}
_GENERIC = "Would you like help choosing frames, checking your fit or comparing lenses?"
_BUDGET = "What exact upper limit should I use for the whole cart, including delivery?"
_DAYS = "What is the latest acceptable delivery day? Try ‘within 5 days’ or ‘by Friday’."
_YES = r"(?:yes|yeah|yep|yup|sure|ok(?:ay)?|correct|sounds good|that works|go ahead|haan|ha|confirm)"
_ACTIONS = {
    # A shopper asking for a sample is browsing. A fictional fit needs explicit consent.
    "demo_fit": r"(?:(?:use|try|show me|choose) (?:the |a )?)?(?:demo|(?:demo|example|sample) (?:fit|profile|measurements?))(?: 136 ?mm)?",
    "clear_polarized": (r"(?:(?:can|could) (?:we|you) )?(?:remove|clear|drop|turn off) "
                        r"(?:(?:the|my) )?polari[sz](?:ed|ation) (?:filter|requirement)"),
    "use_fit": r"(?:use|keep|confirm) (?:my |the )?(?:saved |current |existing |profile )?(?:fit|size|measurements?|face width)|(?:my |saved |current )(?:saved )?(?:fit|measurements?)",
    "use_city": r"(?:use|keep|confirm) (?:my |the )?(?:saved |current |existing |profile )?(?:city|location|delivery city)|(?:my |saved |current )(?:saved )?(?:city|location)",
    "use_lens": r"(?:(?:use|keep|confirm) )?(?:my |the )?(?:saved |current |existing |profile )(?:power|prescription|rx|lenses|lens choice)|use my (?:power|prescription|lenses|rx)",
    "confirm": r"(?:(?:yes|ok|okay)[, ]+)?(?:show|see|find|compare|suggest|recommend)(?: me)?(?: the| my)?(?: top| best| all)?(?: five| 5)? (?:options|matches|results|choices|recommendations|picks|them)|show me|let's go",
}
_DEFAULT = {"fit":"use_fit", "city":"use_city", "lens":"use_lens"}
_OPEN = {"style":"any_style", "eta":"no_eta", "budget":"no_budget"}
# Work and style cues prompt the shopper. They do not opt into coatings,
# frame colours or any paid feature.
_SOFT_CUES = (
    ("screens", r"(?:for )?(?:long |extended )?(?:coding|programming|screen time|computer work|"
                r"working (?:on (?:a |my )?)?(?:screens?|computers?|laptops?)|"
                r"(?:long )?hours? (?:at|in front of) (?:a |my )?(?:computer|screen|laptop))(?: hours?)?"),
    ("subtle", r"(?:nothing|not) (?:too )?flashy|(?:a )?subtle(?: look| style)?|understated"),
)
_UNCONSTRAINED = (
    ("no_budget", r"no (?:fixed |specific |maximum )?(?:budget|price)(?: cap| limit)?|no price ceiling|"
                  r"budget no limit|any (?:price|budget)|(?:budget|price) (?:is )?(?:open|flexible|unlimited)|"
                  r"(?:i )?(?:don't|do not) have a budget|no spending limit|unlimited budget"),
    ("no_eta", r"no rush|no hurry|no (?:specific |fixed )?(?:deadline|time limit|delivery deadline|delivery date)|"
               r"any (?:time|day|date|delivery date)|whenever|anytime|not urgent|delivery (?:is )?flexible"),
    ("any_style", r"any (?:frame )?(?:style|shape or colou?r|colou?r or shape|shape|colou?r|design|brand)"
                  r"(?: (?:works|is fine|is okay))?|no (?:style|shape|colou?r|brand) preference|no preference (?:on|for) style|"
                  r"surprise me"),
)

# Convert short spoken number phrases without treating "two pairs" as a price.
_SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_VALUES = {w: i for i,w in enumerate(_SMALL)}
_VALUES.update({w: i*10 for i,w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)})
_VALUES.update({"ek":1, "do":2, "teen":3, "char":4, "chaar":4, "paanch":5, "panch":5,
                "chhe":6, "saat":7, "aath":8, "nau":9, "das":10})
_UNIT = "(?:" + "|".join(_VALUES) + ")"
_CHUNK = rf"{_UNIT}(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?"
_NUMBER = re.compile(rf"\b(?:(?P<k>{_CHUNK}) (?:thousand|hazar|hazaar)(?: (?:and )?(?={_UNIT}))?)?"
                     rf"(?:(?P<h>{_CHUNK}) (?:hundred|sau)(?: (?:and )?(?={_UNIT}))?)?"
                     rf"(?P<n>{_CHUNK})?\b")


def _numbers(text):
    def convert(m):
        if not m[0] or m[0] in ("zero", "do"):
            return m[0]
        after = text[m.end():]
        if re.match(r"[- ](?:power|pairs?|sunglasses|frames?|glasses)\b", after):
            return m[0]
        if re.match(r" (?:calendar )?(?:days?|din)\b", after) and " and " in m[0]:
            # "two thousand and five days" gives two separate answers.
            before, days = m[0].rsplit(" and ", 1)
            return _numbers(before) + " and " + _numbers(days)
        total = 0
        for chunk, scale in zip(m.groups(), (1000,100,1)):
            if not chunk:
                continue
            parts = re.split("[ -]", chunk)
            n = _VALUES[parts[0]]
            if not n or (len(parts) > 1 and (n < 20 or n % 10)):
                return m[0]
            if len(parts) > 1:
                n += _VALUES[parts[1]]
            if scale == 100 and total and n >= 10:
                return m[0]
            total += n * scale
        return str(total)
    return _NUMBER.sub(convert, text)


def _replacement(text):
    """Handle a named swap only when both sides unambiguously edit the same field.

    A phrase like 'blue instead of black' names two colours. Treating them as
    two simultaneous constraints is wrong, but blindly dropping everything
    after 'instead of' could lose a budget, a lens requirement or a different
    field. Match complete field values and let the strict parser check the rest.
    """
    if not any(word in text for word in ("instead of", "rather than", "swap ", "switch ", "change ", "replace ")):
        return text
    for key in ("colour", "shape", "material", "rim", "brand", "city"):
        value = rf"(?:{_RULES[key]})"
        # Keep the surrounding request, e.g. 'blue instead of black under 1200'.
        left = rf"(?<![\w-])({value})(?: ones?| frames?)?"
        right = rf"({value})(?![\w-]| (?:cut|light|ray|face|lenses?)\b)"
        for join, index in ((left + r" (?:instead of|rather than) " + right, 1),
                            (r"^(?:instead of|rather than) " + left + r",? (?:try |use )?" + right, 2),
                            (r"\b(?:change|switch) (?:from )?" + left + r" to " + right, 2),
                            (r"\b(?:swap|replace) " + left + r" (?:for|with) " + right, 2)):
            match = re.search(join, text)
            if match:
                return text[:match.start()] + match[index] + text[match.end():]
    return text


def _phrasing(text):
    """Map only explicit aliases and low-risk conversational introductions."""
    rules = (
        (r"^(?:hey|hi|hello|hii+|yo|namaste)(?: there| ai| lenskart)?\b[, !.]*", ""),
        (r"\b(?:pls|plz|kindly|thanks|thank you|please|mujhe|muje|chahiye|chahie|dikhao|dikha do|batao)\b[ ,]*", ""),
        (r"^(?:yeah|yes|yep|ok|okay)[ ,]+", ""),
        (r"^(?:actually|on second thought|i changed my mind|you know what)[ ,]+", ""),
        (r"^no, (?=(?:make (?:it|that|them)|try|change|switch|i want) )", ""),
        (r"[, ]+instead[, ]*$", ""),
        (r"^(?:(?:can|could|would) (?:you|we|i) |let's )?(?:just )?(?:try|go with|switch to|change to|make (?:it|that|them)|let me try|go for) ", ""),
        (r"^(?:can|could) we (?:do|have) ", ""),
        (r"^(?:something |anything )?(?:cheaper|more affordable) than ", "under "),
        (r"^(?:something |anything )?(?:cheaper|more affordable)[, ]+(?=under |below |up to |within |at most |less than )", ""),
        (r"^(?:can you |could you )?(?:bring|take) (?:the price|it|that) down to ", "up to "),
        (r"^(?:can you |could you )?(?:change|switch|set) (?:my |the )?(?:frame )?material to ", ""),
        (r"^(?:(?:could|can) (?:you|we) )?(?:filter (?:by|for|to)|show (?:me )?only|only show(?: me)?|use|add|apply) (?=(?:the )?polari[sz]ed\b)", ""),
        (r"\bpolari[sz]ed (?:ones?|options?|filter)\b", "polarized"),
        (r"\b(?:only|just) polari[sz]ed\b|\bpolari[sz]ed only\b", "polarized"),
        (r"^(?:(?:can|could|would|may) (?:you|i|we) |i(?:'d like| want| need) to )?(?:change|update|set|reduce|increase|raise|lower) (?:my |the )?budget to ", "budget "),
        (r"^(?:(?:can|could|would|may) (?:you|i|we) |i(?:'d like| want| need) to )?(?:change|update|set|move) (?:my |the )?(?:city|time|delivery|deadline|colour|color|shape|style) to ", ""),
        (r"^(?:(?:can|could) you )?make (?:my |the )?budget |^(?:my |the )?budget is now ", "budget "),
        (r"^(?:my )?budget (?:is|of) (.*) now$",r"budget \1"),
        (r"^(?:do you have|have you got|can i try|i(?:'d like| want| need) to buy) (?:some )?", "show "),
        (rf"^(?:show (?:me )?|i want )?only ({_COLOURS}|{_RULES['shape']}) (?:ones?|options?)$", r"\1"),
        (r"\b(?:show|find|suggest) (?:me )?(?:some )?different (?=(?:sunglasses|glasses|frames|eyeglasses)\b)", "show "),
        (r"\b(?:sun[ -]?(?:glass(?:es)?|glases|glasess|glasse)|shades|sunnies)\b", "sunglasses"),
        (r"\b(?:i m|im) (?:looking|searching) for\b", "looking for"),
        (r"\b(?:i'm|i am) searching for\b", "looking for"),
        (r"\b(?:may|could|can) i (?:see|browse|try)(?: your| the)?\b", "show"),
        (r"\b(?:what|which) (sunglasses|eyeglasses|glasses|frames|specs) (?:do you have|are available)\b",r"\1"),
        (r"\b(?:different |good |nice |best )?(?:options|choices|suggestions|recommendations) (?:for|of|in) (?=(?:sunglasses|eyeglasses|glasses|frames|specs)\b)",""),
        (r"\b(?:nice|new|good|stylish|cool|different|trendy) (?=pair of\b)",""),
        (r"\b(?:sunglasses|eyeglasses|glasses|frames|specs) (?:options|choices|to wear)\b",lambda m:m[0].split()[0]),
        (r"\bcolou?red (?=(?:sunglasses|eyeglasses|glasses|frames|specs)\b)", ""),
        (r"\b(?:i'd like|i would like|i want|i plan) to spend(?: up to)?\b", "up to"),
        (r"\b(under|below|less than|up to|at most) (?:my |the )?budget of\b",r"\1"),
        (r"\bis (?:the |my )?(?:total )?budget\b","budget"),
        (r"\b(?:non[ -]?powered|zero[ -]?power|0[ -]?power|no power|without power) glasses\b","zero power eyeglasses"),
        (r"\b(?:eye[ -]glasses|eyeglass|chashma|chasma|power glasses|prescription glasses)\b",
         lambda m: "prescription eyeglasses" if m[0] in ("power glasses","prescription glasses") else "eyeglasses"),
        (r"\b(?:suggest|recommend|find|show|compare|list|give|i want to see)(?: me)? (?:the )?(?:(?:at least|top|best) )?(?:five|5) (?:different )?(?:(?:types?|options?) (?:for|of) )?(?!(?:days?|weeks?|hours?|rupees)\b)(?=[a-z])","show me "),
        (r"\b(?:five|5) (?:different )?(?:options?|types?) (?:for|of) "," "),
        (r"^(?:i (?:want|need|would like)|i'd like) (?:at least )?(?:5|five) (?:different )?"
         r"(?=(?:sunglasses|eyeglasses|glasses|frames)\b)", "show me "),
        (r"\b(?:good|nice|stylish|cool|best|fashionable|trendy|new) (?=(?:sunglasses|eyeglasses|glasses|frames|spectacles|specs)\b)"," "),
        (r"\bi just (?:want|need|wanted)\b", "i want"),
        (r"\b(?:one|1) pair of\b","a pair of"),
        (r"\b(?:the |my )?budget (?:should be|will be|would be|can be)\b","budget"),
        (r"\b(?:(?:delivery )?time|deadline|eta) (?:should be|will be|is)\b"," "),
        (r"\b(?:suggest|give|pick|recommend|show|find|choose|help me (?:choose|pick(?: out)?|find|buy|select)) (?:me )?(?:some )?(?:nice |good |best |the best |different )?", "show "),
        (r"\b(?:i(?:'m| am) (?:after|looking (?:to buy|for))|i(?:'d| would) (?:like|love)(?: to (?:get|buy|see|try|purchase|browse))?|"
         r"i (?:wanna|want|need|wish)(?: to (?:get|buy|see|order|try|purchase|browse))?|can i (?:get|see|have)|i'm interested in|"
         r"i am interested in|i want (?:it|them)|how about|what about|could i get|i prefer|i like|i'll take)\b"," "),
        (rf"\bsomething (?=(?:for|below|under|up to|at most) (?:rs\.?|inr|₹|\d|{_UNIT}\b))",""),
        (r"\b(?:i (?:live|stay|am based) in|i(?:'m| am) (?:from|in)|(?:my )?(?:city|location) is|send (?:them|it) to|"
         r"deliver (?:it|them) to|delivery (?:city|location) (?:is )?)\b"," in "),
        (r"\b(?:i (?:can|could) spend|i can pay|my limit is|my maximum is|i can go (?:up )?to|my price limit is)(?: up to)?\b","up to"),
        (r"\b(?:i (?:can )?wait(?: for)?|i need (?:them|it)|i want (?:it|them)|i want|delivery (?:should be|is)|"
         r"i'd like (?:them|it)|(?:it|them) (?:should |must )?(?:be )?(?:delivered|arrive)|"
         r"make it|change (?:the |my )?(?:budget|deadline|city|style|colour|color|delivery|it) to|"
         r"(?:i )?(?:want|need) (?:it|them) delivered|deliver (?:it|them)|(?:it|them) delivered)\b"," "),
        (r"\b(?:it|them) (?:by|before|within|in|to)\b",lambda m:m[0].split()[-1]),
        (r"\b(?:without power|non[ -]powered|no number|power free|bina power|plain lenses|0[ -]?power)\b","zero power"),
        (r"\b(?:my )?(?:preferred )?(?:frame (?:colou?r|shape)|colou?r|shape|style) (?:is|should be)\b"," "),
        (r"\b(?:i (?:do not|don't|dont) (?:need|want|have)|i have no) (?:a )?(?:prescription|power)\b","zero power"),
        (r"\b(?:delivery by|deliver by|arrive by)\b","by"),
        (r"\b(?:it|them) (?=today|tomorrow|in |within |by |before )", " "),
        (r"\bthis (?=(?:mon|tues|wednes|thurs|fri|satur|sun)day\b)", " "),
        (r"\b(?:mein|me) (?=(?:[0-9]|ek|do|teen|chaar|paanch|saat) (?:din|days?)\b)", " "),
        (r"\b(?:in|within) (?:a|one) week\b","within 7 days"),
        (r"\b(?:one|a) week\b","7 days"),
        (r"\b(?:by (?:the )?)?day after tomorrow\b","within 2 days"),
        (r"\b(?:rupee|rupaye|rupay)\b", "rupees"),
        (r"\b(?:blr|banglore)\b","bengaluru"),
        (r"\b(?:tmrw|tmr|tomorow)\b","tomorrow"),
        (rf"\b({_COLOURS}|{_RULES['shape']}|{_RULES['material']}) ones?\b", r"\1"),
        (r"\b(?:is fine|would be fine|works for me|is good|is okay|is ok|will do|works|will work|sounds good|that's fine|would work|should work)\b", " "),
    )
    for pattern, replacement in rules:
        text = re.sub(pattern, replacement, text)
    return _replacement(" ".join(text.split()).strip(" ,?!"))


def _numbers_and_limits(text, slot):
    text = _numbers(text)
    text = re.sub(r"\b(?:no later than|in the next|within the next|in a maximum of|in less than)\s+(?=\d+ days?\b)",
                  lambda m: "under " if m[0].startswith("in less") else "within ", text)
    text = re.sub(r"\b(?:less than|under|below) ([1-9]\d{0,3}) *days?\b",
                  lambda m: f"{int(m[1])-1} days", text)
    text = re.sub(r"\b(\d{1,2}) (?:thousand|hazar|hazaar)\b",r"\g<1>000",text)
    text = re.sub(r"\bdo (?:din|days?)\b", "2 days", text)
    text = re.sub(r"\b(\d+)\s*din(?: (?:mein|me|ke andar))?\b",r"\1 days",text)
    text = re.sub(r"\b(?:in|within|by|up to|upto|max|maximum|at most|no more than|not more than) (?=\d+ *(?:calendar )?days?\b)","",text)
    text = re.sub(r"\b(\d+) *(?:calendar )?days?(?: (?:max|maximum|at most|or less|only|deadline|delivery))?\b",r"within \1 days",text)
    text = re.sub(r"\b(?:in |on |within )?exactly within (\d+) days\b",r"in \1 days",text)
    text = re.sub(r"\bwithin within\b", "within", text)
    text = re.sub(rf"\b({_MONEY}k?) (?:ke andar|tak)\b",r"up to \1",text)
    if slot == "lens" and re.fullmatch(r"(?:(?:my )?power (?:is )?)?0(?:\.0+)?",text):
        return "zero power"
    if slot == "fit":
        match = re.fullmatch(r"(?:my face (?:is )?|width (?:is )?|i am |i\'m )?(\d{3}(?:\.\d{1,2})?)(?: *mm)?(?: wide)?", text)
        if match:
            return "face width " + match[1] + " mm"
        if re.fullmatch(r"(?:i have )?(?:an? )?(?:round|square|oval|rectangle|oblong|heart|diamond)", text):
            return text + " face"
    if slot == "eta":
        short = re.fullmatch(r"(?:(?:within|in|by|up to|at most|max|maximum) )?(\d{1,2})",text)
        if short:
            return f"within {short[1]} days"
    if slot == "eta" and re.fullmatch(r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?|tomorrow|today|\d{4}-\d{2}-\d{2}",text):
        return "by " + text

    # Keep dates, written budgets and optical measurements untouched. Bare
    # amounts become inclusive caps only with an unambiguous money cue.
    covered = [(m.start(),m.end()) for m in _TOKEN.finditer(text)]
    amount = re.compile(rf"(?<![\w.+-])(?P<currency>₹ *|(?:rs\.?|inr) *)?(?P<n>{_MONEY})(?![.,]\d)"
                        r"(?P<unit> *k)?(?P<suffix> *(?:rupees|rs\.?|inr|/-))?(?![\w.-])")
    def convert(m):
        if any(m.start() < hi and m.end() > lo for lo, hi in covered):
            return m[0]
        if m.start() >= 2 and text[m.start()-1] == "," and text[m.start()-2].isdigit():
            return m[0]
        if (m.group("currency") or m.group("unit") or m.group("suffix")
                or slot == "budget" or len(m["n"].split(".")[0].replace(",","")) >= 3):
            return "up to " + m[0]
        return m[0]
    return amount.sub(convert, text)


def interpret(text: str, slot: str | None, today: date) -> dict:
    """Recognise one reply, including answers supplied ahead of the current question."""
    if not isinstance(text,str) or not text.strip() or len(text)>1024:
        return _result(error="Send a short answer of up to 1,024 characters.")
    text = " ".join(unicodedata.normalize("NFKC",text).lower().translate(_SYMBOLS).split()).strip(" ,!?")
    text = re.sub(r"\.$", "", text)
    quick = re.sub(r"^(?:please |yes,? |okay,? )|(?:,? please)$", "", text).strip()
    if slot in _DEFAULT and re.fullmatch(r"(?:use |keep )?(?:my |the )?(?:same|saved|current|existing)(?: profile| one)?|use my profile",quick):
        return _result(flags=(_DEFAULT[slot],))
    if re.fullmatch(_YES,text):
        if slot in (*_DEFAULT, "review", "results"):
            return _result(flags=(_DEFAULT.get(slot,"confirm"),))
        return _result(error=_HINTS.get(slot,_GENERIC))
    if re.fullmatch(r"(?:you|u) (?:decide|choose|suggest|pick)(?: for me)?",quick):
        return _result(flags=("any_style",))
    if slot in _OPEN and re.fullmatch(r"skip|anything(?: is fine| will do| works)?|no (?:particular )?preference|"
                                      r"i don't mind|whatever|any|no limit|none|doesn't matter|no specific preference",quick):
        return _result(flags=(_OPEN[slot],))
    for flag, pattern in _ACTIONS.items():
        if re.fullmatch(pattern,quick):
            return _result(flags=(flag,))
    if re.search(r"\b\d+(?:\.\d+)?k? (?:to|or) \d",text):
        return _result(error="Please give one maximum price or one delivery deadline.")
    if re.search(r"\b(?:next week|next (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
                 r"asap|as soon as possible|in a few days|soon|(?<!not )urgent(?:ly)?)\b",text):
        return _result(error=_DAYS)
    if re.search(r"\b(?:around|approximately|roughly|about|approx|near)\s+(?:₹|rs\.?|inr|\d|"+_UNIT+r"\b)", text):
        return _result(error=_BUDGET)
    flags = []
    # An explicit saved-fit clause can accompany a complete shopping request.
    # Keep numbers attached to dimensions distinct from INR values.
    text,n = re.subn(r"(?:^|[ ,]+)(?:and )?(?:use|using|with) (?:my |the )?(?:saved |current |existing )?"
                     r"(?:fit|measurements)\b(?!\s*(?:of|is|\d))", " ", text)
    if n:
        flags.append("use_fit")
    text = re.sub(r"(?<!frame width )(?<!face width )(?<!bridge )(?<!temple )(?<!lens width )"
                  r"\b(1\d{2}(?:\.\d+)?)\s*mm (oval|round|square|heart|diamond|oblong)(?: face)?(?=,|$)",
                  r"face width \1 mm \2 face", text.strip())
    for flag,pattern in (*_SOFT_CUES, *_UNCONSTRAINED):
        if flag == "any_style" and slot == "results" and re.search(r"\bany (?:colou?r|shape|brand)\b",text):
            return _result(error="Which style should I keep? Say ‘any style’ to clear all style filters.")
        text,count = re.subn(r"\b(?:"+pattern+r")\b"," ",text)
        if count:
            flags.append(flag)
    if "screens" in flags:
        text = re.sub(r"^(?:i (?:need|want)|i'm looking for|find me|show me) something\b", "", text)
    if "screens" in flags and slot in (None, "category") and not re.search(
            r"\b(?:sunglass(?:es)?|sun glasses|shades|sunnies|eyeglasses|glasses|frames?|specs|spectacles)\b", text):
        text = "eyeglasses " + text
    if flags and re.fullmatch(r"(?:\s|[,.;]|and\b|please\b|with\b|i\b|have\b|my\b)*",text):
        return _result(flags=flags)
    text = _phrasing(text)
    if flags and not text:
        return _result(flags=flags)
    # "Only" modifies a confirmed style. Never erase it in an unknown
    # instruction like "only lenses" or a frame-only price request.
    pref = re.fullmatch(rf"(?:just |only )?({_COLOURS}|{_RULES['shape']}|{_RULES['material']})(?: only)?",text)
    if pref:
        text = pref[1]
    if slot in (None,"category") and not re.search(r"\b(?:sunglasses|eyeglasses|eyeframes?)\b",text):
        text = re.sub(r"\b(?:glasses|specs|spectacles|frames?(?! (?:width|size|shape|material|colou?r|only|budget)))\b",
                      "eyeglasses", text)
    if re.search(r"(?<![.₹])\b(?:[2-9]|[1-9]\d|two|three|four|five|six) (?:different )?(?:sunglasses|specs|eyeglasses|glasses|frames|pairs?)\b",text):
        return _result(error="I can compare five options for one pair. Do you want to see recommendations for one pair?")
    terms = _numbers_and_limits(text,slot)
    if " instead of " in terms:
        # "Under 1200 instead of 2000" and "by Monday instead of Friday".
        # Drop a superseded limit only if the entire right-hand side is
        # precisely that limit, with no other conditions or unsupported words.
        revised, prior = terms.split(" instead of ", 1)
        new, old = parse(revised, today), parse(prior, today)
        if not new["issues"] and not old["issues"] and (
            ("budget_paise" in new and set(old)=={"issues","budget_paise"}) or
            ("deadline" in new and "deadline" in old and
             set(old) <= {"issues","deadline","max_eta_days","delivery_from"})
        ):
            terms = revised
    intent = parse(terms,today)
    if intent["issues"]:
        message = intent["issues"][0]
        if message.startswith(("Rephrase unsupported","Provide one request")):
            message = _HINTS.get(slot,_GENERIC)
        return _result(error=message)
    if (("no_budget" in flags and "budget_paise" in intent)
            or ("no_eta" in flags and "deadline" in intent)):
        return _result(error="I heard two different limits. Please give one budget and one deadline.")
    return _result(terms=terms,intent=intent,flags=flags)

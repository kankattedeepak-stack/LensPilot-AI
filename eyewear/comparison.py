"""Read-only answers about a previously verified, displayed shortlist.

No SKU, price, comparison or attribute is furnished by a language model.
An index is only a reference for the caller to recheck before quoting.
"""
from datetime import date
import re
import unicodedata

from .response import inr


_NUMBERS = {
    word: i for i, group in enumerate((
        "one first 1st", "two second 2nd", "three third 3rd", "four fourth 4th",
        "five fifth 5th", "six sixth 6th", "seven seventh 7th", "eight eighth 8th",
        "nine ninth 9th", "ten tenth 10th"), 1) for word in group.split()
}
_REF = (r"(?:the )?(?:(?:option|frame|pair|pick|choice) )?(?:number |no\.? |# ?)?"
        r"(?:[0-9]{1,2}|" + "|".join(_NUMBERS) + r")(?: one| frame| option| pair| pick)?")
_THIS = r"(?:it|this|that|this one|that one|this pair|that pair|these|them)"
_TARGET = rf"(?:{_REF}|{_THIS})"
_SELECT = re.compile(
    r"(?:(?:show(?: me)?|let me see|select|choose|open|pick|i (?:want|like|prefer|choose)"
    r"|i'd like|i'll (?:go with|take)|go with|check|view|add) )?"
    rf"({_REF})(?: to (?:my |the )?(?:cart|bag))?")
_PAIR = rf"({_REF}) *(?:vs\.?|versus|and|or|with|to|&) *({_REF})"
_COMPARE = re.compile(
    rf"(?:(?:compare|difference between|what(?:'s| is) the difference between|"
    rf"which(?: one)? is better[,]?) )?{_PAIR}"
    rf"(?:,? which(?: one)? is better| for me| side by side)?")
_WHY = re.compile(
    rf"(?:why(?: did you (?:pick|choose|recommend|suggest|rank)| do you recommend| is)?|"
    rf"explain|tell me (?:more )?about|details (?:for|of)|what about|how about) "
    rf"({_TARGET})(?: first| (?:the )?best(?: choice| option| match)?| your (?:top )?pick| for me)?")
_FIT = re.compile(
    rf"(?:will|does|would|can|do|could) ({_TARGET}) "
    r"(?:fit|suit|work for|look good on|match)(?: my face(?: shape| width)?| me| my size)?")
_SIZE = re.compile(rf"is ({_TARGET}) (?:a good fit|the right size|too (?:big|small|wide|narrow))(?: for (?:me|my face))?")
_PRICE = re.compile(rf"(?:show (?:me )?|what(?:'s| is) the )?(?:price breakdown|breakdown|price|total|cost|"
                    rf"how much(?: is| does)?)(?: (?:for |of )?({_TARGET}))?(?: cost)?")
_MATERIAL_OF = re.compile(rf"(?:what(?:'s| is) (?:the )?)?(?:frame )?material (?:of|for) ({_TARGET})")
_DELIVERY = re.compile(rf"(?:when (?:will|does|would) ({_TARGET}) (?:arrive|get here|be delivered)|(?:delivery date|eta) (?:for|of) ({_TARGET}))")
_MATERIAL = re.compile(rf"(?:what(?:'s| is| are)|what material (?:is|are)) ({_TARGET}) made (?:of|from)")
_SCORE_REF = re.compile(rf"(?:explain|break down|why|what is|what's)(?: the)? (?:match )?(?:score|percentage)(?: for| of)? ({_TARGET})")
_SCORE_SUFFIX = re.compile(rf"(?:explain|why|break down) ({_TARGET})(?:'s)? (?:match )?(?:score|percentage)")
_BEST = re.compile(
    r"(?:which(?: one| frame| pair| option)?(?: is|'s| has)? (?:the )?|what(?:'s| is) (?:the |your )?)?"
    r"(best(?: match| pick| one| overall| option)?|better|top pick|cheapest|cheaper|least expensive|"
    r"lowest price|most affordable|fastest(?: delivery)?|quickest|arrives (?:first|earliest|soonest)|"
    r"can i get (?:first|soonest)|will (?:arrive|get here) (?:first|soonest|fastest)|"
    r"fits best|fits me best|will fit me best|closest fit|best fit)(?: for me)?")
_SCORE = re.compile(
    r"(?:what (?:does|do) (?:the |a |this |that )?(?:[0-9]{1,3} ?%|match score|score|percentage|percentages|%) mean"
    r"|how (?:is|are) (?:the )?(?:match |these )?(?:scores?|percentages?) calculated"
    r"|how (?:did|do) you (?:rank|score|calculate) (?:these|them|the scores|the percentages)"
    r"|explain (?:the )?(?:match |these )?(?:scores?|percentages?|ranking)|why (?:this|that) score"
    r"|why [0-9]{1,3} ?%|how did you get [0-9]{1,3} ?%|score breakdown)")
_LIGHT = (r"which(?: one| frame| pair| option)?(?: here)? (?:is (?:the )?(?:lighter|lightest|more lightweight)"
          r"|weighs (?:less|the least|least))")
_WEIGHT = re.compile(
    rf"(?:{_LIGHT}|(?:anything|something|any|show me something|do you have (?:something|anything|any))"
    r" (?:a (?:little|bit) )?(?:lighter|lightweight)(?: options?| frames?)?|"
    r"(?:show me |i want |i need )?(?:a )?(?:lighter|lightweight|light weight) (?:frames?|glasses|options?)|"
    r"compare (?:the |their )?weights?|how (?:heavy|light) are (?:they|these)|"
    r"what(?:'s| is) (?:the |their )?weight|frame weights?|weights?)")
_WEIGHT_REF = re.compile(
    rf"(?:how much (?:does|do) ({_TARGET}) weigh|(?:is|are) ({_TARGET}) (?:heavy|light|lightweight)|"
    rf"(?:how (?:heavy|light) (?:is|are)|what(?:'s| is) the weight of|weight of) ({_TARGET}))")
_WEIGHT_PAIR = re.compile(rf"(?:{_LIGHT},? {_PAIR}|{_PAIR},? {_LIGHT})")


def _index(ref, current):
    if not ref or re.fullmatch(_THIS, ref):
        return current
    token = re.search(r"(?<!\w)(?:[0-9]{1,2}(?:st|nd|rd|th)?|" + "|".join(_NUMBERS) + r")\b", ref)[0]
    return (int(token) if token.isdigit() else _NUMBERS[token]) - 1


def _money(paise):
    return inr(paise).removesuffix(".00")


def _day(cart):
    d = date.fromisoformat(cart["delivery_date"])
    return f"{d.day} {d:%b}"


def _name(cart):
    return f"{cart['colour']} {cart['shape']} frame from {cart['brand'].title()}"


def _numbers(indices):
    nums = [f"#{i+1}" for i in indices]
    return nums[0] if len(nums)==1 else ", ".join(nums[:-1]) + " and " + nums[-1]


def _label(index, match, distinction=""):
    c = match["cart"]
    suffix = f", with {distinction} on this list" if distinction else ""
    return (f"#{index+1} is the {_name(c)} ({match['score']}% match){suffix}. "
            f"It’s {c['fit']['width_mm']:g} mm wide, costs {_money(c['pricing']['total_paise'])} "
            f"in total and is due by {_day(c)}.")


def _fit_sentence(cart):
    fit = cart["fit"]
    measured, width = fit.get("measured_width_mm"), fit["width_mm"]
    if not fit["difference_mm"]:
        detail = f"Its {width:g} mm width matches your measurement exactly."
    elif measured is not None:
        direction = "wider" if width > measured else "narrower"
        detail = f"At {width:g} mm, it’s {fit['difference_mm']:g} mm {direction} than your {measured:g} mm measurement."
    else:
        detail = f"Its {width:g} mm width is {fit['difference_mm']:g} mm from your measurement."
    return detail


def _reason(index, matches):
    m = matches[index]
    c = m["cart"]
    lead = f"#{index+1} is the {_name(c)} ({m['score']}% match)."
    explanation = ""
    if len(matches)>1 and m["score"]==matches[0]["score"]:
        tied = [i for i, other in enumerate(matches) if i!=index and other["score"]==m["score"]]
        if tied:
            explanation = " It shares the top score with " + _numbers(tied) + "."
        elif index==0:
            gain = _advantage(c,matches[1]["cart"])
            if gain:
                explanation = f" It edges out #2 because it {gain}."
    return (f"{lead} {_fit_sentence(c)} The total is {_money(c['pricing']['total_paise'])}, "
            f"with delivery by {_day(c)}.{explanation}")


def _breakdown(index, match):
    p = match["points"]
    return (f"{_label(index, match)} Width match scores {p['fit']}/50, "
            f"price {p['price']}/30 and delivery {p['delivery']}/20.")


def _answer(message, choices=None):
    result = {"status":"answer", "message":message}
    if choices:
        result["choices"] = choices
    return result


def _advantage(left, right):
    gains = []
    if left["fit"]["difference_mm"] < right["fit"]["difference_mm"]:
        gains.append("comes closer to your measured width")
    saving = right["pricing"]["total_paise"] - left["pricing"]["total_paise"]
    if saving > 0:
        gains.append(f"costs {_money(saving)} less")
    if left["delivery_date"] < right["delivery_date"]:
        gains.append("arrives sooner")
    return " and ".join(gains[:2])


def _compare(i, j, matches):
    if i == j:
        return _answer("Choose two different frame numbers to compare.")
    first, second = matches[i], matches[j]
    if first["score"] == second["score"]:
        verdict = "They have the same match score."
    else:
        a, b = (i, j) if first["score"] > second["score"] else (j, i)
        gain = _advantage(matches[a]["cart"],matches[b]["cart"]) or "has the higher match score"
        verdict = f"I’d pick #{a+1} because it {gain}."
    c, d = first["cart"], second["cart"]
    same_price = c["pricing"]["total_paise"] == d["pricing"]["total_paise"]
    same_day = c["delivery_date"] == d["delivery_date"]
    shared = []
    if same_price:
        shared.append(f"cost {_money(c['pricing']['total_paise'])} in total")
    if same_day:
        shared.append(f"are due by {_day(c)}")
    if shared:
        verdict += " Both " + " and ".join(shared) + "."
    def row(k):
        item = matches[k]
        cart = item["cart"]
        details = [f"{cart['fit']['width_mm']:g} mm",f"{item['score']}% match"]
        if not same_price:
            details.append(_money(cart["pricing"]["total_paise"])+" total")
        if not same_day:
            details.append("by "+_day(cart))
        return f"#{k+1} is the {_name(cart)} (" + ", ".join(details) + ")."
    return {**_answer(f"{verdict} {row(i)} {row(j)}"), "pair": (i,j)}


def _weight(matches, refs):
    # The ODIN data has material, but no measured frame mass. A difference
    # in width, price, rim or material alone cannot establish relative weight.
    note = "The catalog doesn’t list frame weights, so I can’t tell which is lighter."
    ids = refs or list(range(min(2, len(matches))))
    names = [(i, matches[i]["cart"].get("material")) for i in ids]
    if len(names)==1:
        i, material = names[0]
        note = f"I don’t have a measured weight for #{i+1}."
        if material:
            note += f" The frame is made of {material}."
    elif all(material for _,material in names):
        (i,a),(j,b) = names
        note += (f" Both #{i+1} and #{j+1} are made of {a}." if a==b else
                 f" #{i+1} is made of {a} and #{j+1} of {b}.")
    options = [f"Compare {ids[0]+1} and {ids[1]+1}"] if len(ids)>1 and ids[0]!=ids[1] else []
    return _answer(note+" Did you mean a lighter colour?", options+["Lighter colour","Change style"])


def _ranked(text, matches, current):
    if text in ("which would you pick", "what do you recommend", "which one do you recommend",
                "which one would you pick", "which one would you recommend", "what's your favorite",
                "which should i buy", "which one should i buy", "which one", "which one would you choose",
                "which one should i go for", "which one should i pick", "what would you choose",
                "which one do you suggest", "what would you recommend", "recommend one"):
        return _answer(_reason(0, matches))
    if text in ("which one suits me", "which one suits me best", "which suits my face",
                "which one suits my face", "which is best for my face", "which one will suit me"):
        text = "closest fit"
    if text in ("why", "why this one", "why that one", "why did you choose it", "why did you pick it"):
        return _answer(_reason(current, matches))
    if _SCORE.fullmatch(text):
        number = re.search(r"[0-9]+", text)
        i = next((i for i, m in enumerate(matches) if m["score"] == int(number[0])), None) if number else current
        example = "No frame on this list has that score." if i is None else _breakdown(i, matches[i])
        return _answer("The percentage is a shopping match score. A closer frame width earns up to 50 points, "
                       "lower total price up to 30 and delivery timing up to 20. "
                       "It cannot guarantee physical fit. " + example)
    if _WEIGHT.fullmatch(text):
        return _weight(matches, [])
    if re.fullmatch(r"(?:compare|show me the difference between) (?:the |these )?(?:first|top) (?:two|2)(?: frames| pairs| picks| options)?",text):
        if len(matches)>=2:
            return _compare(0,1,matches)
        text = "compare"
    if text in ("compare", "compare all", "compare them", "compare all of them", "compare these",
                "what's the difference", "what is the difference between them", "how do they compare",
                "what's the difference between them", "compare the two", "compare both"):
        if len(matches) == 1:
            return _answer("I only have one verified option on this list. " + _label(0,matches[0]) +
                           " Would you like to try another style?")
        if len(matches) == 2:
            return _compare(0,1,matches)
        return _answer(" ".join(_label(i, item) for i, item in enumerate(matches)))
    best = _BEST.fullmatch(text)
    if not best:
        return None
    mode = best[1]
    if mode in ("cheapest", "cheaper", "least expensive", "lowest price", "most affordable"):
        label, values = "the lowest total", [m["cart"]["pricing"]["total_paise"] for m in matches]
    elif mode in ("fits best", "fits me best", "will fit me best", "closest fit", "best fit"):
        label, values = "the closest width match", [m["cart"]["fit"]["difference_mm"] for m in matches]
    elif mode.startswith(("fastest", "quickest", "arrives", "can i get", "will")):
        label, values = "the earliest delivery", [m["cart"]["delivery_date"] for m in matches]
    else:
        return _answer(_reason(0, matches))
    minimum = min(values)
    winners = [i for i, value in enumerate(values) if value == minimum]
    first = winners[0]
    if len(winners)>1:
        return _answer(f"{_numbers(winners)} are tied for {label}. " + _label(first,matches[first]))
    if len(matches)==1:
        return _answer("There’s one verified option on this list. " + _label(first,matches[first]))
    return _answer(_label(first, matches[first], label))


def resolve_choice(text: str, matches: list[dict], selected: int | None = None) -> dict | None:
    """Only consume a complete question. Leave refinements and compound actions to the router."""
    if not matches or not isinstance(text, str) or not 0 < len(text) <= 256:
        return None
    current = selected if type(selected) is int and 0 <= selected < len(matches) else 0
    key = " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split()).strip().rstrip(" .!?")
    key = re.sub(r"^(?:please,? )?(?:(?:can|could|would) you )?(?:please,? )?", "", key).removesuffix(" please").rstrip(",")
    ranked = _ranked(key, matches, current)
    if ranked:
        return ranked
    for kind, pattern in (("compare", _COMPARE), ("why", _WHY), ("fit", _FIT), ("fit", _SIZE),
                          ("score",_SCORE_REF), ("score",_SCORE_SUFFIX), ("price", _PRICE),
                          ("material", _MATERIAL), ("material", _MATERIAL_OF), ("delivery", _DELIVERY),
                          ("weight", _WEIGHT_PAIR), ("weight", _WEIGHT_REF),
                          ("select", _SELECT)):
        result = pattern.fullmatch(key)
        if not result:
            continue
        targets = [ref for ref in result.groups() if ref]
        refs = [_index(ref,current) for ref in targets] or [current]
        if any(i < 0 or i >= len(matches) for i in refs):
            options = " or ".join(f"#{i+1}" for i in range(len(matches)))
            if len(matches)==1:
                return _answer("Only #1 is on this list. Choose #1 for details or try a different style.")
            return _answer(f"That number isn’t on the current list. Choose {options}.")
        i, m = refs[0], matches[refs[0]]
        c = m["cart"]
        if kind == "select":
            return {"status": "select", "index": i}
        if kind == "price":
            p = c["pricing"]
            return _answer(f"#{i+1} costs {_money(p['total_paise'])} in total. "
                           f"Frame {_money(p['frame_paise'])}, lenses {_money(p['lens_paise'])}, "
                           f"blue-cut {_money(p['blue_cut_paise'])}, delivery {_money(p['delivery_paise'])}, "
                           f"minus {_money(p['discount_paise'])} in discounts.")
        if kind == "why":
            return _answer(_reason(i, matches))
        if kind == "fit":
            shape = c["fit"].get("face_shape")
            criterion = f" for your {shape} face" if shape else ""
            return _answer(f"#{i+1} passed the fit checks{criterion}. {_fit_sentence(c)} "
                           "A try-on is still the best way to check comfort.")
        if kind == "score":
            return _answer(_breakdown(i, m))
        if kind == "delivery":
            city = " in "+c["city"].title() if c.get("city") else ""
            return _answer(f"#{i+1} is due{city} by {_day(c)}. I’ll check the date again before reserving it.")
        if kind == "material":
            material = c.get("material")
            return _answer(f"#{i+1} is made of {material}." if material else
                           f"The catalog doesn’t list the material for #{i+1}.")
        if kind == "weight":
            return _weight(matches, refs)
        return _compare(i, refs[1], matches)
    return None


def interpret_choice(text: str, matches: list[dict], selected: int | None = None) -> dict | None:
    """Keep the original text-only interface for callers without comparison cards."""
    response = resolve_choice(text, matches, selected)
    if response:
        response.pop("pair", None)
    return response

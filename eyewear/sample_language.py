"""Parse a display count separately from a product number, budget or order quantity.

Only the browsing words are consumed here. The caller must parse any remaining
terms with the regular shopping parser and verify every displayed product.
"""
from __future__ import annotations

import re
import unicodedata

_NUMBERS = {
    word: value
    for value, words in enumerate((
        "one ek", "two do", "three teen", "four char chaar", "five panch paanch",
        "six chhe", "seven saat", "eight aath", "nine nau", "ten das",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
        "seventeen", "eighteen", "nineteen", "twenty",
    ), 1)
    for word in words.split()
}
_N = r"(?:[1-9]\d?|" + "|".join(_NUMBERS) + r")"
_COUNT = re.compile(
    rf"(?P<low>{_N})(?:(?: *[-–—‑−‐] *| (?:to|or|ya|se) |(?<=do) (?=teen\b)|(?<=2) (?=3\b))(?P<high>{_N}))?(?= |$)"
)
_APPROX = {"a couple of": 2, "couple of": 2, "a couple": 2, "couple": 2,
           "a few": 3, "few": 3, "some": 5, "several": 5, "kuch": 5,
           "a handful of": 5, "a": 1, "an": 1}
_UNITS = re.compile(
    r"^(?:(?:calendar )?days?|weeks?|hours?|din|rupees?|rs|inr|k|thousand|hundred|"
    r"hazar|hazaar|sau|mm|millimet(?:re|er)s?|power|diopt(?:re|er)s?|budget|maximum|max)\b"
)
_PREFIX = re.compile(
    r"^(?:(?:can|could|would|will) (?:you|u) )?"
    r"(?:(?:show|send|give|suggest|recommend|list|display|find|share|get)(?: me| us)?"
    r"|(?:can|may|could) (?:i|we) (?:see|view|get|have|look at|browse|check out)"
    r"|(?:let me|i(?:'d like| want| would like| need) to|i wanna) (?:see|browse|view|look at|check out)"
    r"|(?:do you have|have you got|what about|how about|i want|i need|i'd like|i would like)"
    r"|mujhe|muje|dikhao|dikha do)(?: |$)"
)
_PREVIEW = re.compile(
    r"\b(?:samples?|sampls?|examples?|previews?|pictures?|pics?|photos?|images?|"
    r"designs?|models?|styles|options|choices|variations|variants|matches|results|collections|"
    r"suggestions|recommendations|picks|alternatives|products|items|ones|namune)\b"
)
_CATEGORY = re.compile(
    r"\b(?:frames|sun[ -]?glass(?:es)?|sunglases|shades|sunnies|specs|spectacles|"
    r"eye[ -]?(?:glasses|frames)|glasses|chashmas?|chashme)\b"
)
# Quantity, selection, demo-profile and write intents belong to other handlers.
_RESERVED = re.compile(
    r"\b(?:pairs?|cart|bag|buy|order|purchase|pay|reserve|compare|versus|vs|"
    r"shopper|profile|demo|why|which|difference|bogo|both|"
    r"(?:sample|example) (?:fit|measurements?)|(?:option|frame|sample|choice|pick) (?:number |# ?)?\d+|"
    r"no (?:more(?! than)|samples?|examples?|pictures?|photos?)|without (?:samples?|pictures?|photos?))\b|#\d"
)
_POLITE = re.compile(r"\b(?:please|kindly|plz|pls|zara|thanks|thank you)\b[,!?]*")


def _value(number):
    return int(number) if number.isdigit() else _NUMBERS[number]


def parse_samples(text: str, *, include_minimum: bool = False) -> dict | None:
    """Return a read-only display request, or None to leave other intents alone."""
    if not isinstance(text, str) or not 0 < len(text) <= 1024:
        return None
    q = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    q = " ".join(_POLITE.sub(" ", q).split()).strip(" ,!?.")
    if not q or _RESERVED.search(q):
        return None
    if (re.search(r"\b(?:do not|don't|dont|never) (?:show|send|give|want|need|display)\b", q)
            or re.fullmatch(r"(?:show (?:me )?)?(?:all styles|any style|cheaper (?:ones|options))", q)):
        return None
    q = re.sub(r"^(?:hey|hi|hello|okay|ok|yes|sure|haan)[ ,!]+", "", q)
    prefix = _PREFIX.match(q)
    if prefix:
        q = q[prefix.end():]
    suffix = re.search(r" (?:dikhao|dikhana|dikha do|dikhaao|dikha dijiye|chahiye|batao)(?: na)?$", q)
    if suffix:
        q = q[:suffix.start()]
    q = re.sub(r"^(?:just |the |your |my |some of the |any )+", "", q)

    # The ordinal "first one" already refers to one item on a displayed list.
    if re.fullmatch(r"(?:first|second|third|fourth|fifth|best) (?:one|option|frame|pick)", q):
        return None
    q = re.sub(rf"^(?:some|kuch) (?={_N}\b)", "", q)

    # A count has to be part of a request to see options. A bare "show 2"
    # selects the second card. A price, width or ETA stays in the terms.
    more = False
    ordered = False
    limit = 5
    for marker in ("first", "top", "best", "at least", "next", "another", "other",
                   "different", "more", "new", "aur"):
        if q.startswith(("new delhi", "more than ")):
            break
        if q == marker or q.startswith(marker+" "):
            more = marker in ("next", "another", "other", "different", "more", "new", "aur")
            ordered = True
            if marker == "another":
                limit = 1
            q = q[len(marker):].strip()
            break
    count = _COUNT.match(q)
    approximate = None
    if count and not _UNITS.match(q[count.end():].lstrip()):
        limit = max(_value(n) for n in count.groups() if n)
        q = q[count.end():].strip()
    else:
        count = None
        for phrase, n in _APPROX.items():
            if q == phrase or q.startswith(phrase+" "):
                approximate, limit = phrase, n
                q = q[len(phrase):].strip()
                break
    if re.match(r"^(?:more(?! than)|other|different|new(?! delhi)|additional|aur)(?: |$)", q):
        more = True
        q = q.partition(" ")[2]
    if q in ("them", "these", "those", "of these", "of them", "of those", "of your options"):
        if not (prefix or count or approximate or more):
            return None
        q = ""
        ordered = True
    # The verifier enforces these properties on every result. Resolve only
    # exact references to existing requirements, never an explicit new value.
    q, verified = re.subn(r"^(?:only )?(?:verified|matching|eligible|available|in-stock|in stock) "
               r"(?=(?:samples|options|products|matches|frames|sunglasses|eyeglasses|results)\b)", "", q)
    q = re.sub(r" (?:within my budget|in my budget|within this budget|in this price range|"
               r"matching my requirements|that match my requirements|that fit my budget|"
               r"that meet my requirements|based on my preferences)$", "", q)
    noun = _PREVIEW.search(q)
    if not noun:
        product = _CATEGORY.search(q)
        if product:
            # Preserve the original guided opener for 'I want sunglasses'.
            if not (more or ordered or count or approximate or suffix or verified):
                return None
        elif q or not (more or (ordered and count) or
                       (prefix and ((count and count["high"]) or
                                    (approximate and approximate not in ("a", "an"))))):
            return None

    # Remove browsing nouns, never words identifying a product, city, budget,
    # clinical need or other constraint. Any unknown text still needs review.
    if "alternatives" in q.split():
        more = True
    q = re.sub(r"\b(?:of|for) (?:them|these|those|the same|these ones|these frames)\b", " ", q)
    q = _PREVIEW.sub(" ", q)
    q = " ".join(q.split()).strip(" ,!?.")
    q = re.sub(r"^(?:of|for) (?:the |some )?", "", q)
    q = re.sub(r"^(?:these|those|them|the same|again|frames|frame|their|all of them)$", "", q)
    q = re.sub(r" (?:again|to choose from|to look at)$", "", q)
    result = {"limit": min(limit, 10), "more": more, "terms": q}
    if include_minimum:
        # Don't suggest higher budgets when a range is already satisfied.
        least = min(_value(n) for n in count.groups() if n) if count else 1
        result["minimum"] = min(10, least)
    return result

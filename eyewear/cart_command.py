"""Recognise explicit requests for a single temporary cart hold.

This parser only resolves a reference in the displayed list. The caller must
check list ownership, re-quote the pinned SKU and verify again before a hold.
It cannot set a price, change inventory, place an order or take payment.
"""
from __future__ import annotations

import re
import unicodedata


_CARDINAL = "one two three four five six seven eight nine ten".split()
_ORDINAL = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
_NUMBERS = {word: i for words in (_CARDINAL, _ORDINAL) for i, word in enumerate(words)}
_NUMBERS.update({f"{i}{suffix}": i-1 for i, suffix in enumerate(
    ("st", "nd", "rd", "th", "th", "th", "th", "th", "th", "th"), 1)})
_NOUN = r"(?:option|pick|choice|frame|pair)"
_REF = re.compile(
    rf"(?:the )?(?P<label>(?:{_NOUN} )?(?:number |no\.? |# ?)?)(?P<rank>[0-9]{{1,2}}|"
    + "|".join(_NUMBERS) + rf")(?P<suffix> (?:one|{_NOUN}))?")
_CHEAPEST = re.compile(
    r"(?:the )?(?:cheapest|most affordable|lowest[- ]priced?|least expensive)"
    rf"(?: (?:one|{_NOUN}))?(?: (?:here|on this list|of these))?")
_PRONOUN = re.compile(r"it|(?:this|that)(?: one| frame| pair| option)?|my (?:selection|pick)")
_POLITE = re.compile(
    r"^(?:please[, ]+)?(?:(?:can|could|would|will) you |i(?:'d| would) like to |"
    r"i want to |go ahead and )?(?:(?:please|kindly) )?")
_ACTION = re.compile(r"(add|put|place|reserve|hold|buy|select|choose|pick)(?: (.+))?")
_DEST = re.compile(r"(?:^| )(?:to|in|into) (?:my |the )?(?:shopping )?(?:cart|bag|basket)$")
_COATING = re.compile(r" (with|without|with no) (?:the )?blue[ -]?cut(?: lenses| lens| coating)?$")
_AMBIGUOUS = ("Which single frame should I add? Say “add #1 to cart”, or tell me "
              "what you want to change first.")


def _resolve(target, matches, selected):
    """Return a zero-based index or None. Never choose arbitrarily for 'it'."""
    if not target or _PRONOUN.fullmatch(target):
        if selected is not None:
            return selected if type(selected) is int and 0 <= selected < len(matches) else None
        return 0 if len(matches) == 1 else None
    if _CHEAPEST.fullmatch(target):
        # Ties favour the higher-ranked displayed frame. Never substitute frame
        # price for an unknown all-in total or silently skip a malformed card.
        totals = [m["cart"]["pricing"].get("total_paise") for m in matches]
        if all(type(v) is int and v >= 0 for v in totals):
            return min(range(len(matches)), key=totals.__getitem__)
        return None
    ref = _REF.fullmatch(target)
    if not ref:
        return None
    rank = ref["rank"]
    if rank.isdigit() or rank in _CARDINAL:
        # “Buy two” may mean a quantity. Require “number two” or “#2”.
        if not ref["label"] or ref["suffix"]:
            return None
    index = int(rank) - 1 if rank.isdigit() else _NUMBERS[rank]
    return index if 0 <= index < len(matches) else None


def strip_greeting(key: str) -> str:
    """Normalize the same polite opener for dispatch and sandbox classification."""
    return re.sub(r"^(?:hi+|hey|hello|namaste)(?: there)?[\s,!.]+", "", key)


def parse_cart(text: str, matches: list[dict], selected: int | None = None) -> dict | None:
    """No command → None. Ambiguous command → a question. Otherwise, one proposed hold."""
    if not isinstance(text, str) or not 0 < len(text) <= 1024:
        return None
    key = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    key = " ".join(key.replace("‐", "-").replace("–", "-").split()).rstrip(" .!?")
    key = strip_greeting(key)
    key = re.sub(r",? (?:please|thanks|thank you)$", "", _POLITE.sub("", key))
    key = re.sub(r" (?:now|for me)$", "", key)
    action = _ACTION.fullmatch(key)
    if not action:
        return None
    verb, target = action[1], action[2] or ""
    if verb == "buy" and re.search(r"\b(?:sun ?glasses|eye ?glasses|glasses|frames|shades|specs)\b", target):
        # “I want to buy sunglasses” opens a search, not a cart command.
        return None
    if verb == "hold" and target == "on":
        return None
    # Accept either word order, while never removing the same clause twice.
    dest = _DEST.search(target)
    if dest:
        target = target[:dest.start()]
    coating = _COATING.search(target)
    if coating:
        target = target[:coating.start()]
        if not dest:
            dest = _DEST.search(target)
            if dest:
                target = target[:dest.start()]
    if not dest:
        # A bare “select 2” or a coating change on its own should remain a
        # normal quote or preference change, with no inventory side effects.
        if verb in ("choose", "select", "pick") and not coating:
            return None
        if verb in ("put", "place"):
            return None
        if verb == "add" and re.fullmatch(r"blue[ -]?cut(?: lenses| lens| coating)?", target):
            return None
    if not matches:
        return {"error": "Let’s find a verified pair first. Which frames would you like to see?"}
    if not target and not (dest and verb == "add"):
        return {"error": _AMBIGUOUS}
    if verb in ("choose", "select", "pick") and (target.isdigit() or target in _CARDINAL):
        target = "number " + target
    index = _resolve(target, matches, selected)
    if index is None:
        return {"error": _AMBIGUOUS}
    return {"index": index, "blue_cut": None if not coating else coating[1] == "with",
            "reserve": True}

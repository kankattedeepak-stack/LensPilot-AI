"""Small offline FAQ classifier. Fit TF-IDF once on labelled example questions.

Each topic's nearest example votes by cosine similarity. Unknown terms, weak
matches and close ties abstain. The corpus is English and deliberately narrow.
No user training data, profile reads, availability lookups or cart operations.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .policy import BLUE_CUT_PAISE, LENS_PAISE, MEMBER_CAP, WIDTH_TOLERANCE
from .simulate import CITIES

_EXAMPLES = {
    "price": (
        "how much is blue cut coating", "what is the price of prescription lenses",
        "how do you calculate total price", "how much does shipping cost",
        "how is the total price calculated", "what is included in the price", "how does pricing work",
        "how much does blue cut cost", "what are the lens charges", "how much are single vision lenses",
        "how much does delivery cost", "what are the delivery fees", "are there hidden fees",
        "is delivery free", "are there any extra fees", "what is the total cost",
        "what is the price breakdown", "how much do lenses cost", "how much is blue cut",
    ),
    "stock": (
        "does a quote hold stock", "how long do you hold stock", "how long is the stock hold",
        "how long is stock held", "does a quote reserve stock", "when does my cart expire",
        "how long does a reservation last", "how long can you hold a frame", "is stock reserved",
        "how long is my cart hold", "how long is my quote valid", "how does stock reservation work",
        "does adding to cart reserve inventory", "when does a hold expire",
    ),
    "fit": (
        "how do you verify fit", "what do i need for fit", "how do you choose my frame size",
        "what measurements are needed", "what measurements do you need", "how do you check fit", "what face measurements are required",
        "why do you need my face width", "how do i measure my face", "how is frame size determined",
        "how do i know my frame size", "how do you check frame fit", "what is needed for sizing",
        "why is face shape important", "how does sizing work", "how is fit verified",
    ),
    "member": (
        "how does membership work", "what is the membership discount",
        "is membership mandatory", "is membership required", "do i need a membership", "will you add a membership automatically",
        "how does the member discount work", "can i use my existing membership", "what offers are available",
        "how do discounts work", "can i combine offers", "is membership optional", "what is the member offer",
        "do you add membership", "how much is the membership discount", "can discounts stack",
    ),
    "lens": (
        "which lenses do you support", "are single vision lenses available", "do you offer progressive lenses",
        "what types of lenses do you support", "which lenses are available", "what lens options do you have",
        "do you support prescription lenses", "are progressive lenses supported", "do you offer blue cut",
        "do you support blue cut lenses", "do you support single vision lenses", "are zero power lenses supported", "what prescription details are required",
        "what lenses are supported for sunglasses", "what details do i need for prescription lenses",
    ),
    "eta": (
        "how long does delivery take", "what is the delivery cutoff", "when is the shipping cut off",
        "what is the shipping cutoff", "when is the delivery cut off",
        "how do you calculate the delivery date", "how is the eta calculated", "how fast is shipping",
        "how does delivery work", "what are your delivery times", "how long does shipping take",
    ),
    "cities": (
        "where do you deliver", "which cities are supported", "what cities do you ship to",
        "which cities are covered", "what are your delivery locations", "where is delivery available",
        "which cities do you deliver to", "what areas do you serve", "where do you ship",
    ),
}
_ANSWERS = {
    "price": (
        f"The demo adds the frame, lenses, coating and delivery, then subtracts one eligible discount. "
        f"Zero power adds ₹0, single vision ₹{LENS_PAISE['single_vision'] // 100} and blue-cut "
        f"₹{BLUE_CUT_PAISE // 100}. Delivery is ₹0 or ₹49 depending on the route."
    ),
    "stock": (
        "A quote alone reserves nothing. Adding a verified pair to the demo cart rechecks stock "
        "and holds it until the quote expires, up to 120 seconds from the original quote. "
        "Removing the pair releases it. No order is placed."
    ),
    "fit": (
        "Enter measured face width in millimetres and face shape in your demo profile. The frame must "
        f"match the size band, be within {WIDTH_TOLERANCE} mm of that width and pass the demo shape check. "
        "Use a confirmed measurement. This screening cannot guarantee physical fit."
    ),
    "member": (
        "Membership is optional and never added automatically. The demo selects one eligible discount. "
        f"Existing members can save 10% of the frame price up to ₹{MEMBER_CAP // 100}. "
        "The public offer saves ₹100 on frames priced at ₹1,500 or more."
    ),
    "lens": (
        "The demo supports zero power or single vision, with optional blue-cut on compatible frames. "
        "Single vision requires both eyes’ SPH and CYL, AXIS for nonzero CYL, astigmatism status and PD. "
        "Sunglasses support uncoated zero power only. Progressive lenses are unsupported."
    ),
    "eta": (
        "Demo transit takes one day from a local store or three to four days from the warehouse. "
        "Single vision and blue-cut each add one day. At or after 2 PM IST, add one more day. "
        "Your quote checks the actual simulated route and deadline."
    ),
    "cities": "Demo delivery cities include " + ", ".join(city.title() for city in CITIES) + ".",
}
_STOP = set("a an the i my you your does do is are there have be will can for to of in it please".split())


def _tokens(text):
    return Counter(word for word in text.replace("-", " ").split() if word not in _STOP)


_DOCS = [(label, _tokens(q)) for label, examples in _EXAMPLES.items() for q in examples]
_DF = Counter(t for _, counts in _DOCS for t in counts)
_IDF = {t: 1 + math.log((len(_DOCS) + 1) / (df + 1)) for t, df in _DF.items()}


def _vector(counts):
    weights = {term: freq * _IDF[term] for term, freq in counts.items()}
    norm = math.sqrt(sum(v * v for v in weights.values()))
    return {term: value / norm for term, value in weights.items()}


_INDEX = [(label, _vector(counts)) for label, counts in _DOCS]
_VOCAB = {label: {t for name, words in _DOCS if name == label for t in words} for label in _EXAMPLES}


def answer(text: str) -> str | None:
    """Return a fixed informational answer or defer to the ordinary shopping flow."""
    if not isinstance(text, str) or not 4 <= len(text) <= 160:
        return None
    q = " ".join(text.lower().split())
    if not re.fullmatch(r"(?:how|what|why|when|where|which|can|do|does|will|are|is) [a-z -]+[?.]?", q):
        return None
    if re.search(r"^(?:can|will) (?:i|you) (?:get|add|hold|reserve|deliver|ship) ", q) and "automatically" not in q:
        return None
    counts = _tokens(q.rstrip("?."))
    if not counts or counts.keys() - _IDF.keys():
        return None
    query = _vector(counts)
    scores = dict.fromkeys(_EXAMPLES, 0.0)
    for label, doc in _INDEX:
        similarity = sum(weight * doc.get(term, 0) for term, weight in query.items())
        scores[label] = max(scores[label], similarity)
    best, second = sorted(scores, key=scores.get, reverse=True)[:2]
    if counts.keys() - _VOCAB[best]:
        return None
    if scores[best] < 0.74 or scores[best] - scores[second] < 0.14:
        return None
    return _ANSWERS[best]

"""Local conversation router. No catalog prompt, raw transcript or write privileges."""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from .cart_command import parse_cart, strip_greeting
from .comparison import resolve_choice
from .faq import answer
from .intent import _COLOURS, _RULES
from .sample_language import parse_samples
from .policy import BLUE_CUT_PAISE, polarized_label

SHOW = "SHOW_OPTIONS"
REFINE = "REFINE_CONSTRAINTS"
EXPLAIN = "COMPARE_OR_EXPLAIN"
CART = "CART_ACTION"
GENERAL = "GENERAL_QA_AND_CHITCHAT"
NEW = "NEW_SEARCH"


@dataclass(frozen=True)
class Turn:
    """Six compact exchanges, scoped to one search. Never store health data or user text."""
    intent: str
    step: str
    outcome: str
    topic: str
    focus_sku: str
    offer: str
    changed: tuple[str, ...]


@dataclass
class Route:
    intent: str
    text: str
    restart: bool = False
    limit: int | None = None
    more: bool = False
    reply: dict | None = None
    command: dict | None = None
    topic: str = ""
    focus: int | None = None
    offer: str = ""
    greeting: bool = False
    minimum: int = 1
    comparison: tuple[int, ...] = ()

    def respond(self, msg, choices=None):
        self.reply = dict(status="answer", message=msg)
        if choices is not None:
            self.reply["choices"] = choices
        return self


def normalize(raw):
    return " ".join(unicodedata.normalize("NFKC",raw).casefold().replace("’","'").split()).strip(" .!?")


def remember(search, route, result, old_terms):
    current = search.terms
    changed = tuple(sorted(k for k in old_terms.keys() | current.keys()
                           if old_terms.get(k) != current.get(k)))
    sku = ""
    if result.get("status") in ("cart","held"):
        sku = result["cart"]["product_id"]
    elif route.focus is not None and 0 <= route.focus < len(search.matches):
        sku = search.matches[route.focus]["cart"]["product_id"]
    search.history.append(Turn(route.intent, result.get("step",search.step),result["status"],
                               route.topic,sku,route.offer,changed))
    del search.history[:-6]


def _advice(q, s):
    """Price-free education except for the actual configured blue-cut charge."""
    r = Route(GENERAL,q)
    has_list = bool(s.matches)
    cont = ["Refresh options"] if has_list else ["Continue shopping"]
    if re.search(r"\b(?:night driving|driving at night|drive at night|driving in the dark)\b",q):
        r.topic="driving"
        return r.respond("For night driving, avoid dark sunglasses. If you wear glasses, keep your prescription current and your lenses clean. Ask an optometrist about glare or an anti-reflection coating. I can help you look for eyeglasses, but I can’t certify a pair for driving.", ["New search for eyeglasses",*cont])
    if re.search(r"\b(?:how (?:can|do|should) i|how to|help me|where (?:can|do) i)\b",q) and re.search(
            r"\b(?:face|head|temple|frame) (?:size|width)|measure (?:my |the )?face|know my size",q):
        r.topic="fit"
        return r.respond("Hold a ruler horizontally across your face and measure from temple to temple in millimetres. Find my fit can also estimate the width from a photo with a ruler. Check the measurement before you save it.",["Find my fit",*cont])
    polar = bool(re.search(r"\bpolari[zs](?:ation|ed|ing|er)\b",q))
    uv = bool(re.search(r"\buv(?:[ -]?400| protection)?\b|ultraviolet",q))
    blue = bool(re.search(r"\bblue[ -]?(?:cut|light|block(?:ing)?)\b",q))
    question = bool(re.search(r"\b(?:difference|vs|versus|mean|means|meaning|explain|better|worth|tell me about|what(?:'s| are| is| does)|why|how do|should i|do i need|is it|are they|do they)\b",q))
    if blue and not (uv or polar) and re.fullmatch(
            r"(?:how much (?:is|does)|what(?:'s| is) the (?:cost|price) of) (?:the )?blue[ -]?cut(?: lenses)?(?: cost)?", q):
        return r.respond(f"Blue-cut adds ₹{BLUE_CUT_PAISE//100} per pair of compatible eyeglasses. I include that charge when checking your budget.")
    if not question or not (polar or uv or blue):
        return None
    if blue and re.search(r"\b(?:cost|price|charges?|how much)\b",q):
        return None
    r.topic="lenses"
    parts=[]
    if blue:
        parts.append("Blue-cut lenses filter some visible blue light. They cost ₹%d extra on compatible glasses here. Relief from screen strain isn’t guaranteed." % (BLUE_CUT_PAISE//100))
    if polar:
        parts.append("Polarized lenses cut reflected glare, like sunlight bouncing off a road or water.")
    if uv:
        parts.append("UV400 describes ultraviolet protection up to 400 nm.")
    if polar or uv:
        if polar and uv:
            parts.append("A pair can have both features. Check the UV label separately, since polarization alone doesn’t establish UV protection.")
        elif polar and blue:
            parts.append("For reflected sunlight, look for polarization. This store only offers the blue-cut add-on with compatible eyeglasses.")
        else:
            parts.append("Polarization alone doesn’t establish UV protection. Check the UV rating separately.")
        if s.terms.get("polarized"):
            parts.append("Your search already requires a polarized label.")
            return r.respond(" ".join(parts),["Remove polarized filter",*cont])
        r.offer="Filter by polarized" if s.terms.get("classification")=="sunglasses" else "New search for polarized sunglasses"
        parts.append("Would you like me to show only sunglasses labelled polarized?")
    elif s.terms.get("classification")=="sunglasses":
        parts.append("This demo only offers blue-cut on compatible eyeglasses.")
        return r.respond(" ".join(parts),["New search for blue-cut eyeglasses",*cont])
    elif s.terms.get("blue_cut"):
        parts.append("It’s already included in your search.")
        return r.respond(" ".join(parts),["No blue-cut",*cont])
    else:
        r.offer="Add blue-cut"
        parts.append("Would you like to include it in the total?")
    return r.respond(" ".join(parts),[r.offer,*cont])


def _recent(s):
    # A new page or revision invalidates pronouns. Never reuse numeric ranks
    # across lists. Match the saved reference by stable product ID.
    for turn in reversed(s.history):
        if turn.topic=="compare":
            return None
        if turn.outcome in ("matches","no_match") or turn.changed:
            break
        if turn.focus_sku:
            return next((i for i,m in enumerate(s.matches)
                         if m["cart"]["product_id"]==turn.focus_sku),None)
    return s.selected


def route(raw, s):
    q = normalize(raw)
    last = s.history[-1] if s.history else None
    if last and last.offer:
        if q in {"yes","yes please","please do","apply it","sure","go ahead","okay","ok","yeah","do that","yes do that","yes filter them","yes, please"}:
            q=normalize(last.offer)
        elif q in {"no","no thanks","no thank you","nope","keep it","leave it","no, thanks"}:
            return Route(GENERAL,q).respond("Sure. I’ve kept your search as it was.")
    again = re.fullmatch(r"(?:new search|start over|start again|start a new search|let's start over|new chat|reset|restart)(?:[\s,:.–-]+(?:(?:for|with) )?(.+))?", q)
    restart = again is not None
    if again:
        q = again[1] or "new search"
    if q in {"hi","hi there","hello","hii","hey","hello there","hey there","namaste","hi ai","hello lenskart",
             "help","can you help","can you help me","can you help me pick","help me choose","help me pick",
             "how does this work","what can you do","what should i buy","suggest something","can you help me choose",
             "good morning","good afternoon","good evening","what do you sell","how are you","i need help","new search"}:
        return Route(NEW if restart else GENERAL,"new search" if restart else "hi",restart=restart,greeting=True)
    greeting = bool(re.match(r"^(?:hi+|hey|hello|namaste)\b",q))
    q = strip_greeting(q)
    # Only a clear fresh search discards constraints. A single preference
    # such as "actually I want metal frames" always edits the current request.
    if not restart and s.terms and re.search(
            r"^(?:now |instead |actually )?(?:i (?:want|need|would like)|i'm looking for|i'd like|find me|let's shop for) (?:some |new |a pair of )?(?:[\w-]+ ){0,3}(?:sunglasses|shades|eyeglasses|spectacles|specs)\b",q):
        cat = "sunglasses" if re.search(r"\b(?:sunglasses|shades)\b",q) else "eyeframe"
        restart = cat!=s.terms.get("classification") or bool(re.search(r"\b(?:new|another|fresh)\b",q))
    if restart:
        q = re.sub(r"^(?:actually|now|instead)[ ,]+| instead$", "", q)
        preview=parse_samples(q, include_minimum=True)
        if preview and preview["terms"]:
            return Route(NEW,preview["terms"],True,preview["limit"],greeting=greeting,minimum=preview["minimum"])
        return Route(NEW,q,True,greeting=greeting)
    if q in ("what did i ask for","what are my filters","what did i say","remind me of my preferences","what's my budget","what is my budget","what are my preferences","my requirements"):
        return Route(GENERAL,q,topic="summary")
    if q in ("thanks","thank you","thank you so much","ok thanks","cool","great","thanks a lot","thank you very much"):
        return Route(GENERAL,q).respond("You’re welcome. We can keep looking or change one of your preferences.")
    if q in ("continue shopping","keep looking","resume","continue","carry on"):
        return Route(SHOW,"refresh options")
    if re.fullmatch(r"(?:(?:please )?(?:open|view|show|check)(?: me)? )?(?:my |the )?(?:verified )?cart",q):
        return Route(CART,q,topic="open_cart")
    if q in ("remove my pair","remove it from my cart","remove from cart","empty cart","empty my cart","remove it from cart"):
        return Route(CART,q,topic="open_cart")
    if s.matches and re.fullmatch(r"(?:are |do )?any of (?:these|them) polari[sz]ed",q):
        q="are these polarized"
    if re.fullmatch(r"(?:(?:do you have|can i get|can i see|show me|i want|i meant) )?"
                    r"(?:(?:anything|something|a|some|in a) )?lighter colou?rs?",q):
        return Route(GENERAL,q).respond("Which frame colour would you like to try? I’ll keep your other requirements and check what’s available.",
                                        ["Silver","Transparent","Light grey","Change style"])
    if re.fullmatch(r"(?:can|could|would) you (?:please )?(?:show|give|suggest|find) (?:me )?(?:something else|more|other options)",q):
        q="show more"
    # Advice is generic. Questions about specific products require evidence.
    product_question=s.matches and re.fullmatch(r"(?:is|are) (?:it|they|these|this one) polari[sz]ed",q)
    advice=None if product_question else _advice(q,s)
    if advice:
        return advice
    if re.search(r"\buv[ -]?400\b",q):
        return Route(GENERAL,q).respond("I don’t have verified UV400 ratings for these frames. I can check for a polarized label, which addresses glare. You’ll still need to verify UV protection separately.",["Continue shopping"])
    if q in ("what is my size","what size am i","my profile","what is my fit","my size","what's my size",
             "i don't know my size","i don't know my face shape","i don't know my fit","help me measure","measure my face","check my fit","photo fit","scan my face"):
        return Route(GENERAL,q)
    if not re.search(r"\b(?:sunglasses|eyeglasses|specs|shades|glasses|frames)\b",q) or re.search(r"\bcart\b",q):
        # A past discussion can resolve a question, never authorize a write.
        # A pronoun cannot silently hold a prior selection after switching
        # attention to another frame or comparing multiple frames.
        target = s.selected if s.selected == _recent(s) else None
        cmd=parse_cart(q,s.matches,target)
        if cmd:
            return Route(CART,q,command=cmd)
    if q in ("back to top picks","refresh options","refresh","show me again","show my options","show them again","back to results","show matches"):
        return Route(SHOW,"refresh options",limit=5 if "top" in q else None)
    if q in ("show more","what else do you have","show me more","others","something else","what else","more","show me something else","show me different frames","next","next page","more frames","any more","other options","more options","next 5","next five"):
        return Route(SHOW,"",limit=5 if q in ("next five","next 5") else None,more=True)
    recent=_recent(s)
    if s.matches:
        current=recent if recent is not None else 0
        similar = re.fullmatch(r"(?:(?:can|could) you )?(?:show|find|give|suggest)(?: me)? (?:more|something|frames|ones) (?:similar to|like) (?:option )?#?(\d{1,2})",q)
        if similar and 1<=int(similar[1])<=len(s.matches):
            i=int(similar[1])-1
            c=s.matches[i]["cart"]
            labels=[c[key].title() for key in ("shape","colour","material") if c.get(key)]
            return Route(EXPLAIN,q,topic="similar",focus=i).respond(
                f"Which detail of #{i+1} would you like to keep? I can look for the same shape, colour or material.",labels+["Show more"])
        if re.fullmatch(r"(?:(?:could|can|would) you )?(?:show|find|recommend|suggest|give) (?:me )?(?:something|anything|a pair|some frames) (?:a little |a bit )?(?:cheaper|more affordable)",q):
            q="cheapest"
        if q in ("show me this one","show this one","show me that one","tell me about it","more about it"):
            if recent is None and len(s.matches)>1:
                return Route(EXPLAIN,q).respond("Which frame would you like to see up close?",[f"Show {i+1}" for i in range(min(5,len(s.matches)))])
            q=f"show {current+1}"
        if q in ("why is it so expensive","why are they so expensive","why so expensive","why does it cost so much","how much is it","price","price breakdown","how much","total","what's the price","how much does it cost","how much will it cost","final price","what is the total","breakdown","what about the price"):
            q=f"price breakdown for {current+1}"
        elif q in ("when will it arrive","when can i get it","when will i get it","how soon can i get it",
                   "how many days","what's the delivery date","when can you deliver","when will it be delivered",
                   "when will they arrive","when can i get them","when will i receive it","eta","delivery time"):
            return Route(EXPLAIN,q,topic="eta",focus=current)
        elif q in ("something cheaper","show me cheaper options","cheaper","can you show me something cheaper","show me cheaper ones","any cheaper ones","show me the cheapest","which one costs less"):
            q="cheapest"
        elif q in ("i like it","show me the best one","i want the best one","i'll take it","show it to me"):
            q=f"show {current+1}" if "best" not in q else "show 1"
        elif q in ("why that one","why did you choose it","why did you pick it","why this one","why it"):
            q=f"why {current+1}"
        elif q in ("will it fit","will it fit me","does it fit","will this fit my face","does it fit me","will it fit my face"):
            q=f"will #{current+1} fit my face"
        follow=re.fullmatch(r"(?:what about|and|how about) (?:option )?#?([1-9]|10)",q)
        if follow and last:
            rank=int(follow[1])
            if last.topic=="eta" and rank<=len(s.matches):
                return Route(EXPLAIN,q,topic="eta",focus=rank-1)
            q={"fit":f"will #{rank} fit my face","price":f"price of #{rank}"}.get(last.topic,f"why #{rank}")
        specific=re.fullmatch(r"(?:is|are) (?:option |frame )?(?:#?(\d{1,2})|it|these|they|this one) polari[sz]ed",q)
        if specific:
            ids=([int(specific[1])-1] if specific[1] else
                 list(range(len(s.matches))) if "these" in q or "they" in q else [current])
            if any(i<0 or i>=len(s.matches) for i in ids):
                return Route(EXPLAIN,q).respond("Which of the displayed frames should I check?")
            yes=["#"+str(i+1) for i in ids if polarized_label(s.matches[i]["cart"]["name"])]
            msg=("The catalog explicitly labels "+", ".join(yes)+" as polarized." if yes else "I can’t confirm polarization from the catalog for that selection.")
            return Route(EXPLAIN,q).respond(msg,["Filter by polarized","Refresh options"])
        choice=resolve_choice(q,s.matches,selected=recent)
        if choice:
            if choice["status"]=="select":
                return Route(CART,q,command=dict(index=choice["index"],blue_cut=None,reserve=False))
            pair = choice.pop("pair", ())
            if pair:
                return Route(EXPLAIN,q,topic="compare",reply=choice,comparison=pair)
            ids=re.findall(r"(?<![\d₹])#?(\d{1,2})(?![\d%])",q)
            topic="compare" if len(ids)>1 or "compare" in q else "fit" if "fit" in q else "price" if "price" in q or "cost" in q else "why"
            focus=int(ids[0])-1 if len(ids)==1 and 1<=int(ids[0])<=len(s.matches) else None
            if focus is None and topic!="compare" and len(ids)==0:
                cited=re.search(r"#(\d+)",choice["message"])
                if cited:
                    focus=int(cited[1])-1
            return Route(EXPLAIN,q,topic=topic,focus=focus,reply=choice)
    faq = answer(q)
    if faq:
        return Route(GENERAL,q,topic="faq").respond(faq)
    if re.search(r"\b(?:compare|explain #|why #|which one|will #)\b",q) or re.search(r"#\d",q):
        if s.matches:
            return Route(EXPLAIN,q).respond("Which details should I compare? I can check fit, price and delivery for the numbered frames.",
                                            (["Compare 1 and 2"] if len(s.matches)>1 else [])+["Why #1?","Show more"])
        return Route(EXPLAIN,q).respond("Let’s get a verified list first. I can then compare the frames by fit, total price and delivery.",["Show options","Continue shopping"])
    if re.search(r"\b(?:weight|lightest|lighter|lightweight|weigh)\b",q):
        return Route(EXPLAIN,q).respond("Do you mean lighter in weight or a lighter colour? The catalog lacks weights in grams. I can filter by frame colour or material.",["Change style","Continue shopping"])
    style = re.fullmatch(r"(?:(?:can|could|may) i (?:get|see|try|have)|do you (?:have|carry)|have you got|show me)"
                         r" (?:those|these|them|it|this|anything|something|some|any)(?: ones| frames)?(?: in)? "
                         rf"({_COLOURS}|{_RULES['shape']}|{_RULES['material']})(?: instead)?", q)
    if style:
        return Route(REFINE,style[1])
    preview = parse_samples(q, include_minimum=True)
    if preview:
        return Route(SHOW,preview["terms"],limit=preview["limit"],more=preview["more"],greeting=greeting,minimum=preview["minimum"])
    first=not s.terms and bool(re.search(r"\b(?:sun[\s-]?glass(?:es)?|sunglases|shades|sunnies|eyeglasses|frames|glasses|specs|spectacles|chashma)\b",q))
    return Route(NEW if first else REFINE,q,greeting=greeting)

"""Session-scoped shopping dialogue. A shortlist is a comparison, never a reservation."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime
import re
import secrets

from .conversation import route, remember, SHOW, EXPLAIN
from .tradeoffs import alternatives, REMOVE
from .engine import shop
from .intent import parse
from .phrases import interpret
from .policy import band, valid_rx, resolve
from .response import inr
from .shortlist import shortlist, _points

STYLE = ("colour","shape","material","brand","rim")
DEMO = "Try sample shopper"
SAVED = "Use saved fit"
ANY = "Any style"


def money(value):
    return inr(value).removesuffix(".00")


@dataclass
class Search:
    terms: dict = field(default_factory=dict)
    step: str = "category"
    history: list = field(default_factory=list)
    display_limit: int = 5
    uncapped: bool = False
    flexible: bool = False
    styled: bool = False
    fit: str = ""
    matches: list = field(default_factory=list)
    earlier: set = field(default_factory=set)
    list_id: str = ""
    selected: int | None = None
    screens: bool = False
    subtle: bool = False
    needs_rx: bool = False
    fit_conflict: bool = False

    def reset_results(self):
        self.list_id = ""
        self.matches = []
        self.earlier.clear()
        self.selected = None

    def profile(self, account):
        profile = deepcopy(account)
        if self.fit == "demo":
            # A separate fictional wearer, explicitly selected. Do not import
            # the account's measurements, prescription or member entitlement.
            profile = dict(width_mm=136, face_shape="oval", member=False, lens_kind="plano")
        if self.terms.get("lens_kind") == "plano":
            profile["lens_kind"] = "plano"
            profile.pop("rx", None)
        return profile

    def summary(self, account):
        t, values = self.terms, []
        if "classification" in t:
            values.append("Sunglasses" if t["classification"] == "sunglasses" else "Eyeglasses")
        if "budget_paise" in t:
            values.append("Up to " + money(t["budget_paise"]))
        elif self.uncapped:
            values.append("Open budget")
        if "deadline" in t:
            d = date.fromisoformat(t["deadline"])
            values.append(("On " if "delivery_from" in t else "By ") + f"{d.day} {d:%b}")
        elif self.flexible:
            values.append("Flexible delivery")
        if t.get("city"):
            values.append(t["city"].title())
        if "lens_kind" in t:
            values.append("Zero power" if t["lens_kind"] == "plano" else "Single vision")
        if t.get("blue_cut"):
            values.append("Blue-cut")
        if t.get("polarized"):
            values.append("Polarized")
        if self.fit:
            p = self.profile(account)
            values.append(("Sample · " if self.fit=="demo" else "") +
                          f'{p["width_mm"]:g} mm {p["face_shape"]}')
        values.extend(t[k].title() for k in STYLE if k in t)
        return values

    def edits(self, account):
        # Keep the browser independent of INR formatting and translated labels.
        values = self.summary(account)
        city = self.terms.get("city", "").title()
        return [
            "Change budget" if v.startswith(("Up to ","Open budget")) else
            "Change delivery" if v.startswith(("By ","On ","Flexible delivery")) else
            "Change city" if v==city else
            "Change lenses" if v in ("Zero power","Single vision","Blue-cut") else
            "Remove polarized filter" if v=="Polarized" else
            "Change fit" if " mm " in v else
            "Change style" if v not in ("Eyeglasses","Sunglasses") else ""
            for v in values]

    def next_step(self):
        t = self.terms
        if self.fit_conflict or self.needs_rx:
            return "fit"
        if not t.get("classification"):
            return "category"
        if "budget_paise" not in t and not self.uncapped:
            return "budget"
        if "deadline" not in t and not self.flexible:
            return "eta"
        if not t.get("city"):
            return "city"
        if "lens_kind" not in t or (t["classification"]=="sunglasses" and
                                  (t["lens_kind"]!="plano" or t.get("blue_cut"))):
            return "lens"
        if not self.fit:
            return "fit"
        if not self.styled and not any(k in t for k in STYLE):
            return "style"
        return "results"


def canonical(terms, today):
    """Serialize only understood fields. Reject a lossy or ambiguous round trip."""
    parts = ["sunglasses" if terms["classification"]=="sunglasses" else "eyeglasses"]
    for key in (*STYLE, "size", "city"):
        if key in terms:
            parts.append(terms[key])
    if terms.get("polarized"):
        parts.append("polarized")
    if "budget_paise" in terms:
        parts.append("up to " + money(terms["budget_paise"]))
    if "deadline" in terms:
        parts.append(("on " if "delivery_from" in terms else "by ") + terms["deadline"])
    parts.append("zero power" if terms["lens_kind"] == "plano" else "single vision")
    for field, yes, no in (("blue_cut", "blue-cut", "no blue-cut"),
                           ("use_member_offer", "use my membership", "no membership"),
                           ("use_offers", None, "no offers")):
        if field in terms:
            parts.append(yes if terms[field] else no)
    for key, label in (("width_mm","face width"), ("frame_width_mm","frame width"),
                       ("bridge_mm","bridge"),("temple_mm","temple"),("lens_mm","lens width")):
        if key in terms:
            parts.append(f"{label} {terms[key]:g} mm")
    if "face_shape" in terms:
        parts.append(terms["face_shape"]+" face")
    text = ", ".join(p for p in parts if p)
    data = parse(text, today)
    if data.pop("issues") or data != terms:
        return None
    return text


def _ask(s, account, note=None):
    sun = s.terms.get("classification")=="sunglasses"
    city = account["city"].title()
    item = "sunglasses" if sun else "glasses"
    prompts = {
        "category": ("What are you looking for today?", ["Sunglasses","Eyeglasses","Blue-cut glasses"]),
        "budget": (f"What’s the most you’d like to spend on {item}, including lenses and delivery?",
                   ["₹1,500", "₹2,000", "₹3,000", "No budget limit"]),
        "eta": ("How soon do you need them? You can give me a number of days or a date.",
                ["3 days", "5 days", "By Friday", "No deadline"]),
        "city": (f"Where should I deliver them? Your saved city is {city}.",
                 list(dict.fromkeys([city, "Pune", "Bengaluru", "Mumbai", "Delhi"]))),
        "lens": (("This catalog supports sunglasses with zero power and no extra coating. Does that work for you?"
                  if sun else "Which lenses do you want? I can use a prescription saved in your profile."),
                 ["Zero power", "Prescription eyeglasses"] if sun else
                 ["Use my lenses", "Zero power", "Single vision", "Zero power with blue-cut"]),
        "fit": (f'Can I use your saved fit of {account["width_mm"]:g} mm and {account["face_shape"]} face shape? '
                'You can also check it with a photo.', [SAVED]),
        "style": ("Any favourite colour, shape or brand? Choose any style for the widest selection.",
                  [ANY, "Black", "Round", "Rectangle", "Square"]),
        "results": ("What would you like to change?", ["Change budget","Change delivery","Change style"]),
    }
    msg, choices = prompts[s.step]
    if s.step=="fit" and s.fit_conflict:
        msg = (f'Your request differs from the saved {account["width_mm"]:g} mm {account["face_shape"]} fit. '
               'Edit your profile, or choose Use saved fit to replace the requested size and shape. '
               'I’ll keep your other answers.')
        choices = [SAVED]
    elif s.step=="fit" and s.needs_rx:
        msg = "Please confirm your prescription for both eyes and PD in Edit profile. I’ll keep your other answers."
        choices = ["Zero power"]
    elif s.step=="fit" and s.terms.get("lens_kind")=="plano" and not any(
            k in s.terms for k in ("size","width_mm","face_shape","use_member_offer")):
        choices.append("Demo fit")
        msg += " Or try a separate 136 mm oval demo fit for this search."
    if s.step=="city" and sun and not any(k in s.terms for k in (
            "size","width_mm","face_shape","use_member_offer","blue_cut")) and s.terms.get("lens_kind","plano")=="plano":
        choices.append(DEMO)
        msg += " The optional sample shopper uses Pune, zero power and a 136 mm oval fit."
    if s.step=="lens" and sun and s.terms.get("blue_cut"):
        msg = "These sunglasses only come with zero power and no extra coating. Would you like to drop blue-cut or switch to prescription eyeglasses?"
        choices=["Zero power without blue-cut","Prescription eyeglasses"]
    if s.step=="lens" and not sun:
        saved = "Single vision" if account["lens_kind"]=="single_vision" else "Zero power"
        msg = f"Your saved lenses are {saved.lower()}. Which lenses should I check? Blue-cut is optional and adds ₹400."
        choices = ["Use my lenses","Zero power","Single vision with blue-cut","Zero power with blue-cut"]
        if s.screens and "blue_cut" not in s.terms:
            msg = f"For screen use, you can choose blue-cut for ₹400 extra. Your saved lenses are {saved.lower()}. Which lenses would you like?"
        if "blue_cut" in s.terms:
            choices = ["Use my lenses","Zero power","Single vision",
                       "No blue-cut" if s.terms["blue_cut"] else "Blue-cut"]
            msg = ("I’ll include blue-cut for ₹400." if s.terms["blue_cut"] else "I’ll leave off blue-cut.") + f" Your saved lenses are {saved.lower()}. Which lenses should I check?"
    if s.step=="style" and s.subtle:
        msg = "For a subtle look, would you like black, gunmetal or another colour?"
        choices = ["Black", "Gunmetal", "Brown", ANY]
    return dict(status="ask", step=s.step, message=(note+" " if note else "")+msg, choices=choices)


def _discard(session):
    # Previous recommendations cannot authorize holds after the buyer changes terms.
    for token, q in list(session.quotes.items()):
        if token != session.held_id and q.guided_profile is not None:
            del session.quotes[token]


def _refine(s):
    choices = []
    if any(k in s.terms for k in STYLE):
        choices.append(ANY)
    if "deadline" in s.terms:
        choices.append("Change delivery")
    choices.append("Change budget")
    if s.fit=="saved" and s.terms.get("lens_kind")=="plano" and not any(
            k in s.terms for k in ("size", "width_mm", "face_shape","use_member_offer")):
        choices.append("Demo fit")
    return choices


def _results(store, session, s, now, trace, note="", more=False, requested=False, minimum=1):
    t = s.terms
    text = canonical(t, now.date())
    if text is None:
        return _ask(s, session.profile, "Can you check the details above before we continue?")
    prior = s.earlier | {m["cart"]["product_id"] for m in s.matches} if more else set()
    profile = s.profile(session.profile)
    result = shortlist(store.db, text, profile, now=now, exclude=prior, limit=s.display_limit)
    if result["status"]=="exhausted":
        # No new products. Never pretend that a duplicate is a fresh result.
        return _results(store,session,s,now,trace,"You’ve seen every match. ",requested=True)
    s.reset_results()
    s.earlier = prior
    s.step = "results"
    trace.step("Independent checks", f'{result.get("count",0)} distinct frames verified')
    if result["status"] != "matches":
        if result["status"]=="clarify":
            return dict(status="ask", step="fit", message=" ".join(result["questions"]),
                        choices=["Change fit","Change lenses","Start over"])
        advice, changes = alternatives(store.db,s,session.profile,now,canonical,result.get("reason"))
        trace.step("Alternatives",f"{len(changes)} suggested next steps. No automatic edits.")
        # Suggestions are plain search replies. They are never cart permissions.
        result["message"]=note+advice
        choices=changes+[label for label in _refine(s) if label!="Demo fit"]+["Change style","Refresh options"]
        result["choices"]=list(dict.fromkeys(choices))[:max(3,len(changes))]
        return result
    s.matches = deepcopy(result["matches"])
    s.list_id = secrets.token_urlsafe(24)
    for i, m in enumerate(s.matches,1):
        trace.link(trace.root, f"ranked #{i}", session.graph.frame(m["cart"]))
    best = s.matches[0]
    c = best["cart"]
    n = len(s.matches)
    if more:
        intro = f"Here are {n} more matches." if n>1 else "Here’s one more match."
    elif n==1 and result["count"]==1:
        intro="I found one pair that meets all your requirements."
    elif n==1:
        intro="Here’s my top pick."
    elif result["count"]>n:
        intro=f'I found {result["count"]} matches. Here are the top {n}.'
    else:
        intro=f"Here are the {n} pairs that meet all your requirements."
    day = date.fromisoformat(c["delivery_date"])
    pick = (f'The {c["colour"]} {c["shape"]} from {c["brand"].title()} is {c["fit"]["width_mm"]:g} mm '
            f'and costs {money(c["pricing"]["total_paise"])} all in, due {day.day} {day:%b} in {c["city"].title()}.')
    choices = (["Compare 1 and 2"] if n>1 else []) + ["Why #1?"]
    if n>1 and s.matches[1]["score"] == best["score"]:
        pick+=f' The top two tie at {best["score"]}%, so I’d choose by style.'
    elif n>1:
        pick+=f' It leads at {best["score"]}%.'
    if result["count"] > n:
        choices.append("Show more")
    if more:
        choices.append("Back to top picks")
    if requested and not more and n<minimum:
        advice, changes=alternatives(store.db,s,session.profile,now,canonical,"few",n,s.display_limit)
        if advice:
            pick+=" "+advice
            choices=changes+choices
    choices += [label for label in _refine(s) if label!="Demo fit"]
    if not more and not requested and n<3:
        choices.insert(0,"Show me 2–3 samples")
    result.update(list_id=s.list_id, step="results", message=note+intro+" "+pick, choices=list(dict.fromkeys(choices)))
    return result


def _options(store,session,s,now,trace,route):
    if route.limit is not None:
        s.display_limit=route.limit
    # A sample request makes style optional, even if required details
    # still need to be collected. Existing style constraints remain intact.
    if route.intent==SHOW or s.next_step()=="style":
        s.styled=True
    s.step=s.next_step()
    if s.step!="results":
        return _ask(s,session.profile,"Sure. I’ll keep the details you’ve given me.")
    _discard(session)
    return _results(store,session,s,now,trace,more=route.more,requested=True,minimum=route.minimum)


def _choose(store, session, s, index, now, stamp, trace, *, reserve_intent=False):
    selected = s.matches[index]
    sku = selected["cart"]["product_id"]
    text = canonical(s.terms, now.date())
    profile = s.profile(session.profile)
    if not text:
        return _ask(s, session.profile, "Please check the date again.")
    quote = shop(store.db, text, profile, now=now, product_id=sku, trace=trace)
    _discard(session)
    if quote.get("cart") != selected["cart"]:
        if reserve_intent:
            # The buyer asked to hold a specific card, never an unseen replacement.
            from .repair import recover_selection
            return recover_selection(store,session,s,selected["cart"],now,stamp,trace)
        return _results(store,session,s,now,trace,"The selected offer changed, so I checked again. ")
    return _publish(session,s,index,text,profile,quote,stamp,trace)


def _publish(session,s,index,text,profile,quote,stamp,trace):
    """Publish an independently checked quote. This does not request a hold."""
    from .store import Quote
    selected = s.matches[index]
    s.selected = index
    token = secrets.token_urlsafe(24)
    expires = int(datetime.fromisoformat(quote["expires_at"]).timestamp())
    if len(session.quotes)>=32:
        del session.quotes[next(key for key in session.quotes if key!=session.held_id)]
    session.quotes[token] = Quote(text,quote,expires,trace.event_id,deepcopy(profile),s.fit=="demo")
    session.graph.quote(trace, quote["cart"])
    trace.step("Fresh selection", f"Option {index+1} rechecked. No hold yet")
    return {**{k:v for k,v in quote.items() if k!="binding"}, "quote_id":token,
            "seconds_left":expires-stamp, "selected_index":index+1, "list_id":s.list_id,
            "guided":True, "score":selected["score"], "sample":s.fit=="demo",
            "message":f'Option {index+1} · {selected["score"]}% match. Here’s the full price before you reserve it.'}


def recovered_quote(session,text,profile,quote,now,stamp,trace):
    """Bind the recovered frame to a new, one-item list and the original shopper."""
    from .store import StoreError
    s=session.guide
    parsed=parse(text,now.date())
    req,errors=resolve(parsed,profile)
    terms={k:v for k,v in parsed.items() if k!="issues"}
    normalized=canonical(terms,now.date()) if not errors else None
    if not normalized or s is None or s.profile(session.profile)!=profile:
        raise StoreError(409,"Please verify your search again before reserving.")
    c=quote["cart"]
    points=_points(c,req)
    _discard(session)
    s.reset_results()
    s.terms=terms
    s.step="results"
    s.list_id=secrets.token_urlsafe(24)
    s.matches=[{"cart":deepcopy(c),"score":sum(points.values()),"points":points}]
    # The text signed at verification must also be the text used on the hold.
    reply=_publish(session,s,0,text,profile,quote,stamp,trace)
    reply.update(summary_parts=s.summary(session.profile),edits=s.edits(session.profile),step=s.step)
    return reply


def _cart_command(store,session,s,cmd,now,stamp,trace):
    if cmd.get("error"):
        return dict(status="answer",message=cmd["error"])
    i=cmd["index"]
    if not cmd["reserve"]:
        return _choose(store,session,s,i,now,stamp,trace)
    if session.held_id:
        return dict(status="answer",message="There’s already a pair in your cart. Please remove it before switching frames.",choices=["Show my cart"])
    if store.sentinel.failures:
        return dict(status="answer",message="Reservations are paused because a store check failed. No pair was added.")
    # A coating edit can change the price, lab time and even the route.
    # First revalidate the original item, then pin that same SKU for the edit.
    if cmd["blue_cut"] is not None and cmd["blue_cut"]!=s.terms.get("blue_cut",False):
        before=s.matches[i]["cart"]
        profile=s.profile(session.profile)
        sku=before["product_id"]
        if shop(store.db,canonical(s.terms,now.date()),profile,now=now,product_id=sku).get("cart")!=before:
            _discard(session)
            return _results(store,session,s,now,trace,"That offer changed. I didn’t reserve anything. ")
        revised=dict(s.terms,blue_cut=cmd["blue_cut"])
        text=canonical(revised,now.date())
        if not text:
            return dict(status="answer",message="Can you confirm which lenses you want? I haven’t changed the cart.")
        proposal=shop(store.db,text,profile,now=now,product_id=sku)
        if proposal.get("status")!="cart":
            detail={"deadline":"It would miss your delivery date.","budget":"The new total exceeds your budget.",
                    "exact_date":"It can’t arrive on the exact date you requested.",
                    "lens":"This frame doesn’t support that lens configuration."}.get(proposal.get("reason"),"I couldn’t verify the new configuration.")
            if cmd["blue_cut"] and revised["classification"]=="sunglasses":
                detail="These sunglasses only support zero power without blue-cut."
            return dict(status="answer",message=f"I couldn’t add #{i+1} with that change. {detail} Your cart is unchanged.",
                        choices=[f"Show {i+1}","Change lenses","Change budget"])
        req,_=resolve(parse(text,now.date()),profile)
        points=_points(proposal["cart"],req)
        updated=deepcopy(s)
        updated.terms=revised
        updated.matches[i]={"cart":proposal["cart"],"points":points,"score":sum(points.values())}
        response=_choose(store,session,updated,i,now,stamp,trace)
        if response["status"]!="cart":
            return dict(status="answer",message="That configuration changed. Please check the frame again.")
        # Commit only if the independent reservation succeeds. Other ranked
        # cards belong to the old lens configuration and must not be reused.
        response["_revised"]=revised
    else:
        response=_choose(store,session,s,i,now,stamp,trace,reserve_intent=True)
    if response["status"]=="cart":
        response["_reserve"]=True
    return response


def receipt(c,rank):
    day=date.fromisoformat(c["delivery_date"])
    lenses="zero power" if c["lens_kind"]=="plano" else "single vision"
    if c["blue_cut"]:
        lenses+=" with blue-cut"
    return (f'I added #{rank}, the {c["colour"]} {c["shape"]} by {c["brand"].title()}, to your demo cart. '
            f'{c["fit"]["width_mm"]:g} mm, {lenses}, {money(c["pricing"]["total_paise"])} including delivery. '
            f'Reserved at {c["node"]} for {c["city"].title()} by {day.day} {day:%b}. No payment or order was placed.')


def chat(store, session, data, now, stamp, trace):
    from .store import StoreError
    raw = data["text"].strip()
    if data.get("list_id") and (not session.guide or data["list_id"] != session.guide.list_id):
        raise StoreError(409, "Those recommendations are from another search. Check your latest options.")
    if not session.guide or data.get("restart"):
        session.guide = Search()
        _discard(session)
    s = session.guide
    plan=route(raw,s)
    if plan.restart:
        session.guide = s = Search()
        _discard(session)
    old_terms=dict(s.terms)
    raw=q=plan.text
    session.options.clear()
    session.style_pending=None
    trace.link(trace.root,"uses",session.graph.profile())
    trace.step("Conversation intent",f"{plan.intent} · {len(s.history)} recent turns · {len(s.matches)} displayed frames")
    def done(payload):
        payload["intent"]=plan.intent
        payload["summary_parts"]=s.summary(session.profile)
        payload["edits"]=s.edits(session.profile)
        if payload["status"]=="answer":
            if s.matches:
                payload.setdefault("choices",[f"Show {i+1}" for i in range(min(2,len(s.matches)))]+["Show me 2–3 samples","Change budget"])
            elif s.step!="results":
                payload.setdefault("choices",_ask(s,session.profile)["choices"])
            else:
                payload.setdefault("choices",["Change budget","Change delivery","Change style"])
        if s.list_id and payload["status"] in ("answer","ask"):
            payload["list_id"]=s.list_id
        payload.setdefault("step",s.step)
        payload.setdefault("sample",s.fit=="demo")
        if plan.greeting and q not in ("hi","new search") and payload["status"]=="ask":
            payload["message"]="Hi! I’d be happy to help. "+payload["message"]
        if plan.comparison and s.matches:
            # Only verified, displayed indices may be included in the comparison.
            refs=plan.comparison
            if len(refs)==2 and all(0<=i<len(s.matches) for i in refs):
                payload["comparison"]=[dict(rank=i+1,**s.matches[i]) for i in refs]
        remember(s,plan,payload,old_terms)
        return payload
    if s.terms.get("deadline"):
        delta = (date.fromisoformat(s.terms["deadline"])-now.date()).days
        if delta<0 or delta != s.terms["max_eta_days"]:
            for k in ("deadline","max_eta_days","delivery_from"):
                s.terms.pop(k,None)
            s.reset_results()
            _discard(session)
            s.step="eta"
            return done(_ask(s,session.profile,"The day changed. Please confirm a fresh deadline."))
    if plan.intent==EXPLAIN and s.matches:
        # Validate each displayed SKU again. If a live fact changed, answer
        # with a freshly numbered list instead of quoting stale information.
        text=canonical(s.terms,now.date())
        if not text or any(shop(store.db,text,s.profile(session.profile),now=now,
                         product_id=m["cart"]["product_id"]).get("cart")!=m["cart"] for m in s.matches):
            _discard(session)
            return done(_results(store,session,s,now,trace,"An offer changed, so I rechecked your choices. "))
        trace.step("Conversation evidence","Rechecked the displayed pairs against current inventory")
    if plan.reply:
        return done(plan.reply)
    if plan.command:
        return done(_cart_command(store,session,s,plan.command,now,stamp,trace))
    if plan.topic=="summary":
        parts=s.summary(session.profile)
        return done(dict(status="answer",message=("So far, you’ve chosen "+", ".join(parts)+"." if parts else "We haven’t set any preferences yet.")))
    if plan.topic=="open_cart":
        return done(dict(status="answer",open_cart=True,message="Here’s your demo cart. You can remove a pair there."))
    if plan.topic=="eta":
        cart=s.matches[plan.focus]["cart"]
        d=date.fromisoformat(cart["delivery_date"])
        days=cart["eta_days"]
        return done(dict(status="answer",message=f'Option #{plan.focus+1} is due in {cart["city"].title()} by {d:%A}, {d.day} {d:%B} ({days} day{"s" if days!=1 else ""}), including lens preparation.'))
    if plan.intent==SHOW and q in ("","refresh options"):
        return done(_options(store,session,s,now,trace,plan))
    if q in ("hi","new search"):
        if s.matches:
            return done(dict(status="answer",message="Hi! Would you like to compare your current picks or look for a different style?",
                             choices=(["Compare 1 and 2"] if len(s.matches)>1 else ["Why #1?"])+["Show me 2–3 samples","Change style"]))
        return done(_ask(s,session.profile,"Hi! I’ll help you find a pair that fits your face, budget and schedule."))
    if q in ("what is my size","what size am i","my profile","what is my fit","my size","what's my size"):
        profile = s.profile(session.profile)
        name = "The sample shopper" if s.fit=="demo" else "Your saved profile"
        return done(dict(status="answer",message=f'{name} has a {profile["width_mm"]:g} mm width and {profile["face_shape"]} face shape. That falls in the {band(profile["width_mm"])} range. You can review your measurements in Find my fit.'))
    remove=next((k for k,v in REMOVE.items() if q==v.lower()),None)
    if q in ("any color","all colours","all colors"):
        remove="colour"
    if remove and remove!="blue_cut":
        if remove in s.terms:
            del s.terms[remove]
            s.styled=True
            _discard(session)
            s.reset_results()
        return done(_options(store,session,s,now,trace,plan))
    if re.search(r"(?<![\w₹])\d{6}(?!\d)",q) and (s.step=="city" or re.fullmatch(r"\d{6}", q) or re.search(r"pin\s*(?:code)?|\bdeliver(?:y)?\b|\bto \d{6}",q)):
        return done(_ask(s,session.profile,"I can check city-level routes only. Please give the delivery city without a PIN code."))
    edits = {"price":"budget","budget":"budget","time":"eta","delivery":"eta","deadline":"eta",
             "city":"city","style":"style","fit":"fit","size":"fit","lenses":"lens","lens":"lens"}
    change = re.fullmatch(r"(?:(?:can|could) (?:i|you|we) |i want to )?(?:edit|change|update)(?: my| the)? (price|budget|time|delivery|deadline|city|style|fit|size|lenses|lens)",q)
    if change:
        s.step=edits[change[1]]
        s.reset_results()
        _discard(session)
        return done(_ask(s,session.profile))
    if q in ("i don't know my size","i don't know my face shape","i don't know my fit","help me measure","measure my face","check my fit","photo fit","scan my face"):
        return done(dict(status="ask",step="fit",message="Use a photo or a confirmed width in your fit profile. I’ll keep your shopping preferences.",choices=[SAVED]))
    if q in ("i don't know","i dont know","not sure","i'm not sure","no idea") and s.step in ("budget","eta"):
        hint = ("You can set a starting limit and change it later." if s.step=="budget" else
                "Choose No deadline if there’s no particular date.")
        return done(_ask(s,session.profile,hint))
    if q in ("i don't know","i dont know","not sure","anything","skip","no preference","whatever") and s.step in ("budget","eta","style"):
        q = {"budget":"no budget limit","eta":"no deadline","style":"any style"}[s.step]
        raw = q
    # These choices are explicit shortcuts, never implicit profile replacements.
    if q == DEMO.lower():
        if DEMO not in _ask(s,session.profile)["choices"]:
            return done(_ask(s,session.profile,"That sample can’t replace your lens or fit requirements."))
        raw = "Pune zero power"
        demo = True
    else:
        demo = q in ("demo fit","use demo fit","sample fit","try demo fit")
    if q in ("use saved fit","use my fit","my saved fit","saved fit"):
        raw="use my fit"
    if q in ("use my lenses","use saved lenses","saved prescription","use my prescription"):
        raw = "single vision" if session.profile["lens_kind"]=="single_vision" else "zero power"
    if q=="prescription eyeglasses":
        raw="single vision eyeglasses"
    if s.step=="lens" and s.terms.get("classification")=="sunglasses" and q in {
            "yes","yes please","yeah","yep","sure","ok","okay","that works","haan"}:
        if s.terms.get("lens_kind")=="single_vision" or s.terms.get("blue_cut"):
            return done(_ask(s,session.profile,"To change your lens request, explicitly select zero power without blue-cut."))
        raw="zero power"
    if s.step=="style" and q in ("no","no thanks","i'm open","don't mind","any will do","any of them","you choose","any works","no particular style","not really","all","up to you"):
        raw = "any style"
    if s.step=="eta" and q in ("any number of days","no time limit","no hurry","any day is fine","i can wait","no urgency"):
        raw = "no deadline"
    if q in ("no budget limit","any budget","no budget","no limit","open budget"):
        raw="no budget limit"
    if q in ("any style","all styles","no style preference","surprise me","show all styles"):
        raw="any style"
    part = interpret(raw,s.step,now.date())
    fields = {k:v for k,v in part["intent"].items() if k!="issues"}
    flags = set(part["flags"])
    if part["error"]:
        reply = _ask(s,session.profile)
        reply["message"] = part["error"]
        reply["rephrase"] = True
        if s.matches:
            reply["choices"] = ["Refresh options","Change budget","Change style"]
        return done(reply)
    if not fields and not flags:
        return done(_ask(s,session.profile))
    if demo or "demo_fit" in flags:
        flags.add("demo_fit")
    pending = deepcopy(s)
    t = pending.terms
    if plan.limit is not None:
        pending.display_limit=plan.limit
    if "clear_polarized" in flags:
        t.pop("polarized",None)
    pending.screens |= "screens" in flags
    pending.subtle |= "subtle" in flags
    supplied_rx = fields.pop("rx", None)
    # Never store raw prescription replies in the conversational history.
    if supplied_rx is not None:
        fields["lens_kind"] = "single_vision"
        pending.needs_rx = supplied_rx != session.profile.get("rx")
    elif fields.get("lens_kind")=="plano":
        pending.needs_rx = False
    if "deadline" in fields or "no_eta" in flags:
        for k in ("deadline","max_eta_days","delivery_from"):
            t.pop(k,None)
        pending.flexible = "no_eta" in flags
    if "no_budget" in flags:
        pending.uncapped=True
        t.pop("budget_paise",None)
    if "budget_paise" in fields:
        pending.uncapped=False
    if "any_style" in flags:
        for k in STYLE:
            t.pop(k,None)
        pending.styled=True
    if "use_city" in flags:
        fields["city"]=session.profile["city"]
    if "use_lens" in flags:
        fields["lens_kind"]=session.profile["lens_kind"]
    if "demo_fit" in flags:
        if (fields.get("lens_kind",t.get("lens_kind"))!="plano" or
            any(k in fields or k in t for k in ("width_mm","face_shape","size","use_member_offer"))):
            return done(_ask(s,session.profile,"The sample is only for a separate zero-power shopper."))
        pending.fit="demo"
    if "use_fit" in flags:
        if s.fit_conflict and q not in ("use saved fit","use my fit","my saved fit","saved fit"):
            return done(_ask(s,session.profile,"Please choose a fit explicitly."))
        if s.fit_conflict:
            for key in ("size","width_mm","face_shape"):
                t.pop(key,None)
        pending.fit="saved"
    t.update(fields)
    if "classification" not in t and t.get("polarized"):
        t["classification"]="sunglasses"
    if "classification" not in t and any(k in fields for k in (*STYLE,"blue_cut","lens_kind","size")):
        t["classification"]="eyeframe"
    if pending.fit=="demo" and t.get("lens_kind")!="plano":
        pending.fit=""
    pending.fit_conflict = (any(t[k]!=session.profile.get(k) for k in ("width_mm","face_shape") if k in t)
                            or ("size" in t and t["size"]!=band(session.profile["width_mm"])))
    if pending.fit_conflict:
        pending.fit=""
    elif "width_mm" in t or "face_shape" in t or ("size" in t and pending.fit=="demo"):
        pending.fit="saved"
    if t.get("lens_kind")=="single_vision" and t.get("classification")!="sunglasses" and not valid_rx(session.profile.get("rx")):
        pending.needs_rx=True
    if t.get("classification")=="sunglasses" and "lens_kind" in fields and fields["lens_kind"]=="plano" and s.step=="lens" and "blue_cut" not in fields:
        if t.get("blue_cut"):
            return done(_ask(s,session.profile,"Please say “zero power without blue-cut” to remove the coating."))
    if pending.terms==s.terms and pending.fit==s.fit and not fields and flags=={"confirm"}:
        return done(_ask(s,session.profile))
    _discard(session)
    pending.reset_results()
    session.guide = s = pending
    if plan.intent==SHOW or plan.limit is not None:
        s.styled=True
    s.step = s.next_step()
    trace.step("Dialogue", "Check all constraints" if s.step=="results" else f"Ask about {s.step}")
    if s.step!="results":
        return done(_ask(s,session.profile))
    return done(_results(store,session,s,now,trace,requested=plan.intent==SHOW or plan.limit is not None,minimum=plan.minimum))

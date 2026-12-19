"""Read-only counterfactual searches. A proposed change has no purchase authority."""
from datetime import date

from .phrases import interpret
from .shortlist import shortlist
from .response import inr

STYLE = ("colour","shape","material","brand","rim")
REMOVE = {k: "Any " + k for k in STYLE}
REMOVE["polarized"]="Remove polarized filter"
REMOVE["blue_cut"]="No blue-cut"


def money(value):
    return inr(value).removesuffix(".00")


def _summary(t, reason):
    shape=" ".join(t[k] for k in ("colour","material","shape","rim","brand") if k in t)
    kind="sunglasses" if t["classification"]=="sunglasses" else "eyeglasses"
    item=(shape+" "+kind).strip()
    if t.get("polarized"):
        item="polarized "+item
    cap=money(t["budget_paise"]) if "budget_paise" in t else "your budget"
    when=date.fromisoformat(t["deadline"]) if "deadline" in t else None
    due=f"{when.day} {when:%b}" if when else "your date"
    return {
        "budget": f"The full price of the eligible {item} exceeds {cap} after lenses, offers and delivery.",
        "deadline": f"None of the eligible {item} can arrive in {t['city'].title()} by {due}, including lens preparation.",
        "exact_date": f"None of the eligible {item} arrive exactly on {due}.",
        "budget_and_deadline": f"The available {item} miss both the {cap} limit and delivery by {due}.",
        "fit_or_style": f"I couldn’t find {item} that match your measurements and style together.",
        "measurements": "The matching frames don’t have all the dimensions I need to check your fit.",
        "lens": f"I can’t verify your lens choice on the matching {item}.",
        "availability": f"I can’t verify an in-stock route to {t['city'].title()} for these {item}.",
        "stock": f"No matching {item} have an available unit right now.",
        "fit": f"The matching {item} don’t pass the width and shape checks together.",
        "review_failed":"I couldn’t independently verify the current offers. Please refresh before choosing a pair."
    }.get(reason, "I couldn’t verify any pair against all your requirements.")


def _edit(cart, terms, today):
    """Describe only the fields a real candidate needs the shopper to change.

    Accept a chip only when the same parser used for typed replies reads it
    back as precisely those edits. A catalog value can be missing, unsupported
    in English, or ambiguous between a brand, a material and a colour.
    """
    fields = {}
    words = []
    for key in STYLE:
        if key in terms and cart.get(key) != terms[key]:
            if not cart.get(key):
                return None
            fields[key] = cart[key]
            words.append(cart[key])
    price = cart["pricing"]["total_paise"]
    if "budget_paise" in terms and price > terms["budget_paise"]:
        fields["budget_paise"] = price
        words.append("up to " + money(price))
    days = cart["eta_days"]
    if "max_eta_days" in terms and days > terms["max_eta_days"]:
        if "delivery_from" in terms:
            return None
        fields.update(deadline=cart["delivery_date"], max_eta_days=days)
        words.append(f"within {days} days")
    if not words:
        return None
    label = " ".join(words).capitalize()
    parsed = interpret(label, "results", today)
    if parsed["flags"] or parsed["intent"] != {"issues": [], **fields}:
        return None
    return label, {**terms, **fields}


def _review_steps(t, reason):
    """Open the relevant question. These controls make no eligibility claim."""
    if reason == "review_failed":
        return ["Refresh options", "Change style"]
    if reason in ("stock", "availability"):
        return ["Refresh options", "Change city", "Change style"]
    if reason in ("fit", "measurements"):
        return ["Change style", "Change fit", "Refresh options"]
    actions = []
    if reason == "lens":
        actions.append("Change lenses")
    if any(k in t for k in STYLE):
        actions.append("Change style")
    if "budget_paise" in t:
        actions.append("Change budget")
    if "deadline" in t:
        actions.append("Change delivery")
    return list(dict.fromkeys(actions + ["Refresh options", "Change style"]))[:3]


def alternatives(db, s, account, now, canonical, reason, have=0, desired=3):
    """Prove each suggested alternative. Never relax an exact day, Rx, width or fit."""
    terms=s.terms
    profile=s.profile(account)
    options=[]
    tried={}
    def check(t):
        text=canonical(t,now.date())
        if not text:
            return None
        if text not in tried:
            tried[text]=shortlist(db,text,profile,now=now,limit=10)
        r=tried[text]
        return r if r["status"]=="matches" and r["count"]>have else None
    def add(label,r):
        if r and len(options)<3 and label not in [k for k,n in options]:
            options.append((label,r["count"]))

    def concrete(result):
        if not result or have:
            return
        # At most ten candidate rows from the already checked shortlist.
        # Re-run the *exact* edit before displaying a name or a result count.
        for m in result["matches"]:
            if len(options) >= 3:
                return
            edit = _edit(m["cart"], terms, now.date())
            if edit:
                label, revised = edit
                add(label, check(revised))

    keys=[k for k in ("polarized","colour","shape","material","brand","rim","blue_cut") if terms.get(k)]
    if reason!="review_failed":
        style_searches=[]
        for k in keys:
            if len(options)==2:
                break
            t=dict(terms)
            if k=="blue_cut":
                t[k]=False
            else:
                t.pop(k)
            result=check(t)
            add(REMOVE[k],result)
            if k in STYLE and result:
                style_searches.append(result)
        if len(options)<2 and sum(k in terms for k in STYLE)>1:
            broad=check({k:v for k,v in terms.items() if k not in STYLE})
            add("Any style",broad)
            if broad and not style_searches:
                style_searches.append(broad)
        for result in style_searches:
            concrete(result)
        if "deadline" in terms and "delivery_from" not in terms and len(options)<3:
            t={k:v for k,v in terms.items() if k not in ("max_eta_days","deadline")}
            later=check(t)
            if later:
                for days,d in sorted({(m["cart"]["eta_days"],m["cart"]["delivery_date"]) for m in later["matches"]}):
                    if days<=terms["max_eta_days"]:
                        continue
                    add(f"Within {days} days",check(dict(t,deadline=d,max_eta_days=days)))
                    break
        if "budget_paise" in terms and len(options)<3:
            t={k:v for k,v in terms.items() if k!="budget_paise"}
            dearer=check(t)
            if dearer:
                prices=sorted({m["cart"]["pricing"]["total_paise"] for m in dearer["matches"]})
                for price in prices:
                    if price>terms["budget_paise"]:
                        add("Up to "+money(price),check(dict(t,budget_paise=price)))
                    if len(options)>=3 or (len(options)>=2 and options[-1][1]>=desired):
                        break
        if not options and not have:
            # Try paired changes only after the single edits failed. Prefer
            # keeping the requested style. Keep exact dates and all fit, Rx,
            # lens, membership and destination requirements in both searches.
            limits={"budget_paise"}
            if "delivery_from" not in terms:
                limits.update(("deadline","max_eta_days"))
            for omit in (limits, limits.union(STYLE)):
                candidate={k:v for k,v in terms.items() if k not in omit}
                if candidate!=terms:
                    concrete(check(candidate))
                if options:
                    break
    note="" if have else _summary(terms,reason)
    if options:
        # When a single change suffices, describe the trade-off in ordinary
        # terms. Every figure comes from an independently checked search.
        prices = [(label.removeprefix("Up to "),n) for label,n in options if label.startswith("Up to ₹")]
        any_colour = next((n for label,n in options if label=="Any colour"), None)
        if len(prices) + int(any_colour is not None) == len(options):
            changes = []
            if any_colour:
                changes.append(f"If you’re open to other colours, I can show {any_colour} "
                               + ("pair" if any_colour==1 else "pairs") + " within your current limits.")
            if prices:
                changes.append(("Keeping your colour, " if any_colour else "") +
                               " or ".join(f"a {price} limit gives you {n} " + ("match" if n==1 else "matches")
                                           for price,n in prices) + ".")
                changes[-1] = changes[-1][0].upper()+changes[-1][1:]
            note = " ".join(x for x in [note,*changes,"Would you like to try that?" if len(options)==1 else "Which would you prefer?"] if x)
        else:
            suggestions=[label+" ("+str(n)+(" match)" if n==1 else " matches)") for label,n in options]
            note+=(" " if note else "")+"These changes would work. "+" · ".join(suggestions)+". Which would you like to try?"
    elif not have:
        # A failed search does not authorize relaxing a limit. These labels
        # navigate to questions or a fresh check, never a ready-to-buy offer.
        steps=_review_steps(terms,reason)
        note+=" I’ve kept your requirements. Choose a detail to review or recheck the search."
        return note,steps
    return note,[label for label,_ in options]

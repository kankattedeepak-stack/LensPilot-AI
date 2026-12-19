"""Deterministic pricing copy and a strictly optional, local model adapter."""
from __future__ import annotations

import json
from datetime import date

from .intent import parse


def inr(paise):
    return f"₹{paise // 100:,}.{paise % 100:02}"


def explain(cart):
    """Render only verified fields, with no generated prices or guarantees."""
    p, f = cart["pricing"], cart["fit"]
    lens = "single vision" if cart["lens_kind"] == "single_vision" else "zero power"
    coating = "blue-cut" if cart["blue_cut"] else "no coating"
    offer = p["offer"] or "none"
    return (f"{cart['name']} fits the configured {f['size']} band. "
            f"Frame {f['width_mm']:g} mm, measured face {f['measured_width_mm']:g} mm. "
            f"Frame {inr(p['frame_paise'])} + {lens} {inr(p['lens_paise'])} + "
            f"{coating} {inr(p['blue_cut_paise'])} + delivery {inr(p['delivery_paise'])} "
            f"− discount {inr(p['discount_paise'])} ({offer}) = {inr(p['total_paise'])}. "
            f"No membership added. Simulated delivery to {cart['city'].title()} on "
            f"{cart['delivery_date']}. Stock is not held.")


def suggest_rephrase(text: str, today: date, local_model):
    """Optional one-call parser for a private, approved inference backend.

    Pass a callable accepting a dictionary and returning a JSON string. Invoke
    only on approved input. Its output is always a suggestion for confirmation.
    Nothing here has access to the database, cart builder or account profile.
    """
    original = parse(text, today)
    if (not original["issues"] or not isinstance(text, str)
            or not 0 < len(text.strip()) <= 1024):
        return None
    message = {
        "instruction": ("Rewrite one eyewear request in simple English preserving all constraints. "
                        "Do not invent values. If uncertain return null. Use one JSON object with "
                        "the sole field 'request', a string or null."),
        "text": text,
        "today_ist": today.isoformat(),
    }
    try:
        raw = local_model(message)
        if not isinstance(raw, str) or len(raw) > 2048:
            return None
        proposal = json.loads(raw)
        if not isinstance(proposal, dict) or set(proposal) != {"request"}:
            return None
        candidate = proposal["request"]
        parsed = parse(candidate, today)
        if parsed["issues"] or any(parsed.get(k) != v for k, v in original.items() if k != "issues"):
            return None
        return {"status": "clarify", "proposed_request": candidate, "requires_confirmation": True}
    except (ValueError, TypeError, OSError, RecursionError, RuntimeError):
        return None

"""Opt-in style clarification. The network receives one allowlisted adjective only."""
from __future__ import annotations

import json
import re
from datetime import date
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .intent import parse
from .response import suggest_rephrase

_ENDPOINT = "http://127.0.0.1:11434/api/chat"
_SHAPES = ("rectangle", "square", "round", "oval", "geometric", "cat eye", "aviator", "clubmaster")
_STYLE = re.compile(
    r"\b(?:angular|bold|boxy|circular|classic|curvy|edgy|geometrical|minimalist|"
    r"retro|rounded|sharp|sleek|vintage|winged)\b", re.ASCII | re.IGNORECASE
)
_LIMIT = 4096


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _shape(model: str, style: str) -> str | None:
    payload = {
        "model": model, "stream": False, "format": "json",
        "options": {"temperature": 0, "num_predict": 32},
        "messages": [
            {"role": "system", "content": (
                "Suggest a single eyewear frame shape for this style adjective. "
                "Return JSON with only the key shape. Use null if unsure. Choices: "
                + ", ".join(_SHAPES)
            )},
            {"role": "user", "content": style},
        ],
    }
    request = Request(_ENDPOINT, data=json.dumps(payload).encode(), method="POST",
                      headers={"Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=2) as response:
            raw = response.read(_LIMIT + 1)
            if response.status != 200 or len(raw) > _LIMIT:
                return None
        reply = json.loads(raw)
        if not isinstance(reply, dict) or reply.get("done") is not True or "error" in reply:
            return None
        message = reply.get("message")
        if (not isinstance(message, dict) or message.get("role") != "assistant"
                or message.get("tool_calls") or not isinstance(message.get("content"), str)):
            return None
        proposal = json.loads(message["content"])
        if isinstance(proposal, dict) and set(proposal) == {"shape"} and proposal["shape"] in _SHAPES:
            return proposal["shape"]
    except HTTPError as exc:
        exc.close()
    except (OSError, HTTPException, ValueError, RecursionError):
        pass
    return None


def rephrase(text: str, today: date, model: str | None) -> str | None:
    """Return editable wording for explicit customer confirmation, never a cart."""
    if (not isinstance(model, str) or "cloud" in model.lower()
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}(?::[A-Za-z0-9_.-]{1,48})?", model)
            or not isinstance(text, str) or not 0 < len(text) <= 1024):
        return None
    matches = list(_STYLE.finditer(text))
    if len(matches) != 1 or "shape" in parse(text, today):
        return None
    term = matches[0]

    def replace(shape):
        return text[:term.start()] + shape + text[term.end():]

    # Confirm this one word is the only ambiguity before making any model call.
    # A neutral probe catches incomplete requests, contact details and conflicts.
    probe = parse(replace("rectangle"), today)
    if (probe["issues"] or probe.get("shape") != "rectangle" or "rx" in probe
            or probe.get("lens_kind") == "single_vision" or "width_mm" in probe or "face_shape" in probe):
        return None

    def local_model(_private_message):
        # Never serialize _private_message. It contains the customer's original text.
        selected = _shape(model, term.group().lower())
        return json.dumps({"request": replace(selected) if selected else None})

    suggestion = suggest_rephrase(text, today, local_model)
    if suggestion and suggestion["requires_confirmation"] and suggestion["status"] == "clarify":
        return suggestion["proposed_request"]
    return None

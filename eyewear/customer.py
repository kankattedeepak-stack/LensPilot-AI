"""Read one customer's historical ODIN data for private review, never auto-cart."""
from __future__ import annotations

import csv
import math
import re
from copy import deepcopy
from datetime import date

_COLUMNS = frozenset({
    "customer_id", "purchase_date", "face_shape", "face_proportion", "vision",
    "astigmatism", "sph_right", "cyl_right", "axis_right", "sph_left",
    "cyl_left", "axis_left", "pd_mm",
})


def _number(raw: str) -> float:
    if not re.fullmatch(r"[+-]?[0-9]{1,3}(?:\.[0-9]{1,4})?", raw):
        raise ValueError("Missing or malformed historical measurement.")
    return float(raw)


def _eye(row: dict, side: str) -> dict:
    sph, cyl = (_number(row[f"{key}_{side}"]) for key in ("sph", "cyl"))
    value = row[f"axis_{side}"]
    if value and not re.fullmatch(r"[0-9]{1,3}", value):
        raise ValueError("Invalid historical AXIS.")
    axis = int(value) if value else None
    if (cyl and not axis) or (axis is not None and not 0 <= axis <= 180):
        raise ValueError("Check historical CYL and AXIS.")
    return {"sph": sph, "cyl": cyl, "axis": axis}


def _review_fields(row: dict) -> dict:
    # Keep both eyes and PD for same-day comparisons even for zero power.
    if not row["face_shape"] or not row["face_proportion"]:
        raise ValueError("Missing historical fit details.")
    eyes = {side: _eye(row, side) for side in ("right", "left")}
    has_cyl = any(e["cyl"] for e in eyes.values())
    powered = has_cyl or any(e["sph"] for e in eyes.values())
    label = row["astigmatism"].split(" ", 1)[0]
    if (label not in {"none", "no", "low", "moderate", "high", "yes"}
            or (label not in {"none", "no"}) != has_cyl):
        raise ValueError("Check the astigmatism label and CYL.")
    vision = row["vision"]
    if vision in {"zero power", "plano"}:
        expected_power = False
    elif vision.startswith(("mild myopia", "moderate myopia", "high myopia",
                            "myopia", "hyperopia", "cylinder only")):
        expected_power = True
    else:
        raise ValueError("Unsupported historical vision category.")
    if expected_power != powered:
        raise ValueError("Check the vision label against both eyes.")
    pd = _number(row["pd_mm"])
    if pd <= 0:
        raise ValueError("Check the recorded PD.")
    return {
        "face_shape": row["face_shape"],
        "face_proportion": row["face_proportion"],
        "lens_kind": "single_vision" if powered else "plano",
        "rx": {**eyes, "pd_mm": pd, "astigmatism": has_cyl},
    }


def history_draft(path, customer_id: str, as_of: date) -> dict:
    """Read a dated review draft. This offline operation scans an ODIN CSV once."""
    if not isinstance(customer_id, str) or not customer_id.strip() or type(as_of) is not date:
        raise ValueError("Supply a customer ID and an as-of date.")
    latest = None
    selected = []
    with open(path, encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src, strict=True)
        names = reader.fieldnames or []
        if not _COLUMNS.issubset(names) or len(names) != len(set(names)):
            raise ValueError("Missing or duplicate ODIN history headers.")
        for row in reader:
            if row["customer_id"] != customer_id:
                continue
            if None in row or None in row.values():
                raise ValueError("Malformed historical record.")
            try:
                day = date.fromisoformat(row["purchase_date"].strip())
            except ValueError:
                continue
            if day > as_of or (latest is not None and day < latest):
                continue
            if day != latest:
                selected.clear()
                latest = day
            selected.append({key: " ".join(row[key].casefold().split())
                             for key in _COLUMNS - {"customer_id", "purchase_date"}})
    if not selected:
        raise ValueError("No dated purchase available for review.")
    draft = _review_fields(selected[0])
    if any(row["vision"] != selected[0]["vision"]
           or row["astigmatism"] != selected[0]["astigmatism"]
           or _review_fields(row) != draft for row in selected[1:]):
        raise ValueError("Conflicting same-day fit or prescription. Obtain a current profile.")
    if draft["lens_kind"] == "plano":
        del draft["rx"]
    return {**draft, "source_date": latest.isoformat(), "requires_confirmation": True}


def confirm_profile(draft: dict, *, width_mm: float, city: str, confirmed: bool = False) -> dict:
    """After private review, bind fresh measurements. Never grant membership."""
    if confirmed is not True or draft.get("requires_confirmation") is not True:
        raise ValueError("Review the historical details and explicitly confirm them first.")
    if (type(width_mm) not in (int, float) or not 0 < width_mm < 1000
            or not math.isfinite(width_mm) or not isinstance(city, str) or not city.strip()):
        raise ValueError("Supply a measured face width in mm and a destination city.")
    fields = ("face_shape", "face_proportion", "lens_kind", "rx")
    return {**{key: deepcopy(draft[key]) for key in fields if key in draft},
            "width_mm": width_mm, "city": " ".join(city.casefold().split())}

"""Display units for legacy geometric results (gum line, margin, contacts, insertion, undercut).

Those modules store coordinate lengths under `*_mm` names and write "mm" into reason texts, but the values are
in native scan coordinates. Stored artifacts are never changed. For display and export, the recorded unit
evidence of the current dimensions result (the existing mechanism) decides the label: with declared or
verified evidence lengths are multiplied by the recorded scale (areas by its square) and labelled mm; otherwise
they stay in native scan units.
"""
from copy import deepcopy

from ..report.facts import _NATIVE_LENGTH
from . import dimensions_service

UNCONFIRMED = {"status": "unconfirmed", "millimetres_per_native_unit": None, "source": None}


def evidence(case, jobs) -> dict:
    """Unit evidence of the case's current dimensions result, as the report uses it; unconfirmed otherwise."""
    result = dimensions_service.result_for(dimensions_service.current(case, jobs))
    units = ((result or {}).get("values") or {}).get("units") or ((result or {}).get("inputs") or {}).get("units")
    if not units or units.get("status") not in ("unconfirmed", "declared", "verified"):
        return dict(UNCONFIRMED)
    return {k: units.get(k) for k in UNCONFIRMED}


def scale(units: dict) -> float | None:
    value = units.get("millimetres_per_native_unit")
    return value if units.get("status") in ("declared", "verified") and value else None


def relabel(text: str | None, units: dict) -> str | None:
    """Rewrite '<number> mm' / '<number> mm²' using the evidence; numbers are converted only with a recorded scale."""
    if not text:
        return text
    factor = scale(units)

    def render(match):
        squared = bool(match[2])
        value = float(match[1]) * (factor ** (2 if squared else 1) if factor else 1)
        return f"{value:.8g} " + ("mm" if factor else "native scan units") + ("²" if squared else "")

    return _NATIVE_LENGTH.sub(render, text)


def display(result: dict | None, units: dict) -> dict | None:
    """A copy of a module result with relabelled reason texts and the evidence attached as `display_units`."""
    if not result:
        return result
    out = deepcopy(result)
    out["reason"] = relabel(out.get("reason"), units)
    for side in ("mesial", "distal"):
        part = (out.get("values") or {}).get(side)
        if isinstance(part, dict):
            part["reason"] = relabel(part.get("reason"), units)
    out["display_units"] = units
    return out

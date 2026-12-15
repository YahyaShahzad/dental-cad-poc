"""Validate a report plan and render factual statements from trusted records."""
from .facts import MODEL_CARD

TITLES = {
    "case_overview": "Case overview",
    "segmentation": "Segmentation analysis",
    "dimensions": "Anatomical dimension analysis",
    "margin": "Gum line and margin analysis",
    "contacts": "Mesial and distal contact analysis",
    "insertion_undercut": "Insertion direction and undercut analysis",
    "reliability": "Measurement reliability assessment",
    "technician_review": "Issues requiring technician review",
    "limitations": "Limitations",
    "summary": "Overall summary",
}
SCOPES = {"full_region": "Full tooth region", "largest_component": "Largest connected component"}
STATUSES = {"measured": "measured", "estimated": "estimated", "low_confidence": "low confidence",
            "unavailable": "unavailable"}
METRICS = ("mesiodistal_width", "buccolingual_width", "visible_crown_height", "tooth_surface_area",
           "connected_component_count")
DIMENSIONS = tuple(tuple(f"dimensions.{scope}.{metric}" for metric in METRICS) for scope in SCOPES)
LEADS = {
    "direct": "",
    "findings": "The source facts record the following findings.",
    "review": "Review the findings marked estimated, low confidence, or unavailable.",
    "scopes": "The findings below include both measurement scopes.",
}
MAX_PARAGRAPHS = 8
MAX_FACTS = 32


class InvalidDraft(ValueError):
    pass


def section_facts(facts: list[dict]) -> dict[str, list[list[str]]]:
    """The template and model share the same coverage requirements."""
    keyed = {fact["key"]: fact for fact in facts if fact.get("key")}
    review_keys = ("seg.target_conf", "gum.length", "margin.length", "margin.mean_dev",
                   "contact.mesial.gap", "contact.mesial.joined", "contact.distal.gap", "contact.distal.joined",
                   "ins.angle", "uc.area", "dimensions.unavailable", *sum(DIMENSIONS, ()))
    review = tuple(key for key in review_keys if key in keyed and keyed[key]["status"] in ("low_confidence", "unavailable"))
    comparisons = tuple(key for key in keyed if key.startswith("dimensions.comparison."))
    groups = {
        "case_overview": [("case.number", "case.target_fdi", "case.jaw")],
        "segmentation": [("seg.teeth_count", "seg.detected_fdi"), ("seg.target_conf", "seg.orientation_conf")],
        "dimensions": [("dimensions.unavailable",), *DIMENSIONS],
        "margin": [("gum.length", "gum.closed"), ("margin.length", "margin.mean_dev", "margin.max_dev",
                                                 "margin.coverage", "margin.edited")],
        "contacts": [tuple(f"contact.{side}.{metric}" for metric in ("fdi", "gap", "area", "tolerance", "joined"))
                     for side in ("mesial", "distal")],
        "insertion_undercut": [("ins.angle", "ins.long", "ins.residual"), ("uc.area", "uc.depth")],
        "reliability": [("dimensions.unit_evidence", "dimensions.unit_scale"), comparisons,
                        ("seg.target_conf", "margin.length", "contact.mesial.gap", "contact.distal.gap")],
        "technician_review": [review[:10], review[10:]],
        "limitations": [tuple(f"limitation.{i}" for i in range(len(MODEL_CARD["limitations"])))],
        "summary": [("case.target_fdi", "seg.target_conf", "margin.length", "dimensions.unavailable"),
                    ("dimensions.full_region.mesiodistal_width", "dimensions.full_region.visible_crown_height")],
    }
    return {section: [ids for part in chunks if (ids := [keyed[k]["id"] for k in part if k in keyed])]
            for section, chunks in groups.items()}


def model_schema() -> dict:
    paragraph = {"type": "object", "additionalProperties": False, "required": ["lead", "facts"], "properties": {
        "lead": {"enum": list(LEADS)},
        "facts": {"type": "array", "minItems": 1, "maxItems": MAX_FACTS,
                  "items": {"type": "string", "pattern": "^F[0-9]+$"}},
    }}
    sections = {s: {"type": "array", "maxItems": MAX_PARAGRAPHS, "items": paragraph} for s in TITLES}
    return {"type": "object", "additionalProperties": False, "required": ["sections"], "properties": {
        "sections": {"type": "object", "additionalProperties": False, "required": list(TITLES), "properties": sections},
    }}


def _display_value(value):
    if isinstance(value, (list, tuple)):
        return ", ".join(_display_value(v) for v in value)
    return f"{value:.8g}" if isinstance(value, float) else str(value)


def display_unit(unit: str | None) -> str:
    return {"native_unit": "native scan units", "native_unit²": "native scan units²",
            "native_unit^2": "native scan units²", "mm^2": "mm²"}.get(unit, unit or "")


def fact_sentence(fact: dict) -> str:
    label, status, value = fact["label"], fact["status"], fact["value"]
    unit = display_unit(fact.get("unit"))
    if fact["group"] == "method":
        statement = value.rstrip(".")
    elif status == "unavailable" or value is None:
        statement = f"{label} is unavailable"
    else:
        suffix = unit if unit in ("%", "°") else f" {unit}" if unit else ""
        statement = f"{label}: {_display_value(value)}{suffix} ({STATUSES[status]})"
    reason = fact.get("reason")
    if reason:
        statement += f" — {reason.rstrip('.')}"
    return f"{statement} [{fact['id']}]."


def render_plan(plan: dict, facts: list[dict]) -> dict[str, list[str]]:
    """A model chooses ordering and approved transitions. It cannot write a factual clause."""
    required = section_facts(facts)
    indexed = {fact["id"]: fact for fact in facts}
    if not isinstance(plan, dict) or set(plan) != {"sections"}:
        raise InvalidDraft("Response must contain only sections.")
    sections = plan["sections"]
    if not isinstance(sections, dict) or set(sections) != set(TITLES):
        raise InvalidDraft("Response must contain the required report sections.")
    out = {}
    for section in TITLES:
        paragraphs = sections[section]
        if not isinstance(paragraphs, list) or len(paragraphs) > MAX_PARAGRAPHS:
            raise InvalidDraft(f"Invalid paragraph list in {section}.")
        expected = {fid for group in required[section] for fid in group}
        used = set()
        out[section] = []
        for paragraph in paragraphs:
            if not isinstance(paragraph, dict) or set(paragraph) != {"lead", "facts"}:
                raise InvalidDraft(f"Only a transition and fact references are allowed in {section}.")
            transition, refs = paragraph["lead"], paragraph["facts"]
            if not isinstance(transition, str) or transition not in LEADS:
                raise InvalidDraft(f"Unapproved transition in {section}.")
            if not isinstance(refs, list) or not 1 <= len(refs) <= MAX_FACTS:
                raise InvalidDraft(f"Invalid fact list in {section}.")
            for ref in refs:
                if not isinstance(ref, str) or ref not in expected or ref in used:
                    raise InvalidDraft(f"Unknown, out-of-scope, or repeated fact in {section}.")
                used.add(ref)
            claims = [indexed[ref] for ref in refs]
            if transition == "review" and all(f["status"] == "measured" for f in claims):
                raise InvalidDraft(f"Review transition lacks a quality flag in {section}.")
            if transition == "scopes" and not SCOPES.keys() <= {f.get("scope") for f in claims}:
                raise InvalidDraft(f"Scope transition needs both measurement scopes in {section}.")
            out[section].append(" ".join(part for part in (LEADS[transition], *(fact_sentence(f) for f in claims)) if part))
        if used != expected:
            raise InvalidDraft(f"Required facts are missing from {section}.")
        if not out[section]:
            out[section] = ["No source facts are available for this section."]
    return out
